---
name: sfm-create-lights
description: Steps for lights (spawn_light / list_elements / remove_element) — selectable-light recipe, shadow budget, eye-icon refresh
---

# SFM Create Lights

Full recipe: `docs/lighting.md` (repo root). Before any change, follow the
**Standard workflow** in `AGENTS.md` (bridge health, pre-change save,
discover-before-mutate, verify, save only when asked). Cameras have their
own skill (`sfm-create-cameras`).

## Steps

1. **Discover**: `list_elements(kind="light")` shows the scene's Lights
   DAG children.
2. **Spawn**: `spawn_light(name=..., color="210,230,255", intensity=260,
   position=..., target=..., casts_shadows=..., uberlight=..., texture=...)`.
   `color` / `position` / `target` are comma-separated strings; an empty
   `position` places the light at `target + (distance, 0, distance*0.5)`
   aimed at `target` (`distance` defaults to 100, `uberlight` to false,
   `texture` to `effects/gobo_radial`).
3. **Verify**: `list_elements(kind="light")`, then move the light and confirm the
   viewport reacts. `move` / `rotate` key the existing channel log so the
   change is durable and renders; value-only writes do not drive the
   render. The spawn result reports `controls` and `operators`; a native
   light set has transform plus the light-setting controls (intensity,
   ambient intensity, FOVs, radius, distances, attenuation, shadows, edges,
   cut-on/off, volumetric, width/height) and RGBA color controls.
   `casts_shadows`, `uberlight` and `texture` are attributes only; the
   native light set does not animate them.
4. **Remove**: `remove_element(kind="light", name=...)` deletes the light and its anim
   set; the deletion refreshes through the native Cameras group eye icon.

## Shadow budget

Keep **shadow-casting lights ≤ 8** — the viewport warns "Too many
shadowed lights (36 > 8)". Prefer `casts_shadows=false` for fill lights;
the multi-light performance study is paused because FPS readings are
noisy past that limit.

## Native refresh (no manual visibility toggling)

Spawned lights refresh through the native Animation Set Editor eye-icon
role (`CheckStateRole` toggle). If the editor row is still queued,
`ui_refresh.queued` is true and a one-shot Qt timer completes it; do not
add manual viewport actions or raw `visible` writes.
