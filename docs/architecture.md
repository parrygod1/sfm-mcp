# Architecture

```
OpenCode (agent)
  │  MCP stdio (JSON-RPC)
sfm_mcp_server.py        Python 3.10+, official `mcp` SDK
  │  JSON over TCP 127.0.0.1:7250
sfm_bridge.py            Python 2.7, runs INSIDE SFM
  │  direct calls, main thread only (QTimer pump)
sfm / sfmApp / sfmUtils / vs.*   (SFM's embedded API)
```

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
  starts a fresh one in place — no SFM restart. The light helper is loaded
  on demand from `tools/light_spawn.py` and cached; pass `refresh_script=True`
  (bridge-side) to re-read it after editing.

## File map

| File                                | Runs on         | Purpose                                                                 |
| ----------------------------------- | --------------- | ----------------------------------------------------------------------- |
| `sfm_bridge.py`                     | SFM Python 2.7  | In-SFM TCP bridge and tool implementations                              |
| `sfm_mcp_server.py`                 | Python 3.10+    | MCP stdio server, proxies to the bridge                                 |
| `opencode.jsonc`                    | OpenCode        | Per-machine MCP registration (gitignored; see `opencode.jsonc.example`) |
| `config.py`                         | Python 3 + docs | Per-machine paths (gitignored; see `config.example.py`)                 |
| `requirements.txt`                  | Python 3        | `mcp>=2` SDK dependency                                                 |
| `light_spawn.py`                    | SFM Python 2.7  | Source of truth for the light-spawn recipe, loaded by the bridge        |
| `camera_spawn.py`                   | SFM Python 2.7  | Native-structure camera spawning with empty-session bootstrap           |
| `model_spawn.py`                    | SFM Python 2.7  | Generic MDL creation + native model-template cloning                    |
| `native_bootstrap.py`               | SFM Python 2.7  | Native track bootstrap and eye-icon renderer refresh                    |
| `animation_groups.py`               | SFM Python 2.7  | Parse/validate/apply SFM's user-editable animation-group template       |
| `animate.py`                        | SFM Python 2.7  | Generic animation keying helper, loaded by the bridge                   |
| `sfm_startup/bridge_autorun.py`     | SFM Python 2.7  | Install asset: Autoinit Manager entry                                   |
| `sfm_startup/sfm_init_block.py.txt` | SFM Python 2.7  | Install asset: content for the `usermod` bootstrap block                |
| `launch_sfm.cmd`                    | Windows         | Launch SFM with the default session auto-loaded                         |
| `tools/analyze_mdmp.py`             | Python 3        | Windows minidump triage                                                 |

Runtime output is written to `logs/`
