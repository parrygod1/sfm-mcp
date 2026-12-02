"""Animatable material controls for the SFM MCP bridge.

Loaded on demand by sfm_bridge.py (Python 2.7 inside SFM), like
tools/material_ops.py. Everything here runs against the open session's
DMX; nothing touches asset files on disk.

Pattern: expose a material parameter on existing override elements
(`gameModel.materials`) as one animatable control (slider) in an animation
set:

    control -channel-> value element -DmeConnectionOperator-> N materials

Flow of setup_animatable_material_param():

1. preflight_animatable_material_param(): validates everything without
   mutating the scene (type support, existing override elements, attribute
   type conflicts, name collisions). Any problem raises ValueError before
   an undo scope is opened, so a rejected call leaves no partial state.
2. One vs.CUndoScopeGuard covers the whole mutation (one Ctrl+Z entry).
3. The control's channel log is chosen by attribute type (see
   LOG_ELEMENT_TYPES): float uses sfmUtils.CreateControlledValue (the
   live-proven path); every other supported type uses
   create_typed_controlled_value(), which mirrors sfmUtils' channel setup
   with the typed log element.

Facts this relies on (see docs/materials.md and docs/api-notes.md):

- A DmeChannel has exactly ONE output; fan-out goes through a
  DmeConnectionOperator (sfmUtils.CreateConnection + AddOutput).
- sfmUtils.CreateChannel hardcodes a DmeFloatLog, so non-float controls
  must build their channel themselves.
- Override elements must already exist (created by SFM's Add Override
  Materials). This module never creates override elements.
- DME attribute types must match the engine material var.
- Shader-combo keys (`$cloakpassenabled`, `$emissiveblendenabled`, ...)
  cannot be enabled from overrides or runtime writes; they come from the VMT.

Public functions:
  attr_kind(attr_type)                      -> normalized kind name
  log_element_type(attr_type)               -> DmeXxxLog element type name
  find_override_element(game_model, name)   -> existing element or None
  ensure_typed_attribute(element, name, attr_type, value)
  preflight_animatable_material_param(...)  -> plan dict, or ValueError
  create_typed_controlled_value(...)        -> (control, value_element)
  setup_animatable_material_param(...)      -> summary dict
  set_control_value(anim_set, control_name, value, vs, sfm_app)
  read_param_values(anim_set, attr_name)
  cleanup_animatable_material_param(anim_set, shot, control_name, vs, sfm_utils)
"""

from contextlib import contextmanager

# DmAttributeType_t values (vs.AT_* numbers), so callers can pass plain
# names without importing vs first.
ATTR_TYPES = {
    "int": 2,
    "float": 3,
    "bool": 4,
    "string": 5,
    "binary": 6,
    "time": 7,
    "color": 8,
    "vector2": 9,
    "vector3": 10,
    "vector4": 11,
    "qangle": 12,
    "quaternion": 13,
    "matrix": 14,
}

# Animatable kinds and the typed log element each one uses. Every class
# below exists in this SFM build's vs/movieobjects.py (CDme*Log). Kinds not
# listed here (string, binary, time, matrix) are rejected for controls.
LOG_ELEMENT_TYPES = {
    "int": "DmeIntLog",
    "float": "DmeFloatLog",
    "bool": "DmeBoolLog",
    "color": "DmeColorLog",
    "vector2": "DmeVector2Log",
    "vector3": "DmeVector3Log",
    "vector4": "DmeVector4Log",
    "qangle": "DmeQAngleLog",
    "quaternion": "DmeQuaternionLog",
}


def _as_text(value):
    """Return str in both Py2 (in-SFM) and Py3 (host-side tests)."""
    if isinstance(value, bytes) and bytes is not str:
        return value.decode("utf-8", "replace")
    return str(value)


def _basename(path):
    return _as_text(path).replace("\\", "/").split("/")[-1]


def attr_kind(attr_type):
    """Normalize a kind name ('vector3') or ATTR_TYPES id (10) to the name."""
    if isinstance(attr_type, bool):
        raise ValueError("attribute type must be a name or id, not bool")
    if isinstance(attr_type, int):
        for kind, code in ATTR_TYPES.items():
            if code == attr_type:
                return kind
        raise ValueError("unknown attribute type id: %d" % attr_type)
    kind = _as_text(attr_type).strip().lower()
    if kind not in ATTR_TYPES:
        raise ValueError("unknown attribute type: %r" % (attr_type,))
    return kind


def log_element_type(attr_type):
    """Return the typed log element name for an animatable attribute type."""
    kind = attr_kind(attr_type)
    if kind not in LOG_ELEMENT_TYPES:
        raise ValueError(
            "%s is not animatable (animatable types: %s)"
            % (kind, ", ".join(sorted(LOG_ELEMENT_TYPES))))
    return LOG_ELEMENT_TYPES[kind]


@contextmanager
def _undo_scope(vs, desc):
    """Hold a vs.CUndoScopeGuard for the duration of the with-block."""
    guard = vs.CUndoScopeGuard(_as_text(desc))
    try:
        yield
    finally:
        del guard


def ensure_typed_attribute(element, attr_name, attr_type, value):
    """Add or overwrite `attr_name` with the DME type for `attr_type`.

    Returns the attribute name, or None when the element already has that
    attribute with a different type (DME refuses the change).
    """
    code = ATTR_TYPES[attr_kind(attr_type)]
    if element.HasAttribute(attr_name):
        if int(element.GetAttribute(attr_name).GetType()) != code:
            return None
        element.SetValue(attr_name, value)
        return _as_text(attr_name)
    attr = element.AddAttribute(attr_name, code)
    if attr is None:
        return None
    attr.SetValue(value)
    return _as_text(attr_name)


def find_override_element(game_model, material):
    """Return the existing override DmeMaterial for `material`, else None.

    `material` is a basename ('pauling_shirt_1'), an mtlName path, or an
    element. Never creates anything.
    """
    if hasattr(material, "GetName") and not isinstance(material, str):
        return material
    wanted = _basename(material)
    for element in game_model.materials:
        if _as_text(element.GetValue("name")) == wanted:
            return element
        if _as_text(element.GetValue("mtlName")).endswith("/" + wanted):
            return element
    return None


def _find_control(anim_set, control_name):
    for control in anim_set.controls:
        if _as_text(control.GetName()) == _as_text(control_name):
            return control
    return None


def _channel_names(anim_set, shot, sfm_utils):
    if sfm_utils is None or shot is None:
        return set()
    clip = sfm_utils.GetChannelsClipForAnimSet(anim_set, shot)
    if clip is None:
        return set()
    return set(_as_text(channel.GetName()) for channel in clip.channels)


def preflight_animatable_material_param(anim_set, control_name, attr_name,
                                        attr_type, materials,
                                        extra_params=None, shot=None,
                                        sfm_utils=None):
    """Validate a setup request without changing anything.

    Returns a plan dict {"kind", "log_type", "control", "connection",
    "elements", "extras"} or raises ValueError listing every problem found.
    Nothing is created, written or undone here.
    """
    problems = []
    control = _as_text(control_name or "").strip()
    attr = _as_text(attr_name or "").strip()
    if not control:
        problems.append("control_name must not be empty")
    if not attr:
        problems.append("attr_name must not be empty")

    kind = None
    try:
        kind = attr_kind(attr_type)
        log_element_type(kind)
    except ValueError as exc:
        problems.append(str(exc))

    extras = []
    seen = set([attr])
    for item in list(extra_params or []):
        if len(item) != 3:
            problems.append("extra_params entries must be (name, type, value)")
            continue
        extra_name, extra_type, extra_value = item
        extra_name = _as_text(extra_name)
        if extra_name in seen:
            problems.append("duplicate material parameter: %s" % extra_name)
            continue
        seen.add(extra_name)
        try:
            extras.append((extra_name, attr_kind(extra_type), extra_value))
        except ValueError as exc:
            problems.append("%s: %s" % (extra_name, exc))

    items = list(materials or [])
    if not items:
        problems.append("at least one target material is required")

    elements = []
    missing = []
    names = set()
    game_model = anim_set.gameModel
    for item in items:
        element = find_override_element(game_model, item)
        label = _basename(item)
        if element is None:
            missing.append(label)
            continue
        label = _as_text(element.GetValue("name")) or label
        if label in names:
            problems.append("duplicate target material: %s" % label)
        names.add(label)
        if kind is not None:
            code = ATTR_TYPES[kind]
            if (element.HasAttribute(attr)
                    and int(element.GetAttribute(attr).GetType()) != code):
                problems.append("%s: %s has a conflicting attribute type"
                                % (label, attr))
        for extra_name, extra_kind, _ in extras:
            if (element.HasAttribute(extra_name) and
                    int(element.GetAttribute(extra_name).GetType())
                    != ATTR_TYPES[extra_kind]):
                problems.append("%s: %s has a conflicting attribute type"
                                % (label, extra_name))
        elements.append(element)
    if missing:
        problems.append(
            "no override element for: %s (create them with SFM's Add "
            "Override Materials first)" % ", ".join(missing))

    if control and _find_control(anim_set, control) is not None:
        problems.append("control already exists: %s" % control)
    connection = control + "_conn"
    for operator in anim_set.operators:
        if _as_text(operator.GetName()) == connection:
            problems.append("connection already exists: %s" % connection)
    channel = control + "_channel"
    if control and channel in _channel_names(anim_set, shot, sfm_utils):
        problems.append("channel already exists: %s" % channel)

    if problems:
        raise ValueError("preflight failed: " + "; ".join(problems))
    return {
        "kind": kind,
        "log_type": LOG_ELEMENT_TYPES[kind],
        "control": control,
        "connection": connection,
        "elements": elements,
        "extras": extras,
    }


def create_typed_controlled_value(control_name, kind, default_value,
                                  anim_set, shot, vs, sfm_utils):
    """Create control + typed channel + value element for any animatable kind.

    Mirrors sfmUtils.CreateControlAndChannel / CreateChannel / CreateControlledValue
    but builds the log with LOG_ELEMENT_TYPES[kind] instead of DmeFloatLog.
    Returns (control, value_element). Not yet live-verified for non-float
    kinds; see docs/materials.md.
    """
    kind = attr_kind(kind)
    code = ATTR_TYPES[kind]
    log_type = log_element_type(kind)
    control_name = _as_text(control_name)
    file_id = shot.GetFileId()

    control = anim_set.FindOrAddControl(control_name, False)
    if control is None:
        raise RuntimeError("could not create control: %s" % control_name)
    sfm_utils.AddElementToRig(control, anim_set)
    sfm_utils.AddAttributeToElement(control, "value", code, default_value)
    sfm_utils.AddAttributeToElement(control, "defaultValue", code,
                                    default_value)

    channel = vs.CreateElement("DmeChannel", control_name + "_channel",
                               file_id)
    sfm_utils.AddElementToRig(channel, anim_set)
    log = vs.CreateElement(log_type, kind + " log", file_id)
    channel.SetLog(log)
    log.SetKey(vs.DmeTime_t(0), default_value)

    clip = sfm_utils.GetChannelsClipForAnimSet(anim_set, shot)
    if clip is None:
        raise RuntimeError("could not find channels clip for animation set")
    clip.channels.AddToTail(channel)
    control.SetValue("channel", channel)
    channel.SetInput(control, "value")

    value_element = vs.CreateElement(
        "DmElement", control_name + "_value", anim_set.GetFileId())
    value_element.AddAttribute("value", code).SetValue(default_value)
    channel.SetOutput(value_element, "value")
    sfm_utils.AddElementToRig(value_element, anim_set)
    return control, value_element


def setup_animatable_material_param(anim_set, shot, control_name, attr_name,
                                    attr_type, default_value, group_name,
                                    materials, extra_params=None,
                                    vs=None, sfm_utils=None, desc=None):
    """Expose `attr_name` on existing override materials as one control.

    anim_set / shot   : CDmeAnimationSet / DmeFilmShot from sfmApp
    control_name      : slider name, e.g. 'cloak' or 'shirt_color'
    attr_name         : material attribute, e.g. '$cloakfactor' or '$color2'
    attr_type         : any animatable kind (see LOG_ELEMENT_TYPES), e.g.
                        'float', 'color', 'vector3', 'quaternion'
    default_value     : initial control value (also written to materials);
                        must match the kind (float, vs.Color, vs.Vector, ...)
    group_name        : control group shown in the Animation Set Editor
    materials         : override basenames ('pauling_shirt_1') or elements
    extra_params      : optional [(attr_name, attr_type, value), ...] written
                        to every material, e.g. the cloaking script's
                        $detailframe / $detailblendfactor / $colortint_tmp
    vs / sfm_utils    : the `vs` and `sfmUtils` modules (bridge globals)
    desc              : undo description

    Runs preflight first; a rejected request opens no undo scope. Otherwise
    the whole setup is one Ctrl+Z entry.
    """
    if vs is None or sfm_utils is None:
        raise ValueError("setup needs the `vs` and `sfm_utils` modules")
    plan = preflight_animatable_material_param(
        anim_set, control_name, attr_name, attr_type, materials,
        extra_params=extra_params, shot=shot, sfm_utils=sfm_utils)
    kind = plan["kind"]
    control_name = plan["control"]
    attr_name = _as_text(attr_name).strip()
    desc = desc or "sfm-mcp: %s -> %s" % (control_name, attr_name)

    with _undo_scope(vs, desc):
        for element in plan["elements"]:
            if ensure_typed_attribute(element, attr_name, kind,
                                      default_value) is None:
                raise RuntimeError("%s: %s type changed during setup"
                                   % (_as_text(element.GetName()), attr_name))
            for extra_name, extra_kind, extra_value in plan["extras"]:
                if ensure_typed_attribute(element, extra_name, extra_kind,
                                          extra_value) is None:
                    raise RuntimeError(
                        "%s: %s type changed during setup"
                        % (_as_text(element.GetName()), extra_name))

        if kind == "float":
            control, value_element = sfm_utils.CreateControlledValue(
                control_name, "value", ATTR_TYPES[kind], default_value,
                anim_set, shot)
        else:
            control, value_element = create_typed_controlled_value(
                control_name, kind, default_value, anim_set, shot, vs,
                sfm_utils)

        connection = sfm_utils.CreateConnection(
            plan["connection"], value_element, "value", anim_set)
        for element in plan["elements"]:
            connection.AddOutput(element, attr_name)

        group = anim_set.FindOrAddControlGroup(
            anim_set.GetRootControlGroup(), _as_text(group_name))
        group.AddControl(control)

    return {
        "control": _as_text(control.GetName()),
        "connection": _as_text(connection.GetName()),
        "group": _as_text(group_name),
        "attribute": attr_name,
        "kind": kind,
        "log_type": plan["log_type"],
        "materials": [_as_text(e.GetName()) for e in plan["elements"]],
    }


def set_control_value(anim_set, control_name, value, vs, sfm_app):
    """Undo-guarded control write, then forced re-evaluation."""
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
        value = (_as_text(element.GetValue(attr_name))
                 if element.HasAttribute(attr_name) else None)
        out.append((_as_text(element.GetName()), value))
    return out


def cleanup_animatable_material_param(anim_set, shot, control_name, vs,
                                      sfm_utils):
    """Remove a control, its channel and its connection in one Ctrl+Z entry."""
    control_name = _as_text(control_name)
    removed = {"control": 0, "channel": 0, "connection": 0}
    with _undo_scope(vs, "sfm-mcp: remove %s" % control_name):
        control = _find_control(anim_set, control_name)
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
            for i in range(len(channels) - 1, -1, -1):
                if _as_text(channels[i].GetName()) == control_name + "_channel":
                    channels.remove(i)
                    removed["channel"] += 1

        operators = anim_set.operators
        for i in range(len(operators) - 1, -1, -1):
            if _as_text(operators[i].GetName()) == control_name + "_conn":
                operators.remove(i)
                removed["connection"] += 1
    return removed
