# Agent workflow for SFM MCP

This is the operational guide for agents using this repository. `README.md`
is intentionally short and user-facing; this file explains how to work safely,
which tools to call, and which docs to read before mutating a scene.

## Skills first

The step-by-step procedures from the docs below are encoded as portable
agent skills in `.agents/skills/<skill-id>/SKILL.md` (SKILL.md + frontmatter
format; harness-agnostic). Load the relevant skill by its ID **before**
scene work through your harness's skill mechanism, and follow it exactly:

| Skill                    | Use when                                           |
| ------------------------ | -------------------------------------------------- |
| `sfm-fatal-patterns`     | before any DME mutation or risky scene work        |
| `sfm-material-overrides` | skins, textures, material parameters               |
| `sfm-material-animation` | animatable material controls (cloak-style sliders) |
| `sfm-animation`          | keying transforms / flexes, audits, wrap sampling  |
| `sfm-create-models`      | creating, cloning, removing models                 |
| `sfm-create-lights`      | lights                                             |
| `sfm-create-cameras`     | cameras                                            |
| `sfm-create-rig`         | native rig menu, constraints, custom rig cleanup   |

## Read first

Before doing scene work, read the relevant docs (the skills above encode
their must-follow steps; consult a doc for the full evidence and details).

If the runtime is the Workshop addon there is no repo checkout on disk: use
`docs("agents")`, `docs()` and `docs("skill:<id>")` instead of these relative
links. The same files ship inside the addon.

| Task                               | Read                                                                     |
| ---------------------------------- | ------------------------------------------------------------------------ |
| Any mutation                       | [docs/api-notes.md](docs/api-notes.md)                                   |
| Crashes, forbidden APIs            | [docs/crash-forensics.md](docs/crash-forensics.md)                       |
| Models, rigs, native menu          | [docs/models.md](docs/models.md)                                         |
| Materials, skins, texture override | [docs/materials.md](docs/materials.md)                                   |
| Animation keys and wrap issues     | [docs/animation.md](docs/animation.md)                                   |
| Lights/cameras                     | [docs/lighting.md](docs/lighting.md), [docs/cameras.md](docs/cameras.md) |
| Constraints/lock/IK findings       | [docs/constraints-and-ik.md](docs/constraints-and-ik.md)                 |
| File layout and bridge internals   | [docs/architecture.md](docs/architecture.md)                             |

### Additional docs

This install is Source 2009-era. Use these to check how various source systems work:

- **Console commands** - https://developer.valvesoftware.com/wiki/Console_Command_List
- **Material parameters** - (https://developer.valvesoftware.com/wiki/Category:Material_System)

Keep reusable helpers under `tools/`. Tests must use synthetic files only;
do not copy game assets into the repo.

## Standard workflow

1. **Check the bridge**

   Call `scene_snapshot()` once (it includes ping, session info, animation
   sets, element counts and a short filtered dag list). Confirm
   `ping.has_document` and note the FPS, head time, shot, `session.map` and
   `state_id`. For pose or rig work, call it with `detail="manifest"`: one
   read returns control names and their current local poses, so do not walk
   `list_dags` + `get_transform` per control. Call `ping` alone only when
   checking for a crash, or use `batch_call([...])` to combine several
   reads into one round trip.

   If `has_document` is `false`, no session is open. Ask the user which
   `.dmx` to use, then call `open_session(path)` with an absolute path. Do
   not use `NewDocument`/`LoadMap` to open an existing scene: `NewDocument`
   creates a map-less session and `LoadMap` alone does not attach a map in
   this build. If you do not know the path, or SFM is not running, call
   `paths()` first: it returns `sfm.exe`, the sessions folder and recent
   `.dmx` files without needing the bridge. See
   [docs/sessions.md](docs/sessions.md).

2. **Check prerequisites before spawning**

   A session's map comes from the movie (`session.map`). To load a map, call
   `attach_map("<mapname>")`: it sets the active clip's `mapname`
   (`session -> activeClip -> mapname`) inside an undo scope and runs the
   console command `map <mapname>`. Wait for `session.map` to populate
   before mutating; a first-time load can take tens of seconds. Do not
   write `mapname` with bare `execute_python` (that is the unguarded-DME
   undo assert) and do not use `LoadMap`. See
   [docs/sessions.md](docs/sessions.md).

3. **Save the scene before any changes**

   Save the current session before the new mutations so existing work is
   recoverable. If the change is large, possibly destructive, experimental, or could crash
   SFM, ask the user for approval to create a separate session backup first instead of saving
   in place.

   Do not create a backup without user approval.

4. **Discover before mutating**

   Use `scene_snapshot(filter="head")` or `list_dags(filter="head", limit=20)`
   to resolve exact element names in one short response; use `find_dag` and
   `get_transform` only for the one control you need. Do not guess names in
   write calls. Use `batch_call([...])` when several independent reads are
   needed; it accepts read-only tools only.

5. **Mutate with the dedicated tool**

   Prefer `move`, `rotate`, `set_flex`, `animate`, `animate_batch`, `spawn_*`, etc. over raw
   DME writes. All dedicated mutations use `vs.CUndoScopeGuard`; one call is
   one Ctrl+Z entry.

6. **Verify behavior, not just state**

   For animation writes pass `verify=true` to `animate` / `animate_batch`:
   it samples the logged values at the anchor frames in the same call.
   `audit_anim` is compact by default (counts, alignment, first/last keys);
   use `full=true` only when debugging dense logs. For constraints and locks,
   move the driver and confirm the follower actually follows. Run `ping`
   after changes are completed, or fold it into the next `batch_call`.

7. **Save final results only when asked**

   Do not call `save_session` after the work is done unless the user explicitly
   asks. The pre-change save from step 3 is the only save made by default.

## Protocol

Three layers, and only one of them speaks MCP:

```
MCP client  --MCP JSON-RPC over stdio-->  sfm_mcp_server.py
sfm_mcp_server.py  --line-delimited JSON over TCP-->  sfm_bridge.py (in SFM)
sfm_bridge.py  --direct calls, main thread-->  sfm / sfmApp / vs / PySide
```

- The bridge is **not** an MCP server. Never point an MCP client at the bridge
  port; the bridge does no `initialize` handshake, `tools/list`, or `tools/call`.
  `sfm_mcp_server.py` is the only process that speaks MCP to the client.
- Request: one JSON object per line, `args` optional.

  ```json
  { "tool": "ping", "args": {} }
  ```

- Reply: exactly one line.

  ```json
  {"ok": true, "data": {}}
  {"ok": false, "error": "...", "error_code": "no_document", "traceback": "..."}
  ```

- One connection may carry many requests; the Python 3 server keeps a single
  long-lived socket. Requests run on SFM's main thread; a stall returns
  `ok:false` with "bridge main-thread timeout" after 120 s.
- Unknown tools return immediately with an `available` list of bridge tools.
- Send a JSON object, not an array: a JSON-RPC batch is not supported and can
  block until the timeout.
- Port comes from `%LOCALAPPDATA%\SFM-MCP\bridge_config.json` (dev override:
  `SFM_MCP_STATE_DIR`; default 7250; the `SFM_MCP_PORT` environment variable is
  a diagnostic override). Read it before probing; this machine may use a
  non-default port.
- Raw probe from outside SFM:

  ```powershell
  py -3 -c "import socket,json;s=socket.create_connection(('127.0.0.1',7250));s.sendall((json.dumps({'tool':'ping','args':{}})+'\n').encode());print(s.makefile('r').readline())"
  ```

- No authentication. Any local process that reaches the port can run tools,
  including `execute_python`. It binds loopback only; keep it that way.

## Error recovery

Bridge failures carry an `error_code`; the server formats them as
`ERROR[code]: message`. Match the code, not the text:

| code                  | meaning                   | recovery                                                            |
| --------------------- | ------------------------- | ------------------------------------------------------------------- |
| `no_document`         | no session open           | ask which `.dmx`, then `open_session(path)`                         |
| `not_found`           | bad dag/set/material name | re-read `scene_snapshot(detail="manifest")`; do not guess           |
| `invalid_argument`    | bad parameter             | fix the argument; do not retry unchanged                            |
| `unknown_tool`        | stale tool list           | reconnect the MCP client/server                                     |
| `bridge_timeout`      | main thread blocked       | `ping` once; if it also fails, check the SFM process; do not repeat |
| `bridge_down`         | socket refused/closed     | start SFM or reload the bridge; do not repeat                       |
| `bridge_bad_response` | protocol corruption       | reload the bridge                                                   |

Never repeat an identical call. A retry is valid only after the input or
the environment changed. If two calls in a row fail the same way, stop and
report the blocker instead of probing further. Compare
`scene_snapshot().state_id` to tell whether the scene changed; do not
re-read the whole scene to check.

## Opening a different session

Ask before discarding unsaved work. Verify the switch with `scene_snapshot()` (its `session` field) and `ping`.
Full details are in [Sessions](docs/sessions.md).

## Tool choice map

| Goal                         | Tool                                                                       |
| ---------------------------- | -------------------------------------------------------------------------- | ----- | ------------------------------------------------------------------------------------ |
| One-call overview            | `scene_snapshot`, `batch_call` (read-only ops in one round trip)           |
| Controls + current pose      | `scene_snapshot(detail="manifest")` (names and local poses, one call)      |
| Tool documentation           | `help(topic)`; `docs(topic)` for AGENTS.md, skills and reference docs      |
| Health / version             | `ping`                                                                     |
| SFM install / sessions       | `paths()` (works without SFM or the bridge)                                |
| Session and shot details     | `scene_snapshot()` (`session` field, including `session.map`)              |
| Open a session               | `open_session(path)` (absolute `.dmx`; discards unsaved changes)           |
| Load a map                   | `attach_map(mapname)` (guarded `mapname` + `map`; then wait)               |
| Find animation sets and DAGs | `scene_snapshot()`, `list_dags(filter=..., limit=...)`, `find_dag`         |
| Read current local transform | `get_transform`, or `scene_snapshot(detail="manifest")` for many controls  |
| Key a single pose            | `move`, `rotate`, or `animate(op=..., anchors="frame:...")`                |
| Key over time                | `animate(op="rot"                                                          | "pos" | "value", anchors=...)`, `animate_batch`(add`verify=true` to sample in the same call) |
| Read a logged pose           | `read_pos`, `read_rot`                                                     |
| Check log health             | `audit_anim`                                                               |
| Face flexes                  | `set_flex`, `get_flex`                                                     |
| Bodygroups                   | `bodygroup_ops` (`list`, `set`)                                            |
| Material overrides / skins   | `material_ops` (`list_*`, `set_*`, `clear_overrides`)                      |
| Animatable material params   | `execute_python` + `tools/material_anim.py` (pattern in docs/materials.md) |
| Native rig menu              | `apply_native_rig`, `anim_set_select_status`                               |
| Create / clone models        | `create_model`, `spawn_model`                                              |
| Cameras and lights           | `spawn_camera`, `spawn_light`                                              |
| List or remove elements      | `list_elements(kind=...)`, `remove_element(kind, name)`                    |
| Game commands                | `run_console_command`                                                      |
| Launch SFM                   | `launch_sfm`                                                               |
| Open another running session | `execute_python` + `sfmApp.OpenDocument(filename=...)`                     |
| Last resort only             | `execute_python`                                                           |

If a tool definition changes, reconnect the MCP server so the client rebuilds
its tool list.

## Safety rules

- **Never mutate DME without an undo scope.** A bare `SetValue`,
  `CreateElement`, `AddAttribute` or control write asserts the undo system
  and exits SFM (crashes #3, #10, #12, #14). Use a dedicated tool. If a
  one-off really needs `execute_python`, hold
  `guard = vs.CUndoScopeGuard("sfm-mcp: ...")` for the whole mutation and
  `del guard` in `finally`. This includes the `mapname` write used to load
  a map; prefer `attach_map`.
- Save the scene before making changes. For large, destructive, or
  crash-prone changes, ask for approval to create a session backup first.
  Never overwrite a session the user said to leave unsaved.
  Do not save final results unless explicitly asked.
- Do **not** reapply `baseline`, `replace`, or `restore_bind_defaults` unless
  explicitly asked.
- `log.RemoveKeys(t0, t1)` is forbidden; it killed SFM during a live probe.
- Do not mutate `QItemSelectionModel` directly; `sm.select()` and
  `setCurrentIndex()` crashed SFM.
- Do not call bridge-side `sfm.FindDag()` argument-order probes or
  `DmeTransformControl.GetDag()` experiments; they crashed SFM.
- Name-based `sfm.Move`, `sfm.Rotate`, and `sfm.SelectDag` no-op from the
  bridge without UI context.
- Editor-mode switches such as `SetTimelineMode` are unsafe from the bridge.
- Use sparse rotation keys for long turns; sample around ±180° wrap points.
- `execute_python` is arbitrary code execution inside SFM and is the
  highest-risk tool.
- Before editing direct asset files such as `.mdl`, `.vmt`, `.vtf`, `.pcf`, `.wav`,
  or default SFM `.py` scripts, ask for approval.
- After changing a `.vmt`, always run
  `mat_reloadmaterial <relative material path>` from the bridge console tool.
  Never use `mat_reloadtextures` or `mat_reloadallmaterials` for this.
- Do not not edit global client configs.

## Launch and window handling

On Windows systems, `launch_sfm` may fail with `WinError 740`; use an elevated
`Start-Process ... -Verb RunAs` launch when needed.

## GUI and native menu operations

Mouse-taking tools are annotated as destructive/unsafe; keep the user note
short: approval is needed because the tool takes control of the mouse. Full
HOW/WHY belongs in docs.

For `apply_native_rig`:

- It re-wraps `CQAnimationSetControlTree` as `QTreeView`, uses
  `visualRect()` and `viewport.mapToGlobal()` for exact row coordinates,
  sends real mouse events, and triggers the native QAction from a deferred
  `QMenu` event filter.
- Fixed pixel offsets break when earlier rigs expand rows.
- The native QAction has the correct animation-set context even when
  `sfm.GetCurrentAnimationSet()` returns `None` from the bridge.
- `apply_native_rig` returns scheduling info immediately; verify with
  `list_dags(...)` and `anim_set_select_status`.
- A successful `rig_biped_simple` rig has 23 `rig_` controls and 4
  `ikConstraint` entries.

A minimized SFM window can make the menu action match but not fire. Restore
first, then trigger the mouse tool.

## Constraints, locks, and custom rig scripts

- Native transform lock path: select follower first, Ctrl-click driver,
  right-click, then `DAG Utilities Menu -> lock transform`.
- Shipped constraint scripts live in
  `game/platform/scripts/sfm/dag/multi/`: `constraint_aim.py`,
  `constraint_orient.py`, `constraint_parent.py`, `constraint_point.py`.
- Convention: the **last selected** control is constrained to earlier
  selections.
- `sfm.IKConstraint()` is a 2-bone solver. The experimental spine-IK script
  was removed; see [docs/constraints-and-ik.md](docs/constraints-and-ik.md).
- Complex custom rig scripts must ship with a matching removal script or
  callable cleanup function. Test both on a throwaway model before applying
  them to a real model. Cleanup must remove constraints, handles, transform
  controls, custom groups, and null control-array entries.

## Crash handling

A failed bridge call may still leave SFM dead. This is a stop condition, not
a triage task:

1. Call `ping` once to confirm.
2. Check `Get-Process -Name sfm` once. No process means SFM is gone.
3. Do not replay the failed call and do not rerun the same probe unchanged.
4. Tell the user SFM died and ask before relaunching. A saved session is the
   only rollback point; anything unsaved is lost.

Dump analysis (`tools/analyze_mdmp.py`) is a user/developer option, not part
of the agent workflow. Prevent the next crash with `sfm-fatal-patterns`.

## Installer and runtime notes

- Distribution is the Steam Workshop addon at `game\workshop\sfm_mcp`; Steam
  updates it in place. The repo is the development checkout, not an install
  channel.
- Per-user state (venv, config, connection, logs) lives in
  `%LOCALAPPDATA%\SFM-MCP`. The installer never writes into the game folder.
- Autostart comes from Autoinit Manager running
  `workshop\scripts\sfm\autoinit\sfm_mcp.py`. Do not edit
  `usermod\scripts\sfm\sfm_init.py`; enabling Autoinit Manager is its own
  addon's setup step.
- Unsubscribing removes the addon but keeps `%LOCALAPPDATA%\SFM-MCP`; Repair
  distinguishes a missing addon from missing local state and never deletes
  either one implicitly.
- Spawned models, cameras, and lights must trigger the native Animation Set
  Editor eye-icon refresh. `ui_refresh.queued: true` means a Qt timer will
  complete it.
- Relative MDL paths are resolved through SFM's mounted filesystem, not hard
  coded content folders.
