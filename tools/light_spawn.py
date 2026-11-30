# -*- coding: utf-8 -*-
"""Generic light spawner for THIS SFM session (not part of the bridge).

Load from the bridge (it does this automatically and caches the module):
    execfile(r"<MCP_HOME>\tools\light_spawn.py")
    spawn_light("my_light", color=(255, 0, 0, 255))

Proven recipe (2026-11-29):
  * parent under the scene's existing "Lights" DAG
  * create a DmeProjectedLight with explicit attributes
  * create a genuinely new DmeAnimationSet with an `light` AT_ELEMENT
    attribute and a transform control backed by vector/quaternion logs
  * NO raw visible writes; the native editor eye-icon role is toggled
    off/on programmatically after creation to refresh the renderer.

Every mutation is inside a vs.CUndoScopeGuard.
"""
import math
import os

import sfmApp
import vs

try:
    import sfmUtils
except Exception:
    sfmUtils = None

_bootstrap_path = os.path.join(os.path.dirname(__file__), "native_bootstrap.py")
execfile(_bootstrap_path, globals())

LIGHTS_DAG = "Lights"
DEFAULT_TARGET = (148.0, 344.0, 196.0)


def shot():
    return sfmApp.GetShots()[0]


def find(root, name):
    """Recursive element lookup by name."""
    def rec(el, depth):
        if el is None or depth > 16:
            return None
        try:
            if el.GetName() == name:
                return el
            for k in el.children:
                got = rec(k, depth + 1)
                if got is not None:
                    return got
        except Exception:
            pass
        return None
    return rec(root, 0)


def lights_dag(s=None):
    s = s or shot()
    return find(s.scene, LIGHTS_DAG)


def _norm(v):
    length = math.sqrt(sum(x * x for x in v))
    return (v[0] / length, v[1] / length, v[2] / length)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _quat_from_to(base, direction):
    """Quaternion rotating SFM's light forward axis (+X) onto direction."""
    b, d = _norm(base), _norm(direction)
    c = _dot(b, d)
    if c > 0.99999:
        return (0.0, 0.0, 0.0, 1.0)
    if c < -0.99999:
        ax = _cross(b, (1.0, 0.0, 0.0))
        if sum(abs(x) for x in ax) < 0.001:
            ax = _cross(b, (0.0, 1.0, 0.0))
        ax = _norm(ax)
        return (ax[0], ax[1], ax[2], 0.0)
    ax = _norm(_cross(b, d))
    half = math.acos(max(-1.0, min(1.0, c))) / 2.0
    s = math.sin(half)
    return (ax[0] * s, ax[1] * s, ax[2] * s, math.cos(half))


def _make_anim_set(s, light, name, pos, rot):
    """Create a fresh anim set that makes the light selectable in SFM."""
    aset = vs.CreateElement("DmeAnimationSet", name, s.GetFileId())
    s.animationSets.AddToTail(aset)
    if not aset.HasAttribute("light"):
        aset.AddAttribute("light", vs.AT_ELEMENT)
    aset.SetValue("light", light)

    tc = vs.CreateElement("DmeTransformControl", "transform", s.GetFileId())
    aset.AddControl(tc)
    aset.GetRootControlGroup().AddControl(tc)

    def make_channel(cname, log_type, log_name, to_attr, value):
        ch = vs.CreateElement("DmeChannel", cname, s.GetFileId())
        log = vs.CreateElement(log_type, log_name, s.GetFileId())
        ch.SetLog(log)
        log.SetKey(vs.DmeTime_t(0), value)
        ch.toElement = light.transform
        ch.toAttribute = to_attr
        if sfmUtils is not None:
            try:
                sfmUtils.AddElementToRig(ch, aset)
            except Exception:
                pass
            try:
                clip = sfmUtils.GetChannelsClipForAnimSet(aset, s)
                if clip is not None:
                    clip.channels.AddToTail(ch)
            except Exception:
                pass
        return ch

    pc = make_channel("transform_pos", "DmeVector3Log", "vector3 log",
                      "position", pos)
    oc = make_channel("transform_rot", "DmeQuaternionLog", "quaternion log",
                      "orientation", rot)
    tc.SetPositionChannel(pc)
    tc.SetOrientationChannel(oc)
    try:
        tc.SetDefaultPosition(pos)
        tc.SetDefaultOrientation(rot)
    except Exception:
        pass
    return aset


def spawn_light(name, color=(255, 0, 0, 255), position=None,
                target=DEFAULT_TARGET, distance=100.0, intensity=500.0,
                casts_shadows=True, uberlight=False,
                texture="effects/gobo_radial"):
    """Spawn one light under the scene's "Lights" DAG, with a fresh anim set.

    `position` defaults to `target + (distance, 0, distance * 0.5)`.
    The light is aimed at `target`.
    """
    s = shot()
    root = lights_dag(s)
    if root is None:
        raise RuntimeError("scene has no 'Lights' DAG")
    if find(s.scene, name) is not None:
        raise RuntimeError("element already exists: " + name)

    if position is None:
        position = (target[0] + distance, target[1],
                    target[2] + distance * 0.5)
    pos = vs.Vector(float(position[0]), float(position[1]), float(position[2]))
    direction = (target[0] - position[0], target[1] - position[1],
                 target[2] - position[2])
    q = _quat_from_to((1.0, 0.0, 0.0), direction)
    rot = vs.Quaternion(q[0], q[1], q[2], q[3])

    guard = vs.CUndoScopeGuard("sfm-mcp: spawn light " + str(name))
    try:
        light = vs.CreateElement("DmeProjectedLight", name, s.GetFileId())
        root.children.AddToTail(light)
        light.intensity = float(intensity)
        light.castsShadows = bool(casts_shadows)
        light.uberlight = bool(uberlight)
        light.texture = texture
        light.color = vs.Color(int(color[0]), int(color[1]),
                               int(color[2]),
                               int(color[3]) if len(color) > 3 else 255)
        light.transform.GetAttribute("position").SetValue(pos)
        light.transform.GetAttribute("orientation").SetValue(rot)
        aset = _make_anim_set(s, light, name, pos, rot)
        refresh_report = refresh_native_element_visibility(name)
    finally:
        del guard

    return {
        "name": name,
        "parent": root.GetName(),
        "color": str(light.color),
        "visible": str(light.visible),
        "anim_set": aset.GetName(),
        "controls": len(aset.controls),
        "ui_refresh": refresh_report,
    }


def remove_light(name):
    """Remove a light and its anim set by name."""
    s = shot()
    removed = {"light": False, "anim_set": False}
    refresh_report = None
    guard = vs.CUndoScopeGuard("sfm-mcp: remove light " + str(name))
    try:
        root = lights_dag(s)
        if root is not None:
            for i in range(len(root.children) - 1, -1, -1):
                if root.children[i].GetName() == name:
                    root.children.remove(i)
                    removed["light"] = True
        for i in range(len(s.animationSets) - 1, -1, -1):
            if s.animationSets[i].GetName() == name:
                s.animationSets.remove(i)
                removed["anim_set"] = True
        if any(removed.values()):
            refresh_report = refresh_scene_visibility()
    finally:
        del guard
    removed["ui_refresh"] = refresh_report
    return removed


def list_lights():
    root = lights_dag()
    if root is None:
        return []
    return [root.children[i].GetName() for i in range(len(root.children))]
