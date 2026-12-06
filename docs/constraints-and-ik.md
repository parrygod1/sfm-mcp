# Constraints and IK findings

Script-level constraint and IK findings. Selection is done through the
`select` tool.

## Shipped constraint scripts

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
constrained to the earlier selections**. Use `select(names=[...])` with the
driver first and the follower last to reproduce that order.

`Remove Constraints` calls `sfm.RemoveConstraints()`. There is no dedicated
MCP tool for it; use `execute_python` inside an undo guard only if the
selection and cleanup have been verified.

Live results on a throwaway rigged model:

- `PointConstraint` created `pointConstraint_rig_hand_L`; moving
  `rig_hand_L` moved `rig_hand_R`, so the direction was confirmed.
- `OrientConstraint` created `orientConstraint_rig_hand_L`.
- `ParentConstraint` created `parentConstraint_rig_hand_L`.
- `AimConstraint` created `aimConstraint_rig_hand_L`.
- `Remove Constraints` removed the added constraint.

Bridge-side selection queries are unreliable. Do not call the constraint
APIs with hand-built selection; use `select` deliberately and verify the
result before treating a constraint as created.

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

Do not retry those from the bridge. There is no supported bridge-side path for
creating custom IK; treat it as out of scope for the MCP tools.

When creating constraint scripts, prefer adding constraints to the animation set editor
so that they can be removed by the user.
