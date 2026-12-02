# SFM MCP

A client-agnostic Model Context Protocol server that lets an AI agent inspect
and animate **Source Filmmaker** through a small bridge running inside SFM's
Python 2.7. The MCP server itself is a separate Python 3 process.

No engine binaries are patched. GUI automation is used where SFM has no
script execution equivalent, such as its native Rig menu.

## Quick setup

1. Install runtime files with the cross-platform installer or SFM's
   `Scripts > SFM MCP > Install` menu. See
   [installation](docs/installation.md).
2. Install Python 3.10+ dependencies:

   ```sh
   pip install -r requirements.txt
   ```

3. Start the bridge inside SFM:

   ```python
   execfile(r"<MCP_HOME>\sfm_bridge.py")
   ```

   Startup assets can do this automatically; see
   [autostart](docs/sfm-autostart.md).

4. Register `sfm_mcp_server.py` as a stdio MCP server in your MCP client.
   The included `opencode.jsonc` is an example for OpenCode; the installer
   does not edit client configs.

Per-machine paths belong in `config.py` (copy from `config.example.py`) and,
for the in-SFM bridge, the `SFM_MCP_HOME` user environment variable.

## Basic use

Once connected, ask your agent to:

- check SFM state: `scene_snapshot()` (one call, includes session details) or `ping`
- inspect a scene: `list_dags(filter="head", limit=20)`, `find_dag`, or
  `batch_call([...])` to combine several reads
- read full tool docs: `help("animate")` (`help()` lists topics)
- pose or key controls: `move`, `rotate`, `animate(op="rot", anchors="0:0,20,0")`
- spawn scene elements: `create_model`, `spawn_camera`, `spawn_light`
- apply a native rig: `apply_native_rig`

Tools return JSON. Mutations are undo-guarded, so Ctrl+Z in SFM undoes one
tool call.

## What it can do

- **Scene analysis** - list models, bones, and controls, and read their
  current positions and rotations.
- **Pose and animate** - move or rotate a control now, or key an animation over
  time, then read the values back to check them.
- **Faces** — set and read facial expressions (flexes).
- **Bodygroups** — list and switch model parts such as helmets, weapons, and
  gear.
- **Materials** — list a model's skins and material names, identify which
  skin is which variant, switch skins, and override a texture with another
  asset.
- **Rigging** - apply SFM's own rigs to models through the real Rig menu. This uses a lot of workarounds.
- **Model manipulation** - add or remove models, cameras, and lights, and run game
  console commands.
- **Session utilities** - save the session, jump to a frame, refresh the view,
  and launch SFM.
- **GUI manipulation** - Some features may not work via script or the agent may not be able to figure them out. It's possible for the agent to navigate the GUI via script execution to work around some limitations.
- **Python execution** - run raw Python inside SFM when no dedicated tool fits.
  This is the riskiest option and should be a last resort.

Detailed usage lives in the docs and in [`agents.md`](agents.md).

## Known limitations

- Elements in the Animation Set Editor can't be selected by script. The agent has to use mouse events, though it's instructed to ask for approval first.
- Constraint operations can be finnicky. This is related to the point above, and likely the agent will need mouse approval.
- When there is no element in the scene and a model needs to be added, the agent will have to bootstrap one by spawning a light first.
- Some script executions can cause SFM to crash. There are documented cases for the agent to avoid.

## Docs

- [Agent workflow and safety rules](agents.md)
- [Installation](docs/installation.md)
- [Architecture](docs/architecture.md)
- [SFM API notes](docs/api-notes.md)
- [Animation](docs/animation.md)
- [Models and rigging](docs/models.md)
- [Constraints and IK findings](docs/constraints-and-ik.md)
- [Lighting](docs/lighting.md)
- [Cameras](docs/cameras.md)
- [Screenshots](docs/screenshots.md)
- [Sessions](docs/sessions.md)
- [SFM autostart](docs/sfm-autostart.md)
- [Crash forensics](docs/crash-forensics.md)
- [Token-cost analysis and optimization plan](docs/token-optimization.md)
