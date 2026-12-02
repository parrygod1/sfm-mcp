---
name: sfm-animation
description: Proven steps for keying transforms and flexes (sparse anchors, separate bookmark transaction, verify by sampling, audit after every write)
---

# SFM Animation Keying

Details and live-proven evidence: `docs/animation.md` (repo root).
Tools: `animate(op="rot"|"pos"|"value", anchors=...)` for both single-frame
and multi-frame keys, `animate_batch` for several controls in one call,
plus `read_pos` / `read_rot` / `audit_anim`. A single-frame key is just one
anchor, e.g. `animate(op="rot", name="bip_head", anchors="12:0,20,0")`.

## Recipe (in order)

1. **Follow the Standard workflow in `AGENTS.md`** (bridge health via
   `scene_snapshot()`, pre-change save, resolve control names via
   `list_dags(filter=..., limit=20)` / `find_dag`; combine reads with
   `batch_call([...])`).
2. **Snapshot before writing** — the tools read base poses for every
   frame before the first write (log compression rewrites logs mid-write).
3. **Key sparse by default**: `sparse=true` writes only anchor keys for
   SFM's Bezier Graph Editor and replaces stale bookmarks. Use
   `sparse=false` only as an explicit dense per-frame fallback after
   sampling proves compression flattened a curve.
4. **Keys and bookmarks are separate data.** The tools already write
   bookmarks in a SECOND undo transaction (keys first). Writing both in
   one transaction produced keys that never showed in the Graph Editor —
   trust the two-transaction order. `ease`: `cosine` (default), `linear`,
   `hold`; `relative=true` composes onto the existing pose.
5. **Verify by sampling, not key counts.** Pass `verify=true` to
   `animate` / `animate_batch` to sample `read_pos` / `read_rot` at
   anchor frames inside the same call. Log compression is nondeterministic
   across sessions — shape is what matters, ignore `keys_after`.
6. **`audit_anim` after a write** when alignment matters. Its compact
   default reports counts, alignment, first/last keys and a capped frame
   sample (always including the last key); use `full=true` only for dense
   debugging. It catches stale bookmarks, unbookmarked keys and last-key
   drift — the problems that made scripted keyframes invisible.
7. **`ping` after changes** (or fold it into the next `batch_call`) and
   save only when asked.

## Caveats to respect

- **Quaternion wrap**: any rotating element (models, lights, bones,
  cameras, transform controls) can flip near ±180° or full turns. Prefer
  sparse keys, split long turns, keep neighbors in the same hemisphere,
  and sample `read_rot` several frames before/after wrap points.
- **Rig-driven controls** (IK arms, spine) get their log re-baked on edit
  and can flatten — warn the user to keep Ctrl+Z ready.
- **Damaged logs are not repairable in place**: after many
  write/undo/compression cycles, delete keyframes (user, Graph Editor)
  and re-key sparse on the clean remainder, or reload the session file.
- Time is `DmeTime_t` in seconds: the shot's frame 0 sits at
  `DmeTime_t(5.0)`; the tools handle this via `animate.py` helpers.

## Forbidden (crash or silent corruption, headlessly)

- `log.RemoveKeys(t0, t1)` — killed SFM.
- `log.GetKeyCurveType()` / `log.IsUsingCurveTypes()` — SFM crash
  (`ifm.dll+0x507901`).
- `log.InsertKey(t, v, 3)` — mismatched values.
- `log.GetKeyValue(int)` — index vs time argument mismatch.
- `log.RemoveBookmark(t, c)` — silent no-op.

## Batch plans

For multi-control moves use `animate_batch` (one keys transaction + one
bookmarks transaction total; bad control names abort cleanly before any
write). Anchor format: `rot/pos` = `[frame, a, b, c]`, `value` =
`[frame, v]`.
