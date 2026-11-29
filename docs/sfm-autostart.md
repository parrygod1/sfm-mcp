# SFM autostart and session launch

## Manual bridge start

In SFM: **Windows > Script Editor**, then:

```python
execfile(r"D:\Work\programming\sfm-mcp\sfm_bridge.py")
```

Re-running this line hot-reloads the bridge in place.

## Automatic bridge start (install once)

The bridge is launched by KiwifruitDev's Autoinit Manager, which is
bootstrapped from SFM's native `usermod\scripts\sfm\sfm_init.py` startup
hook. It executes every mod's `scripts\sfm\autoinit\*.py` at startup.

1. Copy [`sfm_startup/bridge_autorun.py`](../sfm_startup/bridge_autorun.py)
   to:

   ```
   D:\Games\Steam\steamapps\common\SourceFilmmaker\game\sfmmcp\scripts\sfm\autoinit\bridge_autorun.py
   ```

   Adjust the `BRIDGE` and `LOG` paths at the top if this repo is not at
   `D:\Work\programming\sfm-mcp`.

2. Append the contents of
   [`sfm_startup/sfm_init_block.py.txt`](../sfm_startup/sfm_init_block.py.txt)
   to:

   ```
   D:\Games\Steam\steamapps\common\SourceFilmmaker\game\usermod\scripts\sfm\sfm_init.py
   ```

   This bootstraps `workshop\scripts\sfm\sfm_init_local.py` (the Autoinit
   Manager) — a pre-existing workshop script, not something this repo
   installs.

After a restart, the session loads and the bridge starts automatically;
no pasting is needed. Startup progress is logged to `logs/autorun.log`
and `logs/bridge.log`.

**Uninstall:** delete `bridge_autorun.py` from the SFM game dir and remove
the appended block from `sfm_init.py`.

> The earlier `.pth`-based autorun hook was retired (`sfm_mcp.pth` removed).
> Do not use it — it required the Script Editor to be opened once before the
> bridge would fire.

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
   -sfm_loadsession "d:\work\sfm-blender\mtt_heavy_test.dmx"
   ```

2. **`launch_sfm.cmd`** in this repo — double-click to launch with that
   session. Refuses to run if SFM is already up; Steam must be running.

3. **`launch_sfm` MCP tool** — same guarded launch through the toolset.
   The agent asks for approval before calling it.
