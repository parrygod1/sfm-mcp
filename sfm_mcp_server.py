"""
SFM MCP server - v0.1
=====================
A Model Context Protocol server that proxies OpenCode (or any MCP client)
to the JSON-over-TCP bridge running inside Source Filmmaker
(sfm_bridge.py, loaded via SFM's Script Editor).

Requires Python 3.10+ and the official MCP SDK (v2):  pip install "mcp>=2"
Run by OpenCode as a local MCP server (see opencode.jsonc in this folder),
or manually test with:  python sfm_mcp_server.py

The server always starts, even when SFM/the bridge is down. Tool calls then
return a clear "bridge not reachable" message instead of failing silently.
"""

import ctypes
import ctypes.wintypes as wt
import json
import os
import socket
import subprocess
import sys
import time

from PIL import Image, ImageGrab

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

# Machine-specific values come from config.py next to this file
# (see config.example.py). Environment variables override.
_HERE = os.path.dirname(os.path.abspath(__file__))
_PROJ_SHOTS_DIR = os.path.join(_HERE, "shots")


def _load_config():
    """Import config.py if present; env vars override; missing values
    stay None and the tools that need them raise a clear error."""
    cfg = {}
    sys.path.insert(0, _HERE)
    try:
        import config  # noqa
        cfg = {k: getattr(config, k) for k in
               ("MCP_HOME", "SFM_GAME_DIR", "SFM_EXE", "DEFAULT_SESSION")}
    except Exception:
        pass
    for key in ("SFM_GAME_DIR", "SFM_EXE", "SFM_SESSION"):
        v = os.environ.get(key)
        if v:
            cfg[key] = v
    cfg["SFM_SESSION"] = cfg.get("SFM_SESSION") or cfg.get("DEFAULT_SESSION")
    return cfg


_CFG = _load_config()
SFM_EXE = _CFG.get("SFM_EXE")
SFM_GAME_DIR = _CFG.get("SFM_GAME_DIR")
DEFAULT_SESSION = _CFG.get("SFM_SESSION")

BRIDGE_HOST = "127.0.0.1"
BRIDGE_PORT = 7250
CONNECT_TIMEOUT = 5.0
REQUEST_TIMEOUT = 130.0  # > bridge main-thread timeout (120s)


def _current_bridge_port():
    """Read the SFM-selected bridge port without restarting this server."""
    override = os.environ.get("SFM_MCP_PORT", "")
    if override:
        try:
            return int(override)
        except ValueError:
            pass
    game = SFM_GAME_DIR
    if game:
        try:
            path = os.path.join(game, "sfmmcp", "bridge_config.json")
            with open(path, "r", encoding="utf-8") as handle:
                return int(json.load(handle).get("port", BRIDGE_PORT))
        except Exception:
            pass
    return BRIDGE_PORT

INSTRUCTIONS = """\
Source Filmmaker (SFM) control bridge.

Prerequisites: SFM must be running with a session open and the bridge
active. It auto-starts at SFM launch if the startup assets are installed;
otherwise run in SFM's Script Editor:
    execfile(r"<MCP_HOME>\sfm_bridge.py")

Workflow tips:
- Call `ping` first to confirm the bridge is alive.
- Call `list_animation_sets` to discover animation sets (they live per
  shot, not on the movie). Most tools take an optional `anim_set` name
  (default: first available).
- Use `list_dags` to discover control/dag names in an animation set,
  then address them by name.
- `get_transform` returns LOCAL DME attribute values
  (valuePosition/valueOrientation), not world-space.
- `screenshot_window` grabs the visible SFM window via Windows GDI to a PNG.
  The model-side agent cannot view images; the user must check the file.
- `spawn_light` / `remove_light` / `list_lights` manage generic lights under
  the scene's Lights DAG. `spawn_light` creates a selectable light with a
  fresh animation set and refreshes it through the native eye-icon role.
- `spawn_camera` / `remove_camera` / `list_cameras` manage native-structure
  cameras (9 controls, 8 rescale operators, 18-channel clip). `spawn_camera`
  never clones or hand-builds channelTrackGroup; an empty session is
  bootstrapped once with SFM's native new-light action and retried safely.
- `create_model` creates any MDL generically (bones, bind pose, transform
  controls, clip, flex controls, player eye/view target). No per-model
  template and no sfm.CreateModel/CreateAnimationSet calls. Empty sessions
  use the same one-shot native bootstrap. Group-template coverage is
  validated; low-coverage models fall back to one `all` group.
- `spawn_model` / `remove_model` / `list_models` clone a UI-created model
  template (wrapper DAG + model/bones + anim set + clip), then rewire the
  copied controls to the CLIP channels. Optional model_path changes the MDL;
  use only models with compatible bone hierarchies. Never calls
  sfm.CreateModel / sfm.CreateAnimationSet (UI-context-only).
- `run_console_command` executes game console commands (cvars etc.).
- Coordinates are Source engine units; rotations are degrees.
- `move`/`rotate` key an existing channel's log so the change is durable and
  renders; value-only writes do not drive the render. Keep shadow-casting
  lights under 8.
- For animation over time prefer `animate_rot` / `animate_pos` /
  `animate_value` with sparse Bezier anchor keys (the default). Use
  sparse=false only as a dense per-frame fallback when compression ruins a
  curve. Rig-driven controls (IK arms) re-bake their log on edit - have
  Ctrl+Z ready.
- `animate_batch` writes several controls in one call; `audit_anim` checks
  key/bookmark alignment after writes; `save_session(path)` saves
  programmatically. Run audit after every animation write - watch for the
  log's LAST key drifting to a neighbor's value.
- Quaternion wrap/compression can affect any rotating model, light, camera,
  bone or transform control near ±180°. Prefer sparse rotation keys for
  full/long turns and sample read_rot around wrap points.
- Selection-based engine queries can crash SFM (see
  docs/crash-forensics.md); prefer the element-tree tools.
- `apply_native_rig` applies SFM's native Rig menu. It needs approval because
  it takes control of the mouse; verify with `list_dags`.
- Spawned models, cameras and lights refresh through the native Animation
  Set Editor eye-icon role; no manual visibility toggle is needed. If the
  editor row is still queued, ui_refresh.queued is true and a one-shot Qt
  timer completes the same native refresh.
- `Scripts > SFM MCP > Config` shows bridge status, edits the persistent
  port, runs/restarts/stops the bridge, and toggles autoinit.
- `execute_python` runs arbitrary Python 2.7 INSIDE SFM. It is powerful
  and can crash or destabilize SFM - prefer the dedicated tools when
  possible.
"""


def _call(tool, **args):
    """Send one request to the in-SFM bridge and return its JSON response."""
    try:
        s = socket.create_connection((BRIDGE_HOST, _current_bridge_port()),
                                     timeout=CONNECT_TIMEOUT)
    except Exception:
        raise RuntimeError(
            "SFM bridge not reachable on %s:%d. Start SFM, open a session, "
            "then run in SFM's Script Editor: "
            "execfile(r'<MCP_HOME>\\sfm_bridge.py')"
            % (BRIDGE_HOST, _current_bridge_port())
        )
    try:
        s.settimeout(REQUEST_TIMEOUT)
        s.sendall((json.dumps({"tool": tool, "args": args}) + "\n")
                  .encode("utf-8"))
        with s.makefile("r") as f:
            line = f.readline()
    finally:
        s.close()

    if not line:
        raise RuntimeError("bridge closed the connection without a response")
    try:
        resp = json.loads(line)
    except Exception:
        raise RuntimeError("bridge returned invalid JSON: %r" % line[:500])
    if not resp.get("ok"):
        msg = resp.get("error", "unknown bridge error")
        tb = resp.get("traceback")
        raise RuntimeError("%s%s" % (msg, ("\n" + tb) if tb else ""))
    return resp.get("data")


def _call_str(tool, **args):
    """Helper: bridge call -> JSON text (or ERROR text on failure)."""
    try:
        return json.dumps(_call(tool, **args), indent=2)
    except Exception as e:
        return "ERROR: %s" % e


def _find_sfm_window():
    """Locate the SFM main window, minimized or not.

    Returns (hwnd, title, was_minimized) or None."""
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def enum_proc(hwnd, lparam):
        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0 and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            # SFM's main window ends with "Source Filmmaker [Beta]";
            # exclude other apps that merely mention SFM (e.g. the
            # OpenCode window running this project's session).
            if ("Source Filmmaker [Beta]" in buf.value and
                    "OpenCode" not in buf.value):
                found.append((hwnd, buf.value,
                              bool(user32.IsIconic(hwnd))))
        return True

    user32.EnumWindows(enum_proc, 0)
    best = None
    for hwnd, title, iconic in found:
        rect = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        # minimized windows report the -32000 sentinel; area is only
        # used for ranking - validity is re-checked after restore
        area = max(0, rect.right - rect.left) * \
            max(0, rect.bottom - rect.top)
        if best is None or area > best[0]:
            best = (area, hwnd, title, iconic)
    if best is None:
        return None
    return (best[1], best[2], bool(best[3]))


mcp = MCPServer("sfm", instructions=INSTRUCTIONS, version="0.1.0")


@mcp.tool()
def screenshot_window(path: str = "") -> str:
    """Windows-level (GDI) screenshot of the SFM window - captures the
    CURRENT frame on screen. If SFM is minimized it is restored for the
    capture and left restored afterwards; re-minimizing this build can leave
    the viewport on an empty gray map. If it is merely unfocused it is
    brought to front first. In-source captures were removed: Qt grabWidget
    returns stale D3D content, and the engine 'screenshot' command captures
    something else entirely (user-verified). Default saves under
    <MCP_HOME>/shots/."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    user32 = ctypes.windll.user32
    try:
        found = _find_sfm_window()
    except Exception as e:
        return "ERROR: window lookup failed: %s" % e
    if not found:
        return ("ERROR: no 'Source Filmmaker [Beta]' window found "
                "(not even minimized)")
    hwnd, title, was_min = found
    SW_RESTORE = 9
    if was_min:
        try:
            user32.ShowWindow(hwnd, SW_RESTORE)
        except Exception:
            pass
    try:
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass
    if was_min:
        time.sleep(0.8)  # let the restored window repaint a frame
    try:
        rect = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        if rect.right - rect.left < 50 or rect.bottom - rect.top < 50:
            return ("ERROR: window rect invalid after restore - raise "
                    "SFM manually and retry")
        bbox = (max(0, rect.left), max(0, rect.top),
                rect.right, rect.bottom)
        out = path or os.path.join(
            _PROJ_SHOTS_DIR, "window_%d.png" % int(time.time()))
        d = os.path.dirname(out)
        if d and not os.path.isdir(d):
            os.makedirs(d)
        img = ImageGrab.grab(bbox=bbox)
        img.save(out)
    except Exception as e:
        return "ERROR: grab failed: %s" % e
    finally:
        # Intentionally leave SFM restored. This build can return from a
        # minimized state with an empty gray viewport, so auto-minimizing
        # after capture is unsafe.
        pass
    return json.dumps({"path": out, "size": list(img.size),
                       "window": title[:80],
                       "was_minimized": was_min,
                       "left_restored": True}, indent=2)


@mcp.tool()
def ping() -> str:
    """Check that the SFM bridge is alive. Returns SFM version and whether a
    document/session is open. Call this first."""
    return _call_str("ping")


@mcp.tool()
def session_info() -> str:
    """Get session state: fps, head time, current shot, shot list, current
    animation set name, timeline mode."""
    return _call_str("session_info")


@mcp.tool()
def list_animation_sets() -> str:
    """List animation sets across all shots (name, type, shot). Animation
    sets live per-shot in this SFM build - the movie-level array is empty."""
    return _call_str("list_animation_sets")


@mcp.tool()
def list_dags(anim_set: str = "", limit: int = 250) -> str:
    """List controls/dags in an animation set, with names and types.
    anim_set: optional name (default: first available set). Includes flex
    controls, transform controls, and game-model bone dags."""
    return _call_str("list_dags", anim_set=anim_set or None, limit=limit)


@mcp.tool()
def find_dag(name: str, anim_set: str = "") -> str:
    """Look up one control/dag by name within an animation set; returns
    name/type/kind or null."""
    return _call_str("find_dag", name=name, anim_set=anim_set or None)


@mcp.tool()
def select(names: list[str], anim_set: str = "",
           clear_first: bool = True) -> str:
    """Select control/dag elements by name. clear_first replaces the
    selection. Prefer transform controls over raw bone dags (crash-safety,
    see docs/crash-forensics.md)."""
    return _call_str("select", names=names, anim_set=anim_set or None,
                     clear_first=clear_first)


@mcp.tool()
def get_selection() -> str:
    """Return the currently selected dag nodes."""
    return _call_str("get_selection")


@mcp.tool()
def get_transform(name: str, anim_set: str = "") -> str:
    """Read LOCAL position/orientation of a named control/dag from DME
    attribute data (safe path; world-space reads are currently
    unavailable - see docs/crash-forensics.md)."""
    return _call_str("get_transform", name=name, anim_set=anim_set or None)


@mcp.tool()
def move(name: str, x: float, y: float, z: float, anim_set: str = "",
         relative: bool = True, space: str = "",
         ref_object: str = "") -> str:
    """Move a transform control via an undo-guarded DME write (Ctrl+Z
    works in SFM). relative=True offsets the local valuePosition.
    space/ref_object accepted but ignored (the sfm command layer
    silently no-ops headlessly - see CRASH doc)."""
    return _call_str("move", name=name, x=x, y=y, z=z,
                     anim_set=anim_set or None, relative=relative,
                     space=space or None, ref_object=ref_object or None)


@mcp.tool()
def rotate(name: str, pitch: float, yaw: float, roll: float,
           anim_set: str = "", relative: bool = True, space: str = "",
           ref_object: str = "") -> str:
    """Rotate a transform control via an undo-guarded DME write
    (degrees; relative composes onto the current quaternion)."""
    return _call_str("rotate", name=name, pitch=pitch, yaw=yaw, roll=roll,
                     anim_set=anim_set or None, relative=relative,
                     space=space or None, ref_object=ref_object or None)


@mcp.tool()
def run_console_command(command: str) -> str:
    """Execute a game console command inside SFM (e.g. cvar changes like
    'r_maxdlights 32')."""
    return _call_str("run_console_command", command=command)


@mcp.tool()
def set_head_time(frames: float | None = None, seconds: float | None = None) -> str:
    """Move the playhead to an absolute time, in shot-relative frames or
    seconds."""
    return _call_str("set_head_time", frames=frames, seconds=seconds)


@mcp.tool()
def refresh_frame() -> str:
    """Pump SFM's event loop and render one frame (forces a UI refresh)."""
    return _call_str("refresh_frame")


@mcp.tool()
def set_flex(name: str, value: float, anim_set: str = "",
             undoable: bool = True) -> str:
    """Set a face flex (or any float value control) to a value (0..1 for
    flexes). Keyed flexes are keyed in their existing channel log
    (durable); channel-less flexes take a guarded direct value write
    that renders immediately (live-proven on the heavy). Ctrl+Z-able."""
    return _call_str("set_flex", name=name, value=value,
                     anim_set=anim_set or None, undoable=undoable)


@mcp.tool()
def get_flex(name: str, anim_set: str = "") -> str:
    """Read a flex/value control: current value, whether it is channel-
    driven, and its key count."""
    return _call_str("get_flex", name=name, anim_set=anim_set or None)


@mcp.tool()
def material_ops(op: str = "list_skins", anim_set: str = "",
                 model_path: str = "", skin: int | None = None,
                 texture: str = "", material: str = "",
                 params: str = "", key: str = "", value: str = "",
                 undoable: bool = True) -> str:
    """Inspect or change a model's materials, skins, and texture overrides.

    op:
      list_skins      list skin families with their material names (default)
      list_materials  list all material names in the MDL
      get_skin        read the current skin index and its variant
      set_skin        set the skin index (undoable by default)
      list_overrides  read gameModel material overrides
      set_texture     override $basetexture on the current skin's body/head
                      materials, or on `material` / "all"
      set_param       set arbitrary VMT params on `material` / "all" /
                      comma-separated material names
      clear_overrides remove material overrides

    `texture` may be a .vmt/.vtf path or a basetexture name. Read operations
    resolve the model from anim_set; write ops need anim_set so they can
    write the gameModel. model_path is optional for read ops.

    For `set_param`, pass either `params` (JSON object mapping VMT keys to
    string values) or a single `key` + `value` pair.
    """
    return _call_str("material_ops", op=op, anim_set=anim_set or None,
                     model_path=model_path or None, skin=skin,
                     texture=texture or None, material=material or None,
                     params=params or None, key=key or None, value=value or None,
                     undoable=undoable)


@mcp.tool()
def bodygroup_ops(op: str = "list", anim_set: str = "", group: str = "",
                  value: str = "", undoable: bool = True) -> str:
    """Inspect or set a model's bodygroups.

    op:
      list  show bodygroup names, submodels, and current values
      set   set `group` (name or index) to `value`

    `value` accepts an integer, 'blank', or 'default'. For example, setting
    a 'Headwear' group to 'blank' removes the hat/helmet submodel. Writes
    are undoable by default.
    """
    return _call_str("bodygroup_ops", op=op, anim_set=anim_set or None,
                     group=group or None, value=value or None,
                     undoable=undoable)


@mcp.tool()
def launch_sfm(session: str = "") -> str:
    """Launch SFM directly with -sfm_loadsession to auto-load a session
    (default: the configured DEFAULT_SESSION from config.py). Steam must
    be running. Refuses to launch if SFM is already up (the bridge binds
    port 7250 once). The agent must ask the user for approval before
    calling this (standing rule)."""
    if not SFM_EXE or not os.path.isfile(SFM_EXE):
        return ("ERROR: sfm.exe not configured - set SFM_EXE in config.py "
                "(see config.example.py)")
    sess = session or DEFAULT_SESSION
    if not sess:
        return ("ERROR: no session configured - set DEFAULT_SESSION in "
                "config.py (see config.example.py)")
    if not os.path.isfile(sess):
        return "ERROR: session file not found: %s" % sess
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq sfm.exe"],
            capture_output=True, text=True, timeout=10).stdout
    except Exception as e:
        return "ERROR: process check failed: %s" % e
    if "sfm.exe" in out.lower():
        return ("ERROR: SFM is already running - close it first "
                "(the bridge binds port 7250 once).")
    args = [SFM_EXE, "-useqtport", "-tools", "-dev", "-sw",
            "+mat_hdr_level", "3", "+mat_queue_mode", "0", "-insecure",
            "-sfm_loadsession", sess]
    try:
        proc = subprocess.Popen(args, cwd=SFM_GAME_DIR)
    except Exception as e:
        return "ERROR: launch failed: %s" % e
    return json.dumps({
        "launched": True,
        "pid": proc.pid,
        "session": sess,
        "note": "wait for full load, then Windows > Script Editor > "
                "execfile(r'<MCP_HOME>\\sfm_bridge.py') to start the bridge",
    }, indent=2)


@mcp.tool()
def spawn_light(name: str, color: str = "255,0,0,255", position: str = "",
                target: str = "148,344,196", distance: float = 100.0,
                intensity: float = 500.0, casts_shadows: bool = True,
                uberlight: bool = False,
                texture: str = "effects/gobo_radial") -> str:
    """Spawn a selectable light under the scene's Lights DAG.

    color/position/target are comma-separated numbers (RGB[A] and XYZ).
    Empty position uses target + (distance, 0, distance*0.5). Creates a fresh
    anim set with a transform control. Manual visibility toggle still needed
    to refresh SFM's UI.
    """
    return _call_str(
        "spawn_light", name=name, color=color, position=position,
        target=target, distance=distance, intensity=intensity,
        casts_shadows=casts_shadows, uberlight=uberlight, texture=texture)


@mcp.tool()
def remove_light(name: str) -> str:
    """Remove a spawned light and its animation set by name."""
    return _call_str("remove_light", name=name)


@mcp.tool()
def list_lights() -> str:
    """List the children of the scene's Lights DAG."""
    return _call_str("list_lights")


@mcp.tool()
def spawn_camera(name: str, position: str = "40,-180,100",
                 target: str = "0,0,0", fov: float = 30.0,
                 make_active: bool = True) -> str:
    """Spawn a native-structure camera from scratch (no cloning).

    Creates DmeCamera + 9-control anim set + 8 rescale operators + native
    18-channel clip under Cameras. position/target are comma-separated XYZ;
    the camera is aimed level (roll 0). A truly empty session is
    bootstrapped once with SFM's native new-light action, then retried
    automatically. The tool never hand-builds shared track infrastructure.
    """
    return _call_str("spawn_camera", name=name, position=position,
                     target=target, fov=fov, make_active=make_active)


@mcp.tool()
def remove_camera(name: str) -> str:
    """Remove a spawned camera, its animation set and channels clip."""
    return _call_str("remove_camera", name=name)


@mcp.tool()
def list_cameras() -> str:
    """List DmeCamera elements in the scene and the active camera."""
    return _call_str("list_cameras")


@mcp.tool()
def spawn_model(template: str, name: str, offset: str = "0,0,0",
                model_path: str = "", fullpath: str = "") -> str:
    """Clone a UI-created model template into a new native model.

    template is an existing anim-set name (e.g. 'axis_helper1'). Copies the
    wrapper DAG + DmeGameModel/bones + anim set + channels clip, then rewires
    each transform control to the CLIP's channels and the copied transforms.
    offset is comma-separated XYZ added to rootTransform. Optional
    model_path/fullpath change the cloned MDL (use only compatible models).
    Requires native channelTrackGroup; never hand-builds it.
    """
    return _call_str("spawn_model", template=template, name=name,
                     offset=offset, model_path=model_path,
                     fullpath=fullpath)


@mcp.tool()
def create_model(name: str, model_path: str, fullpath: str = "",
                 position: str = "0,0,0", yaw: str = "",
                 group_mode: str = "auto", min_coverage: float = 0.5) -> str:
    """Create any MDL generically - no template and no UI factory calls.

    Builds DmeGameModel + full bone hierarchy + bind pose + root/bone
    controls + channels clip + MDL flex controls + player eye/view target.
    Player models default to yaw -180; other models default to yaw 0.
    group_mode: auto (validate template coverage, fallback to all),
    template (force exact matches + Unknown), or all. Empty sessions use
    SFM's native one-shot track bootstrap; shared infrastructure is never
    hand-built. The native eye-icon role refreshes the renderer afterward.
    """
    return _call_str("create_model", name=name, model_path=model_path,
                     fullpath=fullpath, position=position, yaw=yaw,
                     group_mode=group_mode, min_coverage=min_coverage)


@mcp.tool()
def remove_model(name: str) -> str:
    """Remove a cloned model wrapper, animation set and channels clip."""
    return _call_str("remove_model", name=name)


@mcp.tool()
def list_models() -> str:
    """List DmeGameModel elements in the scene."""
    return _call_str("list_models")


# Requires approval: this tool takes control of the mouse. Details in docs.
@mcp.tool(
    title="Apply a native SFM rig",
    description=(
        "Apply SFM's native Rig menu to an animation set. Requires approval "
        "because it takes control of the mouse."
    ),
    annotations=ToolAnnotations(
        title="Native SFM rig (GUI menu)",
        readOnlyHint=False,
        destructiveHint=True,
        idempotentHint=False,
        openWorldHint=True,
    ),
)
def apply_native_rig(anim_set: str, rig_script: str = "rig_biped_simple",
                     wait_ms: int = 2500) -> str:
    return _call_str("apply_native_rig", anim_set=anim_set,
                     rig_script=rig_script, wait_ms=wait_ms)


@mcp.tool()
def anim_set_select_status() -> str:
    """Read-only status of a deferred native Animation Set Editor action."""
    return _call_str("anim_set_select_status")


@mcp.tool()
def animate_rot(name: str, anchors: str, ease: str = "cosine",
                relative: bool = True, sparse: bool = True,
                anim_set: str = "") -> str:
    """Key a rotation animation on a transform control.

    anchors: "frame:pitch,yaw,roll; ..." in degrees, e.g.
    "0:0,0,0; 12:0,20,0; 24:0,-20,0; 60:0,0,0". Default writes only
    anchor keys for SFM's Bezier Graph Editor. sparse=False is an explicit
    dense per-frame fallback when a curve is demonstrably flattened.
    ease: cosine|linear|hold. relative composes onto the existing pose.
    """
    return _call_str("animate_rot", name=name, anchors=anchors, ease=ease,
                     relative=relative, sparse=sparse,
                     anim_set=anim_set or None)


@mcp.tool()
def animate_pos(name: str, anchors: str, ease: str = "cosine",
                relative: bool = True, sparse: bool = True,
                anim_set: str = "") -> str:
    """Key a position animation on a transform control.

    anchors: "frame:dx,dy,dz; ..." e.g. "0:0,0,0; 30:0,0,30; 60:0,0,0".
    Default writes only anchor keys for SFM's Bezier Graph Editor.
    sparse=False is an explicit dense per-frame fallback.
    ease: cosine|linear|hold.
    """
    return _call_str("animate_pos", name=name, anchors=anchors, ease=ease,
                     relative=relative, sparse=sparse,
                     anim_set=anim_set or None)


@mcp.tool()
def animate_value(name: str, anchors: str, ease: str = "cosine",
                  sparse: bool = True, anim_set: str = "") -> str:
    """Key a float/stereo value control (flexes) over time.

    anchors: "frame:value; ..." e.g. "0:0; 12:1; 24:0". Stereo controls
    key both right and left channels. Default writes only Bezier anchors;
    sparse=False is an explicit dense per-frame fallback.
    """
    return _call_str("animate_value", name=name, anchors=anchors,
                     ease=ease, sparse=sparse, anim_set=anim_set or None)


@mcp.tool()
def key_rot(name: str, frame: int, pitch: float = 0.0, yaw: float = 0.0,
            roll: float = 0.0, relative: bool = True,
            anim_set: str = "") -> str:
    """Single-frame rotation key on a transform control (degrees)."""
    return _call_str("key_rot", name=name, frame=frame, pitch=pitch,
                     yaw=yaw, roll=roll, relative=relative,
                     anim_set=anim_set or None)


@mcp.tool()
def key_pos(name: str, frame: int, dx: float = 0.0, dy: float = 0.0,
            dz: float = 0.0, relative: bool = True,
            anim_set: str = "") -> str:
    """Single-frame position key on a transform control."""
    return _call_str("key_pos", name=name, frame=frame, dx=dx, dy=dy,
                     dz=dz, relative=relative, anim_set=anim_set or None)


@mcp.tool()
def key_value(name: str, frame: int, value: float,
              anim_set: str = "") -> str:
    """Single-frame value/flex key (stereo aware)."""
    return _call_str("key_value", name=name, frame=frame, value=value,
                     anim_set=anim_set or None)


@mcp.tool()
def read_rot(name: str, frame: int, anim_set: str = "") -> str:
    """Read the logged orientation at a frame as Euler degrees."""
    return _call_str("read_rot", name=name, frame=frame,
                     anim_set=anim_set or None)


@mcp.tool()
def read_pos(name: str, frame: int, anim_set: str = "") -> str:
    """Read the logged position at a frame."""
    return _call_str("read_pos", name=name, frame=frame,
                     anim_set=anim_set or None)


@mcp.tool()
def audit_anim(name: str, anim_set: str = "") -> str:
    """Health report for a control's logs: keys, bookmarks, alignment.

    Returns per-log key/bookmark frames plus stale_bookmarks and
    unbookmarked_keys - alignment problems are what make scripted
    keyframes invisible in the Graph Editor.
    """
    return _call_str("audit_anim", name=name, anim_set=anim_set or None)


@mcp.tool()
def animate_batch(plan: str) -> str:
    """Write a whole animation plan in ONE call (one keys transaction +
    one bookmarks transaction total).

    plan: JSON list of ops:
      [{"op": "rot"|"pos"|"value", "name": "control",
        "anim_set": "set", "anchors": [[frame, v...], ...],
        "ease": "cosine"|"linear"|"hold", "relative": true,
        "sparse": false}, ...]
    anchors per op: rot/pos = [frame, a, b, c], value = [frame, v].
    """
    return _call_str("animate_batch", plan=plan)


@mcp.tool()
def save_session(path: str) -> str:
    """Save the current document to `path` (full session .dmx path),
    silently. Verify the file mtime afterwards to confirm."""
    return _call_str("save_session", path=path)


@mcp.tool()
def execute_python(code: str) -> str:
    """Run arbitrary Python 2.7 code inside SFM (full access to sfm, sfmApp,
    vs, PySide). Assign to `result` to return its repr. print() goes to SFM's
    Script Editor console. Powerful - can destabilize SFM; prefer dedicated
    tools where possible."""
    return _call_str("execute_python", code=code)


if __name__ == "__main__":
    mcp.run()  # stdio transport
