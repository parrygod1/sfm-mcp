# Materials and skins

`material_ops` inspects a model's Source MDL material metadata and applies
session-local texture overrides. It never edits `.mdl`, `.vmt`, `.vtf`, or
other asset files; all changes live in the open SFM session and are undoable.
Prefer material overrides over `vmt` file changes.

## Examples

```
material_ops(op="list_skins", anim_set="sniper1")
material_ops(op="get_skin", anim_set="sniper1")
material_ops(op="set_skin", anim_set="sniper1", skin=3)
material_ops(op="list_materials", anim_set="sniper1")
material_ops(op="list_overrides", anim_set="sniper1")
material_ops(op="set_texture", anim_set="sniper1",
             texture="tf/materials/models/props_gameplay/sewer_door01.vmt")
material_ops(op="clear_overrides", anim_set="sniper1")
```

## How it works

- **Skin/material lookup:** reads `studiohdr_t` from the MDL on disk. The
  header's `skinindex` points to an array of material refs (`numskinref` per
  family, `numskinfamilies` families); `textureindex` / `numtextures` name
  the materials. Parsing lives in `tools/material_ops.py`, loaded on demand
  by the bridge.
- **Why file parsing:** much faster and more reliable than cycling skins and
  looking at the viewport. For TF2 player models the first two refs in a
  family are the body and head materials, so their names identify the
  variant.
- **`set_skin`:** guarded by `vs.CUndoScopeGuard` (one Ctrl+Z). If a `skin`
  control/channel exists, the result includes a note because that channel
  may override a direct gameModel write.
- **`set_texture`:** adds a `DmeMaterial` override to
  `gameModel.materials`. It accepts a `.vmt` path, a `.vtf` path, or a bare
  basetexture name. For a `.vmt`, `tools/material_ops.py` reads
  `$basetexture` from the file; the VTF is then verified through SFM's
  mounted filesystem. By default the override targets the current skin's
  body and head materials. Pass `material="all"` to override every slot, or
  a material name/basename to target one slot. Existing overrides for those
  slots are replaced.
- **`set_param`:** adds or updates arbitrary VMT keys on `gameModel.materials`
  override entries. Pass `params` as a JSON object, or a single `key` +
  `value` pair. Existing overrides are updated in place rather than
  replaced. Values are written as strings, which is fine for texture/path
  vars but not for numeric or color vars (see "Override attribute types"
  below). It cannot enable a shader feature that the VMT does not compile.
- **`list_overrides` / `clear_overrides`:** inspect and remove those entries.
  Texture writes and clearing are undo-guarded.

## Override attribute types (`DmeMaterial`)

SFM copies each `gameModel.materials` attribute into the engine material var
of the same name. The DME attribute **type must match the var**, not just the
text value. `material_ops set_param` writes every value as `AT_STRING`, which
is correct for texture/path vars but wrong for numeric and color vars: e.g.
`$color2 = "[5 5 5]"` parsed to `(0, 0, 0)` and turned the shirt black.

Complete DME attribute type list. These names come from `vs.GetTypeString(v)`
and match SFM's _Add Attribute_ menu exactly (the menu also shows `color2`,
which has no separate exposed `vs.AT_*` constant — see note below).

| UI name          | `vs.AT_*`             | Value | Python creator / value class                                                                                                                               |
| ---------------- | --------------------- | ----- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| element          | `AT_ELEMENT`          | 1     | `AddAttribute(DME)`                                                                                                                                        |
| int              | `AT_INT`              | 2     | `AddAttributeAsInt` / `int`                                                                                                                                |
| float            | `AT_FLOAT`            | 3     | `AddAttributeAsFloat` / `float`                                                                                                                            |
| bool             | `AT_BOOL`             | 4     | `AddAttributeAsBool` / `bool`                                                                                                                              |
| string           | `AT_STRING`           | 5     | `AddAttributeAsString` / `str`                                                                                                                             |
| binary           | `AT_VOID`             | 6     | `AddAttributeAsVoid`                                                                                                                                       |
| time             | `AT_TIME`             | 7     | `AddAttributeAsTime`                                                                                                                                       |
| color            | `AT_COLOR`            | 8     | `AddAttributeAsColor` / `vs.Color(r,g,b,a)`                                                                                                                |
| color2           | _(not exposed)_       | —     | 3-component color in the UI (`vs.color24`); no separate `AT_` constant in the Python API — do not probe it from the bridge (it triggered a `tier0` assert) |
| vector2          | `AT_VECTOR2`          | 9     | `AddAttributeAsVector2`                                                                                                                                    |
| vector3          | `AT_VECTOR3`          | 10    | `AddAttributeAsVector3` / `vs.Vector(x,y,z)`                                                                                                               |
| vector4          | `AT_VECTOR4`          | 11    | `AddAttributeAsVector4`                                                                                                                                    |
| qangle           | `AT_QANGLE`           | 12    | `AddAttributeAsQAngle` / `vs.QAngle(p,y,r)`                                                                                                                |
| quaternion       | `AT_QUATERNION`       | 13    | `AddAttributeAsQuaternion` / `vs.Quaternion`                                                                                                               |
| matrix           | `AT_VMATRIX`          | 14    | `AddAttributeAsVMatrix` / `vs.VMatrix`                                                                                                                     |
| element_array    | `AT_ELEMENT_ARRAY`    | 15    | `AddAttribute(..., vs.AT_ELEMENT_ARRAY)`                                                                                                                   |
| int_array        | `AT_INT_ARRAY`        | 16    | `AddAttributeAsIntArray`                                                                                                                                   |
| float_array      | `AT_FLOAT_ARRAY`      | 17    | `AddAttributeAsFloatArray`                                                                                                                                 |
| bool_array       | `AT_BOOL_ARRAY`       | 18    | `AddAttributeAsBoolArray`                                                                                                                                  |
| string_array     | `AT_STRING_ARRAY`     | 19    | `AddAttributeAsStringArray`                                                                                                                                |
| binary_array     | `AT_VOID_ARRAY`       | 20    | `AddAttributeAsVoidArray`                                                                                                                                  |
| time_array       | `AT_TIME_ARRAY`       | 21    | `AddAttributeAsTimeArray`                                                                                                                                  |
| color_array      | `AT_COLOR_ARRAY`      | 22    | `AddAttributeAsColorArray`                                                                                                                                 |
| vector2_array    | `AT_VECTOR2_ARRAY`    | 23    | `AddAttributeAsVector2Array`                                                                                                                               |
| vector3_array    | `AT_VECTOR3_ARRAY`    | 24    | `AddAttributeAsVector3Array`                                                                                                                               |
| vector4_array    | `AT_VECTOR4_ARRAY`    | 25    | `AddAttributeAsVector4Array`                                                                                                                               |
| qangle_array     | `AT_QANGLE_ARRAY`     | 26    | `AddAttributeAsQAngleArray`                                                                                                                                |
| quaternion_array | `AT_QUATERNION_ARRAY` | 27    | `AddAttributeAsQuaternionArray`                                                                                                                            |
| matrix_array     | `AT_VMATRIX_ARRAY`    | 28    | `AddAttributeAsVMatrixArray`                                                                                                                               |

For material overrides specifically, the observed engine-var mapping is:
texture/path params → `string`; float params → `float`; `$color2` → `vector3`;
`$cloakcolortint` / `$colortint_base` → `color`; bool/int params → `bool`;
transform params → `matrix`.

Engine var type 2 covers both vectors and colors; the DME type is chosen per
parameter: `$color2` works as `AT_VECTOR3` with `vs.Vector(r, g, b)` (values
above 1 are allowed, e.g. `< 200, 200, 200 >` for a bright boost), while
`$cloakcolortint` and `$colortint_base` are authored as `AT_COLOR` with
`vs.Color(r, g, b, a)`.

**Crash finding:** adding a typed attribute to a freshly created, unnamed
`DmeMaterial` element crashed SFM in `shaderapidx9.dll` (one access violation,
one DEP/function-pointer fault at `0x67`). Assigning a `vs.color24` into an
`AT_COLOR` attribute on a throwaway element produced a `tier0` assert dump.
Add typed attributes to an **existing** override element that has a `name`
attribute — the kind created by SFM's _Add Override Materials_ UI — and do
not call `IMaterial.Refresh()`.

Also note that a material override cannot enable a shader-combo key that the
VMT does not define (e.g. `$emissiveblendenabled` on a VMT without it); the
`GetParams()` var exists, but the compiled shader never uses it.

**Cloak follow-up:** the same applies to `$cloakpassenabled`. Setting the
runtime material var to `1` (plus `$cloakfactor = 1`) let a body material
cloak for a moment, but with override materials active SFM rebuilds the
material from the VMT at render time and the runtime flag is lost — only
materials whose VMTs contain `$CloakPassEnabled 1` keep working. A
`$cloakpassenabled` bool attribute on the override element does **not**
enable the pass either. Confirmed on `miss_pauling1`: six of its VMTs
(head, eyeball_l/r, tongue, pauling_hair, pauling_glasses) carry the key,
and those are exactly the materials that cloak.

## Cloaking (`$cloakfactor`) example

The bridge helper in [tools/material_anim.py](../tools/material_anim.py) implements:

- Override `DmeMaterial` elements (named per material) carrying the params
  with correctly typed attributes (`$cloakfactor` float,
  `$cloakcolortint` color, plus `$detailframe` int 100,
  `$detailblendfactor` float 0 and `$colortint_tmp` vector3 `[0 0 0]`
  from the script).
- One `cloak` control built with `sfmUtils.CreateControlledValue`, and one
  `DmeConnectionOperator` built with `sfmUtils.CreateConnection` whose
  `AddOutput` targets every override element's `$cloakfactor`.
- The control goes into a named control group (`Cloak`) so the Animation
  Set Editor shows it.
- **`$cloakpassenabled` must come from the VMTs**; without asset edits, only
  VMT-enabled materials visually cloak. Ask the user before touching VMTs.
  This parameter likely requires SFM restart and may be prone to causing crashes.

## Animatable material controls (one-call helper)

Any animatable material parameter on existing override elements can be
exposed as one slider with a single call to
`setup_animatable_material_param` in [tools/material_anim.py](../tools/material_anim.py)
— no `sfm.CreateAnimationSet`, no mouse, no per-material channels.

### Pipeline

1. **Preflight (no mutation):** `preflight_animatable_material_param` checks
   that the attribute kind is animatable, every target material already has
   an override element, the attribute and extra parameters have no type
   conflicts, and the control, connection and channel names are free. Every
   problem is reported together in one `ValueError`. A rejected request opens
   no undo scope and leaves the scene untouched.
2. **One undo scope:** `vs.CUndoScopeGuard` covers all remaining steps, so
   the whole setup is one Ctrl+Z entry.
3. **Typed channel:** the control's channel log is chosen by attribute kind
   (table below). `float` uses `sfmUtils.CreateControlledValue` (live-proven).
   Every other kind uses `create_typed_controlled_value`, which mirrors
   sfmUtils' channel setup but builds the typed log.
   `sfmUtils.CreateChannel` always builds a `DmeFloatLog`, so non-float
   controls cannot use it.
4. **Fan-out:** one `DmeConnectionOperator` (`<control>_conn`) with
   `AddOutput(element, attr)` per material. A `DmeChannel` has one output.
5. **Group:** the control is added to the named control group.
6. **Evaluate:** `set_control_value` writes the value undo-guarded and forces
   re-evaluation (`SetHeadTimeInFrames(GetHeadTimeInFrames())`).

Override elements are never created by this helper. Create them in SFM first
with *Add Override Materials*; creating unnamed typed override elements from
the bridge crashed SFM (crashes #8, #9).

### Animatable kinds and log types

| Kind (`attr_type`) | Typed log element | DME attribute | Example attribute | Default value |
| --- | --- | --- | --- | --- |
| `float` | `DmeFloatLog` | `AT_FLOAT` (3) | `$cloakfactor` | `0.0` |
| `int` | `DmeIntLog` | `AT_INT` (2) | `$detailframe` | `0` |
| `bool` | `DmeBoolLog` | `AT_BOOL` (4) | `$phong` | `False` |
| `color` | `DmeColorLog` | `AT_COLOR` (8) | `$cloakcolortint` | `vs.Color(255,255,255,255)` |
| `vector2` | `DmeVector2Log` | `AT_VECTOR2` (9) | (any 2-float param) | `vs.Vector2D(...)` |
| `vector3` | `DmeVector3Log` | `AT_VECTOR3` (10) | `$color2` | `vs.Vector(1, 1, 1)` |
| `vector4` | `DmeVector4Log` | `AT_VECTOR4` (11) | (any 4-float param) | `vs.Vector4D(...)` |
| `qangle` | `DmeQAngleLog` | `AT_QANGLE` (12) | (rotation params) | `vs.QAngle(0, 0, 0)` |
| `quaternion` | `DmeQuaternionLog` | `AT_QUATERNION` (13) | (rotation params) | `vs.Quaternion(...)` |

Strings, binaries, times and matrices are rejected for controls. The nine
log classes above exist in this SFM build's `vs/movieobjects.py`. Which kinds
are safe to animate on a given material var must still be checked in
SFM; see the status note below.

### One-call recipes

Vector3 (shirt tint through `$color2`, the case that needed custom SFM code
before):

```python
ns = {}
execfile(r"<MCP_HOME>\tools\material_anim.py", ns)
shot = sfmApp.GetShots()[0]
aset = [a for a in shot.animationSets if a.GetName() == "miss_pauling1"][0]
ns["setup_animatable_material_param"](
    aset, shot,
    control_name="shirt_color2", attr_name="$color2", attr_type="vector3",
    default_value=vs.Vector(1, 1, 1), group_name="Color",
    materials=["pauling_shirt_1", "pauling_shirt_2"],
    vs=vs, sfm_utils=sfmUtils)
```

Cloak (float, with the workshop script's extra parameters; the cloaking
pattern used on `miss_pauling1`, live-proven as a float control):

```python
ns["setup_animatable_material_param"](
    aset, shot,
    control_name="cloak", attr_name="$cloakfactor", attr_type="float",
    default_value=0.0, group_name="Cloak",
    materials=[str(e.GetName()) for e in aset.gameModel.materials],
    extra_params=[("$detailframe", "int", 100),
                  ("$detailblendfactor", "float", 0.0),
                  ("$colortint_tmp", "vector3", vs.Vector(0, 0, 0))],
    vs=vs, sfm_utils=sfmUtils)
ns["set_control_value"](aset, "cloak", 1.0, vs, sfmApp)
```

Color (for a `$cloakcolortint`-style slider) uses the same call with
`attr_type="color"` and a `vs.Color(...)` default.

### Other helpers

- `preflight_animatable_material_param(...)` runs the checks alone. Use it
  to validate a plan before any write.
- `set_control_value` writes the slider value and re-evaluates.
- `read_param_values` reads `attr_name` from every override element.
- `cleanup_animatable_material_param` removes the control, its channel and
  its connection operator in one Ctrl+Z entry.

### Tests

`tests/test_material_anim.py` runs on the host with synthetic fakes (no SFM):

```
python -m unittest tests.test_material_anim -v
```

It covers: `_undo_scope` as a context manager (released on normal exit and on
exceptions); the kind-to-log mapping for every animatable kind and for type
ids; rejection of unsupported kinds and unknown types; each preflight
rejection (missing material, type conflict, existing control, connection and
channel, duplicate material, extra-parameter conflict, all problems reported
together); that a rejected setup opens no undo scope and makes no mutating
calls; and that each kind selects the expected log element and uses exactly
one undo scope.

### Status and limits

- **Verified in SFM:** the float cloak control (`sfmUtils.CreateControlledValue`
  + `DmeConnectionOperator` fan-out + guarded value write + re-evaluation),
  live on `miss_pauling1`.
- **Implemented, not yet live-verified in SFM:** the typed log path for every
  non-float kind, including the vector3 `$color2` recipe. Host tests cover the
  selection logic and the call sequence, not the engine's evaluation of the
  channel. Before relying on a non-float control, run this checklist in a
  throwaway session first:
  1. The override element already exists and has the target attribute with
     the expected type (`list_overrides`, then a typed read-back).
  2. The setup call succeeds and raises no error.
  3. `set_control_value` changes a value, and `read_param_values` shows the
     new value on every material after a frame pump.
  4. The slider is visible in the Animation Set Editor, in the named group.
  5. Save is not needed to test it; if SFM crashes, stop and do not replay
     the call. The preventive list is in `sfm-fatal-patterns`; incident
     history is development-only (`dev/crash-forensics.md`).
- **Limits that apply to every kind:**
  - Shader-combo keys (`$cloakpassenabled`, `$emissiveblendenabled`, ...)
    must come from the VMT. A control cannot enable them, and runtime writes
    of such keys crashed SFM (crash #15).
  - Runtime material-var writes (`IMaterialVar.SetValueAutodetectType`,
    `ColorModulate`) are discarded on rebuild and mixed with typed overrides
    they crashed SFM (crashes #8, #11). Use typed override attributes only.
  - Only one output per channel: fan-out to N materials always goes through
    the connection operator.
  - An animatable parameter is only visible on materials whose shader uses
    it. A control on a parameter the VMT's shader ignores may show no effect.
    Check the VMT first.

## Direct VMT edits

After every VMT change, run:

```
mat_reloadmaterial <relative material path>
```

OR

`mat_reloadallmaterials` - This may take some time to reload though.

## Reference

Valve's material-system documentation is a useful reference for VMT keys such as `$basetexture`:

- [Material System](https://developer.valvesoftware.com/wiki/Category:Material_System)
