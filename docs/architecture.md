# Architecture

```
MCP client (agent)
  │  MCP JSON-RPC over stdio
launcher.py                %LOCALAPPDATA%\SFM-MCP\bin
  │  resolves runtime, reconciles deps
sfm_mcp_server.py          Python 3.10+, official `mcp` SDK
  │  line-delimited JSON over TCP 127.0.0.1:7250
sfm_bridge.py              Python 2.7, runs INSIDE SFM
  │  direct calls, main thread only (QTimer pump)
sfm / sfmApp / sfmUtils / vs.*   (SFM's embedded API)
```

The wire contract is documented in the Protocol section of
[AGENTS.md](../AGENTS.md). The bridge is not an MCP server.

## Distribution model

The Workshop addon is the runtime. It is never copied, so Steam updates take
effect on the next SFM launch. Installation writes only per-user state under
`%LOCALAPPDATA%\SFM-MCP`:

```
venv\                 Python 3 environment
bin\launcher.py       stable MCP entry point
config.py             machine paths
bridge_config.json    port / autoinit
install.json          installed version + paths
mcp-connection.json   client snippet
logs\                 bridge, autorun, usage, install logs
```

The game folder contains only Steam-owned files:

```
workshop\sfm_mcp\                         runtime payload
workshop\scripts\sfm\autoinit\sfm_mcp.py  startup entry (Autoinit Manager)
workshop\scripts\sfm\mainmenu\SFM MCP\    menu entries
```

`usermod\scripts\sfm\sfm_init.py` is not modified.

## Key design points

- **Main-thread rule.** Every `sfm`/`vs` call runs on SFM's main thread.
  Socket threads only enqueue requests; a PySide `QTimer` (20 ms) executes
  them on the main thread and returns the result.
- **Defensive by default.** Every tool call is wrapped: a failure returns
  `{"ok": false, "error": ..., "traceback": ...}` instead of killing the
  bridge. Native crashes inside SFM are a separate matter.
- **Server starts even when SFM is down.** Calls then return a clear
  "bridge not reachable" message.
- **Hot-reload.** The bridge keeps its server/timer state on
  `__builtin__`, so re-executing `sfm_bridge.py` stops the old server and
  starts a fresh one in place — no SFM restart. Helper modules are re-read
  on every exec.
- **Stable client path.** The client starts the venv Python with
  `bin/launcher.py`, which resolves the current addon and reconciles
  `requirements.txt`. Addon updates never require editing client config.
- **Docs over MCP.** `docs(topic)` serves `AGENTS.md`, skills and reference
  docs from the runtime, so installation and development share one source.

## File map

| File | Runs on | Purpose |
|---|---|---|
| `sfm_bridge.py` | SFM Python 2.7 | In-SFM TCP bridge and tool implementations |
| `sfm_mcp_server.py` | Python 3.10+ | MCP stdio server, proxies to the bridge |
| `sfm_startup/launcher.py` | Python 3 | Installed to `%LOCALAPPDATA%`; resolves runtime and deps |
| `sfm_startup/autoinit/sfm_mcp.py` | SFM Python 2.7 | Shipped startup entry for Autoinit Manager |
| `sfm_startup/installer_core.py` | Python 2.7 + 3 | Venv/state/connection setup, Repair, Uninstall |
| `sfm_startup/menu/SFM MCP/` | SFM Python 2.7 | Install / Repair / Uninstall / Config dialogs |
| `tools/package_workshop.py` | Python 3 | Builds the publishable `artifacts/` tree |
| `tools/light_spawn.py` | SFM Python 2.7 | Light-spawn recipe, loaded by the bridge |
| `tools/camera_spawn.py` | SFM Python 2.7 | Native-structure camera spawning |
| `tools/model_spawn.py` | SFM Python 2.7 | Generic MDL creation + template cloning |
| `tools/native_bootstrap.py` | SFM Python 2.7 | Native track bootstrap and renderer refresh |
| `tools/animation_groups.py` | SFM Python 2.7 | Animation-group templates |
| `tools/animate.py` | SFM Python 2.7 | Generic animation keying helper |
| `VERSION` | any | Release version source (copied into the artifact's `version.json`) |
| `CHANGELOG.md` | any | Release notes, one section per version |
| `version.json` (generated) | any | Ship version, surfaced by bridge/Config |
| `launch_sfm.cmd` | Windows | Launch SFM with a default session |

`dev/` holds development-only material (crash notes, minidump analyzer) and
is never packaged. Tests under `tests/` use synthetic folders only. Packaging
output is `artifacts/`; runtime output is `%LOCALAPPDATA%\SFM-MCP\logs`.
