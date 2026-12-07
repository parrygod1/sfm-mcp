# SFM MCP

A Model Context Protocol server that lets an AI agent interact
with **Source Filmmaker** through a bridge running inside SFM's
Python 2.7. The MCP server itself is a separate Python 3 process.

## Requirements

- Python 3.10
- [**Autoinit Manager**](https://steamcommunity.com/sharedfiles/filedetails/?id=3400621327) for automatic startup.

## Install

SFM MCP is distributed through the Steam Workshop. The addon stays in
`game\workshop\sfm_mcp` so Steam updates reach the running code.

1. Subscribe to [**SFM MCP**](https://steamcommunity.com/sharedfiles/filedetails/?id=3851897296) on the Steam Workshop. Alternatively, download the release from the github repo and drop it in `/usermod`.
2. Restart Source Filmmaker.
3. Run `Scripts > SFM MCP > Install`. It will create a per-user Python environment and the client connection file.
4. Paste the connection snippet into your MCP client.

With Autoinit Manager, the addon starts the bridge
automatically on later launches. Settings and
logs live in `%LOCALAPPDATA%\SFM-MCP`; nothing is written into the game
folder. See [installation](docs/installation.md).

## Basic use

Once connected, ask your agent to:

- read the workflow guide and skills: `docs("agents")`, `docs()`
- open a session: `open_session(path)` (absolute `.dmx` path)
- check SFM state: `scene_snapshot()` (one call, includes session details and the map) or `ping`
- inspect a scene: `list_dags(filter="head", limit=20)`, `find_dag`, or
  `batch_call([...])` to combine several reads
- read full tool docs: `help("animate")` (`help()` lists topics)
- pose or key controls: `move`, `rotate`, `animate(op="rot", anchors="0:0,20,0")`
- spawn scene elements: `create_model`, `spawn_camera`, `spawn_light`

Changes are undo-guarded, so Ctrl+Z in SFM undoes one tool call.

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
- **Model manipulation** - add or remove models, cameras, and lights, and run game
  console commands.
- **Session utilities** - save the session, jump to a frame, refresh the view,
  and launch SFM.
- **Python execution** - run raw Python inside SFM when no dedicated tool fits.
  This is the riskiest option and should be a last resort.

Detailed usage lives in the docs and in [`AGENTS.md`](AGENTS.md). Agents can
load both through the MCP server with `docs("agents")`.

## Known limitations

- When there is no element in the scene and a model needs to be added, the agent will have to bootstrap the scene by spawning a light first.
- Some script executions can cause SFM to crash. The `sfm-fatal-patterns` skill lists the fatal classes and safe alternatives.
- Some functionalities from the animation set editor are not available since they are not exposed in python

## Docs

- [Agent workflow and safety rules](AGENTS.md)
- [Installation](docs/installation.md)
- [Development](docs/development.md)
- [Architecture](docs/architecture.md)
- [SFM API notes](docs/api-notes.md)
- [Animation](docs/animation.md)
- [Models](docs/models.md)
- [Constraints and IK](docs/constraints-and-ik.md)
- [Lighting](docs/lighting.md)
- [Cameras](docs/cameras.md)
- [Sessions](docs/sessions.md)
- [SFM autostart](docs/sfm-autostart.md)
