# -*- coding: utf-8 -*-
"""Bootstrap SFM's native per-shot animation-track infrastructure.

A truly empty shot has no ``channelTrackGroup`` /
``animSetEditorChannels`` track.  Those objects carry native editor state and
must not be hand-built.  SFM's own "Create Animation Set for New Light" action
creates them without a picker or mouse input.

The action is queued with ``QTimer.singleShot(0, ...)``.  It must run only
after the bridge's main-thread pump has returned; triggering it re-entrantly
from the pump can crash SFM.  The bridge retries the original operation
after the queued native action has had a chance to run.
"""

import sfmApp
import vs
from PySide import QtCore, QtGui


class NativeTrackBootstrapRequired(RuntimeError):
    """Non-fatal control flow: native bootstrap queued; retry shortly."""

    code = "native_track_bootstrap_queued"

    def __init__(self, info):
        RuntimeError.__init__(
            self,
            "empty session: native animation-track bootstrap queued; retry "
            "the operation shortly")
        self.data = info or {}


def native_track_exists(shot):
    """Return True when the shot has SFM's native channels track."""
    try:
        tg = shot.FindTrackGroup("channelTrackGroup")
        return tg is not None and tg.FindTrack("animSetEditorChannels") is not None
    except Exception:
        return False


def _prepare_scene(shot):
    """Create the minimal native scene containers used by the light action."""
    if shot.scene is None:
        scene = vs.CreateElement("DmeDag", "scene", shot.GetFileId())
        shot.SetValue("scene", scene)
    else:
        scene = shot.scene
    for name in ("Lights", "Cameras"):
        try:
            if not any(scene.children[i].GetName() == name
                       for i in range(len(scene.children))):
                scene.FindOrAddChild(name)
        except Exception:
            # The native action can create missing containers itself on some
            # builds; preserve the original error if it cannot.
            pass
    return scene


def _find_action(text):
    """Find a native Animation Set Editor QAction by visible label."""
    app = QtGui.QApplication.instance()
    if app is None:
        return None
    for widget in app.allWidgets():
        try:
            if str(widget.metaObject().className()) != "CQAnimationSetEditor":
                continue
            if not hasattr(widget, "actions"):
                continue
            for action in widget.actions():
                if str(action.text()) == text:
                    return action
        except Exception:
            continue
    return None


def refresh_native_element_visibility(name, allow_defer=True, attempt=0):
    """Toggle an Animation Set Editor eye icon off/on natively.

    SFM's DME-to-engine scene cache does not notice a script-created model
    until the editor's visibility role changes.  The tree's column 2 uses
    ``CheckStateRole`` with the tooltip ``Toggle Visibility``.  Driving that
    model role is the same operation as clicking the eye icon, but requires
    no mouse input and leaves the element visible.
    """
    name = str(name)
    sfmApp.ProcessEvents()
    app = QtGui.QApplication.instance()
    if app is None:
        raise RuntimeError("Qt application unavailable for native refresh")
    for header in app.allWidgets():
        try:
            if str(header.metaObject().className()) != "QHeaderView":
                continue
            model = header.model()
            if model is None or model.columnCount() < 3:
                continue
            parent = header.parent()
            in_tree = False
            for _ in range(6):
                if parent is None:
                    break
                if str(parent.metaObject().className()) == \
                        "CQAnimationSetControlTree":
                    in_tree = True
                    break
                parent = parent.parent()
            if not in_tree:
                continue
            def find_index(parent, depth=0):
                if depth > 12:
                    return None
                # Check siblings first so top-level model wrappers do not
                # require walking every light/camera control subtree.
                for i in range(model.rowCount(parent)):
                    candidate = model.index(i, 0, parent)
                    if str(candidate.data(QtCore.Qt.DisplayRole)) == name:
                        return candidate
                for i in range(model.rowCount(parent)):
                    child = find_index(model.index(i, 0, parent), depth + 1)
                    if child is not None:
                        return child
                return None

            found = find_index(QtCore.QModelIndex())
            if found is None:
                continue
            index = model.index(found.row(), 2, found.parent())
            tooltip = str(index.data(QtCore.Qt.ToolTipRole))
            if "Toggle Visibility" not in tooltip:
                continue
            off_ok = bool(model.setData(index, QtCore.Qt.Unchecked,
                                        QtCore.Qt.CheckStateRole))
            sfmApp.ProcessEvents()
            on_ok = bool(model.setData(index, QtCore.Qt.Checked,
                                       QtCore.Qt.CheckStateRole))
            sfmApp.ProcessEvents()
            if off_ok and on_ok:
                return {"refreshed": True, "row": found.row(),
                        "method": "native eye-icon CheckStateRole"}
            if allow_defer and attempt < 2:
                QtCore.QTimer.singleShot(
                    300, lambda: refresh_native_element_visibility(
                        name, False, attempt + 1))
                return {"refreshed": False, "queued": True,
                        "row": found.row(),
                        "method": "native eye-icon CheckStateRole"}
            return {"refreshed": False, "row": found.row(),
                    "method": "native eye-icon CheckStateRole"}
        except Exception:
            continue
    if allow_defer and attempt < 2:
        QtCore.QTimer.singleShot(
            300, lambda: refresh_native_element_visibility(
                name, False, attempt + 1))
        return {"refreshed": False, "queued": True,
                "method": "native eye-icon CheckStateRole"}
    return {"refreshed": False, "queued": False,
            "error": "visibility role not found",
            "method": "native eye-icon CheckStateRole"}


def refresh_scene_visibility():
    """Refresh the rendered scene through the native Cameras group eye."""
    return refresh_native_element_visibility("Cameras")


def queue_native_track_bootstrap(shot=None):
    """Queue SFM's native light action and return bootstrap metadata.

    This function never pumps the Qt event loop.  The caller raises
    :class:`NativeTrackBootstrapRequired`; the bridge pump then returns and the
    queued action runs at a safe event-loop boundary.
    """
    if shot is None:
        shot = sfmApp.GetShotAtCurrentTime()
        if shot is None:
            shots = sfmApp.GetShots() or []
            shot = shots[0] if shots else None
    if shot is None:
        raise RuntimeError("no shots in this session")
    if native_track_exists(shot):
        return {"queued": False, "reason": "already_initialized"}

    guard = vs.CUndoScopeGuard("sfm-mcp: prepare native track bootstrap")
    try:
        _prepare_scene(shot)
    finally:
        del guard

    label = "Create Animation Set for New Light"
    action = _find_action(label)
    if action is None:
        raise RuntimeError(
            "empty session and native Animation Set Editor action not found: "
            + label)
    QtCore.QTimer.singleShot(0, action.trigger)
    return {"queued": True, "action": label,
            "bootstrap_element": "light1"}
