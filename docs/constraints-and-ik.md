# Constraints and IK findings

This records the live SFM experiments around transform locks, the DAG
Utilities constraint actions.

## Native transform lock

The workable lock path is the native Animation Set Editor menu:

1. Select the follower first, for example `rig_hand_R`.
2. Ctrl-click the driver, for example `rig_hand_L`.
3. Right-click and choose `DAG Utilities Menu -> lock transform`.

Confirmation came from the menu itself: it then showed
`Lock Transforms To 'rig_hand_L'` and `Unlock Transforms`.

There is no shipped `.py` script for `lock position`, `lock rotation`, or
`lock transform`; those are native C++ editor commands. Earlier attempts to
create the same relationship by mouse drag/drop from one rig handle to another
did not work and contributed to a crash. Do not use drag/drop for locking.

## Shipped constraint actions

These entries are real Valve scripts under:

```text
game/platform/scripts/sfm/dag/multi/
```

Each is a one-line wrapper:

| Menu action         | Script                 | API call                        |
| ------------------- | ---------------------- | ------------------------------- |
| `constraint_aim`    | `constraint_aim.py`    | `sfm.AimConstraint(mo=True)`    |
| `constraint_orient` | `constraint_orient.py` | `sfm.OrientConstraint(mo=True)` |
| `constraint_parent` | `constraint_parent.py` | `sfm.ParentConstraint(mo=True)` |
| `constraint_point`  | `constraint_point.py`  | `sfm.PointConstraint(mo=True)`  |

Convention from the script comments: **the last selected control is
constrained to the earlier selections**.

`Remove Constraints` is exposed under `Constraints -> Remove Constraints` once
a constraint exists; it calls `sfm.RemoveConstraints()`.

Live results on a throwaway rigged model:

- `PointConstraint` created `pointConstraint_rig_hand_L`; moving
  `rig_hand_L` moved `rig_hand_R`, so the direction was confirmed.
- `OrientConstraint` created `orientConstraint_rig_hand_L`.
- `ParentConstraint` created `parentConstraint_rig_hand_L`.
- `AimConstraint` created `aimConstraint_rig_hand_L`.
- `Remove Constraints` removed the added constraint.

These were triggered through the native menu because bridge-side calls to
`sfm.FirstSelectedDag()` and friends see no selection. Do not call the
constraint APIs directly from the bridge with hand-built selection.

## IK API limits

`sfm.IKConstraint()` documents itself as a **2-bone IK Constraint**:

```text
Create 2-bone IK Constraint, poleVector='World space pole vector',
pvTarget='Pole vector target vector', name='Constraint Name',
group='Animation Set Group Name', mo='Maintain Offset', w='Weight',
controls='Create weight controls and channels'
```

Valve's `rig_biped_simple.py` uses it successfully through:

```python
sfmUtils.BuildArmLeg(rigElbowR, rigHandR, boneUpperArmR, boneHandR, True)
```

which produces the four `DmeRigIKConstraintOperator` entries seen on a normal
biped rig.

Unsafe paths discovered during probing:

- Guessing `sfm.FindDag()` argument orders from the bridge crashed SFM.
- `DmeTransformControl.GetDag()` followed by `sfm.SelectDag()` from the bridge
  crashed SFM.
- A four-bone chain `bip_spine_0 -> bip_spine_3` made `IKConstraint()` return
  `None`.
- A two-bone chain with a fixed world-space `+Y` pole target crashed SFM.

Do not retry those from the bridge. Custom IK must run in SFM's native menu
context.

## Cleanup requirement for custom rigs

Any complicated rig script written for this project must ship with a matching
removal path: either a callable cleanup function in the same script or a
separate removal script exposed through the same Rig menu. A custom rig is not
finished until its inverse has been tested on a throwaway model.

The cleanup must remove everything the rig added:

- constraints/operators,
- rig-handle DAGs,
- transform controls and weight controls,
- custom control groups,
- null entries left in `animSet.controls` after destroying controls.

In this experiment, removing the constraint alone left the handle behind;
selecting only the handle with `RemoveConstraints()` left the IK operator
behind. The working cleanup selected the handle plus both chain bones before
calling `sfm.RemoveConstraints()`, destroyed the handle/control/group, then
removed the resulting null control entry.

## Operational notes

- SFM must be restored, not minimized, when a mouse/menu tool is triggered.
  A minimized window made the menu action match but not fire.
- `launch_sfm` can hit `WinError 740`; an elevated
  `Start-Process ... -Verb RunAs` launch works. It must be minimized after
  launch and restored only for mouse work.
