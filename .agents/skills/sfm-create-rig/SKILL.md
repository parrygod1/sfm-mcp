---
name: sfm-create-rig
description: Steps for applying SFM's native rig menu, constraint scripts and custom rig cleanup — mouse-tool approval, minimization pitfall, verification counts, removal-script requirement
---

# SFM Create Rig

Full details: `docs/models.md`, `docs/constraints-and-ik.md` (repo root).
Before any change, follow the **Standard workflow** in `AGENTS.md`.

## Native rig menu

1. **Get approval first.** `apply_native_rig` takes control of the mouse —
   tell the user that up front and wait for approval. It re-wraps
   `CQAnimationSetControlTree` as `QTreeView`, uses `visualRect()` and
   `viewport.mapToGlobal()` for exact row coordinates, sends real mouse
   events, and triggers the native `QAction` from a deferred `QMenu`
   event filter.
2. **Restore SFM first.** A minimized window can make the menu action
   match but not fire.
3. **Fixed pixel offsets break** when earlier rigs expand rows — check
   row layout before reusing offsets.
4. **Verify after applying**: `list_dags(anim_set=<name>, filter="rig_",
   limit=30)` plus `count_only=true` for `ikConstraint` entries, and
   `anim_set_select_status` (apply_native_rig returns scheduling info
   immediately; the native `QAction` has the correct animation-set
   context even when `sfm.GetCurrentAnimationSet()` returns `None` from
   the bridge). A successful `rig_biped_simple` rig has **23 `rig_`
   controls and 4 `ikConstraint` entries**.

## Constraints

- Shipped constraint scripts live in
  `game/platform/scripts/sfm/dag/multi/`: `constraint_aim.py`,
  `constraint_orient.py`, `constraint_parent.py`, `constraint_point.py`.
- Convention: the **last selected** control is constrained to the earlier
  selections.
- Native transform lock path: select follower, Ctrl-click driver,
  right-click → DAG Utilities Menu → lock transform.
- `sfm.IKConstraint()` is a 2-bone solver; the experimental spine-IK
  script was removed (see `docs/constraints-and-ik.md`).
- Selection-based engine queries can crash SFM — prefer element-tree
  tools (`list_dags`, `find_dag`, `get_selection`).

## Custom rig scripts

- Complex custom rig scripts **must ship with a matching removal script
  or callable cleanup function**, and both must be tested on a throwaway
  model before applying to a real model.
- Cleanup must remove constraints, handles, transform controls, custom
  groups and null control-array entries.
- Rig-driven controls (IK arms, spine) re-bake their log on edit — keep
  Ctrl+Z ready (see the `sfm-animation` skill for the log caveats).
