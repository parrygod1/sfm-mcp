# SFM MCP

A Model Context Protocol (MCP) server that lets OpenCode (or any MCP client)
drive **Source Filmmaker** through its embedded Python API: inspect scenes,
pose controls, key flexes, spawn lights, run console commands, and capture
the on-screen viewport.

The server runs as a separate Python 3 process; a small bridge script runs
inside SFM's own Python 2.7. No engine binaries are modified.

## Install

For the one-shot cross-platform installer and the Workshop flow, see
[`docs/installation.md`](docs/installation.md). The manual setup remains
available below.

### 0. Machine configuration (once per machine)

Everything else in the repo is machine-agnostic; per-machine values live
in two places:

1. **`config.py`** — copy `config.example.py` and fill in: the repo folder
   (`MCP_HOME`), the SFM install (`SFM_GAME_DIR`, `SFM_EXE`) and the
   default session (`DEFAULT_SESSION`). `config.py` is gitignored.
2. **`SFM_MCP_HOME` environment variable** (user-level) — how the in-SFM
   bridge finds the repo, since `__file__` is unavailable under
   `execfile` in Python 2:

   ```powershell
   [Environment]::SetEnvironmentVariable('SFM_MCP_HOME', '<MCP_HOME>', 'User')
   ```

   Fallback if you skip it: the autorun asset writes a marker file
   (`game\sfmmcp\sfm_mcp_home.txt`) from the path configured inside it.

Optionally also set `SFM_GAME_DIR` and `SFM_SESSION` env vars for
`launch_sfm.cmd` (it has editable fallback lines instead).

### 1. Python 3 (server process)

Requires Python 3.10+ on PATH:

```sh
pip install -r requirements.txt
```

### 2. SFM (bridge)

The bridge can be started manually from SFM's Script Editor:

```python
execfile(r"<MCP_HOME>\sfm_bridge.py")
```

Re-running that line hot-reloads the bridge without restarting SFM.

For automatic startup at SFM launch, install the two small startup assets
from [`sfm_startup/`](sfm_startup/) — see
[docs/sfm-autostart.md](docs/sfm-autostart.md) for the exact files, the
`usermod\scripts\sfm\sfm_init.py` block, and uninstall steps.

### 3. OpenCode

`opencode.jsonc` in this folder registers the server for any OpenCode session
whose project root is this directory. Check with `/mcps`: the `sfm` server
shows **connected** as soon as the Python 3 process starts — SFM only needs
to be running when a tool is actually called.

To register globally instead:

```sh
opencode mcp add sfm -- python <MCP_HOME>/sfm_mcp_server.py
```

If a tool definition changes, reconnect the MCP server (`/mcps`); the tool
list is built when the server process imports the module.

## Capabilities

| Tool | What it does |
|---|---|
| `ping` | Bridge health, SFM version, document state |
| `session_info` | FPS, head time, timeline mode, shots |
| `list_animation_sets` | Animation sets per shot |
| `list_dags` / `find_dag` | Element-tree walk and name lookup |
| `select` / `get_selection` | Select and inspect transform controls |
| `get_transform` | Read local position/orientation attributes |
| `move` / `rotate` | Key existing transform channels (undo-guarded) |
| `set_flex` / `get_flex` | Key single and stereo face flex channels |
| `animate_rot` / `animate_pos` / `animate_value` | Key eased animations over frame ranges |
| `animate_batch` | Write a whole multi-control animation plan in one call |
| `audit_anim` | Key/bookmark health report for a control |
| `save_session` | Save the document programmatically |
| `key_rot` / `key_pos` / `key_value` | Single-frame animation keys |
| `read_rot` / `read_pos` | Read logged pose at a frame |
| `set_head_time` / `refresh_frame` | Playhead and event pump |
| `run_console_command` | Any game command / cvar |
| `spawn_light` / `remove_light` / `list_lights` | Selectable lights under the scene's `Lights` DAG |
| `spawn_camera` / `remove_camera` / `list_cameras` | Native-structure cameras with 9 controls and a channels clip |
| `create_model` | Create any MDL from scratch with bones, bind pose, flexes and validated groups |
| `spawn_model` / `remove_model` / `list_models` | Clone UI-created model templates with native bones/controls/clips |
| `apply_native_rig` | Select by exact row geometry and trigger SFM's native Rig menu (approval required) |
| `screenshot_window` | Windows GDI capture of the SFM window |
| `launch_sfm` | Launch SFM with a session auto-loaded (asks approval first) |
| `execute_python` | Arbitrary Python 2.7 inside SFM (escape hatch) |

See [docs/lighting.md](docs/lighting.md) for light usage,
[docs/cameras.md](docs/cameras.md) for camera spawning,
[docs/models.md](docs/models.md) for model spawning,
[docs/animation.md](docs/animation.md) for animation keying, and
[docs/api-notes.md](docs/api-notes.md) for the verified mutation paths.
`tools/analyze_mdmp.py` triages SF crash dumps.

## General caveats

- **Save before experiments.** Native SFM crashes still take down the
  process even though a failing bridge call is caught.
- **All mutations are undo-guarded** (`vs.CUndoScopeGuard`); one tool call
  is one Ctrl+Z entry. Unguarded DME writes assert SFM's undo system.
- **Native rigs need approval.** `apply_native_rig` takes control of the mouse
  to use SFM's own Rig menu. It is marked destructive; details are in
  [docs/models.md](docs/models.md).
- **Native refresh for spawned elements.** Models, cameras and lights toggle
  their Animation Set Editor eye-icon role off/on programmatically after
  creation, so the viewport notices them without a manual click or mouse.
  `ui_refresh.queued: true` means the editor row appeared asynchronously and
  a one-shot Qt timer will finish the same native refresh.
- **Quaternion rotations need wrap checks.** Any rotating model, light,
  camera, bone, or transform control can flip when crossing ±180° because
  equivalent quaternions may be compressed into opposite hemispheres. Use
  sparse rotation keys for long/full turns and sample frames around wrap
  points; see [animation](docs/animation.md).
- **Headless command layer is limited.** Name-based `sfm.Move` / `Rotate` /
  `SelectDag` no-op without a UI context; editor-mode switches such as
  `SetTimelineMode` are unsafe from the bridge.
- **Screenshots are Windows-level GDI only.** The SFM window must be visible
  on screen; in-source captures return stale D3D content.
- **Localhost only** (`127.0.0.1:7250`); no remote access. `execute_python`
  is full arbitrary code execution — treat it as the highest-risk tool.

## Docs

- [Architecture and file map](docs/architecture.md)
- [SFM API notes and mutation paths](docs/api-notes.md)
- [Lighting](docs/lighting.md)
- [Cameras](docs/cameras.md)
- [Models](docs/models.md)
- [SFM autostart and session launch](docs/sfm-autostart.md)
- [Screenshots](docs/screenshots.md)
- [Crash forensics](docs/crash-forensics.md)
