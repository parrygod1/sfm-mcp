# Installation

SFM MCP has two distribution methods. Both install the same bridge and expose
the same four SFM menu scripts. Installation is MCP-client agnostic:
it generates a standard stdio connection description and never edits global
OpenCode, Claude, Cursor, or other client configuration.

## Repo download

Requirements:

- Python 3.10 or newer
- Source Filmmaker installed through Steam

Run:

```powershell
py -3 -m pip install -r requirements.txt
py -3 install.py
```

On Linux/macOS, use `python3` instead of `py -3`.

The installer detects common Steam library locations. If it cannot find SFM,
it asks for the SourceFilmmaker `game` folder. It then asks where the MCP
runtime files should live:

```text
SFM folder [D:\Games\Steam\steamapps\common\SourceFilmmaker\game]:
MCP files folder [C:\Users\...\AppData\Local\SFM-MCP\repo]:
```

Press Enter to accept a detected/default path or enter another absolute path.

Non-interactive example:

```powershell
py -3 install.py --yes --sfm-dir "D:\Games\Steam\steamapps\common\SourceFilmmaker\game" --mcp-dir "D:\SFM-MCP"
```

To keep the cloned repo itself as the runtime instead of copying it:

```powershell
py -3 install.py --in-place --sfm-dir "<SFM game folder>"
```

The repo installer performs the complete installation immediately. SFM does
not need to be open, and no Script Editor action is required.

### What repo install changes

1. Copies the runtime to `--mcp-dir`, or uses the repo with `--in-place`.
2. Writes `<game>\sfmmcp\sfm_mcp_home.txt`.
3. Adds a marked bridge-start block to
   `<game>\usermod\scripts\sfm\sfm_init.py`.
4. Installs exactly four menu scripts under
   `<game>\workshop\scripts\sfm\mainmenu\SFM MCP\`, which SFM discovers in
   **Scripts > SFM MCP**.
5. Generates/repairs `config.py` in the runtime.
6. Writes `mcp-connection.json` and `mcp-command.txt` under `<game>\sfmmcp`
   and in the runtime root.

Restart SFM after installation if it was already running.

## Steam Workshop

The Workshop package contains:

```text
<addon>/
  scripts/sfm/mainmenu/SFM MCP/{Install,Repair,Uninstall,Config}.py
  sfm_mcp/
    sfm_bridge.py
    sfm_mcp_server.py
    tools/
    sfm_startup/
```

After subscribing and restarting SFM, run:

```text
Scripts > SFM MCP > Install
```

The installer asks for the runtime location. The default is a stable per-user
folder, not the Steam Workshop directory:

- Windows: `%LOCALAPPDATA%\SFM-MCP\workshop`
- macOS: `~/Library/Application Support/SFM-MCP/workshop`
- Linux: `~/.local/share/SFM-MCP/workshop`

The bundle is copied there, the startup hook and local menu scripts are
installed, and the same generic MCP connection files are generated. Rerun
**Install** after a Workshop update to refresh the copied runtime.

## SFM maintenance menu

Every installed setup has exactly these entries:

| Entry | Purpose |
|---|---|
| **Install** | Install or reinstall from the remembered repo/Workshop source |
| **Repair** | Recreate missing marker/startup/menu/config files; refresh Workshop runtime |
| **Uninstall** | Disable the bridge and remove the startup marker |
| **Config** | Show status, edit port, Run/Restart/Stop, toggle autoinit |

Uninstall deliberately keeps the runtime, state, and four menu scripts so
**Repair** remains available. It never modifies an MCP client's configuration.

## Config menu

`Scripts > SFM MCP > Config` reads and writes
`<game>\sfmmcp\bridge_config.json`:

```json
{
  "autoinit": true,
  "port": 7250
}
```

- **Run** starts the bridge if stopped.
- **Restart** stops and starts it, applying a changed port.
- **Stop** closes the listener and pump timer.
- **Autoinit** controls whether the marked `sfm_init.py` block starts the
  bridge on the next SFM launch.
- The Python 3 MCP server reads the port file before each connection, so no
  client restart is required after a port change.
To remove everything, delete the chosen runtime folder and the local
`usermod\scripts\sfm\SFM MCP` folder manually.

## Connecting any MCP client

The installer writes a client-neutral description:

```json
{
  "mcpServers": {
    "sfm": {
      "command": "C:\\Path\\To\\python.exe",
      "args": [
        "C:\\Users\\...\\SFM-MCP\\repo\\sfm_mcp_server.py"
      ]
    }
  }
}
```

Point the MCP client at `mcp-connection.json`, or copy its `sfm` entry into the
client's own configuration. No client-specific installer is required.

## Runtime location

Runtime location can be supplied three ways, in priority order:

1. `--mcp-dir` on the repo installer
2. `SFM_MCP_DIR` environment variable
3. The interactive prompt/default per-user folder

The chosen path is stored in `<game>\sfmmcp\install_state.json`. Repair uses
that path. The runtime folder must be empty or previously installer-owned;
the installer refuses to overwrite an unrelated non-empty directory.

## Revertible installer test

Run:

```powershell
py -3 -m unittest tests.test_install
```

The test:

- Creates a fake SFM folder and temporary runtime under `tests/` using only
  synthetic code/config files—no game or Workshop assets are copied.
- Runs the real repo installer against those temporary paths.
- Verifies marker, startup hook, menu scripts, config, and MCP connection.
- Exercises Workshop copy, Repair, and Uninstall.
- Confirms the current workspace remains the unchanged source.
- Removes all temporary test files in `tearDown`.

It does not launch SFM, touch the real game folder, or save any session.
