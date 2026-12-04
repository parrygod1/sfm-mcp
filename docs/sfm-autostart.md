# SFM autostart and session launch

## Autostart (Workshop)

The bridge is started by KiwifruitDev's **Autoinit Manager** Workshop addon,
which executes every mod's `scripts\sfm\autoinit\*.py` at SFM startup.

SFM MCP ships one entry, inside the addon:

```text
<game>\workshop\scripts\sfm\autoinit\sfm_mcp.py
```

It resolves the runtime and execs `sfm_bridge.py`:

1. `SFM_MCP_HOME` environment variable (development checkout),
2. otherwise `<game>\workshop\sfm_mcp` (the addon),
3. otherwise the legacy `game\sfmmcp\sfm_mcp_home.txt` marker.

It respects `autoinit` in `%LOCALAPPDATA%\SFM-MCP\bridge_config.json`, so
unchecking **Autoinit** in `Scripts > SFM MCP > Config` disables autostart
without uninstalling anything. Autoinit Manager's own UI can also disable
the entry.

SFM MCP never writes to `usermod\scripts\sfm\sfm_init.py`. Enabling
Autoinit Manager itself is that addon's setup step.

## Manual bridge start

In SFM: **Windows > Script Editor**, then:

```python
execfile(r"<SFM_MCP_HOME>\sfm_bridge.py")
```

Re-running hot-reloads the bridge in place.

## Launching with a session

SFM supports official command-line switches:

```
-sfm_loadsession <full path to session .dmx>
-sfm_moviesettings <file>
-sfm_rendersettings <file>
```

Options:

1. **Steam launch options (persistent):** Properties > Set Launch Options:

   ```
   -sfm_loadsession "<path to your session .dmx>"
   ```

2. **`launch_sfm.cmd`** in this repo — double-click to launch with that
   session. Refuses to run if SFM is already up; Steam must be running.

3. **`launch_sfm` MCP tool** — same guarded launch through the toolset.
   The agent asks for approval before calling it.

`launch_sfm` can hit `WinError 740`; an elevated
`Start-Process ... -Verb RunAs` launch works.
