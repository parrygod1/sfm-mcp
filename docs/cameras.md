# Cameras

Native-structure camera tools backed by
[`camera_spawn.py`](../tools/camera_spawn.py) (loaded and cached by the
bridge; `refresh_script=True` bridge-side re-reads it after edits).

## Tools

| Tool | Purpose |
|---|---|
| `spawn_camera` | Create a camera from scratch with native controls/operators/clip |
| `remove_camera` | Remove a spawned camera, its anim set and channels clip |
| `list_cameras` | List scene cameras and which one is active |

```
spawn_camera(name="my_camera", position="40,-180,100",
             target="0,0,0", fov=30, make_active=true)
list_cameras()
remove_camera(name="my_camera")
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

Everything is created inside one `vs.CUndoScopeGuard`. No cloning, no
visibility writes, no UI-menu dispatch.

## Empty-session requirement (important)

`spawn_camera` **requires** the shot's native `channelTrackGroup` and
`animSetEditorChannels` track to already exist. SFM's UI-context factory
(`sfm.CreateAnimationSet` / `sfmUtils.CreateModelAnimationSet`) initializes
those plus internal links to the shot's film track and Animation Set
Editor selection context. The bridge cannot call that factory safely.

In a truly empty session, create **any model or camera once through SFM's
UI**, then use `spawn_camera` as much as you like. The tool detects the
missing infrastructure and refuses with that instruction.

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
