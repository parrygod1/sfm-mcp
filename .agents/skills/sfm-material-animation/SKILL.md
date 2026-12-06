---
name: sfm-material-animation
description: Steps to expose any animatable override-material parameter (float, int, bool, color, vector2-4, qangle, quaternion) as one slider via tools/material_anim.py — preflight, one undo scope, typed log per kind, verification checklist
---

# SFM Material Animation

Exposes a material parameter on existing override elements as ONE
animatable slider. Based on the workshop cloaking script
(`setup_cloaking_eta_pyside.py` by Miek / Gran PC / Doc_ock_Rokc). Full
methodology and evidence: `docs/materials.md` (repo root). Helper:
`tools/material_anim.py`. Host tests: `tests/test_material_anim.py`.

## Info

- A `DmeChannel` has exactly ONE output. Fan-out to N materials goes
  through a `DmeConnectionOperator`. N channels on one control crashed
  SFM twice.
- `sfmUtils.CreateChannel` always builds a `DmeFloatLog`. Non-float
  controls need the typed log for their kind (table below), which the
  helper creates itself.
- Connection outputs apply on the next evaluated frame. Force it with
  `sfmApp.SetHeadTimeInFrames(sfmApp.GetHeadTimeInFrames())` plus a frame
  pump (`refresh_frame`).
- Every mutation runs inside `vs.CUndoScopeGuard`. Unguarded element
  writes, including probes, assert SFM's undo system.

## Supported kinds

| `attr_type` | Typed log | Default value | Status |
| --- | --- | --- | --- |
| `float` | `DmeFloatLog` | `0.0` | live-proven (cloak) |
| `int` | `DmeIntLog` | `0` | implemented, not live-verified |
| `bool` | `DmeBoolLog` | `False` | implemented, not live-verified |
| `color` | `DmeColorLog` | `vs.Color(255,255,255,255)` | implemented, not live-verified |
| `vector2` | `DmeVector2Log` | `vs.Vector2D(x, y)` | implemented, not live-verified |
| `vector3` | `DmeVector3Log` | `vs.Vector(x, y, z)` | implemented, not live-verified |
| `vector4` | `DmeVector4Log` | `vs.Vector4D(x, y, z, w)` | implemented, not live-verified |
| `qangle` | `DmeQAngleLog` | `vs.QAngle(p, y, r)` | implemented, not live-verified |
| `quaternion` | `DmeQuaternionLog` | `vs.Quaternion(...)` | implemented, not live-verified |

Strings, binaries, times and matrices are rejected for controls.

## Steps

1. Complete the **Standard workflow** in `AGENTS.md` (bridge health,
   pre-change save, discovery of material names).
2. Make sure every target material already has a **named** override
   element (created by SFM's *Add Override Materials*) carrying the
   parameter with the matching typed attribute. The helper never creates
   override elements.
3. Run the preflight alone if you want a dry check. It mutates nothing,
   and it reports all problems together:

```python
ns = {}
execfile(r"<MCP_HOME>\tools\material_anim.py", ns)
shot = sfmApp.GetShots()[0]
aset = [a for a in shot.animationSets if a.GetName() == "<anim_set>"][0]
plan = ns["preflight_animatable_material_param"](
    aset, "shirt_color2", "$color2", "vector3",
    ["pauling_shirt_1", "pauling_shirt_2"], shot=shot, sfm_utils=sfmUtils)
```

4. Set up the control with one call. Preflight runs again inside the call,
   so a rejected request opens no undo scope:

```python
ns["setup_animatable_material_param"](
    aset, shot,
    control_name="shirt_color2", attr_name="$color2", attr_type="vector3",
    default_value=vs.Vector(1, 1, 1), group_name="Color",
    materials=["pauling_shirt_1", "pauling_shirt_2"],
    vs=vs, sfm_utils=sfmUtils)
```

   Cloak (float, the live-proven path, with the script's extra params):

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
```

5. For any kind other than float, run the checklist below before you rely
   on it. Do this in a throwaway session first.
6. Verify with `read_param_values(aset, "<attr>")`, a guarded write through
   `ns["set_control_value"](aset, "<control>", <value>, vs, sfmApp)` (it
   forces re-evaluation), then a read-back on every material. Reset to the
   desired start value, then hand the control to the user for keying.
7. Cleanup (single Ctrl+Z):
   `ns["cleanup_animatable_material_param"](aset, shot, "<control>", vs, sfmUtils)`.

## Non-float checklist (run before relying on a new kind)

1. The override element exists and its target attribute has the expected
   type (`list_overrides`, then a typed read-back).
2. The setup call succeeds with no error.
3. `set_control_value` changes the value, and `read_param_values` shows the
   new value on every material after a frame pump.
4. The slider shows in the Animation Set Editor, in the named group.
5. If SFM crashes, stop and follow the stop rule in `sfm-fatal-patterns`.
   Do not replay the call.

## Limits

- Do NOT write shader-combo keys at runtime (`$cloakpassenabled`,
  `$emissiveblendenabled`, ...). It crashed SFM (`shaderapidx9.dll`). The
  key must come from the VMT. Only VMT-enabled materials visually respond
  unless the user approves asset edits.
- No `IMaterial.Refresh()`. No mixing runtime material-var writes with
  typed overrides.
- A parameter only shows when the material's shader uses it. Check the
  VMT first.
- Per the standard workflow, save final results only when the user asks.
