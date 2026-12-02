---
name: sfm-create-cameras
description: Steps for cameras (spawn_camera / list_elements / remove_element) — native 18-channel structure, empty-session bootstrap rule, eye-icon refresh
---

# SFM Create Cameras

Full recipe: `docs/cameras.md` (repo root). Before any change, follow the
**Standard workflow** in `AGENTS.md` (bridge health, pre-change save,
discover-before-mutate, verify, save only when asked).

## Steps

1. **Discover**: `list_elements(kind="camera")` shows the scene's DmeCamera
   elements and which camera is active.
2. **Spawn**: `spawn_camera(name=..., position=..., target=..., fov=30,
   make_active=true)`. `position` / `target` are comma-separated XYZ; the
   camera aims level (roll 0 — no tilted minimal-arc quaternion); FOV
   range is 10–120.
3. **What it creates** (native structure, no cloning, no raw visibility
   writes, no mouse input or DAG-menu dispatch):
   - `DmeCamera` under the scene's `Cameras` DAG
   - `DmeAnimationSet` with a `camera` element attribute
   - Root control group → `all` group with **9 controls**: `transform`,
     `fieldOfView`, `focalDistance`, `aperture`, `toneMapScale`,
     `bloomScale`, `SSAOBias`, `SSAOStrength`, `SSAORadius`
   - Transform channels reading `valuePosition` / `valueOrientation` and
     writing the camera transform's `position` / `orientation`
   - 8 `DmeExpressionOperator` rescale nodes (`lerp(value, lo, hi)`); per
     property a control channel (`control.value → rescale.value`, mode 3)
     and a scaled channel (`rescale.result → camera.property`, mode 1)
   - A `DmeChannelsClip` with **18 channels** on the existing native
     `animSetEditorChannels` track, time range −5…65 seconds
4. **Verify**: `list_elements(kind="camera")`, plus `get_transform` / `read_pos` /
   `read_rot` on the `transform` control and `ping`.
5. **Remove**: `remove_element(kind="camera", name=...)` deletes the camera, its anim set
   and channels clip; deletion refreshes through the native Cameras group
   eye icon.

## Empty-session rule (do not deviate)

`spawn_camera` uses the shot's native `channelTrackGroup` and
`animSetEditorChannels` track. If they are missing, it queues SFM's native
**Create Animation Set for New Light** action once, returns from the pump,
lets that action initialize the shared infrastructure, then retries
automatically.

NEVER hand-create `channelTrackGroup` from the bridge: a previous attempt
matched the visible attributes but missed hidden initialization and broke
selection/evaluation for every anim set in that session.

## Native refresh

Spawned cameras refresh through the native Animation Set Editor eye-icon
role (`CheckStateRole` toggle). If the editor row is still queued,
`ui_refresh.queued` is true and a one-shot Qt timer completes it; do not
add manual viewport visibility actions.
