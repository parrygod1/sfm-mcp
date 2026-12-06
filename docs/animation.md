# Animation

General keying utility backed by [`animate.py`](../tools/animate.py) (loaded
and cached by the bridge; `refresh_script=True` bridge-side re-reads it after
edits). All of the below was live-proven on 2026-11-29, including a full
session rebuild after an SFM crash.

## Tools

| Tool                                | Purpose                                                             |
| ----------------------------------- | ------------------------------------------------------------------- |
| `animate(op="rot"\|"pos"\|"value")` | Key rotation, position or flexes; one anchor = single-frame key     |
| `read_rot` / `read_pos`             | Read the logged pose at a frame                                     |
| `audit_anim`                        | Health report: counts, alignment, first/last keys, capped samples   |
| `animate_batch`                     | Write a whole multi-control plan in one call (2 transactions total) |
| `scene_snapshot(detail="manifest")` | All controls + current local pose in one read (capped at 200)       |

`anchors` format (comma = values, semicolon = anchors):

```
animate(op="rot", name="bip_upperArm_R", anim_set="heavy",
        anchors="0:0,0,0; 30:0,0,-40; 60:0,0,0; 90:0,0,-40; 120:0,0,0",
        sparse=true)
animate(op="pos", name="bip_head", anchors="0:0,0,0; 30:0,0,30; 60:0,0,0")
animate(op="value", name="JawD", anchors="0:0; 15:0.6; 45:0.6; 60:0")
```

Single-frame keys use one anchor, e.g.
`animate(op="rot", name="bip_head", anchors="12:0,20,0")`.

To read a whole rig before keying, call `scene_snapshot(detail="manifest")`
once: it returns every control with its current local position/orientation.
`get_transform` is the single-control version; do not loop it over a rig.
Results carry `state_id`; compare it to tell whether the scene changed
instead of re-reading the pose.

`ease`: `cosine` (default, smooth), `linear`, `hold` (stay at the previous
anchor until the next). `relative=true` (default) composes the eased delta
onto the pose the log already has at each frame; `relative=false` writes
raw values. Each call produces **two Ctrl+Z entries** (keys, then
bookmarks).

`sparse=true` is the default: it writes only the anchor keys for SFM's
Bezier Graph Editor, keeping curves hand-editable. Sparse rewrites also
replace the log's old bookmark set, so stale per-frame markers are removed.
Use `sparse=false` only as an explicit dense per-frame fallback when sampling
proves compression has flattened a particular curve; final key counts can
still vary.

## The proven write recipe

1. **Snapshot before writing.** Base poses for every frame to be keyed are
   read before the first `SetKey` (compression rewrites logs mid-write).
2. **Key via `log.SetKey(t, value)`** with
   `t = DmeTime_t(5.0 + frame / fps)` — the shot's frame 0 sits at
   `DmeTime_t(5.0)` (same constant the workshop TweenMachine / Reverse
   Animation tools use). `channel.GetCurrentTime()` does NOT track the
   playhead from script. All writes inside one `vs.CUndoScopeGuard`.
3. **Add bookmarks in a SEPARATE undo transaction.** Keys and the
   Graph Editor's keyframe markers (bookmarks) are separate data. After
   keying: `log.AddBookmark(t, c)` for each component — 3 components for
   quaternion/vector logs (`GetNumBookmarkComponents()`), 1 for floats.
   Keys + bookmarks written in ONE transaction produced keys that never
   showed in the Graph Editor; the two-transaction order displayed
   correctly every time (verified on head, neck, and both arms).
4. **Verify with `read_rot` / `read_pos`**, not key counts.

Without step 3 the animation renders but the Graph Editor shows no
keyframes — this cost a whole debugging session to isolate.

## Caveats

- **Log compression is nondeterministic across sessions.** The same
  per-frame write kept all 61 keys in one session and culled to 6 anchors
  in another. The shape is what matters: check `read_rot`/`read_pos` at
  anchor frames, ignore `keys_after`.
- **Quaternion wrap/compression can affect any rotating element.** This is
  not camera-specific: models, lights, bones, and any `DmeTransformControl`
  orientation channel can flip when a rotation crosses ±180° or completes a
  full turn. Dense per-frame quaternion writes may compress equivalent
  orientations into opposite hemispheres, producing a sudden spin or
  pitch/roll jump. Prefer `sparse=true`, split long turns into segments, or
  explicitly keep neighboring quaternions in the same hemisphere. Always
  sample `read_rot` several frames before/after each wrap point, not only at
  animation anchors.
- **Rig-driven controls are fragile.** Controls driven by an IK rig get
  their log re-baked from the rig's evaluated pose when edited (a delta-0
  test flattened a 394-key arm log to 2 uniform keys twice). Bones can
  also display the rig pipeline instead of raw log keys.
- **Accumulated mutation damage is not repairable in place.** A log that
  has been through many write/undo/compression cycles keeps drifting no
  matter what is written back. The working fix was deleting the keyframes
  manually (user, in the Graph Editor) and re-keying sparse on the clean
  remainder — or reloading the session file for a virgin log.
- **Forbidden APIs** (crash or silent corruption when called headlessly):
  `log.GetKeyCurveType()` / `log.IsUsingCurveTypes()` (SFM crash,
  `ifm.dll+0x507901`, near-null read — see
  [crash-forensics](crash-forensics.md)), `log.InsertKey(t, v, 3)`
  (wrote mismatched values), `log.GetKeyValue(int)` (index vs time arg
  mismatch), `log.RemoveBookmark(t, c)` (silently no-ops).

## Speed & safety workflow

- **`animate_batch`** writes a whole plan in one call — everything is
  resolved and snapshotted before the first write (a bad control name
  aborts cleanly), then all keys go in one transaction and all bookmarks
  in a second:

  ```
  animate_batch(plan='[{"op": "rot", "name": "bip_head",
    "anim_set": "heavy", "sparse": true,
    "anchors": [[0,0,0,0],[12,0,20,0],[24,0,-20,0]]},
    {"op": "pos", "name": "rootTransform",
    "anim_set": "soccer_ball1", "relative": false,
    "anchors": [[0,215.5,268.3,215.6],[96,215.5,268.3,135.7]]}]')
  ```

- **`audit_anim`** after every write. It reports key frames, bookmark
  frames, stale bookmarks (markers with no key) and unbookmarked keys.
  Alignment problems are what made keyframes invisible in the Graph
  Editor. Watch for the **last key of a log drifting** — it happened
  twice on the head; the audit catches it.
- Compression may cull the written keys further at any later point
  (keys_before→after drifts over time); run `audit_anim` before
  assuming an animation still has its shape.

## Raw helper form

```python
execfile(r"<MCP_HOME>\tools\animate.py")
animate_rot("bip_upperArm_R", [(0, 0, 0, 0), (30, 0, 0, -40),
                               (60, 0, 0, 0), (90, 0, 0, -40),
                               (120, 0, 0, 0)], sparse=True)
```

Useful extras: `list_controls(anim_set, pattern)` for finding controls,
`resolve(name, anim_set)` for raw access.
