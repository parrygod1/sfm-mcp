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

## Animatable material controls (agnostic pattern)

Any numeric/color material parameter on override materials can be exposed as
one animatable slider with this recipe — no `sfm.CreateAnimationSet`, no
mouse, no per-material channels:

1. **Overrides:** make sure each material has a named `DmeMaterial`
   override element and the target attribute with the correct DME type
   (string-typed numeric attributes parse as 0 — see the type table above).
2. **Control:** `sfmUtils.CreateControlledValue(control, 'value', type,
value, animSet, shot)` creates the control, its channel, and the value
   element the channel writes to.
3. **Fan-out:** `conn = sfmUtils.CreateConnection(control + '_conn',
value_element, 'value', animSet)`, then `conn.AddOutput(element, attr)`
   for every material. A `DmeChannel` has exactly one output, so this
   connection operator is the only way one control can drive N materials.
4. **Visibility:** `group = animSet.FindOrAddControlGroup(
anim_set.GetRootControlGroup(), 'GroupName')` and
   `group.AddControl(control)`.
5. **Evaluate:** connection outputs apply on the next evaluated frame;
   force it with `sfmApp.SetHeadTimeInFrames(sfmApp.GetHeadTimeInFrames())`
   and pump a frame (`refresh_frame`).
6. **Guard:** every step runs inside `vs.CUndoScopeGuard` — unguarded
   writes assert SFM's undo system, _including throwaway probes_.

The bridge helper `tools/material_anim.py` implements this (loaded on
demand like `tools/material_ops.py`):

```python
ns = {}
execfile(r"<MCP_HOME>\tools\material_anim.py", ns)
shot = sfmApp.GetShots()[0]
aset = [a for a in shot.animationSets if a.GetName() == "miss_pauling1"][0]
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

`set_control_value` writes the slider value undo-guarded and forces
re-evaluation; `read_param_values` reads back every material;
`cleanup_animatable_material_param` removes control, channel and connection
operator in one Ctrl+Z entry.

## Direct VMT edits

Direct edits to `.vmt` files require user approval; back up the original
first. They change the asset for every model that uses it, unlike a
`material_ops` override. After every VMT change, run:

```
mat_reloadmaterial <relative material path>
```

from the bridge console tool. Do **not** run `mat_reloadtextures` or
`mat_reloadallmaterials`; `mat_reloadmaterial` alone
has been used safely for the same VMT. Ask user permission to run `mat_reloadallmaterials`
if changes don't take effect.

## Reference

Valve's material-system documentation is a useful reference for VMT keys such as `$basetexture`:

- [Material System](https://developer.valvesoftware.com/wiki/Category:Material_System)
