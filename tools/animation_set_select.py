# -*- coding: utf-8 -*-
"""Animation Set Editor selection and native rig menu trigger.

Uses exact row geometry and real mouse clicks. See docs/models.md for details.

Public functions:
    select_animation_set(name, focus=True)
    apply_native_rig(anim_set, rig_script='rig_biped_simple', wait_ms=2500)
    pending_status()
"""

import re

import ctypes
from PySide import QtCore, QtGui, shiboken
import vs


_APP_SPY = "_sfm_mcp_animset_menu_spy"
_APP_PENDING = "_sfm_mcp_animset_pending"
_APP_LOG = "_sfm_mcp_animset_log"

_LEFT_DOWN = 0x0002
_LEFT_UP = 0x0004
_RIGHT_DOWN = 0x0008
_RIGHT_UP = 0x0010

_EXPLANATION = (
    "Requires approval because it takes control of the mouse. "
    "See docs/models.md for details."
)


def _tree_parts():
    """Return (app, widget, QTreeView wrapper, viewport, model)."""
    app = QtGui.QApplication.instance()
    if app is None:
        raise RuntimeError("no QApplication instance")

    for widget in app.allWidgets():
        if str(widget.metaObject().className()) != "CQAnimationSetControlTree":
            continue

        ptr = shiboken.getCppPointer(widget)
        addr = long(ptr[0]) if isinstance(ptr, tuple) else long(ptr)
        tree = shiboken.wrapInstance(addr, QtGui.QTreeView)

        viewport = None
        for child in widget.findChildren(QtGui.QWidget):
            if child.objectName() == "qt_scrollarea_viewport":
                viewport = child
                break

        selection_models = widget.findChildren(QtGui.QItemSelectionModel)
        if viewport is None or not selection_models:
            raise RuntimeError(
                "Animation Set Editor tree is missing its viewport or model")

        return app, widget, tree, viewport, selection_models[0].model()

    raise RuntimeError("Animation Set Editor control tree not found")


def _find_index(model, name):
    """Find a top-level animation-set row by its displayed name."""
    want = str(name)
    available = []
    for row in range(model.rowCount()):
        idx = model.index(row, 0, QtCore.QModelIndex())
        label = str(idx.data(QtCore.Qt.DisplayRole)) if idx.isValid() else ""
        available.append(label)
        if label == want:
            return idx
    raise ValueError("animation set not found: %s (available: %s)" %
                     (want, ", ".join(available)))


def _row_geometry(name, focus=True):
    """Resolve exact global click point for an animation-set row."""
    app, widget, tree, viewport, model = _tree_parts()
    idx = _find_index(model, name)

    if focus:
        try:
            tree.scrollTo(idx)
            QtGui.QApplication.processEvents()
        except Exception:
            pass

    rect = tree.visualRect(idx)
    if rect.isEmpty():
        raise RuntimeError("row has no visible geometry: %s" % name)

    point = viewport.mapToGlobal(rect.center())

    if focus:
        try:
            ctypes.windll.user32.SetForegroundWindow(int(widget.winId()))
        except Exception:
            pass
        try:
            widget.activateWindow()
        except Exception:
            pass

    info = {
        "anim_set": str(name),
        "row": int(idx.row()),
        "rect": [int(rect.x()), int(rect.y()),
                 int(rect.width()), int(rect.height())],
        "global": [int(point.x()), int(point.y())],
    }
    return app, info


def _click_left(x, y):
    QtGui.QCursor.setPos(int(x), int(y))
    user32 = ctypes.windll.user32
    user32.mouse_event(_LEFT_DOWN, 0, 0, 0, 0)
    user32.mouse_event(_LEFT_UP, 0, 0, 0, 0)


def _click_right():
    user32 = ctypes.windll.user32
    user32.mouse_event(_RIGHT_DOWN, 0, 0, 0, 0)
    user32.mouse_event(_RIGHT_UP, 0, 0, 0, 0)


def _menu_event_types():
    kinds = [QtCore.QEvent.Show]
    extra = getattr(QtCore.QEvent, "ShowToParent", None)
    if extra is not None:
        kinds.append(extra)
    return kinds


def _find_action(menu, text):
    for action in menu.actions():
        try:
            if str(action.text()) == str(text):
                return action
        except Exception:
            continue
    return None


def _resolve_action(root_menu, path):
    menu = root_menu
    steps = list(path)
    for step in steps[:-1]:
        action = _find_action(menu, step)
        if action is None:
            return None
        menu = action.menu()
        if menu is None:
            return None
    return _find_action(menu, steps[-1])


class _MenuActionSpy(QtCore.QObject):
    """App-wide event filter: trigger one native QMenu action, once."""

    def __init__(self, app, path, log, parent=None):
        QtCore.QObject.__init__(self, parent)
        self._app = app
        self._path = list(path)
        self._log = log
        self._fired = False

    def eventFilter(self, obj, event):
        if self._fired or not isinstance(obj, QtGui.QMenu):
            return False
        if event.type() not in _menu_event_types():
            return False
        if str(obj.title()) != "AnimationSet Editor Menu":
            return False

        try:
            action = _resolve_action(obj, self._path)
        except Exception as exc:
            self._log.append({"error": str(exc)})
            return False

        if action is None:
            return False

        self._fired = True
        self._log.append({"matched": True,
                          "menu_path": list(self._path),
                          "action": str(action.text())})
        QtCore.QTimer.singleShot(60, action.trigger)
        return False


def _begin_operation(app):
    if getattr(app, _APP_PENDING, False):
        popup = app.activePopupWidget()
        spy = getattr(app, _APP_SPY, None)
        if popup is not None or spy is not None:
            raise RuntimeError("another native Animation Set Editor "
                               "operation is still pending")
        setattr(app, _APP_PENDING, False)

    old_spy = getattr(app, _APP_SPY, None)
    if old_spy is not None:
        try:
            app.removeEventFilter(old_spy)
        except Exception:
            pass
        setattr(app, _APP_SPY, None)

    setattr(app, _APP_PENDING, True)
    setattr(app, _APP_LOG, [])


def _finish_operation(app, spy):
    try:
        app.removeEventFilter(spy)
    except Exception:
        pass
    if getattr(app, _APP_SPY, None) is spy:
        setattr(app, _APP_SPY, None)

    popup = app.activePopupWidget()
    if popup is not None:
        try:
            popup.close()
        except Exception:
            pass

    setattr(app, _APP_PENDING, False)


def select_animation_set(name, focus=True):
    """Select an animation set by exact row geometry (left click only).

    Returns scheduling info immediately; the click runs on the SFM Qt event
    loop a moment later. No QItemSelectionModel mutation is performed.
    """
    app, info = _row_geometry(name, focus)
    x, y = info["global"]

    def left():
        _click_left(x, y)

    QtCore.QTimer.singleShot(120, left)
    info.update({
        "scheduled": True,
        "action": "select",
        "explanation": _EXPLANATION,
    })
    return info


def apply_native_rig(anim_set, rig_script="rig_biped_simple", wait_ms=2500):
    """Select `anim_set` and trigger SFM's native Rig -> <rig_script> action.

    The script name is validated and checked through SFM's mounted filesystem
    before any GUI input happens. The actual QAction trigger is deferred with
    QTimer so the modal Qt menu does not block the bridge call.
    """
    script = str(rig_script)
    if not re.match(r"^[A-Za-z0-9_]+$", script):
        raise ValueError("invalid rig script name: %s" % script)

    rel = "scripts/sfm/animset/%s.py" % script
    fs = getattr(vs, "g_pFullFileSystem", None)
    if fs is None or not fs.FileExists(rel, "GAME"):
        raise ValueError("rig script not found via mounted filesystem: %s" %
                         rel)

    app, info = _row_geometry(anim_set, True)
    _begin_operation(app)

    log = getattr(app, _APP_LOG)
    spy = _MenuActionSpy(app, ["Rig", script], log)
    setattr(app, _APP_SPY, spy)
    app.installEventFilter(spy)

    x, y = info["global"]

    def right():
        _click_right()

    def left():
        _click_left(x, y)
        QtCore.QTimer.singleShot(220, right)

    def finish():
        _finish_operation(app, spy)

    QtCore.QTimer.singleShot(200, left)
    QtCore.QTimer.singleShot(max(1000, int(wait_ms)), finish)

    info.update({
        "scheduled": True,
        "action": "apply_native_rig",
        "rig_script": script,
        "menu_path": ["Rig", script],
        "explanation": _EXPLANATION,
        "verify_with": ("list_dags(anim_set='%s') - expect 23 rig_ controls "
                        "and 4 ikConstraint entries" % str(anim_set)),
    })
    return info


def pending_status():
    """Report whether a deferred native menu operation is still running."""
    app = QtGui.QApplication.instance()
    if app is None:
        return {"pending": False, "log": []}
    return {
        "pending": bool(getattr(app, _APP_PENDING, False)),
        "log": list(getattr(app, _APP_LOG, [])),
    }
