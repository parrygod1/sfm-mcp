# SFM API notes (0.9.8.15)

Facts established by live probing against this install. These explain why
the bridge uses element-tree walks and channel logs instead of the obvious
command-layer calls.

## Element access

- Attributes are exposed as Python properties (Valve's own `sfmUtils.py`
  idiom): `el.controls`, `el.children`, `el.gameModel` — iterable and
  `Count()`-able.
- `animSet.gameModel` (`DmeGameModel`) **is** the model's root dag; its
  `children` are bone dags (e.g. `heavy_bone 0 (bip_pelvis)`).
- Animation sets live per shot (`shot.animationSets`); the movie-level
  array is empty.
- `sfm.UsingAnimationSet(name)` takes a **name string**; passing an element
  raises a deferred "expected string" error.
- `sfm.GetCurrentAnimationSet()` returns `None` until the Animation Set
  Editor has a UI selection — headless tools must not depend on it.
- `sfm.FindDag` / `Move` / `Rotate` / `SelectAll` silently no-op without a
  UI-current animation set. `find_dag` uses an element-tree walk instead.
- `CDmAnimUtils` / `CUtlVectorDag` are unusable from Python: `dmeutils` is a
  different SWIG module and rejects `vs.*` element wrappers (`AddToTail`
  type error).
- `sfm.CreateAnimationSet` / `CreateDag` / `SelectDag` are UI-context APIs.
  They work from a DAG-menu script but return `None` (or crash on
  `SelectDag`) from the bridge's QTimer pump. See [lighting](lighting.md)
  for the data-model substitute.

## Mutation paths

All mutations must be inside `vs.CUndoScopeGuard` — an unguarded attribute
write asserts SFM's undo system (Valve's own requirement in `vsUtils.noUndo()`).

| Path | Durable | Rendered | Safe |
|---|---|---|---|
| Key an existing channel's log (`log.SetKey`) | yes | yes | yes |
| `dag.SetAbsPosition/Orientation` on rig-driven bones | no — rig re-derives it | one frame | yes |
| `dag.SetAbsPosition` on non-rig dags (script roots, lights, props) | yes | yes | yes |
| Control `valuePosition` / `valueOrientation` writes | data only | no | yes |
| Command-layer `Move` / `Rotate` (even in record mode) | no-op headlessly | no | yes |
| Channel creation onto rig-driven attributes | — | — | crashes SFM |

Consequences in the tools:

- `move` / `rotate` write the **existing channel log** at
  `channel.GetCurrentTime()` (the evaluation system's own clock). Direct
  control-value writes update data but never drive the render.
- `set_flex` keys existing logs: 13 single-channel flexes and 24 stereo
  pairs (both `rightvaluechannel` and `leftvaluechannel`). Channel-less
  flexes are data-only writes and do not render.
- Creating a channel onto a rig-driven bone transform asserts the undo
  system even with a guard held (dual-driver conflict). That path is not
  attempted.

## Time, logs, undo

- `DmeTime_t` takes **seconds**, not frames: `(1/fps) * frames`. Prefer
  `channel.GetCurrentTime()`.
- The shot's frame 0 sits at `DmeTime_t(5.0)` in this session (per the
  workshop TweenMachine tools).
- Realtime refresh idiom: `sfmApp.SetHeadTimeInFrames(sfmApp.GetHeadTimeInFrames())`
  after a write forces re-evaluation.
- Bulk-log undo pattern from TweenMachine:
  `vs.g_pDataModel.StartUndo(desc, desc, opId)` … `FinishUndo()`.
- Log API surface: `FindKey(t)`, `FindKeyWithinTolerance(t, tol)`,
  `GetKeyValue(idx)`, `GetKeyTime(idx)`, `GetKeyCount()`,
  `GetLayer(0).values` / `.times` (directly writable),
  `InsertKey(t, value, curveType)`, `InsertKeyAtTime(t, 3)`, `AddBookmark`,
  `vs.mathlib.VectorLerp`, `QuaternionSlerp`.
- `sfmUtils.CreateChannel` produces only `DmeFloatLog`; transform channels
  need manual `DmeVector3Log` / `DmeQuaternionLog` elements.

## Native scene refresh

- `sfmApp.ProcessEvents()`, `MarkDirty()`, `MarkForNotification()`,
  `OnAttributeChanged()`, playhead stepping and viewport camera toggles do
  **not** publish a script-created model to SFM's engine scene.
- The Animation Set Editor tree's column 2 exposes the eye icon as
  `CheckStateRole` with tooltip `Toggle Visibility`. Calling
  `model.setData(index, Qt.Unchecked/Checked, Qt.CheckStateRole)` off/on is
  the native renderer notification and requires no mouse input.
- Tree rows can be nested (lights under `Lights`, cameras under `Cameras`).
  The header view's item model exposes the hierarchy; new rows may appear one
  event-loop turn later, so refresh helpers queue a one-shot retry.

## Crashes

`SetTimelineMode` from the bridge and raw selection-based engine queries
crashed SFM during probing. Full dump analysis and mitigation rules are in
[crash-forensics.md](crash-forensics.md). Credits for the workshop sources
used to derive these idioms are in [`CREDITS.md`](../CREDITS.md).
