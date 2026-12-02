---
name: sfm-create-models
description: Steps for creating, cloning and removing models (create_model / spawn_model / list_elements / remove_element) — one-shot bootstrap rule, eye-icon refresh, forbidden UI factory calls
---

# SFM Create Models

Full recipe: `docs/models.md` (repo root). Before any change, follow the
**Standard workflow** in `AGENTS.md` (bridge health, pre-change save,
discover-before-mutate, verify, save only when asked).

## Steps

1. **Check the bridge** with one `scene_snapshot()` and confirm the map
   prerequisite through SFM's mounted filesystem if the model needs a map.
2. **Discover first**: `scene_snapshot` / `list_elements(kind="model")` to resolve exact
   names; never guess names in write calls.
3. **Create**: `create_model(name=..., model_path=...)` builds any MDL
   generically (bones, bind pose, root/bone controls, channels clip, MDL
   flex controls, player eye/view target). `group_mode="auto"` validates
   group-template coverage and falls back to an `all` group; `min_coverage`
   tunes the threshold. Player models default to yaw −180; other models
   yaw 0.
4. **Clone instead**: `spawn_model(template=<existing anim set>, name=...)`
   copies wrapper DAG + model/bones + anim set + channels clip and rewires
   controls to the CLIP channels. An optional `model_path`/`fullpath`
   changes the MDL — **only use models with a compatible bone
   hierarchy**. It requires a native `channelTrackGroup`; it never
   hand-builds one.
5. **Empty-session bootstrap:** empty sessions use SFM's native one-shot
   track bootstrap automatically. Never hand-build `channelTrackGroup` or
   shared channel infrastructure from the bridge — a previous attempt
   matched the visible attributes but missed hidden initialization and
   broke selection/evaluation for every anim set in that session.
6. **Verify**: `list_elements(kind="model")`, `list_dags(<anim_set>, filter="rig_",
   limit=30)` for rig controls, and a `get_transform` behavior check.
   Relative MDL paths resolve through SFM's mounted filesystem, not
   hard-coded content folders.
7. **Remove**: `remove_element(kind="model", name=...)` deletes the cloned wrapper,
   animation set and channels clip. `ping` afterwards to confirm SFM is
   alive.

## Hard rules

- Never call `sfm.CreateModel` / `sfm.CreateAnimationSet` — UI-context
  only; they no-op (or crash) from the bridge.
- Spawned/created models refresh through the native Animation Set Editor
  eye-icon role. If the editor row is still queued, `ui_refresh.queued` is
  true and a one-shot Qt timer completes it — do not add manual viewport
  visibility toggles.
- Group-template coverage is validated; low-coverage models fall back to
  one `all` group (do not force `template` mode unless asked).
