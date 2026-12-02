# Cameras

Native-structure camera tools backed by
[`camera_spawn.py`](../tools/camera_spawn.py) (loaded and cached by the
bridge; `refresh_script=True` bridge-side re-reads it after edits).

## Tools

| Tool | Purpose |
|---|---|
| `spawn_camera` | Create a camera from scratch with native controls/operators/clip |
| `list_elements(kind="camera")` | List scene cameras and which one is active |
| `remove_element(kind="camera", name=...)` | Remove a camera, its anim set and channels clip |

```
spawn_camera(name="my_camera", position="40,-180,100",
             target="0,0,0", fov=30, make_active=true)
list_elements(kind="camera")
remove_element(kind="camera", name="my_camera")
```

`position` / `target` are comma-separated XYZ. The camera is aimed with
yaw + pitch and **roll 0** (no tilted minimal-arc quaternion). FOV range is
10–120°.

## What it creates

- `DmeCamera` under the scene's `Cameras` DAG
- `DmeAnimationSet` with a `camera` element attribute
- Root control group → `all` group with **9 controls**:
  `transform`, `fieldOfView`, `focalDistance`, `aperture`, `toneMapScale`,
  `bloomScale`, `SSAOBias`, `SSAOStrength`, `SSAORadius`
- Transform channels reading `valuePosition` / `valueOrientation` and
  writing the camera transform's `position` / `orientation`
- 8 `DmeExpressionOperator` rescale nodes (`lerp(value, lo, hi)`)
- Per property: a control channel (`control.value → rescale.value`, mode 3)
  and a scaled channel (`rescale.result → camera.property`, mode 1)
- A `DmeChannelsClip` with **18 channels** on the existing native
  `animSetEditorChannels` track, time range −5…65 seconds

Everything is created inside one `vs.CUndoScopeGuard`. No cloning, no raw
visibility writes, no mouse input or DAG-menu dispatch. The native editor
eye-icon role is toggled off/on afterward to refresh the renderer; camera
deletion refreshes through the native Cameras group eye icon.

## Empty sessions

`spawn_camera` uses the shot's native `channelTrackGroup` and
`animSetEditorChannels` track. If they are missing, it queues SFM's native
**Create Animation Set for New Light** action once; the bridge returns from
its pump, lets that action initialize the shared infrastructure, then retries
the camera creation automatically.

Do not hand-create `channelTrackGroup` from the bridge: a previous attempt
matched the visible attributes but missed hidden initialization and broke
selection/evaluation for every anim set in that session. This tool never
does it.

## Raw helper form

```python
execfile(r"<MCP_HOME>\tools\camera_spawn.py")
spawn_camera("my_camera", position=(40, -180, 100), target=(0, 0, 0),
             fov=30, make_active=True)
list_cameras()
remove_camera("my_camera")
```
