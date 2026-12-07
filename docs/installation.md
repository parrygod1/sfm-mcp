# Installation

## Prerequisites

- Source Filmmaker (Steam).
- **Python 3.10 or newer** on the machine. SFM runs Python 2.7 internally;
  the MCP server is a separate Python 3 process.
- The **Autoinit Manager** Workshop addon (KiwifruitDev). SFM MCP uses it to
  start the bridge when SFM launches. Without it, use
  `Scripts > SFM MCP > Config > Run` after each launch.

## Steps

1. Subscribe to **SFM MCP** and **Autoinit Manager** on the Steam Workshop.
2. Restart Source Filmmaker so Steam mounts the addon.
3. Run `Scripts > SFM MCP > Install`.
   - If Python 3.10+ is missing, the dialog explains what to install before
     anything is written.
   - If Autoinit Manager is missing, the dialog offers its Workshop page.
   - The installer creates the per-user environment, writes the settings,
     and copies the client connection snippet to the clipboard.
4. Add the snippet to your MCP client (or point the client at
   `%LOCALAPPDATA%\SFM-MCP\mcp-connection.json`).
5. Restart SFM once more. The bridge starts automatically from then on.

## What gets downloaded

| Source         | Content                                                                                                                              |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| Steam Workshop | The SFM MCP addon: bridge, MCP server, `tools/`, docs, agent files, menu scripts, autoinit entry, `requirements.txt`, `version.json` |
| Steam Workshop | Autoinit Manager (one-time)                                                                                                          |
| PyPI           | `mcp` and its dependencies, into the per-user venv (one-time)                                                                        |

## What gets written where

The game folder stays Steam-owned; the installer writes nothing there.

| Path                                            | Owner     | Content                                    |
| ----------------------------------------------- | --------- | ------------------------------------------ |
| `game\workshop\sfm_mcp\`                        | Steam     | Runtime code, tools, docs, `agent/`        |
| `game\workshop\scripts\sfm\autoinit\sfm_mcp.py` | Steam     | Startup entry executed by Autoinit Manager |
| `game\workshop\scripts\sfm\mainmenu\SFM MCP\`   | Steam     | Install / Repair / Uninstall / Config      |
| `%LOCALAPPDATA%\SFM-MCP\venv\`                  | installer | Python 3 environment                       |
| `%LOCALAPPDATA%\SFM-MCP\bin\launcher.py`        | installer | Stable MCP entry point                     |
| `%LOCALAPPDATA%\SFM-MCP\config.py`              | installer | SFM paths, default session                 |
| `%LOCALAPPDATA%\SFM-MCP\bridge_config.json`     | installer | Port and autoinit flag                     |
| `%LOCALAPPDATA%\SFM-MCP\install.json`           | installer | Installed version and paths                |
| `%LOCALAPPDATA%\SFM-MCP\mcp-connection.json`    | installer | Client snippet                             |
| `%LOCALAPPDATA%\SFM-MCP\logs\`                  | runtime   | Bridge, autorun, usage and install logs    |

The MCP server reads `config.py` at startup and exposes the machine paths
through the `paths()` tool, which works even when SFM is closed:
`sfm_game_dir`, `sfm_exe`, `sessions_dir`, the 20 most recent `.dmx`
sessions, `default_session`, `addon_dir` and `state_dir`. An agent uses it
to build absolute paths for `open_session()` and `launch_sfm()`.

If `SFM_GAME_DIR` is missing, a Workshop install infers the game folder
from its own location (`game\workshop\sfm_mcp` -> `game`). A development
checkout has no such relationship, so set `SFM_GAME_DIR` in the repo
`config.py` (copy `dev/config.example.py`).

## Updates

Steam updates the addon in place. The next SFM launch runs the new bridge,
and the launcher reconciles Python dependencies from the addon's
`requirements.txt` the next time the MCP server starts. No reinstall step is
needed.

## Repair, unsubscribe and uninstall

These are three different things:

- **Unsubscribe (Steam):** removes the addon from the game folder. It does
  **not** touch `%LOCALAPPDATA%\SFM-MCP`, so your settings, venv and
  connection survive.
- **Repair:** checks the addon and local state. If the addon is missing
  (unsubscribed), it reports that and keeps your settings; resubscribe,
  restart SFM, and run Repair. If the addon is present but the venv,
  config or connection was removed, Repair recreates them without touching
  the addon.
- **Uninstall:** The addon and settings stay unless you accept the follow-up
  offer to delete the local settings and venv. Close your IDE or agent that
  is using SFM MCP first: if the MCP server is still running (or the IDE
  relaunches it), the venv cannot be deleted. Uninstall then stops the MCP
  server processes running from the venv, deletes the state folder, and
  retries once.

There is no file to clean up in the game folder after unsubscribing.

## Troubleshooting

| Symptom                        | Check                                                         |
| ------------------------------ | ------------------------------------------------------------- |
| No `Scripts > SFM MCP` menu    | The addon is not mounted: subscribe, restart SFM              |
| Bridge not reachable           | `Scripts > SFM MCP > Config` shows Running/Stopped; click Run |
| Autostart does not happen      | Autoinit Manager missing or disabled in its own UI            |
| Client cannot start the server | Python 3.10+ missing, or the venv was deleted; run Repair     |
| Wrong port                     | Config dialog, then Restart; client snippet needs no port     |

The bridge is **not** an MCP server; see the protocol section in
[AGENTS.md](../AGENTS.md). Do not point an MCP client at the bridge port.
