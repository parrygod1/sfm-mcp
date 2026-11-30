# -*- coding: utf-8 -*-
"""Native-structure camera spawning for SFM MCP (session helper).

Load from the bridge (it does this automatically and caches the module):
    execfile(r"<MCP_HOME>\\tools\\camera_spawn.py")

Proven from-scratch recipe (2026-11-29, live-verified in testasdf1):
  * DmeCamera under the scene's Cameras DAG
  * DmeAnimationSet with a `camera` AT_ELEMENT attribute
  * root control group -> `all` group containing 9 controls
  * transform control with EMPTY vector3/quaternion logs; channels read
    valuePosition/valueOrientation and write transform position/orientation
  * 8 camera-property controls, each with:
      control channel (empty float log, mode 3)
        control.value -> <prop>_rescale.value
      DmeExpressionOperator: lerp(value, lo, hi)
      scaled_<prop>_channel (empty float log, mode 1)
        <prop>_rescale.result -> camera.<prop>
  * DmeChannelsClip on the EXISTING native animSetEditorChannels track,
    time range -5..65 seconds, channels in native order

SAFETY: this tool NEVER creates channelTrackGroup / animSetEditorChannels.
Those are initialized by SFM's native new-light action and carry internal
state we cannot safely reproduce. If they are missing (truly empty session),
the helper queues that native action and the bridge retries automatically.
Hand-building that shared track structure corrupted every animation set in a
previous session.

Every mutation is inside one vs.CUndoScopeGuard.
"""

import math
import os

import sfmApp
import vs
from vs.mathlib import AngleQuaternion, QAngle, Quaternion

try:
    import sfmUtils
except Exception:
    sfmUtils = None

_bootstrap_path = os.path.join(os.path.dirname(__file__), "native_bootstrap.py")
execfile(_bootstrap_path, globals())


# prop, current slider value, default slider value, real lo, real hi
CAMERA_PROPS = [
    ("fieldOfView", 0.181818187237, 0.181818187237, 10.0, 120.0),
    ("focalDistance", 0.3567839265, 0.3567839265, 1.0, 200.0),
    ("aperture", 0.0199999996, 0.0199999996, 0.0, 10.0),
    ("toneMapScale", 0.0999099985, 0.0279027931, 0.001, 10.0),
    ("bloomScale", 0.0280000009, 0.0280000009, 0.0, 10.0),
    ("SSAOBias", 0.0500000045, 0.0500000045, 0.0, 0.01),
    ("SSAOStrength", 0.0399999991, 0.0399999991, 0.0, 25.0),
    ("SSAORadius", 0.6000000238, 0.6000000238, 0.0, 25.0),
]


def shot():
    s = sfmApp.GetShotAtCurrentTime()
    if s is None:
        shots = sfmApp.GetShots() or []
        s = shots[0] if shots else None
    if s is None:
        raise RuntimeError("no shots in this session")
    return s


def find(root, name, depth=0):
    """Recursive element lookup by name."""
    if root is None or depth > 16:
        return None
    try:
        if root.GetName() == str(name):
            return root
        for c in root.children:
            got = find(c, name, depth + 1)
            if got is not None:
                return got
    except Exception:
        pass
    return None


def _find_parent(root, name, depth=0):
    if root is None or depth > 16:
        return None
    try:
        for c in root.children:
            if c.GetName() == str(name):
                return root
            got = _find_parent(c, name, depth + 1)
            if got is not None:
                return got
    except Exception:
        pass
    return None


def _native_track(s):
    """Return the existing native animSetEditorChannels track or raise."""
    tg = s.FindTrackGroup("channelTrackGroup")
    if tg is None:
        info = queue_native_track_bootstrap(s)
        raise NativeTrackBootstrapRequired(info)
    track = tg.FindTrack("animSetEditorChannels")
    if track is None:
        info = queue_native_track_bootstrap(s)
        raise NativeTrackBootstrapRequired(info)
    return track


def _rotation(position, target):
    dx = float(target[0]) - float(position[0])
    dy = float(target[1]) - float(position[1])
    dz = float(target[2]) - float(position[2])
    yaw = math.degrees(math.atan2(dy, dx))
    horizontal = math.sqrt(dx * dx + dy * dy)
    pitch = math.degrees(math.atan2(-dz, horizontal))
    q = Quaternion()
    AngleQuaternion(QAngle(pitch, yaw, 0.0), q)
    return q, pitch, yaw


def spawn_camera(name, position=(40.0, -180.0, 100.0),
                 target=(0.0, 0.0, 0.0), fov=30.0, make_active=True,
                 undo_desc=None):
    """Create a native-structure camera from scratch (no cloning).

    Requires native channelTrackGroup / animSetEditorChannels to exist.
    Returns a summary dict.
    """
    s = shot()
    name = str(name)
    if find(s.scene, name) is not None:
        raise RuntimeError("element already exists: " + name)
    if s.FindAnimationSet(name) is not None:
        raise RuntimeError("animation set already exists: " + name)
    track = _native_track(s)
    if track.FindNamedClip(name) is not None:
        raise RuntimeError("channels clip already exists: " + name)

    if s.scene is None:
        scene_root = vs.CreateElement("DmeDag", "scene", s.GetFileId())
        s.SetValue("scene", scene_root)
    cameras = find(s.scene, "Cameras")
    if cameras is None:
        cameras = s.scene.FindOrAddChild("Cameras")

    pos = vs.Vector(float(position[0]), float(position[1]),
                    float(position[2]))
    rot, pitch, yaw = _rotation(position, target)
    fov = float(fov)
    if fov < 10.0 or fov > 120.0:
        raise ValueError("fov must be between 10 and 120")
    fov_slider = (fov - 10.0) / (120.0 - 10.0)

    desc = undo_desc or ("sfm-mcp: spawn camera " + name)
    guard = vs.CUndoScopeGuard(desc)
    try:
        cam = vs.CreateElement("DmeCamera", name, s.GetFileId())
        cameras.children.AddToTail(cam)
        cam.transform.GetAttribute("position").SetValue(pos)
        cam.transform.GetAttribute("orientation").SetValue(rot)
        cam.SetValue("fieldOfView", fov)

        aset = vs.CreateElement("DmeAnimationSet", name, s.GetFileId())
        s.animationSets.AddToTail(aset)
        # Materialize the new editor-tree row before the final eye refresh.
        sfmApp.ProcessEvents()
        aset.AddAttribute("camera", vs.AT_ELEMENT)
        aset.SetValue("camera", cam)

        root = aset.GetRootControlGroup()
        allg = vs.CreateElement("DmeControlGroup", "all", s.GetFileId())
        root.children.AddToTail(allg)

        # Transform control (empty logs, native channel bindings).
        tc = vs.CreateElement("DmeTransformControl", "transform",
                              s.GetFileId())
        aset.AddControl(tc)
        allg.AddControl(tc)
        tc.SetValue("valuePosition", pos)
        tc.SetValue("valueOrientation", rot)

        def tchannel(cname, log_type, from_attr, to_attr):
            ch = vs.CreateElement("DmeChannel", cname, s.GetFileId())
            lg = vs.CreateElement(log_type, cname + "_log", s.GetFileId())
            ch.SetLog(lg)
            ch.SetValue("fromElement", tc)
            ch.SetValue("fromAttribute", from_attr)
            ch.SetValue("toElement", cam.transform)
            ch.SetValue("toAttribute", to_attr)
            ch.SetValue("mode", 3)
            if sfmUtils is not None:
                sfmUtils.AddElementToRig(ch, aset)
            return ch

        pc = tchannel("transform_pos", "DmeVector3Log",
                      "valuePosition", "position")
        oc = tchannel("transform_rot", "DmeQuaternionLog",
                      "valueOrientation", "orientation")
        tc.SetPositionChannel(pc)
        tc.SetOrientationChannel(oc)

        ordered = []
        # Camera property controls (native two-channel + rescale design).
        for prop, _value, default, lo, hi in CAMERA_PROPS:
            value = fov_slider if prop == "fieldOfView" else _value
            ctrl = aset.FindOrAddControl(prop, False)
            ctrl.AddAttribute("value", vs.AT_FLOAT)
            ctrl.AddAttribute("defaultValue", vs.AT_FLOAT)
            ctrl.SetValue("value", value)
            ctrl.SetValue("defaultValue", default)
            allg.AddControl(ctrl)

            op = vs.CreateElement("DmeExpressionOperator",
                                  prop + "_rescale", s.GetFileId())
            op.SetValue("expr", "lerp(value, lo, hi)")
            op.SetValue("value", value)
            op.SetValue("lo", lo)
            op.SetValue("hi", hi)
            op.SetValue("result", lo + value * (hi - lo))
            aset.AddOperator(op)
            if sfmUtils is not None:
                sfmUtils.AddElementToRig(op, aset)

            ch = vs.CreateElement("DmeChannel", prop, s.GetFileId())
            lg = vs.CreateElement("DmeFloatLog", "float log", s.GetFileId())
            ch.SetLog(lg)
            ch.SetValue("fromElement", ctrl)
            ch.SetValue("fromAttribute", "value")
            ch.SetValue("toElement", op)
            ch.SetValue("toAttribute", "value")
            ch.SetValue("mode", 3)
            ctrl.SetValue("channel", ch)
            if sfmUtils is not None:
                sfmUtils.AddElementToRig(ch, aset)

            sch = vs.CreateElement("DmeChannel",
                                   "scaled_" + prop + "_channel",
                                   s.GetFileId())
            slog = vs.CreateElement("DmeFloatLog", "float log",
                                    s.GetFileId())
            sch.SetLog(slog)
            sch.SetValue("fromElement", op)
            sch.SetValue("fromAttribute", "result")
            sch.SetValue("toElement", cam)
            sch.SetValue("toAttribute", prop)
            sch.SetValue("mode", 1)
            ordered.extend([ch, sch])

        # Native-style clip on the EXISTING native track.
        clip = vs.CreateElement("DmeChannelsClip", name, s.GetFileId())
        tf = clip.GetTimeFrame()
        tf.SetStartTime(vs.DmeTime_t(-5.0))
        tf.SetEndTime(vs.DmeTime_t(65.0), True)
        track.AddClip(clip)
        for ch in ordered:
            clip.channels.AddToTail(ch)
        clip.channels.AddToTail(pc)
        clip.channels.AddToTail(oc)

        if make_active:
            s.SetValue("camera", cam)
        refresh_report = refresh_native_element_visibility(name)
    finally:
        del guard

    sfmApp.SetHeadTimeInFrames(sfmApp.GetHeadTimeInFrames())
    return {"name": name, "parent": cameras.GetName(),
            "active": s.camera.GetName() if s.camera is not None else None,
            "position": [round(pos.x, 3), round(pos.y, 3), round(pos.z, 3)],
            "pitch": round(pitch, 3), "yaw": round(yaw, 3), "roll": 0.0,
            "fov": fov, "controls": len(aset.controls),
            "operators": len(aset.operators),
            "clip_channels": len(clip.channels),
            "ui_refresh": refresh_report}


def remove_camera(name):
    """Remove a spawned camera, its anim set and its channels clip."""
    s = shot()
    name = str(name)
    removed = {"camera": False, "anim_set": False, "clip": False}
    refresh_report = None
    guard = vs.CUndoScopeGuard("sfm-mcp: remove camera " + name)
    try:
        cam = find(s.scene, name)
        parent = _find_parent(s.scene, name)
        if cam is not None and parent is not None:
            for i in range(len(parent.children) - 1, -1, -1):
                if parent.children[i].GetName() == name:
                    parent.children.remove(i)
                    removed["camera"] = True
        for i in range(len(s.animationSets) - 1, -1, -1):
            if s.animationSets[i].GetName() == name:
                s.animationSets.remove(i)
                removed["anim_set"] = True
        tg = s.FindTrackGroup("channelTrackGroup")
        if tg is not None:
            track = tg.FindTrack("animSetEditorChannels")
            if track is not None:
                clip = track.FindNamedClip(name)
                if clip is not None:
                    track.RemoveClip(clip)
                    removed["clip"] = True
        if s.camera is not None and s.camera.GetName() == name:
            replacement = None
            for i in range(len(s.animationSets)):
                a = s.animationSets[i]
                try:
                    if a.camera is not None:
                        replacement = a.camera
                        break
                except Exception:
                    pass
            s.SetValue("camera", replacement)
        if any(removed.values()):
            refresh_report = refresh_scene_visibility()
    finally:
        del guard
    removed["ui_refresh"] = refresh_report
    return removed


def list_cameras():
    """List DmeCamera elements in the scene and the active camera."""
    s = shot()
    out = []

    def walk(el, parent=None, depth=0):
        if el is None or depth > 16:
            return
        try:
            if el.GetTypeString() == "DmeCamera":
                out.append({"name": el.GetName(),
                            "parent": parent.GetName()
                            if parent is not None else None,
                            "active": s.camera is not None
                            and s.camera.GetHandle() == el.GetHandle()})
            for c in el.children:
                walk(c, el, depth + 1)
        except Exception:
            pass

    walk(s.scene)
    return out
