# Models

Generic MDL creation and native template cloning, backed by
[`model_spawn.py`](../tools/model_spawn.py) and
[`animation_groups.py`](../tools/animation_groups.py).

## Tools

| Tool | Purpose |
|---|---|
| `create_model` | Create any MDL from scratch — bones, bind pose, controls, clip, flexes, groups |
| `spawn_model` | Clone an existing UI-created model template |
| `remove_model` | Remove a model wrapper, anim set and clip |
| `list_models` | List scene models, MDLs, parents and bone counts |

## Generic creation (preferred)

Before creating a model, make sure a map is loaded and that the map file
actually exists (for example `maps/stage_big.bsp`). Spawning into a truly
empty scene can fault inside `AddBones`.

```
create_model(name="spy2",
             model_path="models/player/spy.mdl",
             fullpath="D:/.../tf/models/player/spy.mdl",
             position="0,0,0",
             yaw="-180")
```

No per-model template and no `sfm.CreateModel` / `sfm.CreateAnimationSet`
calls. The tool reproduces SFM's native factory in data-model steps:

1. Validate an explicit MDL file path, or locate a loose relative MDL
2. Create `DmeGameModel` with `modelName` / `fullpath`
3. `GetModelHandle()` → `g_pMDLCache.GetStudioHdr()`; reject `error.mdl`
4. `AddBones(studiohdr, 0, numbones)` builds the full parented DAG hierarchy
5. Apply `GetBoneDefaultPosition/Orientation` to every bone
6. Apply SFM's fixed Source→SFM root correction quaternion
   `(-0.5,-0.5,-0.5,-0.5)` to bone 0 unless the studio header has
   `STUDIOHDR_FLAGS_STATIC_PROP`; static props keep an identity root
7. Build `rootTransform` + one transform control per bone, with
   vector3/quaternion channels in a native `DmeChannelsClip`
8. Enumerate `studiohdr.numflexcontrollers` and call
   `AddGlobalFlexController(name, index)` for each
9. Build float flex controls, stereo `CloseLid`, `localViewTargetFactor`,
   `eyes_convergence` rescale, and `viewTarget`; bind `model.viewTargetDag`
10. Validate and apply SFM's current animation-group template

Player models default to yaw −180; other models default to yaw 0. Wrapper
DAG stays identity and carries world placement. Root motion targets the
wrapper (stable for procedural skeletons).

### Group-template validation

The group template is **not assumed to fit every model**. The tool reads
`platform\cfg\sfm_defaultanimationgroups.txt` on every call, so user edits
are respected, then checks exact control-name coverage:

- `group_mode="auto"` (default): apply the template when coverage ≥
  `min_coverage` (default 0.5); otherwise fall back to one `all` group
- `group_mode="template"`: force exact matches + `Unknown`
- `group_mode="all"`: always flat

The result includes coverage and unmatched-control count. Workshop models
with custom names won't be forced into Valve's default groups.

## Requirements and safety

- Uses the native `channelTrackGroup` / `animSetEditorChannels` track. In a
  truly empty shot it queues SFM's native **Create Animation Set for New
  Light** action once, then the bridge retries automatically after the action
  creates that shared infrastructure.
- Never creates that shared infrastructure manually — a previous attempt
  corrupted selection/evaluation session-wide.
- Never calls `sfm.CreateModel` / `sfm.CreateAnimationSet`; those require UI
  script context and return `None` from the bridge pump.
- Resolves relative MDLs through SFM's mounted filesystem, not hard-coded
  installation folders; explicit paths must exist and `error.mdl` is rejected.
- Sets `modelName` before `OnAttachToDmeDag`, then attaches exactly once.
- Populates native `flexnames` and `illumPositionDag` metadata.
- Refreshes the renderer through the Animation Set Editor's native eye-icon
  `CheckStateRole` (off/on), without mouse input or raw `visible` writes.
  Model deletion refreshes through the native Cameras group eye icon.
- All writes are inside one `vs.CUndoScopeGuard`.

## Native rigs through the Animation Set Editor

```
apply_native_rig(anim_set="heavy1", rig_script="rig_biped_simple")
```

`apply_native_rig` is the saved form of the GUI selection path validated
across eight rigged player models.

- **How:** re-wrap `CQAnimationSetControlTree` as `QTreeView`, scroll to the
  named row, read its exact `visualRect()`, map the rect centre to global
  coordinates, send real Qt-positioned `mouse_event` left/right clicks, then
  trigger `AnimationSet Editor Menu -> Rig -> <rig_script>` from a
  `QTimer`-deferred `QMenu` event filter.
- **Why:** fixed pixel offsets break as soon as an earlier rig expands its
  row; direct `QItemSelectionModel` mutation crashed SFM; and the native
  `QAction` carries the correct animation-set context that
  `sfm.GetCurrentAnimationSet()` does not expose from the bridge.

It needs approval because it takes control of the mouse. It validates the
script name and confirms the file through SFM's mounted filesystem before any
GUI input. The call returns
scheduling info immediately; verify with
`list_dags(anim_set="heavy1")` — a successful rig has 23 `rig_` controls and
4 `ikConstraint` entries. `anim_set_select_status` reports pending state.

Any non-trivial custom rig script must also provide a matching removal script
or callable cleanup function. Test the removal on a throwaway model before
applying either script to a real model; see
[Constraints and IK findings](constraints-and-ik.md) for the checked recipe.

For transform locks, the shipped constraint actions, and the experimental
custom spine-IK rig, see [Constraints and IK findings](constraints-and-ik.md).

## Bodygroups

```
bodygroup_ops(op="list", anim_set="soldier2_m411")
bodygroup_ops(op="set", anim_set="soldier2_m411",
              group="Headwear", value="blank")
bodygroup_ops(op="set", anim_set="soldier2_m411",
              group="Chinstrap", value="blank")
```

`list` shows each bodygroup's index, submodels, base, and current value.
`set` edits the gameModel's packed body mask; `value` accepts an integer,
`"blank"`, or `"default"`. `blank` selects the empty submodel, so it is the
right choice for removing a helmet/hat. Writes are undo-guarded and do not
edit the MDL file.

## Template cloning (fallback)

```
spawn_model(template="axis_helper1", name="axis_helper2",
            offset="40,0,0")
```

Copies wrapper DAG + model/bones + anim set + clip, then rewires every
transform control to the **clip's** channels and retargets them to the
copied transforms. Optional `model_path` / `fullpath` change the MDL; only
use models with compatible bone hierarchies.

## Raw helper form

```python
execfile(r"<MCP_HOME>\tools\model_spawn.py")
create_model_from_mdl("spy2", "models/player/spy.mdl",
                      fullpath=r"D:/.../tf/models/player/spy.mdl",
                      position=(0, 0, 0), yaw=-180)
list_models()
remove_model("spy2")
```
