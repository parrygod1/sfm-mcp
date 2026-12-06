# Lighting

Lights are spawned by the `spawn_light` MCP tool, backed by
[`light_spawn.py`](../tools/light_spawn.py). That script is the single source of
truth for the recipe; the bridge loads it on demand and caches the module,
so edits take effect without reloading the bridge.

## Usage

```
spawn_light(name="my_light", color="210,230,255", intensity=260,
            position="40,250,290", target="148,344,196",
            casts_shadows=True)
list_elements(kind="light")
remove_element(kind="light", name="my_light")
```

`color`, `position` and `target` are comma-separated strings. An empty
`position` places the light at `target + (distance, 0, distance*0.5)` and
aims it at `target`. `distance` defaults to 100. `uberlight` defaults to
false; `texture` defaults to `effects/gobo_radial`.

Raw helper form inside SFM's Python:

```python
execfile(r"<MCP_HOME>\tools\light_spawn.py")
spawn_light("my_light", color=(255, 0, 0, 255))
remove_light("my_light")
list_lights()
```

## The selectable-light recipe

A bare `DmeProjectedLight` element is **not selectable** in the Animation
Set Editor or viewport. The difference is an animation set, not a
`selectable` DME attribute. `light_spawn.py` does the following, all inside
one `vs.CUndoScopeGuard`:

1. Parent a `DmeProjectedLight` under the scene's existing `Lights` dag.
2. Set intensity, color, shadows, texture and transform attributes.
3. Create a genuinely new `DmeAnimationSet` directly (the UI-context
   `sfm.CreateAnimationSet` is unusable from the bridge).
4. Add an `light` attribute of type `vs.AT_ELEMENT` pointing at the light.
5. Add a `DmeTransformControl` with `DmeVector3Log` / `DmeQuaternionLog`
   channels onto the light transform.
6. Add the native light-setting controls, using the same two-channel +
   `DmeExpressionOperator` rescale design as SFM's own lights:
   `intensity`, `ambientIntensity`, `horizontalFOV`, `verticalFOV`,
   `radius`, `shadowFilterSize`, `minDistance`, `maxDistance`,
   `constantAttenuation`, `linearAttenuation`, `quadraticAttenuation`,
   `shadowDepthBias`, `shadowSlopeScaleDepthBias`, `farZAtten`, `nearEdge`,
   `farEdge`, `cutOn`, `cutOff`, `volumetricIntensity`, `width`,
   `edgeWidth`, `height`, `edgeHeight`.
7. Add RGBA color controls (`color_red` / `color_green` / `color_blue` /
   `color_alpha`) feeding a `DmePackColorOperator` whose output drives the
   light `color` attribute.

`casts_shadows`, `uberlight` and `texture` stay element attributes; the
native light animation set does not animate them. Set them at spawn time.

No raw `visible` writes are performed. After creation the native Animation
Set Editor eye-icon `CheckStateRole` is toggled off/on programmatically; this
is the renderer notification that `ProcessEvents`, `MarkDirty` and playhead
stepping do not provide.

The ranges and control names come from a native light animation set
(`testasdf2.dmx`, converted with `game\bin\dmxconvert.exe`), so the sliders
match SFM's own light set. `spawn_light` returns `controls` and `operators`
counts for verification.

## Caveats

- **Automatic refresh:** the eye-icon toggle leaves the light visible and
  requires no mouse input or manual viewport action. Light deletion refreshes
  through the native Cameras group eye icon.
- **Shadow budget.** The viewport warns "Too many shadowed lights (36 > 8)".
  Keep at most 8 shadow-casting lights in this scene; the multi-light
  performance study is paused because FPS readings are noisy past that.
- `remove_element(kind="light", ...)` deletes both the light and its anim set.
