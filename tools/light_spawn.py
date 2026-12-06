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


# Native light controls and the real-value ranges SFM's own light animation
# set uses. Values are stored as 0..1 sliders and rescaled by an expression
# operator, exactly like the native UI-created light (verified against
# testasdf2.dmx, converted with dmxconvert).
LIGHT_PROPS = (
    ("intensity", 0.0, 1000.0),
    ("horizontalFOV", 10.0, 120.0),
    ("verticalFOV", 10.0, 120.0),
    ("radius", 0.0, 50.0),
    ("shadowFilterSize", 0.0, 24.0),
    ("minDistance", 1.0, 300.0),
    ("maxDistance", 60.0, 3000.0),
    ("constantAttenuation", 0.0, 1000.0),
    ("linearAttenuation", 0.0, 1000.0),
    ("quadraticAttenuation", 0.0, 3000.0),
    ("shadowDepthBias", 0.0, 0.001),
    ("shadowSlopeScaleDepthBias", 0.0, 10.0),
    ("farZAtten", 0.0, 3000.0),
    ("nearEdge", 0.0, 5.0),
    ("farEdge", 0.0, 200.0),
    ("cutOn", 0.0, 200.0),
    ("cutOff", 0.0, 1200.0),
    ("volumetricIntensity", 0.0, 10.0),
    ("width", 0.0, 10.0),
    ("edgeWidth", 0.0, 10.0),
    ("height", 0.0, 10.0),
    ("edgeHeight", 0.0, 10.0),
)


def _attr(light, name, default):
    try:
        if light.HasAttribute(name):
            return light.GetAttribute(name).GetValue()
    except Exception:
        pass
    return default


def _norm_value(actual, lo, hi):
    if hi <= lo:
        return 0.0
    return max(0.0, min(1.0, (float(actual) - lo) / (hi - lo)))


def _register(aset, s, channel):
    """Add a channel/operator to the animation set and its channels clip."""
    if sfmUtils is None:
        return
    try:
        sfmUtils.AddElementToRig(channel, aset)
    except Exception:
        pass
    try:
        clip = sfmUtils.GetChannelsClipForAnimSet(aset, s)
        if clip is not None:
            clip.channels.AddToTail(channel)
    except Exception:
        pass


def _add_float_control(s, aset, group, light, prop, lo, hi, channels):
    """Native two-channel control: slider -> rescale operator -> light attr."""
    actual = _attr(light, prop, lo)
    value = _norm_value(actual, lo, hi)

    ctrl = aset.FindOrAddControl(prop, False)
    if not ctrl.HasAttribute("value"):
        ctrl.AddAttribute("value", vs.AT_FLOAT)
    if not ctrl.HasAttribute("defaultValue"):
        ctrl.AddAttribute("defaultValue", vs.AT_FLOAT)
    ctrl.SetValue("value", value)
    ctrl.SetValue("defaultValue", value)
    group.AddControl(ctrl)

    op = vs.CreateElement("DmeExpressionOperator", prop + "_rescale",
                          s.GetFileId())
    op.SetValue("expr", "lerp(value, lo, hi)")
    op.SetValue("value", value)
    op.SetValue("lo", float(lo))
    op.SetValue("hi", float(hi))
    op.SetValue("result", float(actual))
    aset.AddOperator(op)
    if sfmUtils is not None:
        try:
            sfmUtils.AddElementToRig(op, aset)
        except Exception:
            pass

    ch = vs.CreateElement("DmeChannel", prop, s.GetFileId())
    log = vs.CreateElement("DmeFloatLog", "float log", s.GetFileId())
    ch.SetLog(log)
    ch.SetValue("fromElement", ctrl)
    ch.SetValue("fromAttribute", "value")
    ch.SetValue("toElement", op)
    ch.SetValue("toAttribute", "value")
    ch.SetValue("mode", 3)
    ctrl.SetValue("channel", ch)
    _register(aset, s, ch)
    channels.append(ch)

    scaled = vs.CreateElement("DmeChannel", "scaled_" + prop + "_channel",
                              s.GetFileId())
    slog = vs.CreateElement("DmeFloatLog", "float log", s.GetFileId())
    scaled.SetLog(slog)
    scaled.SetValue("fromElement", op)
    scaled.SetValue("fromAttribute", "result")
    scaled.SetValue("toElement", light)
    scaled.SetValue("toAttribute", prop)
    scaled.SetValue("mode", 1)
    _register(aset, s, scaled)
    channels.append(scaled)


def _add_direct_control(s, aset, group, light, prop, channels):
    """0..1 control wired straight to the light attribute (ambientIntensity)."""
    actual = float(_attr(light, prop, 0.0))
    ctrl = aset.FindOrAddControl(prop, False)
    if not ctrl.HasAttribute("value"):
        ctrl.AddAttribute("value", vs.AT_FLOAT)
    if not ctrl.HasAttribute("defaultValue"):
        ctrl.AddAttribute("defaultValue", vs.AT_FLOAT)
    ctrl.SetValue("value", actual)
    ctrl.SetValue("defaultValue", actual)
    group.AddControl(ctrl)

    ch = vs.CreateElement("DmeChannel", prop, s.GetFileId())
    log = vs.CreateElement("DmeFloatLog", "float log", s.GetFileId())
    ch.SetLog(log)
    ch.SetValue("fromElement", ctrl)
    ch.SetValue("fromAttribute", "value")
    ch.SetValue("toElement", light)
    ch.SetValue("toAttribute", prop)
    ch.SetValue("mode", 3)
    ctrl.SetValue("channel", ch)
    _register(aset, s, ch)
    channels.append(ch)


def _add_color_control(s, aset, group, light, color, channels):
    """Native RGBA control pack: four sliders -> DmePackColorOperator -> color."""
    values = [int(color[0]), int(color[1]), int(color[2])]
    values.append(int(color[3]) if len(color) > 3 else 255)

    pack = vs.CreateElement("DmePackColorOperator", "color_pack",
                            s.GetFileId())
    pack.SetValue("red", values[0] / 255.0)
    pack.SetValue("green", values[1] / 255.0)
    pack.SetValue("blue", values[2] / 255.0)
    pack.SetValue("alpha", values[3] / 255.0)
    pack.SetValue("color", vs.Color(values[0], values[1], values[2],
                                    values[3]))
    aset.AddOperator(pack)
    if sfmUtils is not None:
        try:
            sfmUtils.AddElementToRig(pack, aset)
        except Exception:
            pass

    for key, value in (("red", values[0]), ("green", values[1]),
                       ("blue", values[2]), ("alpha", values[3])):
        prop = "color_" + key
        ctrl = aset.FindOrAddControl(prop, False)
        if not ctrl.HasAttribute("value"):
            ctrl.AddAttribute("value", vs.AT_FLOAT)
        if not ctrl.HasAttribute("defaultValue"):
            ctrl.AddAttribute("defaultValue", vs.AT_FLOAT)
        ctrl.SetValue("value", value / 255.0)
        ctrl.SetValue("defaultValue", value / 255.0)
        group.AddControl(ctrl)

        ch = vs.CreateElement("DmeChannel", prop, s.GetFileId())
        log = vs.CreateElement("DmeFloatLog", "float log", s.GetFileId())
        ch.SetLog(log)
        ch.SetValue("fromElement", ctrl)
        ch.SetValue("fromAttribute", "value")
        ch.SetValue("toElement", pack)
        ch.SetValue("toAttribute", key)
        ch.SetValue("mode", 3)
        ctrl.SetValue("channel", ch)
        _register(aset, s, ch)
        channels.append(ch)

    out = vs.CreateElement("DmeChannel", str(light.GetName()) +
                           "_color_channel", s.GetFileId())
    log = vs.CreateElement("DmeColorLog", "color log", s.GetFileId())
    out.SetLog(log)
    out.SetValue("fromElement", pack)
    out.SetValue("fromAttribute", "color")
    out.SetValue("toElement", light)
    out.SetValue("toAttribute", "color")
    out.SetValue("mode", 1)
    _register(aset, s, out)
    channels.append(out)


def _make_anim_set(s, light, name, pos, rot, color):
    """Create a fresh anim set with transform, light settings and color."""
    aset = vs.CreateElement("DmeAnimationSet", name, s.GetFileId())
    s.animationSets.AddToTail(aset)
    if not aset.HasAttribute("light"):
        aset.AddAttribute("light", vs.AT_ELEMENT)
    aset.SetValue("light", light)

    root = aset.GetRootControlGroup()
    allg = vs.CreateElement("DmeControlGroup", "all", s.GetFileId())
    root.children.AddToTail(allg)

    tc = vs.CreateElement("DmeTransformControl", "transform", s.GetFileId())
    aset.AddControl(tc)
    allg.AddControl(tc)

    channels = []

    def make_channel(cname, log_type, log_name, to_attr, value):
        ch = vs.CreateElement("DmeChannel", cname, s.GetFileId())
        log = vs.CreateElement(log_type, log_name, s.GetFileId())
        ch.SetLog(log)
        log.SetKey(vs.DmeTime_t(0), value)
        ch.toElement = light.transform
        ch.toAttribute = to_attr
        _register(aset, s, ch)
        channels.append(ch)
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

    for prop, lo, hi in LIGHT_PROPS:
        _add_float_control(s, aset, allg, light, prop, lo, hi, channels)
    _add_direct_control(s, aset, allg, light, "ambientIntensity", channels)
    _add_color_control(s, aset, allg, light, color, channels)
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
        aset = _make_anim_set(s, light, name, pos, rot, color)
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
        "operators": len(aset.operators),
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
