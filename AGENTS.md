# Agent workflow for SFM MCP

This is the operational guide for agents using this repository. `README.md`
is intentionally short and user-facing; this file explains how to work safely,
which tools to call, and which docs to read before mutating a scene.

## Skills first

The step-by-step procedures from the docs below are encoded as portable
agent skills in `.agents/skills/<skill-id>/SKILL.md` (SKILL.md + frontmatter
format; harness-agnostic). Load the relevant skill by its ID **before**
scene work through your harness's skill mechanism, and follow it exactly:

| Skill                    | Use when                                            |
| ------------------------ | --------------------------------------------------- |
| `sfm-crash-triage`       | the bridge drops or SFM crashes                     |
| `sfm-material-overrides` | skins, textures, material parameters                |
| `sfm-material-animation` | animatable material controls (cloak-style sliders)  |
| `sfm-animation`          | keying transforms / flexes, audits, wrap sampling   |
| `sfm-create-models`      | creating, cloning, removing models                  |
| `sfm-create-lights`      | lights                                              |
| `sfm-create-cameras`     | cameras                                             |
| `sfm-create-rig`         | native rig menu, constraints, custom rig cleanup    |

## Read first

Before doing scene work, read the relevant docs (the skills above encode
their must-follow steps; consult a doc for the full evidence and details):

| Task                               | Read                                                                     |
| ---------------------------------- | ------------------------------------------------------------------------ |
| Any mutation                       | [docs/api-notes.md](docs/api-notes.md)                                   |
| Crashes, forbidden APIs            | [docs/crash-forensics.md](docs/crash-forensics.md)                       |
| Models, rigs, native menu          | [docs/models.md](docs/models.md)                                         |
| Materials, skins, texture override | [docs/materials.md](docs/materials.md)                                   |
| Animation keys and wrap issues     | [docs/animation.md](docs/animation.md)                                   |
| Lights/cameras                     | [docs/lighting.md](docs/lighting.md), [docs/cameras.md](docs/cameras.md) |
| Constraints/lock/IK findings       | [docs/constraints-and-ik.md](docs/constraints-and-ik.md)                 |
| File layout and bridge internals   | [docs/architecture.md](docs/architecture.md)                             |

### Additional docs

This install is Source 2009-era. Use these to check how various source systems work:

- **Console commands** - https://developer.valvesoftware.com/wiki/Console_Command_List
- **Material parameters** - (https://developer.valvesoftware.com/wiki/Category:Material_System)

Keep reusable helpers under `tools/`. Tests must use synthetic files only;
do not copy game assets into the repo.

## Standard workflow

1. **Check the bridge**

   Call `ping`, then `session_info`. Confirm `has_document` and note the FPS,
   head time, and shot.

2. **Check prerequisites before spawning**

   If loading or spawning into a map, verify the map exists through SFM's
   mounted filesystem first. `maps/stage_big.bsp` has been verified.

3. **Save the scene before any changes**

   Save the current session before the first mutation so existing work is
   recoverable. If the change is large, possibly destructive, experimental, or could crash
   SFM, ask the user for approval to create a separate session backup first instead of saving
   in place.

4. **Discover before mutating**

   Use `list_animation_sets`, `list_dags`, `find_dag`, `get_transform`, and
   `get_selection` to resolve exact element names. Do not guess names in write
   calls.

5. **Mutate with the dedicated tool**

   Prefer `move`, `rotate`, `set_flex`, `animate_*`, `spawn_*`, etc. over raw
   DME writes. All dedicated mutations use `vs.CUndoScopeGuard`; one call is
   one Ctrl+Z entry.

6. **Verify behavior, not just state**

   Read the value back with `get_transform`, `read_pos`, `read_rot`,
   `audit_anim`, or by walking the element tree. For constraints and locks,
   move the driver and confirm the follower actually follows.
   Run `ping` after changes are completed to ensure SFM didn't crash.

7. **Save final results only when asked**

   Do not call `save_session` after the work is done unless the user explicitly
   asks. The pre-change save from step 3 is the only save made by default.

## Opening a different session

Ask before discarding unsaved work. Verify the switch with `session_info` and `ping`.
Full details are in [Sessions](docs/sessions.md).

## Tool choice map

| Goal                           | Tool                                                                       |
| ------------------------------ | -------------------------------------------------------------------------- |
| Health / version               | `ping`                                                                     |
| Session and shot details       | `session_info`                                                             |
| Find animation sets and DAGs   | `list_animation_sets`, `list_dags`, `find_dag`                             |
| Read current local transform   | `get_transform`                                                            |
| Key a single pose              | `move`, `rotate`, `key_pos`, `key_rot`, `key_value`                        |
| Key over time                  | `animate_pos`, `animate_rot`, `animate_value`, `animate_batch`             |
| Read a logged pose             | `read_pos`, `read_rot`                                                     |
| Check log health               | `audit_anim`                                                               |
| Face flexes                    | `set_flex`, `get_flex`                                                     |
| Bodygroups                     | `bodygroup_ops` (`list`, `set`)                                            |
| Material overrides / skins     | `material_ops` (`list_*`, `set_*`, `clear_overrides`)                      |
| Animatable material params     | `execute_python` + `tools/material_anim.py` (pattern in docs/materials.md) |
| Native rig menu                | `apply_native_rig`, `anim_set_select_status`                               |
| Create / clone / delete models | `create_model`, `spawn_model`, `remove_model`, `list_models`               |
| Cameras and lights             | `spawn_camera`, `remove_camera`, `spawn_light`, `remove_light`, `list_*`   |
| Game commands                  | `run_console_command`                                                      |
| Capture viewport               | `screenshot_window`                                                        |
| Launch SFM                     | `launch_sfm`                                                               |
| Open another running session   | `execute_python` + `sfmApp.OpenDocument(filename=...)`                     |
| Last resort only               | `execute_python`                                                           |

If a tool definition changes, reconnect the MCP server so the client rebuilds
its tool list.

## Safety rules

- Save the scene before making changes. For large, destructive, or
  crash-prone changes, ask for approval to create a session backup first.
  Never overwrite a session the user said to leave unsaved.
  Do not save final results unless explicitly asked.
- Do **not** reapply `baseline`, `replace`, or `restore_bind_defaults` unless
  explicitly asked.
- `log.RemoveKeys(t0, t1)` is forbidden; it killed SFM during a live probe.
- Do not mutate `QItemSelectionModel` directly; `sm.select()` and
  `setCurrentIndex()` crashed SFM.
- Do not call bridge-side `sfm.FindDag()` argument-order probes or
  `DmeTransformControl.GetDag()` experiments; they crashed SFM.
- Name-based `sfm.Move`, `sfm.Rotate`, and `sfm.SelectDag` no-op from the
  bridge without UI context.
- Editor-mode switches such as `SetTimelineMode` are unsafe from the bridge.
- Use sparse rotation keys for long turns; sample around ±180° wrap points.
- `execute_python` is arbitrary code execution inside SFM and is the
  highest-risk tool.
- Before editing direct asset files such as `.mdl`, `.vmt`, `.vtf`, `.pcf`, `.wav`,
  or default SFM `.py` scripts, ask for approval.
- After changing a `.vmt`, always run
  `mat_reloadmaterial <relative material path>` from the bridge console tool.
  Never use `mat_reloadtextures` or `mat_reloadallmaterials` for this.
- Do not not edit global client configs.

## Launch and window handling

On Windows systems, `launch_sfm` may fail with `WinError 740`; use an elevated
`Start-Process ... -Verb RunAs` launch when needed.

## GUI and native menu operations

Mouse-taking tools are annotated as destructive/unsafe; keep the user note
short: approval is needed because the tool takes control of the mouse. Full
HOW/WHY belongs in docs.

For `apply_native_rig`:

- It re-wraps `CQAnimationSetControlTree` as `QTreeView`, uses
  `visualRect()` and `viewport.mapToGlobal()` for exact row coordinates,
  sends real mouse events, and triggers the native QAction from a deferred
  `QMenu` event filter.
- Fixed pixel offsets break when earlier rigs expand rows.
- The native QAction has the correct animation-set context even when
  `sfm.GetCurrentAnimationSet()` returns `None` from the bridge.
- `apply_native_rig` returns scheduling info immediately; verify with
  `list_dags(...)` and `anim_set_select_status`.
- A successful `rig_biped_simple` rig has 23 `rig_` controls and 4
  `ikConstraint` entries.

A minimized SFM window can make the menu action match but not fire. Restore
first, then trigger the mouse tool.

## Constraints, locks, and custom rig scripts

- Native transform lock path: select follower first, Ctrl-click driver,
  right-click, then `DAG Utilities Menu -> lock transform`.
- Shipped constraint scripts live in
  `game/platform/scripts/sfm/dag/multi/`: `constraint_aim.py`,
  `constraint_orient.py`, `constraint_parent.py`, `constraint_point.py`.
- Convention: the **last selected** control is constrained to earlier
  selections.
- `sfm.IKConstraint()` is a 2-bone solver. The experimental spine-IK script
  was removed; see [docs/constraints-and-ik.md](docs/constraints-and-ik.md).
- Complex custom rig scripts must ship with a matching removal script or
  callable cleanup function. Test both on a throwaway model before applying
  them to a real model. Cleanup must remove constraints, handles, transform
  controls, custom groups, and null control-array entries.

## Crash handling

A failed bridge call may still leave SFM dead. If the bridge drops:

1. Call `ping` once to confirm.
2. Check `Get-Process -Name sfm`.
3. List recent `*.mdmp` files under the SFM game directory.
4. Triage with `python tools/analyze_mdmp.py <dump.mdmp>`.
5. Do not replay uncertain analysis. Do not restart and immediately repeat the
   same failing call.
6. Ask user for approval to run SFM with the last opened session.

## Installer and runtime notes

- Autoinit and the marker file `game/sfmmcp/sfm_mcp_home.txt` let the in-SFM
  bridge find the repo.
- Installation can use the repo directly or copy runtime files; the menu
  exposes `Config`, `Install`, `Repair`, and `Uninstall`.
- Spawned models, cameras, and lights must trigger the native Animation Set
  Editor eye-icon refresh. `ui_refresh.queued: true` means a Qt timer will
  complete it.
- Relative MDL paths are resolved through SFM's mounted filesystem, not hard
  coded content folders.
