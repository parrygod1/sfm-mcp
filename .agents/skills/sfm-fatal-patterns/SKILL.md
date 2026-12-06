---
name: sfm-fatal-patterns
description: Read before any DME mutation or risky scene work; fatal call classes in this SFM build and the safe alternatives
---

# SFM Fatal Patterns

Read this before the first mutation. These are not recoverable tool errors:
each one has killed SFM and lost unsaved work. Prevention is cheaper than
dump triage, so this skill replaces the old crash-triage procedure.

## Absolute rule: guard every DME mutation

Every DME write, element creation, attribute add, and control-value write
must happen while an undo scope object is alive:

```python
guard = vs.CUndoScopeGuard("sfm-mcp: ...")
try:
    ...
finally:
    del guard
```

A bare `SetValue`, `CreateElement`, `AddAttribute`, or control write without
that guard asserts the undo system and exits SFM. This includes
"read-only" probes that create temporary elements and the `mapname` write
that loads a map. Prefer a dedicated MCP tool; use `execute_python` only when
no tool exists, and wrap the entire mutation in one guard.

## Fatal call classes (do not use)

- **Unguarded DME mutation** - crashes #3, #10, #12, #14. Includes bare
  `mapname`, `valuePosition`, control `value`, and element-creating probes.
- **Channel creation onto rig-driven attributes** - crash #4. Key existing
  channels instead; never add a second writer to a bone the rig drives.
- **`log.RemoveKeys(t0, t1)`** - crash #6. Clean keys in the Graph Editor.
- **`sfmApp.SetTimelineMode(...)`** - crash #2. Editor-mode changes are UI
  actions, not bridge calls.
- **`mat_reloadtextures` / `mat_reloadallmaterials`** - crash #7. Use
  `mat_reloadmaterial <relative material path>`.
- **Material shader tampering** - crashes #8, #9, #11, #15: typed override
  attributes mixed with `IMaterial.Refresh()` / `ColorModulate`, runtime
  combo-key writes (`$cloakpassenabled`) on VMTs lacking the key, and many
  channels fanning out of one control.
- **Selection/query probes** - crash #1: selection plus `GetPosition` on raw
  bone dags, `sfm.FindDag()` argument experiments, and
  `DmeTransformControl.GetDag()` experiments.
- **Direct `QItemSelectionModel` mutation** - `sm.select()` /
  `setCurrentIndex()` crashed SFM.
- **Name-based `sfm.Move` / `sfm.Rotate` / `sfm.SelectDag`** - no-op without
  UI context; do not use them from the bridge.

## Safe alternatives

- Map: `attach_map` (guarded `mapname` + `map` command; then wait).
- Models: `create_model` / `spawn_model`.
- Lights: `spawn_light` (transform, intensity, FOV, attenuation, color and
  the other animatable light settings).
- Cameras: `spawn_camera`.
- Transforms: `move` / `rotate` / `animate`; they key existing channels.
- Materials: `material_ops` and `tools/material_anim.py`.

## If SFM dies anyway

Stop. Do not replay the failed call, and do not rerun the same probe
unchanged. Check the process once, tell the user SFM is gone, and ask before
relaunching. A saved session is the only rollback point; anything unsaved is
lost.
