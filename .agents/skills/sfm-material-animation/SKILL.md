---
name: sfm-material-animation
description: Agnostic steps to expose any override-material parameter as one animatable control (CreateControlledValue + DmeConnectionOperator) via tools/material_anim.py
---

# SFM Material Animation

Exposes a numeric/color parameter on override materials as ONE animatable
slider. Based on the workshop cloaking script
(`setup_cloaking_eta_pyside.py` by Miek / Gran PC / Doc_ock_Rokc);
full methodology in `docs/materials.md` (repo root). Helper:
`tools/material_anim.py`, loaded on demand like `tools/material_ops.py`.

## Info

- A `DmeChannel` has exactly ONE output. Fan-out to N materials must go
  through a `DmeConnectionOperator` — N channels on one control crashed
  SFM twice (default mode and mode-3 rebuilds).
- Channels not referenced by a control's `channel` attribute never
  evaluate; the connection operator does.
- Connection outputs apply on the next evaluated frame — force it with
  `sfmApp.SetHeadTimeInFrames(sfmApp.GetHeadTimeInFrames())` + a frame
  pump (`refresh_frame`).
- Every step runs inside `vs.CUndoScopeGuard`. Unguarded element writes
  — including probes — assert SFM's undo system.

## Steps

1. Complete the **Standard workflow** in `AGENTS.md` (bridge health,
   pre-change save, discovery of material names).
2. Ensure each target material has a **named** `DmeMaterial` override
   element carrying the parameter with the correct typed attribute
   (see the sfm-material-overrides skill type table). Prefer existing
   UI-created override elements; never create new unnamed elements with
   typed attributes.
3. Load the helper and set up control + connection in one guarded call:

```python
ns = {}
execfile(r"<MCP_HOME>\tools\material_anim.py", ns)
shot = sfmApp.GetShots()[0]
aset = [a for a in shot.animationSets if a.GetName() == "<anim_set>"][0]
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

4. Verify with `read_param_values` / guarded read-backs, `refresh_frame`
   and `ping`.
5. Test the slider with a guarded write:
   `ns["set_control_value"](aset, "cloak", 1.0, vs, sfmApp)` (it forces
   re-evaluation itself), read back, then reset to the desired start
   value. Hand the control to the user for keyframing.
6. Cleanup (single Ctrl+Z):
   `ns["cleanup_animatable_material_param"](aset, shot, "cloak", vs, sfmUtils)`.

## Limits

- Do NOT write shader-combo keys at runtime (`$cloakpassenabled`,
  `$emissiveblendenabled`, ...) — it crashed SFM (`shaderapidx9.dll`).
  The key must come from the VMT; only VMT-enabled materials visually
  respond unless the user approves asset edits.
- No `IMaterial.Refresh()`; no mixing runtime material-var writes with
  typed overrides.
- Per the standard workflow, save final results only when the user asks.
