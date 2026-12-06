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

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

# Per-machine values live in %LOCALAPPDATA%\SFM-MCP\config.py (Workshop
# install) or config.py next to this file (development checkout).
# Environment variables override.
_HERE = os.path.dirname(os.path.abspath(__file__))


def _state_dir():
    path = os.environ.get("SFM_MCP_STATE_DIR", "")
    if path:
        return path
    base = os.environ.get("LOCALAPPDATA", "")
    if not base:
        base = os.path.expanduser(os.path.join("~", ".local", "share"))
    return os.path.join(base, "SFM-MCP")


def _config_candidates():
    override = os.environ.get("SFM_MCP_CONFIG", "")
    if override:
        yield override
    yield os.path.join(_state_dir(), "config.py")
    yield os.path.join(_HERE, "config.py")


def _load_config():
    """Execute the first config.py found; env vars override.
    Missing values stay None and only the tools that need them complain."""
    cfg = {}
    for path in _config_candidates():
        if not os.path.isfile(path):
            continue
        namespace = {"__file__": path}
        try:
            with open(path, "r", encoding="utf-8") as handle:
                exec(compile(handle.read(), path, "exec"), namespace)
        except Exception:
            continue
        cfg = {k: namespace[k] for k in
               ("MCP_HOME", "SFM_GAME_DIR", "SFM_EXE", "DEFAULT_SESSION")
               if namespace.get(k)}
        break
    for key in ("SFM_GAME_DIR", "SFM_EXE", "SFM_SESSION"):
        v = os.environ.get(key)
        if v:
            cfg[key] = v
    cfg["SFM_SESSION"] = cfg.get("SFM_SESSION") or cfg.get("DEFAULT_SESSION")
    return cfg


def _infer_game_dir():
    """Infer the game folder from a Workshop install.

    Workshop installs live at <game>\\workshop\\sfm_mcp, so the game folder is
    three levels up. This is only a fallback when config.py has no
    SFM_GAME_DIR; the repo checkout cannot be inferred this way.
    """
    candidate = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
    if os.path.isfile(os.path.join(candidate, "sfm.exe")):
        return candidate
    return ""


_CFG = _load_config()
SFM_GAME_DIR = _CFG.get("SFM_GAME_DIR") or _infer_game_dir()
SFM_EXE = _CFG.get("SFM_EXE") or (
    os.path.join(SFM_GAME_DIR, "sfm.exe") if SFM_GAME_DIR else "")
DEFAULT_SESSION = _CFG.get("SFM_SESSION")
_GAME_SOURCE = ("config" if _CFG.get("SFM_GAME_DIR")
                else ("inferred" if SFM_GAME_DIR else "missing"))

BRIDGE_HOST = "127.0.0.1"
BRIDGE_PORT = 7250
CONNECT_TIMEOUT = 5.0
REQUEST_TIMEOUT = 130.0  # > bridge main-thread timeout (120s)


class _BridgeError(RuntimeError):
    """Bridge failure with a recovery code (bridge_down, bridge_timeout...)."""

    def __init__(self, code, message):
        RuntimeError.__init__(self, message)
        self.code = code


def _current_bridge_port():
    """Read the SFM-selected bridge port without restarting this server."""
    override = os.environ.get("SFM_MCP_PORT", "")
    if override:
        try:
            return int(override)
        except ValueError:
            pass
    candidates = [os.path.join(_state_dir(), "bridge_config.json")]
    if SFM_GAME_DIR:
        candidates.append(os.path.join(
            SFM_GAME_DIR, "sfmmcp", "bridge_config.json"))
    for path in candidates:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                return int(json.load(handle).get("port", BRIDGE_PORT))
        except Exception:
            continue
    return BRIDGE_PORT


def _sessions_dir():
    if not SFM_GAME_DIR:
        return ""
    return os.path.join(SFM_GAME_DIR, "usermod", "elements", "sessions")


def _paths_payload():
    """Machine-local paths and recent sessions, readable without SFM."""
    sessions_dir = _sessions_dir()
    sessions = []
    if sessions_dir and os.path.isdir(sessions_dir):
        try:
            names = [name for name in os.listdir(sessions_dir)
                     if name.lower().endswith(".dmx")]
            names.sort(key=lambda name: os.path.getmtime(
                os.path.join(sessions_dir, name)), reverse=True)
            sessions = names[:20]
        except Exception:
            sessions = []
    return {
        "sfm_game_dir": SFM_GAME_DIR or "",
        "sfm_exe": SFM_EXE or "",
        "sfm_exe_exists": bool(SFM_EXE and os.path.isfile(SFM_EXE)),
        "sessions_dir": sessions_dir,
        "sessions": sessions,
        "default_session": DEFAULT_SESSION or "",
        "default_session_exists": bool(
            DEFAULT_SESSION and os.path.isfile(DEFAULT_SESSION)),
        "addon_dir": _HERE,
        "state_dir": _state_dir(),
        "source": _GAME_SOURCE,
    }


def _runtime_version():
    try:
        with open(os.path.join(_HERE, "version.json"), "r",
                  encoding="utf-8") as handle:
            return str(json.load(handle).get("version") or "0.0.0")
    except Exception:
        return "0.0.0"


INSTRUCTIONS = """Source Filmmaker control bridge (38 tools).

Prerequisites: SFM running with a session open and the bridge active
(auto-started by the Workshop addon, or execfile(r"<MCP_HOME>\\sfm_bridge.py")).

If SFM is not running or you do not know the install path, call `paths()`
first: it returns sfm.exe, the sessions folder and recent .dmx files
without needing the bridge. Call `ping` next. If `has_document` is false,
ask the user which .dmx session to open and call `open_session(path)`; do
not use NewDocument to open an existing scene. To load a map, call
`attach_map(mapname)`: it guards the `mapname` DME write and runs the
`map` command. Wait for `session.map` to populate before mutating; a
first-time map load can take tens of seconds. Start with
`scene_snapshot()`; add `detail="manifest"` when you need control names
and current poses in one read (do not walk list_dags + get_transform for a
whole rig).

Errors are prefixed `ERROR[code]:`. `no_document` -> open_session;
`not_found` -> re-read the manifest; `bridge_timeout`/`bridge_down` ->
check SFM once, then report the blocker. Never repeat an unchanged call.
`get_transform` and the manifest are LOCAL space; `session.map` comes from
the movie, not the shot.

Docs: `docs()` lists topics; read a skill only for the task at hand
(`docs("skill:<id>")`). You do not need `docs("agents")` before scene
work. `help(topic)` documents one tool. Safety rules: AGENTS.md.
`apply_native_rig` takes control of the mouse and needs approval.
"""


_LOG_DIR = os.path.join(_state_dir(), "logs")
_BRIDGE_SOCK = None
_SOCK_LOCK = threading.RLock()
_RESULT_CACHE = {}
_CACHE_TTL = 45.0
# Structural reads only. Never cache pose/key data: the UI can change it
# outside this server. Any non-read call clears the cache.
_CACHEABLE = frozenset(("session_info", "list_animation_sets", "list_dags",
                        "find_dag", "list_models", "list_lights",
                        "list_cameras"))


def _log_line(filename, text):
    try:
        if not os.path.isdir(_LOG_DIR):
            os.makedirs(_LOG_DIR)
        with open(os.path.join(_LOG_DIR, filename), "a", encoding="utf-8") as h:
            h.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text))
    except Exception:
        pass


def _log_usage(tool, chars, ok, ms):
    _log_line("usage.log", "tool=%s chars=%d ok=%d ms=%d" %
              (tool, chars, 1 if ok else 0, int(ms)))


def _log_tool_error(tool, msg, traceback_text):
    _log_line("tool_errors.log", "tool=%s error=%s\n%s" %
              (tool, msg, traceback_text))


def _bridge_socket():
    """One long-lived connection; the bridge handler already loops on it."""
    global _BRIDGE_SOCK
    with _SOCK_LOCK:
        if _BRIDGE_SOCK is None:
            try:
                _BRIDGE_SOCK = socket.create_connection(
                    (BRIDGE_HOST, _current_bridge_port()),
                    timeout=CONNECT_TIMEOUT)
                _BRIDGE_SOCK.settimeout(REQUEST_TIMEOUT)
            except Exception:
                _BRIDGE_SOCK = None
                raise _BridgeError(
                    "bridge_down",
                    "SFM bridge not reachable on %s:%d. Call paths() for "
                    "the SFM install and sessions, then start SFM, open a "
                    "session, and run in SFM's Script Editor: "
                    "execfile(r'<MCP_HOME>\\sfm_bridge.py')"
                    % (BRIDGE_HOST, _current_bridge_port()))
        return _BRIDGE_SOCK


def _close_bridge_socket():
    global _BRIDGE_SOCK
    with _SOCK_LOCK:
        sock, _BRIDGE_SOCK = _BRIDGE_SOCK, None
    if sock is not None:
        try:
            sock.close()
        except Exception:
            pass


def _call(tool, **args):
    """Send one request to the in-SFM bridge and return its JSON response."""
    if tool not in _CACHEABLE and tool != "ping":
        _RESULT_CACHE.clear()
    key = (tool, json.dumps(args, sort_keys=True, separators=(",", ":"),
                            default=str))
    cached = _RESULT_CACHE.get(key)
    if cached is not None and time.time() - cached[0] < _CACHE_TTL:
        return cached[1]

    payload = (json.dumps({"tool": tool, "args": args},
                          separators=(",", ":")) + "\n").encode("utf-8")
    line = None
    for attempt in (0, 1):
        # One socket carries one request/response at a time. The whole
        # exchange is serialized (RLock so nested _bridge_socket() and
        # _close_bridge_socket() calls are safe).
        with _SOCK_LOCK:
            try:
                sock = _bridge_socket()
                sock.sendall(payload)
                with sock.makefile("r") as stream:
                    line = stream.readline()
            except socket.timeout:
                # The request may already have run on SFM's main thread.
                # Retrying an unchanged timeout doubles the hang and can
                # duplicate a write, so fail fast with a typed error.
                _close_bridge_socket()
                raise _BridgeError(
                    "bridge_timeout",
                    "SFM bridge did not answer in %ss. Do not repeat the "
                    "same call; check that SFM is responsive, then retry "
                    "once." % int(REQUEST_TIMEOUT))
            except _BridgeError:
                _close_bridge_socket()
                if attempt:
                    raise
                continue
            except Exception as exc:
                _close_bridge_socket()
                if attempt:
                    raise _BridgeError(
                        "bridge_down",
                        "SFM bridge connection failed on %s:%d: %s"
                        % (BRIDGE_HOST, _current_bridge_port(), exc))
                continue
            if not line:
                _close_bridge_socket()
                if attempt:
                    raise _BridgeError(
                        "bridge_down",
                        "bridge closed the connection without a response")
                continue
            break
    try:
        resp = json.loads(line)
    except Exception:
        raise _BridgeError(
            "bridge_bad_response",
            "bridge returned invalid JSON: %r" % line[:200])
    if not resp.get("ok"):
        msg = resp.get("error", "unknown bridge error")
        tb = resp.get("traceback")
        if tb:
            _log_tool_error(tool, msg, tb)
        if os.environ.get("SFM_MCP_DEBUG", ""):
            msg = "%s\n%s" % (msg, tb)
        raise _BridgeError(resp.get("error_code") or "tool_error", msg)
    data = resp.get("data")
    if tool in _CACHEABLE:
        _RESULT_CACHE[key] = (time.time(), data)
    return data


def _call_str(tool, **args):
    """Bridge call -> compact JSON text (or short ERROR text on failure)."""
    started = time.perf_counter()
    ok = True
    try:
        text = json.dumps(_call(tool, **args), separators=(",", ":"))
    except _BridgeError as e:
        text = "ERROR[%s]: %s" % (e.code, e)
        ok = False
    except Exception as e:
        text = "ERROR: %s" % e
        ok = False
    _log_usage(tool, len(text), ok, (time.perf_counter() - started) * 1000)
    return text


mcp = MCPServer("sfm", instructions=INSTRUCTIONS,
                version=_runtime_version())

# Full tool docs live here; the client sees only a one-line description.
# help(topic) returns the original text on demand.
TOOL_HELP = {}

_SHORT = {
    "help": "Full docs for one tool/op; help() lists all topics.",
    "batch_call": "Run several read-only bridge ops in ONE call. ops=JSON list.",
    "scene_snapshot": "Overview: health, session, sets, counts, dags. detail=manifest adds poses.",
    "ping": "Check bridge health and whether a session is open. Call first.",
    "paths": "SFM install, sfm.exe, sessions folder and recent .dmx files. Works without SFM.",
    "attach_map": "Attach a map safely: guarded mapname + `map`; wait for session.map.",
    "list_dags": "List control/dag names; filter/kinds/limit/count_only supported.",
    "find_dag": "Resolve one control/dag by name within an animation set.",
    "select": "Select controls/dags by name (prefer transform controls).",
    "get_selection": "List currently selected dag nodes.",
    "get_transform": "Read a control's LOCAL position/orientation (not world space).",
    "list_elements": "List models/lights/cameras. kind=all|model|light|camera.",
    "move": "Offset a transform control's local position; undoable.",
    "rotate": "Rotate a transform control in degrees; undoable.",
    "run_console_command": "Run a game console command / cvar inside SFM.",
    "set_head_time": "Move the playhead to an absolute frame or time in seconds.",
    "refresh_frame": "Pump SFM events and render one frame.",
    "set_flex": "Set a flex/value control; keyed when a channel exists.",
    "get_flex": "Read a flex/value control, its path and key count.",
    "material_ops": "Inspect/change skins, materials, texture overrides (op=...).",
    "bodygroup_ops": "List or set model bodygroups (op=list|set).",
    "launch_sfm": "Launch SFM with a session; requires user approval first.",
    "spawn_light": "Spawn a selectable light under the Lights DAG.",
    "spawn_camera": "Spawn a native-structure camera; bootstraps empty sessions.",
    "spawn_model": "Clone a UI-created model template into a new model.",
    "create_model": "Create any MDL generically; no template or UI factory calls.",
    "remove_element": "Remove a model, light or camera by kind and name.",
    "apply_native_rig": "Apply SFM's native rig menu. Takes the mouse; needs approval.",
    "anim_set_select_status": "Status of a deferred native Animation Set Editor action.",
    "animate": "Key rot/pos/value. op=rot|pos|value; anchors='frame:v...; ...'.",
    "read_rot": "Read logged orientation at a frame as Euler degrees.",
    "read_pos": "Read logged position at a frame.",
    "audit_anim": "Compact log-health summary; full=True for every key frame.",
    "animate_batch": "Write many animation ops in one call. plan=JSON list of ops.",
    "save_session": "Save the document to a full .dmx path.",
    "docs": "Read AGENTS.md, a skill, or a reference doc; docs() lists topics.",
    "open_session": "Open a .dmx session by absolute path; discards unsaved changes.",
    "execute_python": "Run Python 2.7 inside SFM. Last resort; can crash SFM.",
}


def _tool(*dargs, **dkwargs):
    """Register a tool with a short schema description, keeping full docs."""
    def deco(fn):
        name = fn.__name__
        doc = (fn.__doc__ or "").strip()
        if doc:
            TOOL_HELP[name] = doc
        fn.__doc__ = _SHORT.get(name, doc.split("\n")[0] if doc else name)
        return mcp.tool(*dargs, **dkwargs)(fn)
    return deco


@_tool()
def ping() -> str:
    """Check that the SFM bridge is alive. Returns SFM version and whether a
    document/session is open. Call this first."""
    return _call_str("ping")


@_tool()
def paths() -> str:
    """Return the SFM install, sfm.exe, sessions folder and recent .dmx
    sessions. Works without the bridge (SFM may be closed); use it to build
    absolute paths for open_session() and launch_sfm()."""
    return json.dumps(_paths_payload(), separators=(",", ":"))


@_tool()
def open_session(path: str) -> str:
    """Open a .dmx session by absolute path.

    Discards unsaved in-memory changes: ask the user first. `OpenDocument`
    returns False in this build even when it succeeds, so verify with the
    returned has_document/movie_name/map fields (or scene_snapshot()).
    """
    return _call_str("open_session", path=path)


@_tool()
def attach_map(mapname: str) -> str:
    """Attach a map to the current session safely.

    Sets the active clip's `mapname` inside an undo scope, then runs the
    console command `map <mapname>`. A first-time load can take tens of
    seconds: wait and poll `scene_snapshot().session.map` before mutating.
    Never write `mapname` with bare `execute_python`; an unguarded DME write
    asserts the undo system and kills SFM.
    """
    return _call_str("attach_map", mapname=mapname)


@_tool()
def list_dags(anim_set: str = "", limit: int = 50, filter: str = "",
              kinds: str = "", count_only: bool = False) -> str:
    """List controls/dags in an animation set, with names and types.

    anim_set: optional name (default: first available set). filter: case-
    insensitive name substring. kinds: comma-separated type names or
    'control'/'dag'. count_only: return totals without the entries.
    """
    return _call_str("list_dags", anim_set=anim_set or None, limit=limit,
                     filter=filter, kinds=kinds, count_only=count_only)


@_tool()
def find_dag(name: str, anim_set: str = "") -> str:
    """Look up one control/dag by name within an animation set; returns
    name/type/kind or null."""
    return _call_str("find_dag", name=name, anim_set=anim_set or None)


@_tool()
def select(names: list[str], anim_set: str = "",
           clear_first: bool = True) -> str:
    """Select control/dag elements by name. clear_first replaces the
    selection. Prefer transform controls over raw bone dags (crash-safety,
    see docs/crash-forensics.md)."""
    return _call_str("select", names=names, anim_set=anim_set or None,
                     clear_first=clear_first)


@_tool()
def get_selection() -> str:
    """Return the currently selected dag nodes."""
    return _call_str("get_selection")


@_tool()
def get_transform(name: str, anim_set: str = "") -> str:
    """Read LOCAL position/orientation of a named control/dag from DME
    attribute data (safe path; world-space reads are currently
    unavailable - see docs/crash-forensics.md)."""
    return _call_str("get_transform", name=name, anim_set=anim_set or None)


@_tool()
def move(name: str, x: float, y: float, z: float, anim_set: str = "",
         relative: bool = True) -> str:
    """Move a transform control via an undo-guarded DME write (Ctrl+Z
    works in SFM). relative=True offsets the local valuePosition."""
    return _call_str("move", name=name, x=x, y=y, z=z,
                     anim_set=anim_set or None, relative=relative)


@_tool()
def rotate(name: str, pitch: float, yaw: float, roll: float,
           anim_set: str = "", relative: bool = True) -> str:
    """Rotate a transform control via an undo-guarded DME write
    (degrees; relative composes onto the current quaternion)."""
    return _call_str("rotate", name=name, pitch=pitch, yaw=yaw, roll=roll,
                     anim_set=anim_set or None, relative=relative)


@_tool()
def run_console_command(command: str) -> str:
    """Execute a game console command inside SFM (e.g. cvar changes like
    'r_maxdlights 32')."""
    return _call_str("run_console_command", command=command)


@_tool()
def set_head_time(frames: float | None = None, seconds: float | None = None) -> str:
    """Move the playhead to an absolute time, in shot-relative frames or
    seconds."""
    return _call_str("set_head_time", frames=frames, seconds=seconds)


@_tool()
def refresh_frame() -> str:
    """Pump SFM's event loop and render one frame (forces a UI refresh)."""
    return _call_str("refresh_frame")


@_tool()
def set_flex(name: str, value: float, anim_set: str = "",
             undoable: bool = True) -> str:
    """Set a face flex (or any float value control) to a value (0..1 for
    flexes). Keyed flexes are keyed in their existing channel log
    (durable); channel-less flexes take a guarded direct value write
    that renders immediately (live-proven on the heavy). Ctrl+Z-able."""
    return _call_str("set_flex", name=name, value=value,
                     anim_set=anim_set or None, undoable=undoable)


@_tool()
def get_flex(name: str, anim_set: str = "") -> str:
    """Read a flex/value control: current value, whether it is channel-
    driven, and its key count."""
    return _call_str("get_flex", name=name, anim_set=anim_set or None)


@_tool()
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


@_tool()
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


@_tool()
def launch_sfm(session: str = "") -> str:
    """Launch SFM directly with -sfm_loadsession to auto-load a session
    (default: the configured DEFAULT_SESSION from config.py). Steam must
    be running. Refuses to launch if SFM is already up (the bridge binds
    port 7250 once). The agent must ask the user for approval before
    calling this (standing rule)."""
    if not SFM_EXE or not os.path.isfile(SFM_EXE):
        return ("ERROR: sfm.exe not found. Call paths() for the detected "
                "install; if it is empty, set SFM_GAME_DIR in config.py "
                "(see config.example.py).")
    sess = session or DEFAULT_SESSION
    if not sess:
        return ("ERROR: no session configured. Call paths() to list the "
                "sessions folder, then pass session=<absolute .dmx path>; "
                "or set DEFAULT_SESSION in config.py.")
    if not os.path.isfile(sess):
        return ("ERROR: session file not found: %s. Call paths() to list "
                "available .dmx files." % sess)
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


@_tool()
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


@_tool()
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


@_tool()
def list_elements(kind: str = "all", limit: int = 50) -> str:
    """List scene models, lights and/or cameras. kind=all|model|light|camera."""
    return _call_str("list_elements", kind=kind, limit=limit)


@_tool()
def remove_element(kind: str, name: str) -> str:
    """Remove a model, light or camera (and its animation set) by name.
    kind=model|light|camera."""
    return _call_str("remove_element", kind=kind, name=name)


@_tool()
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


@_tool()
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


@_tool()
def help(topic: str = "") -> str:
    """Full documentation for one tool/op; call with no argument to list."""
    if not topic:
        return json.dumps({"topics": sorted(TOOL_HELP)},
                          separators=(",", ":"))
    text = TOOL_HELP.get(topic)
    if text is None:
        return "ERROR: unknown topic %r; call help() for the topic list" % topic
    return text


_DOC_LIMIT = 40000


def _doc_agents_path():
    for rel in ("agent/AGENTS.md", "AGENTS.md"):
        path = os.path.join(_HERE, *rel.split("/"))
        if os.path.isfile(path):
            return path
    return ""


def _doc_skills_dir():
    for rel in ("agent/skills", ".agents/skills"):
        path = os.path.join(_HERE, *rel.split("/"))
        if os.path.isdir(path):
            return path
    return ""


def _doc_skill_entries():
    base = _doc_skills_dir()
    entries = []
    if not base:
        return entries
    for name in sorted(os.listdir(base)):
        path = os.path.join(base, name, "SKILL.md")
        if not os.path.isfile(path):
            continue
        description = ""
        try:
            with open(path, "r", encoding="utf-8") as handle:
                text = handle.read()
            if text.startswith("---"):
                head = text.split("---", 2)[1]
                for line in head.splitlines():
                    if line.strip().startswith("description:"):
                        description = line.split(":", 1)[1].strip()
        except Exception:
            pass
        entries.append((name, path, description))
    return entries


def _doc_topics():
    topics = ["agents"]
    skills = _doc_skill_entries()
    if skills:
        topics.append("skills")
        topics.extend("skill:" + name for name, _path, _desc in skills)
    docs_dir = os.path.join(_HERE, "docs")
    if os.path.isdir(docs_dir):
        for name in sorted(os.listdir(docs_dir)):
            if name.endswith(".md"):
                topics.append("doc:" + name[:-3])
    return topics


def _read_doc(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
    except Exception as exc:
        return "ERROR: %s" % exc
    if len(text) > _DOC_LIMIT:
        text = text[:_DOC_LIMIT] + "\n\n[truncated at %d chars]" % _DOC_LIMIT
    return text


@_tool()
def docs(topic: str = "") -> str:
    """Read the workflow guide, a skill, or a reference doc.

    Call with no topic to list them. Topics: agents (AGENTS.md), skills
    (JSON summary), skill:<id> (SKILL.md), doc:<name> (docs/<name>.md).
    A bare doc name ("sessions") or skill id ("sfm-animation") also works.
    Load docs("agents") and the skill matching your task before scene work.
    """
    if not topic:
        return json.dumps({"topics": _doc_topics()}, separators=(",", ":"))
    if topic == "agents":
        path = _doc_agents_path()
        if not path:
            return "ERROR: AGENTS.md is not shipped with this runtime"
        return _read_doc(path)
    if topic == "skills":
        return json.dumps(
            [{"id": name, "description": desc}
             for name, _path, desc in _doc_skill_entries()],
            separators=(",", ":"))
    if topic.startswith("skill:"):
        wanted = topic[len("skill:"):]
        for name, path, _desc in _doc_skill_entries():
            if name == wanted:
                return _read_doc(path)
        return "ERROR: unknown skill %r; docs() lists skills" % wanted
    if topic.startswith("doc:"):
        name = topic[len("doc:"):]
        if not re.match(r"^[A-Za-z0-9_-]+$", name):
            return "ERROR: invalid doc name %r" % name
        path = os.path.join(_HERE, "docs", name + ".md")
        if os.path.isfile(path):
            return _read_doc(path)
        return "ERROR: unknown doc %r; docs() lists docs" % name
    if re.match(r"^[A-Za-z0-9_-]+$", topic):
        path = os.path.join(_HERE, "docs", topic + ".md")
        if os.path.isfile(path):
            return _read_doc(path)
        for name, skill_path, _desc in _doc_skill_entries():
            if name == topic:
                return _read_doc(skill_path)
    return "ERROR: unknown topic %r; docs() lists topics" % topic


@_tool()
def batch_call(ops: str, stop_on_error: bool = False) -> str:
    """Run several read-only bridge ops in one call.

    ops: JSON list of {"tool": name, "args": {...}}. Results keep the
    same order and contain tool/ok/data or tool/ok/error. Mutating tools
    are rejected; use dedicated write tools for those.
    """
    return _call_str("batch_call", ops=ops, stop_on_error=stop_on_error)


@_tool()
def scene_snapshot(filter: str = "", limit: int = 20,
                   detail: str = "summary") -> str:
    """One-call overview: health, session, animation sets, element counts,
    and up to `limit` dag names matching `filter` (substring).

    detail="manifest" also returns every control with its current local
    position/orientation (capped at 200), so you can start posing without
    a list_dags + get_transform walk. detail="pose" limits that manifest
    to the current animation set. Results include `state_id` (changes with
    document, head time, map and element counts) and `counts.scope`.
    """
    return _call_str("scene_snapshot", filter=filter, limit=limit,
                     detail=detail)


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


@_tool()
def anim_set_select_status() -> str:
    """Read-only status of a deferred native Animation Set Editor action."""
    return _call_str("anim_set_select_status")


@_tool()
def animate(op: str, name: str, anchors: str, ease: str = "cosine",
            relative: bool = True, sparse: bool = True,
            anim_set: str = "", verify: bool = False) -> str:
    """Key a rotation, position or float/stereo value control.

    op=rot|pos|value. anchors: 'frame:values; ...' where values are
    pitch,yaw,roll (degrees) for rot, dx,dy,dz for pos, and one value for
    value/flexes. One anchor is a single-frame key (replaces key_rot /
    key_pos / key_value). sparse=true writes only Bezier anchors;
    sparse=false is a dense per-frame fallback. ease=cosine|linear|hold;
    relative=true composes onto the existing pose. verify=true samples the
    logged values at the anchor frames in the same call.
    """
    return _call_str("animate", op=op, name=name, anchors=anchors, ease=ease,
                     relative=relative, sparse=sparse,
                     anim_set=anim_set or None, verify=verify)


@_tool()
def read_rot(name: str, frame: int, anim_set: str = "") -> str:
    """Read the logged orientation at a frame as Euler degrees."""
    return _call_str("read_rot", name=name, frame=frame,
                     anim_set=anim_set or None)


@_tool()
def read_pos(name: str, frame: int, anim_set: str = "") -> str:
    """Read the logged position at a frame."""
    return _call_str("read_pos", name=name, frame=frame,
                     anim_set=anim_set or None)


@_tool()
def audit_anim(name: str, anim_set: str = "", max_frames: int = 12,
               full: bool = False) -> str:
    """Compact health report: counts, alignment, first/last keys and a
    capped frame sample. full=True returns every key/bookmark frame."""
    return _call_str("audit_anim", name=name, anim_set=anim_set or None,
                     max_frames=max_frames, full=full)


@_tool()
def animate_batch(plan: str, verify: bool = False) -> str:
    """Write a whole animation plan in ONE call (one keys transaction +
    one bookmarks transaction total).

    plan: JSON list of ops:
      [{"op": "rot"|"pos"|"value", "name": "control",
        "anim_set": "set", "anchors": [[frame, v...], ...],
        "ease": "cosine"|"linear"|"hold", "relative": true,
        "sparse": false}, ...]
    anchors per op: rot/pos = [frame, a, b, c], value = [frame, v].
    """
    return _call_str("animate_batch", plan=plan, verify=verify)


@_tool()
def save_session(path: str) -> str:
    """Save the current document to `path` (full session .dmx path),
    silently. Verify the file mtime afterwards to confirm."""
    return _call_str("save_session", path=path)


@_tool()
def execute_python(code: str, max_chars: int = 8000) -> str:
    """Run Python 2.7 inside SFM. Assign `result` to return its repr.
    Large results are truncated at max_chars and spilled to a log file."""
    return _call_str("execute_python", code=code, max_chars=max_chars)


if __name__ == "__main__":
    mcp.run()  # stdio transport
