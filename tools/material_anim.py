"""Animatable material controls for the SFM MCP bridge.

Loaded on demand by sfm_bridge.py (Python 2.7 inside SFM), like
tools/material_ops.py. Everything here runs against the open session's
DMX; nothing touches asset files on disk.

This module implements the agnostic pattern for exposing any numeric
material parameter on `gameModel.materials` override elements as a single
animatable control (slider) in an animation set:

    control -channel-> value element -DmeConnectionOperator-> N materials


Live-proven facts this builds on (see docs/materials.md):

- A `DmeChannel` has exactly ONE output; fan-out must go through a
  `DmeConnectionOperator` (`sfmUtils.CreateConnection` + `AddOutput`).
- Channels that are not referenced by a control's `channel` attribute do
  not evaluate when the slider moves; the connection operator does.
- Connection outputs are applied when SFM evaluates a frame; force it with
  `sfmApp.SetHeadTimeInFrames(sfmApp.GetHeadTimeInFrames())` + one frame
  pump (`refresh_frame`).
- Every mutation must run inside `vs.CUndoScopeGuard` (unguarded writes
  assert SFM's undo system, even throwaway probes).
- DME attribute types must match the engine material var (see the type
  table in docs/materials.md).
- Shader-combo keys (`$cloakpassenabled`, `$emissiveblendenabled`, ...)
  cannot be enabled from overrides or runtime material-var writes; they
  must exist in the VMT.

Public functions:
  ensure_override_element(gameModel, material, file_id, name=None)
  ensure_typed_attribute(element, attr_name, attr_type, value)
  setup_animatable_material_param(anim_set, shot, control_name, attr_name,
                                  attr_type, default_value, group_name,
                                  extra_params=None)
  set_control_value(anim_set, control_name, value)
  read_param_values(anim_set, attr_name)
  cleanup_animatable_material_param(anim_set, shot, control_name)
"""

import os
from contextlib import contextmanager

# DmAttributeType_t values (vs.AT_*), duplicated here so callers can pass
# plain names without importing vs first.
ATTR_TYPES = {
    "int": 2,        # AT_INT
    "float": 3,      # AT_FLOAT
    "bool": 4,       # AT_BOOL
    "string": 5,     # AT_STRING
    "binary": 6,     # AT_VOID
    "time": 7,       # AT_TIME
    "color": 8,      # AT_COLOR      (vs.Color)
    "vector2": 9,    # AT_VECTOR2
    "vector3": 10,   # AT_VECTOR3    (vs.Vector)
    "vector4": 11,   # AT_VECTOR4
    "qangle": 12,    # AT_QANGLE     (vs.QAngle)
    "quaternion": 13,  # AT_QUATERNION
    "matrix": 14,    # AT_VMATRIX
}


def _as_text(value):
    """Return str in both Py2 (in-SFM) and Py3 (host-side tests)."""
    if isinstance(value, bytes) and bytes is not str:
        return value.decode("utf-8", "replace")
    return str(value)


def _basename(path):
    return _as_text(path).replace("\\", "/").split("/")[-1]


def resolve_attr_type(attr_type, vs):
    """Accept an int, a 'float' style name, or a vs.AT_* constant."""
    if isinstance(attr_type, int):
        return attr_type
    key = _as_text(attr_type).strip().lower()
    if key in ATTR_TYPES:
        return ATTR_TYPES[key]
    candidate = getattr(vs, "AT_" + key.upper(), None)
    if candidate is not None:
        return int(candidate)
    raise ValueError("unknown attribute type: %r" % (attr_type,))


@contextmanager
def _undo_scope(vs, desc):
    """Context manager around vs.CUndoScopeGuard (Py2 compatible)."""
    guard = vs.CUndoScopeGuard(str(desc))
    try:
        yield
    finally:
        del guard


def ensure_typed_attribute(element, attr_name, attr_type, value, vs):
    """Add/overwrite `attr_name` on `element` with the correct DME type.

    Returns the attribute name on success, None when the element already
    has that attribute with a different type (DME refuses the change).
    """
    attr_type = resolve_attr_type(attr_type, vs)
    if element.HasAttribute(attr_name):
        current = int(element.GetAttribute(attr_name).GetType())
        if current != attr_type:
            return None
        element.SetValue(attr_name, value)
        return attr_name
    attr = element.AddAttribute(attr_name, attr_type)
    if attr is None:
        return None
    attr.SetValue(value)
    return attr_name


def ensure_override_element(game_model, material, file_id, name=None,
                            group_name="Model textures"):
    """Return the override DmeMaterial for `material`, creating it if missing.

    `material` is the plain material basename (e.g. 'pauling_shirt_1').
    The created element gets a `name` attribute equal to the basename -
    SFM's Animation Set Editor relies on named override elements.
    """
    import vs
    material = _basename(material)
    name = _basename(name) if name else material
    arr = game_model.materials
    for i in range(len(arr)):
        element = arr[i]
        if _as_text(element.GetValue("name")) == material:
            return element
        if _as_text(element.GetValue("mtlName")).endswith("/" + material):
            return element
    element = vs.CreateElement("DmeMaterial", name, int(file_id))
    element.SetValue("name", material)
    element.SetValue("mtlName", material)  # relative MDL material path
    if group_name:
        element.SetValue("groupName", group_name)
    arr.AddToTail(element)
    return element


def _find_control(anim_set, control_name):
    for i in range(len(anim_set.controls)):
        control = anim_set.controls[i]
        if _as_text(control.GetName()) == _as_text(control_name):
            return control
    return None


def setup_animatable_material_param(anim_set, shot, control_name, attr_name,
                                    attr_type, default_value, group_name,
                                    materials, extra_params=None,
                                    vs=None, sfm_utils=None, desc=None):
    """Expose `attr_name` on override materials as one animatable control.

    anim_set / shot     : CDmeAnimationSet / DmeFilmShot from sfmApp
    control_name        : slider name, e.g. 'cloak'
    attr_name           : material attribute, e.g. '$cloakfactor'
    attr_type           : 'float' / 'color' / int / vs.AT_* (see ATTR_TYPES)
    default_value       : initial control value (also written to materials)
    group_name          : control group shown in the Animation Set Editor
    materials           : list of override elements (or basenames resolved
                          against anim_set.gameModel.materials)
    extra_params        : optional list of (attr_name, attr_type, value)
                          triples applied to every material, e.g. the
                          cloaking script's $detailframe/$detailblendfactor.
    vs / sfm_utils      : the `vs` and `sfmUtils` modules (bridge globals)
    desc                : undo description; default derived from names

    Returns a dict summary. The whole setup is one Ctrl+Z entry.
    """
    if vs is None or sfm_utils is None:
        raise ValueError("setup needs the `vs` and `sfm_utils` modules")
    game_model = anim_set.gameModel
    file_id = (anim_set.GetFileId()
               if hasattr(anim_set, "GetFileId") else 0)
    desc = desc or "sfm-mcp: %s -> %s" % (control_name, attr_name)

    def _as_element(item):
        if hasattr(item, "FirstAttribute") or hasattr(item, "materials"):
            return item
        return ensure_override_element(game_model, item, file_id)

    elements = [_as_element(item) for item in materials]

    with _undo_scope(vs, desc):
        for element in elements:
            if not ensure_typed_attribute(element, attr_name, attr_type,
                                          default_value, vs):
                raise RuntimeError("%s: attribute %s has a conflicting type"
                                   % (_as_text(element.GetName()), attr_name))
            for extra_name, extra_type, extra_value in (extra_params or []):
                ensure_typed_attribute(element, extra_name, extra_type,
                                       extra_value, vs)

        control, value_element = sfm_utils.CreateControlledValue(
            _as_text(control_name), "value",
            resolve_attr_type(attr_type, vs), default_value, anim_set, shot)
        connection = sfm_utils.CreateConnection(
            _as_text(control_name) + "_conn", value_element, "value", anim_set)
        for element in elements:
            connection.AddOutput(element, _as_text(attr_name))

        group = anim_set.FindOrAddControlGroup(
            anim_set.GetRootControlGroup(), _as_text(group_name))
        group.AddControl(control)

    return {
        "control": _as_text(control.GetName()),
        "connection": _as_text(connection.GetName()),
        "group": _as_text(group_name),
        "attribute": _as_text(attr_name),
        "materials": [_as_text(e.GetName()) for e in elements],
    }


def set_control_value(anim_set, control_name, value, vs, sfm_app):
    """Undo-guarded control write + forced re-evaluation of the timeline."""
    control = _find_control(anim_set, control_name)
    if control is None:
        raise ValueError("control not found: %s" % (control_name,))
    with _undo_scope(vs, "sfm-mcp: %s = %s" % (control_name, value)):
        control.SetValue("value", value)
        sfm_app.SetHeadTimeInFrames(sfm_app.GetHeadTimeInFrames())
    return _as_text(control.GetValue("value"))


def read_param_values(anim_set, attr_name):
    """Read `attr_name` from every override element: [(name, value), ...]."""
    out = []
    arr = anim_set.gameModel.materials
    for i in range(len(arr)):
        element = arr[i]
        out.append((_as_text(element.GetName()),
                    _as_text(element.GetValue(attr_name))
                    if element.HasAttribute(attr_name) else None))
    return out


def cleanup_animatable_material_param(anim_set, shot, control_name, vs,
                                      sfm_utils):
    """Remove a control created by setup_animatable_material_param.

    Removes the control from the animation set and its root control group,
    the control's channel from the channels clip, and the connection
    operator from the animation set. One Ctrl+Z entry.
    """
    control_name = _as_text(control_name)
    with _undo_scope(vs, "sfm-mcp: remove %s" % control_name):
        control = _find_control(anim_set, control_name)
        removed = {"control": 0, "channel": 0, "connection": 0}
        if control is not None:
            try:
                anim_set.GetRootControlGroup().RemoveControl(control)
            except Exception:
                pass
            for i in range(len(anim_set.controls) - 1, -1, -1):
                if _as_text(anim_set.controls[i].GetName()) == control_name:
                    anim_set.controls.remove(i)
                    removed["control"] += 1

        clip = sfm_utils.GetChannelsClipForAnimSet(anim_set, shot)
        if clip is not None:
            channels = clip.channels
            names = [control_name + "_channel",
                     _as_text(getattr(control, "GetName", lambda: "")())
                     + "_channel"]
            for i in range(len(channels) - 1, -1, -1):
                channel = channels[i]
                channel_name = _as_text(channel.GetName())
                if channel_name in names:
                    channels.remove(i)
                    removed["channel"] += 1

        operators = anim_set.operators
        conn_name = control_name + "_conn"
        for i in range(len(operators) - 1, -1, -1):
            if _as_text(operators[i].GetName()) == conn_name:
                operators.remove(i)
                removed["connection"] += 1
    return removed
