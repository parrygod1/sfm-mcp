# -*- coding: utf-8 -*-
"""
SFM MCP bridge - v0.1
====================
Runs INSIDE Source Filmmaker's embedded Python 2.7 and exposes a tiny
JSON-over-TCP tool API on 127.0.0.1 that the MCP server (sfm_mcp_server.py,
a separate Python 3 process) proxies to OpenCode.

Nothing is written into the SFM install. Load it from the Script Editor:

    execfile(r"<MCP_HOME>\sfm_bridge.py")

Design notes
------------
* All sfm/vs calls MUST happen on the main thread. Socket handling runs in
  background threads; a PySide QTimer pumps a work queue on the main thread.
* Every call is wrapped: a failing tool returns {"ok": false, ...} instead of
  killing the bridge.
* Python 2.7 only. No f-strings, no Py3 syntax.

Verified API references (against this SFM install's own wrappers):
  - sfm.FindDag / Move / Rotate / SelectDag / SelectAll / PushSelection /
    PopSelection / FirstSelectedDag / NextSelectedDag / ClearSelection
    (usages confirmed in game/sdktools/python/global/lib/site-packages/sfm/sfmUtils.py)
  - sfmApp.* per Pte Jack's SFM Python Reference Guide (help() dump)
  - vs.dmeutils: CDmAnimUtils.GetDagPosition/GetDagRotation(dagList, space),
    CUtlVectorDag.AddToTail(dag), TS_WORLD_SPACE / TS_LOCAL_SPACE
  - vs.datamodel.CDmElement: GetName(), GetTypeString()
  - vs.mathlib: Vector/QAngle expose .x/.y/.z
"""

from __future__ import print_function

import hashlib
import json
import math
import os
import Queue
import socket
import SocketServer
import sys
import threading
import time
import traceback

import __builtin__

import sfm
import sfmApp

from PySide import QtCore, QtGui

try:
    import sfmUtils
except Exception:
    sfmUtils = None

try:
    import vs
    from vs import dmeutils
    from vs.dmeutils import CDmAnimUtils, CUtlVectorDag, TS_WORLD_SPACE, TS_LOCAL_SPACE
except Exception:
    vs = None
    dmeutils = None
    CDmAnimUtils = None
    CUtlVectorDag = None
    TS_WORLD_SPACE = None
    TS_LOCAL_SPACE = None

try:
    from vs.mathlib import Vector, QAngle, Quaternion, AngleQuaternion
    from vs import DmeTime_t
except Exception:
    Vector = None
    QAngle = None
    Quaternion = None
    AngleQuaternion = None

    class DmeTime_t(object):  # placeholder; tools raise if unavailable
        def __init__(self, *args):
            raise RuntimeError("vs DmeTime_t unavailable")

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
HOST = "127.0.0.1"
PORT = 7250
POLL_MS = 20            # QTimer interval that pumps the work queue
REQUEST_TIMEOUT = 120.0  # seconds a socket thread waits for the main thread


class ToolError(Exception):
    """Tool failure carrying a machine-readable error code.

    Codes let the agent pick a recovery instead of guessing: no_document,
    not_found, invalid_argument, tool_error. See AGENTS.md.
    """

    def __init__(self, code, message, data=None):
        Exception.__init__(self, message)
        self.code = code
        self.data = data


def _state_dir():
    """Per-user state folder (never the Steam-managed addon folder)."""
    path = os.environ.get("SFM_MCP_STATE_DIR", "")
    if path:
        return path
    base = os.environ.get("LOCALAPPDATA", "")
    if not base:
        base = os.path.expanduser(os.path.join("~", ".local", "share"))
    return os.path.join(base, "SFM-MCP")


def _bridge_config_path():
    path = os.path.join(_state_dir(), "bridge_config.json")
    legacy = os.path.join(os.getcwd(), "sfmmcp", "bridge_config.json")
    if not os.path.isfile(path) and os.path.isfile(legacy):
        return legacy  # one-time read of a pre-Workshop install
    return path


def _load_bridge_config():
    try:
        with open(_bridge_config_path(), "r") as handle:
            value = json.load(handle)
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def _save_bridge_config(value):
    path = _bridge_config_path()
    directory = os.path.dirname(path)
    if not os.path.isdir(directory):
        os.makedirs(directory)
    with open(path, "w") as handle:
        json.dump(value, handle, indent=2, sort_keys=True)
        handle.write("\n")


try:
    PORT = int(_load_bridge_config().get("port", PORT))
except Exception:
    PORT = 7250


def _find_home():
    """Locate the runtime (no __file__ under execfile in Py2).

    1. SFM_MCP_HOME environment variable (development checkout).
    2. game/workshop/sfm_mcp (Steam-managed Workshop addon).
    3. Legacy marker game/sfmmcp/sfm_mcp_home.txt (pre-Workshop installs).
    """
    h = os.environ.get("SFM_MCP_HOME", "")
    if h and os.path.isfile(os.path.join(h, "sfm_bridge.py")):
        return h
    addon = os.path.join(os.getcwd(), "workshop", "sfm_mcp")
    if os.path.isfile(os.path.join(addon, "sfm_bridge.py")):
        return addon
    try:
        marker = os.path.join(os.getcwd(), "sfmmcp", "sfm_mcp_home.txt")
        if os.path.isfile(marker):
            h = open(marker).read().strip()
            if h and os.path.isdir(h):
                return h
    except Exception:
        pass
    raise RuntimeError(
        "sfm-mcp: cannot locate the runtime. Install/subscribe to the SFM "
        "MCP Workshop addon, or set SFM_MCP_HOME to a development checkout.")


MCP_HOME = _find_home()
LOG_PATH = os.path.join(_state_dir(), "logs", "bridge.log")


def _bridge_version():
    try:
        with open(os.path.join(MCP_HOME, "version.json"), "r") as handle:
            return str(json.load(handle).get("version", ""))
    except Exception:
        return ""


VERSION = _bridge_version()


def _blog(msg):
    """Stage logging for bridge startup; failures are then diagnosable
    offline via logs/bridge.log even when no live channel exists."""
    try:
        d = os.path.dirname(LOG_PATH)
        if not os.path.isdir(d):
            os.makedirs(d)
        with open(LOG_PATH, "a") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass

# ---------------------------------------------------------------------------
# Globals kept alive for the lifetime of SFM.
# v0.1.1: state lives on __builtin__ (not module globals) so the bridge can
# be started by the startup autorun (its own namespace) and hot-reloaded
# from the Script Editor console (a different namespace) interchangeably.
# Re-executing this file stops the previous instance and starts a new one.
# ---------------------------------------------------------------------------
_WORK = Queue.Queue()
_CLIENTS = set()
_CLIENTS_LOCK = threading.Lock()
_PREV_TIMER = getattr(__builtin__, "_SFM_MCP_TIMER", None)
_PREV_SERVER = getattr(__builtin__, "_SFM_MCP_SERVER", None)
_TIMER = None
_SERVER = None


def _bb_set(name, value):
    setattr(__builtin__, name, value)


def _with_undo(desc, fn, undoable=True):
    """Run fn() inside a proper DME undo scope. Returns fn()'s result.

    Live-learned (crash #3, 2026-11-29): DME mutations from Python must
    occur while an undo scope object exists - an unguarded attribute
    write hits the undo system assert ("error in the undo system").
    Valve's own idiom (vsUtils.noUndo(), cleanEmptyControls.py) holds
    the guard object alive for the duration of the mutations; the scope
    ends when the guard object is destroyed. We never call Release()/
    Abort() explicitly - the SWIG destructor releases exactly once.

    undoable=True  -> vs.CUndoScopeGuard(desc): the mutation lands on
                      SFM's undo stack and the user can Ctrl+Z it.
    undoable=False -> vs.CDisableUndoScopeGuard(): no undo entry.
    """
    if vs is None:
        raise RuntimeError("vs module unavailable")
    if undoable:
        guard = vs.CUndoScopeGuard(str(desc))
    else:
        guard = vs.CDisableUndoScopeGuard()
    try:
        return fn()
    finally:
        del guard


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------
def to_jsonable(v, depth=0):
    """Best-effort conversion of a returned value into JSON-safe data."""
    if depth > 6:
        return repr(v)
    if v is None or isinstance(v, bool) or isinstance(v, (int, float)):
        return v
    if isinstance(v, basestring):
        return v
    if isinstance(v, (list, tuple)):
        return [to_jsonable(x, depth + 1) for x in v]
    if isinstance(v, dict):
        return {str(k): to_jsonable(x, depth + 1) for k, x in v.items()}
    # Vector / QAngle / Quaternion-like SWIG classes.
    # v0.1.1 guard: SWIG __getattr__ can raise TypeError (not just
    # AttributeError) on some wrappers, which escapes hasattr() in
    # Python 2 and kills serialization (seen with set_head_time).
    try:
        has_xyz = all(hasattr(v, a) for a in ("x", "y", "z"))
    except Exception:
        has_xyz = False
    if has_xyz:
        try:
            out = {"x": v.x, "y": v.y, "z": v.z}
            if hasattr(v, "w"):
                out["w"] = v.w
            return out
        except Exception:
            return repr(v)
    return repr(v)


def _name_or_none(el):
    try:
        return None if el is None else el.GetName()
    except Exception:
        return None


def _type_or_none(el):
    try:
        return None if el is None else el.GetTypeString()
    except Exception:
        return None


def _dag_info(dag):
    info = {}
    info["name"] = _name_or_none(dag)
    t = _type_or_none(dag)
    if t:
        info["type"] = t
    return info


def _iter_selection():
    """Iterate the current selection without mutating it.

    FirstSelectedDag/NextSelectedDag termination semantics are not fully
    documented, so iteration is capped and exception-terminated defensively.
    """
    out = []
    try:
        dag = sfm.FirstSelectedDag()
    except Exception:
        dag = None
    while dag is not None and len(out) < 10000:
        out.append(dag)
        try:
            dag = sfm.NextSelectedDag()
        except Exception:
            break
    return out


# ---------------------------------------------------------------------------
# Tools (all run on the main thread via the QTimer pump)
# ---------------------------------------------------------------------------
def t_ping():
    return {
        "bridge": "sfm-mcp v%s" % (VERSION or "dev"),
        "sfm_version": sfmApp.Version(),
        "has_document": bool(sfmApp.HasDocument()),
        "vs_available": vs is not None,
    }


def t_session_info():
    info = {
        "sfm_version": sfmApp.Version(),
        "has_document": bool(sfmApp.HasDocument()),
    }
    if not info["has_document"]:
        return info

    def safe(key, fn):
        try:
            info[key] = fn()
        except Exception as e:
            info[key] = "error: %s" % e

    safe("fps", lambda: sfmApp.GetFramesPerSecond())
    safe("head_time_frames", lambda: sfmApp.GetHeadTimeInFrames())
    safe("head_time_seconds", lambda: sfmApp.GetHeadTimeInSeconds())
    safe("timeline_mode", lambda: sfmApp.GetNameForTimelineMode(sfmApp.GetTimelineMode()))
    safe("movie_name", lambda: _name_or_none(sfmApp.GetMovie()))
    safe("map", lambda: (
        sfmApp.GetMovie().GetMapName() if sfmApp.GetMovie() else ""))
    # The map is stored on the movie, not on the shot. Say so in the result
    # so an empty shot mapname is not read as "no map".
    if "map" in info and not str(info["map"]).startswith("error:"):
        info["map_source"] = "movie"
    safe("current_shot", lambda: _name_or_none(sfmApp.GetShotAtCurrentTime()))
    safe("shots", lambda: [
        {"name": _name_or_none(s), "type": _type_or_none(s)}
        for s in (sfmApp.GetShots() or [])
    ])
    safe("current_animation_set", lambda: _name_or_none(sfm.GetCurrentAnimationSet()))
    return info


def t_open_session(path):
    """Open an absolute .dmx session path; discards unsaved changes."""
    path = os.path.abspath(str(path))
    if not path.lower().endswith(".dmx"):
        raise ValueError("path must be an absolute .dmx session file")
    if not os.path.isfile(path):
        raise RuntimeError("session not found: " + path)
    opened = sfmApp.OpenDocument(filename=path)
    info = t_session_info()
    if not info.get("has_document"):
        raise RuntimeError("OpenDocument did not open a document: " + path)
    info["path"] = path
    # In this build OpenDocument returns False even when it succeeds; always
    # verify with has_document / movie_name.
    info["open_document_return"] = bool(opened)
    return info


def t_attach_map(mapname):
    """Attach a map to the active clip and load it.

    The `mapname` write is a DME mutation and MUST stay inside an undo
    scope; a bare write is the crash #3/#10/#12/#14 class. The console
    `map` command starts the load, which can take tens of seconds on a
    first load; callers poll session.map before mutating.
    """
    mapname = str(mapname or "").strip()
    if not mapname:
        raise ValueError("mapname required")
    # The clip stores "<map>.bsp"; the console command takes "<map>".
    base = mapname[:-4] if mapname.lower().endswith(".bsp") else mapname
    attr_value = base + ".bsp"
    if not sfmApp.HasDocument():
        raise ToolError(
            "no_document",
            "no document open; call open_session(path) first")
    if vs is None:
        raise RuntimeError("vs module unavailable; cannot guard the map write")
    shot = sfmApp.GetShotAtCurrentTime()
    if shot is None:
        shots = sfmApp.GetShots() or []
        shot = shots[0] if shots else None
    if shot is None:
        raise RuntimeError("no active clip/shot in this session")
    guard = vs.CUndoScopeGuard("sfm-mcp: attach map " + base)
    try:
        if not shot.HasAttribute("mapname"):
            shot.AddAttribute("mapname", vs.AT_STRING)
        shot.SetValue("mapname", attr_value)
    finally:
        del guard
    sfmApp.ExecuteGameCommand("map " + base)
    movie = sfmApp.GetMovie()
    return {
        "mapname": attr_value,
        "command": "map " + base,
        "map_now": movie.GetMapName() if movie else "",
        "note": ("Map load started. A first-time load can take tens of "
                 "seconds; poll scene_snapshot().session.map and do not "
                 "mutate until it is populated."),
    }


# ---------------------------------------------------------------------------
# v0.1.1: animation-set resolution via the element tree.
#
# Live-tested facts this code is built on:
#   * Animation sets live per-SHOT: shot.GetAttribute('animationSets')
#     (the movie-level array is always empty in a fresh session).
#   * Element attributes are exposed as Python properties per Valve's
#     own sfmUtils idiom: animSet.controls, animSet.gameModel,
#     dag.children (iterable, Count()-able).
#   * animSet.gameModel (DmeGameModel) IS the root dag of the model.
#   * sfm.FindDag() returns None without a UI-current animation set,
#     so name resolution must go through the element tree.
#   * SelectAll()/FirstSelectedDag() only see the UI-selected animation
#     set, so the old SelectAll-based list_dags was unusable.
#   * CUtlVectorDag.AddToTail() rejects elements from other vs.* SWIG
#     modules entirely (cross-module typemap mismatch) - the
#     CDmAnimUtils route is a dead end from Python.
# ---------------------------------------------------------------------------

def _get_anim_sets():
    """All animation sets across shots: [(shot_name, set_name, element)]."""
    if not sfmApp.HasDocument():
        raise ToolError(
            "no_document",
            "no document open; call open_session(path) with an absolute "
            ".dmx path, or open a session in SFM first")
    out = []
    for sh in (sfmApp.GetShots() or []):
        try:
            sets_attr = sh.GetAttribute("animationSets")
            sets = sets_attr.GetValue()
            if not isinstance(sets, list):
                sets = [sets_attr[i] for i in range(len(sets_attr))]
            for s in sets:
                out.append((sh.GetName(), s.GetName(), s))
        except Exception:
            continue
    return out


def _resolve_anim_set(name=None):
    """Pick an animation set by name, else the first available."""
    all_sets = _get_anim_sets()
    if not all_sets:
        raise RuntimeError("no animation sets in any shot of this session")
    if name is None:
        return all_sets[0][2]
    for _shot, sname, s in all_sets:
        if sname == str(name):
            return s
    raise ValueError("animation set not found: %s (available: %s)" %
                     (name, ", ".join(sname for _q, sname, _s in all_sets)))


def _find_element_by_name(anim_set_el, name):
    """Resolve a name within one animation set.

    Search order: flat controls list, the gameModel root, gameModel
    children (bone dags). Returns (element, kind) or (None, None).
    """
    name = str(name)
    try:
        for c in anim_set_el.controls:
            if c.GetName() == name:
                return c, "control"
    except Exception:
        pass
    try:
        gm = anim_set_el.gameModel
        if gm is not None:
            if gm.GetName() == name:
                return gm, "game_model"
            for k in gm.children:
                if k.GetName() == name:
                    return k, "dag"
    except Exception:
        pass
    return None, None


def t_list_animation_sets():
    return [
        {"shot": shot, "name": sname, "type": s.GetTypeString()}
        for shot, sname, s in _get_anim_sets()
    ]


def t_list_dags(anim_set=None, limit=50, filter="", kinds="",
                count_only=False):
    """List controls/dags of an animation set via element-tree walk.

    filter is a case-insensitive name substring; kinds accepts comma-
    separated type names or 'control'/'dag'. count_only skips the entries.
    """
    limit = max(0, int(limit))
    target = _resolve_anim_set(anim_set)
    entries = []
    try:
        for c in target.controls:
            entries.append(_dag_info(c))
    except Exception as e:
        entries.append({"error": "controls walk: %s" % e})
    try:
        gm = target.gameModel
        if gm is not None:
            for k in gm.children:
                info = _dag_info(k)
                info["game_model_child"] = True
                entries.append(info)
    except Exception:
        pass
    total = len(entries)
    needle = str(filter or "").lower()
    if needle:
        entries = [e for e in entries
                   if needle in str(e.get("name") or "").lower()]
    wanted = [x.strip().lower() for x in str(kinds or "").split(",")
              if x.strip()]
    if wanted:
        def _wanted(e):
            kind = "dag" if e.get("game_model_child") else "control"
            etype = str(e.get("type") or "").lower()
            return kind in wanted or etype in wanted
        entries = [e for e in entries if _wanted(e)]
    matched = len(entries)
    if count_only:
        return {"animation_set": target.GetName(), "total": total,
                "matched": matched}
    return {"animation_set": target.GetName(), "total": total,
            "matched": matched, "returned": min(matched, limit),
            "dags": entries[:limit], "truncated": matched > limit}


def t_find_dag(name, anim_set=None):
    target = _resolve_anim_set(anim_set)
    el, kind = _find_element_by_name(target, name)
    if el is None:
        return None
    info = _dag_info(el)
    info["kind"] = kind
    return info


def t_select(names, anim_set=None, clear_first=True):
    """Select control/dag elements by name.

    Live-tested: SelectDag on transform CONTROLS is safe. SelectDag on raw
    bone dags + sfm.GetPosition() is a crash suspect (see
    docs/crash-forensics.md) - prefer control names.
    """
    target = _resolve_anim_set(anim_set)
    if isinstance(names, basestring):
        names = [names]
    missing = []
    els = []
    kinds = []
    for n in names:
        el, kind = _find_element_by_name(target, n)
        if el is None:
            missing.append(str(n))
        else:
            els.append(el)
            kinds.append(kind)
    if missing:
        raise ValueError("dag(s) not found in animation set '%s': %s" %
                         (target.GetName(), ", ".join(missing)))
    if clear_first:
        sfm.ClearSelection()
    for el in els:
        sfm.SelectDag(el)
    return {"selected": len(els), "names": [str(n) for n in names],
            "kinds": kinds}


def t_get_selection():
    sel = _iter_selection()
    return {
        "count": len(sel),
        "dags": [_dag_info(d) for d in sel],
    }


def _read_vec_attr(el, attr):
    """Read a Vector-ish attribute defensively; never raises."""
    try:
        if not el.HasAttribute(attr):
            return None
        v = getattr(el, attr)
        if v is None:
            return None
        # element attr proxies can hand back a CDmAttribute; unwrap it
        if not all(hasattr(v, a) for a in ("x", "y", "z")):
            if hasattr(v, "GetValue"):
                v = v.GetValue()
        if all(hasattr(v, a) for a in ("x", "y", "z")):
            return {"x": v.x, "y": v.y, "z": v.z}
        return repr(v)
    except Exception as e:
        return "error: %s" % e


def t_get_transform(name, anim_set=None):
    """Read LOCAL position/orientation of a named control from DME data.

    v0.1.1: reads attribute data only (valuePosition/valueOrientation).
    World-space reads are unavailable: CDmAnimUtils rejects cross-module
    SWIG wrappers, and selection-based sfm.GetPosition() is a crash
    suspect (docs/crash-forensics.md). Bone dags may return nulls.
    """
    target = _resolve_anim_set(anim_set)
    el, kind = _find_element_by_name(target, name)
    if el is None:
        raise ValueError("not found in animation set '%s': %s" %
                         (target.GetName(), name))
    out = {"name": str(name), "type": el.GetTypeString(), "kind": kind,
           "space": "local"}
    out["position"] = _read_vec_attr(el, "valuePosition")
    if out["position"] is None:
        out["position"] = _read_vec_attr(el, "position")
    out["orientation"] = _read_vec_attr(el, "valueOrientation")
    if out["orientation"] is None:
        out["orientation"] = _read_vec_attr(el, "orientation")
    return out


def _quat_mul(a, b):
    """Hamilton product a*b on vs Quaternions (pure Python)."""
    ax, ay, az, aw = a.x, a.y, a.z, a.w
    bx, by, bz, bw = b.x, b.y, b.z, b.w
    out = Quaternion()
    out.x = aw * bx + ax * bw + ay * bz - az * by
    out.y = aw * by - ax * bz + ay * bw + az * bx
    out.z = aw * bz + ax * by - ay * bx + az * bw
    out.w = aw * bw - ax * bx - ay * by - az * bz
    return out


def _current_shot():
    shots = sfmApp.GetShots() or []
    return shots[0] if shots else None


def _find_dag_recursive(root, name, depth=0):
    """Recursive dag lookup in the gameModel tree (bones are nested)."""
    if root is None or depth > 14:
        return None
    try:
        if root.GetName() == str(name):
            return root
        kids = root.children
    except Exception:
        return None
    for k in kids:
        r = _find_dag_recursive(k, name, depth + 1)
        if r is not None:
            return r
    return None


def _head_time_t():
    """Current playhead in DME time units.

    Live-learned from the SFM TweenMachine (workshop animation tools):
    DmeTime_t takes SECONDS - (1/fps) * frames - and the shot's frame 0
    sits at DmeTime_t(5.0). Prefer channel.GetCurrentTime() where a
    channel is available; it is the time the evaluation system itself
    uses."""
    fps = sfmApp.GetFramesPerSecond()
    frames = sfmApp.GetHeadTimeInFrames()
    return DmeTime_t((1.0 / fps) * frames + 5.0)


def t_move(name, x, y, z, anim_set=None, relative=True, space=None,
           ref_object=None, undoable=True):
    """Move a target via its proven render-driving path.

    v0.3.3 semantics (both paths live-proven):
      * transform CONTROLS with an existing positionChannel -> key the
        channel log at channel.GetCurrentTime() (camera-proven).
      * DAGs/bones from the gameModel tree (recursive lookup) ->
        guarded dag.SetAbsPosition (bip_head-proven: +30z moved the
        render, no crash, no channel creation, rig does not fight it).
    relative=True offsets from the current value/abs position.
    Undo-guarded (Ctrl+Z in SFM). space/ref_object accepted, ignored.
    """
    target = _resolve_anim_set(anim_set)
    shot = _current_shot()
    if shot is None:
        raise RuntimeError("no shots in this session")
    el, kind = _find_element_by_name(target, name)
    ch = None
    if kind == "control":
        try:
            if el.HasAttribute("positionChannel"):
                ch = el.positionChannel
        except Exception:
            ch = None
    if ch is not None:
        log = ch.GetLog()
        t_now = ch.GetCurrentTime()
        cur = log.GetValue(t_now)
        curv = [cur.x, cur.y, cur.z]
        mode = "channel"
    else:
        dag = None
        if kind in ("game_model", "dag"):
            dag = _find_dag_recursive(el, str(name))
        if dag is None:
            try:
                dag = _find_dag_recursive(target.gameModel, str(name))
            except Exception:
                dag = None
        if dag is None or not hasattr(dag, "SetAbsPosition"):
            raise ValueError(
                "no positionChannel and no dag named '%s' in animation "
                "set '%s'" % (name, target.GetName()))
        mode = "dag"
        p = dag.GetAbsPosition()
        curv = [p.x, p.y, p.z]

    def _do_write():
        if relative:
            nx = curv[0] + float(x)
            ny = curv[1] + float(y)
            nz = curv[2] + float(z)
        else:
            nx, ny, nz = float(x), float(y), float(z)
        if mode == "channel":
            log.SetKey(t_now, Vector(nx, ny, nz))
        else:
            # v0.3.3: direct dag-level absolute-position write -
            # live-proven on bip_head (+30z: render moved, no crash,
            # no channel creation, rig operators do not fight it).
            dag.SetAbsPosition(Vector(nx, ny, nz))
        # TweenMachine realtime refresh idiom
        sfmApp.SetHeadTimeInFrames(sfmApp.GetHeadTimeInFrames())
        return {"moved": str(name), "kind": kind,
                "path": ("existing control channel" if mode == "channel"
                         else "dag abs position"),
                "position": {"x": nx, "y": ny, "z": nz},
                "relative": bool(relative), "undoable": bool(undoable)}

    return _with_undo("sfm-mcp: move %s" % name, _do_write, undoable)


def t_rotate(name, pitch, yaw, roll, anim_set=None, relative=True,
             space=None, ref_object=None, undoable=True):
    """Rotate a target via its proven render-driving path (degrees).

    v0.3.3: existing orientationChannel -> key its log at
    GetCurrentTime(); DAGs -> guarded dag.SetAbsOrientation
    (relative composes q_delta * q_cur). Undo-guarded."""
    target = _resolve_anim_set(anim_set)
    shot = _current_shot()
    if shot is None:
        raise RuntimeError("no shots in this session")
    if Quaternion is None or AngleQuaternion is None or QAngle is None:
        raise RuntimeError("vs.mathlib unavailable")
    el, kind = _find_element_by_name(target, name)
    ch = None
    if kind == "control":
        try:
            if el.HasAttribute("orientationChannel"):
                ch = el.orientationChannel
        except Exception:
            ch = None
    if ch is not None:
        log = ch.GetLog()
        t_now = ch.GetCurrentTime()
        curq = log.GetValue(t_now)
        mode = "channel"
    else:
        dag = None
        if kind in ("game_model", "dag"):
            dag = _find_dag_recursive(el, str(name))
        if dag is None:
            try:
                dag = _find_dag_recursive(target.gameModel, str(name))
            except Exception:
                dag = None
        if dag is None or not hasattr(dag, "SetAbsOrientation"):
            raise ValueError(
                "no orientationChannel and no dag named '%s' in "
                "animation set '%s'" % (name, target.GetName()))
        mode = "dag"
        curq = dag.GetAbsOrientation()

    def _do_write():
        qd = Quaternion()
        AngleQuaternion(QAngle(float(pitch), float(yaw), float(roll)), qd)
        if relative:
            q = _quat_mul(qd, curq)
        else:
            q = qd
        if mode == "channel":
            log.SetKey(t_now, q)
        else:
            # v0.3.3: direct dag-level absolute-orientation write
            dag.SetAbsOrientation(q)
        # TweenMachine realtime refresh idiom
        sfmApp.SetHeadTimeInFrames(sfmApp.GetHeadTimeInFrames())
        return {"rotated": str(name), "kind": kind,
                "path": ("existing control channel" if mode == "channel"
                         else "dag abs orientation"),
                "pitch": float(pitch), "yaw": float(yaw),
                "roll": float(roll), "relative": bool(relative),
                "undoable": bool(undoable)}

    return _with_undo("sfm-mcp: rotate %s" % name, _do_write, undoable)


def t_run_console_command(command):
    """Execute a game/console command, e.g. cvars like r_maxdlights."""
    sfmApp.ExecuteGameCommand(str(command))
    return {"executed": str(command)}


def t_set_head_time(frames=None, seconds=None):
    # v0.1.1: SetHeadTimeInFrames takes an int (float raised
    # "integer argument expected" in live testing).
    if frames is not None:
        sfmApp.SetHeadTimeInFrames(int(frames))
    elif seconds is not None:
        sfmApp.SetHeadTimeInSeconds(float(seconds))
    else:
        raise ValueError("frames or seconds is required")
    return {
        "head_time_frames": sfmApp.GetHeadTimeInFrames(),
        "head_time_seconds": sfmApp.GetHeadTimeInSeconds(),
    }


def t_refresh_frame():
    """Pump the Qt event loop and render one frame (sfmApp.ProcessEvents)."""
    sfmApp.ProcessEvents()
    return {"ok": True}


def t_execute_python(code, max_chars=8000):
    """Run arbitrary Python 2.7 inside SFM.

    Assign a value to `result` in your code to get it returned (as repr).
    print() output goes to the Script Editor console, not the response.
    Result reprs longer than max_chars are spilled to logs/ with a path.
    """
    ns = {
        "sfm": sfm, "sfmApp": sfmApp, "sfmUtils": sfmUtils,
        "vs": vs, "dmeutils": dmeutils,
        "QtGui": QtGui, "QtCore": QtCore,
        "os": os, "sys": sys, "json": json, "math": math,
    }
    exec code in ns
    has_result = "result" in ns
    text = repr(ns["result"]) if has_result else None
    out = {"has_result": has_result, "result_repr": text}
    cap = max(256, int(max_chars)) if text is not None else 0
    if text is not None and len(text) > cap:
        try:
            log_dir = os.path.join(MCP_HOME, "logs")
            if not os.path.isdir(log_dir):
                os.makedirs(log_dir)
            path = os.path.join(
                log_dir, "execute_python_%d.txt" % int(time.time() * 1000))
            with open(path, "w") as handle:
                handle.write(text)
            out["result_repr"] = text[:cap]
            out["truncated"] = True
            out["full_chars"] = len(text)
            out["full_path"] = path
        except Exception as e:
            out["spill_error"] = "%s: %s" % (type(e).__name__, e)
    return out


def t_set_flex(name, value, anim_set=None, undoable=True):
    """Set a face flex control to a value.

    v0.4.1 (corrected after live eyeball verification 2026-11-29):
      * flex controls WITH a channel -> key the existing DmeFloatLog
        at channel.GetCurrentTime() - DURABLE + RENDERS (JawD/multi_*
        proven).
      * STEREO flexes (rightvaluechannel/leftvaluechannel) -> key BOTH
        channels at the same time - the render drivers for 24 heavy
        flexes (Smile, CloseLid, brows, squints... proven by the
        extreme-face test: 27.9% pixel change).
      * channel-less flexes -> guarded direct value write. NOTE:
        data-only - it does NOT drive the render (the gameModel
        evaluates channels, not control value caches; the earlier
        'renders' claim was a HUD-noise false positive).
    Undo-guarded (Ctrl+Z in SFM); realtime refresh included.
    """
    target = _resolve_anim_set(anim_set)
    el, kind = _find_element_by_name(target, name)
    if el is None:
        raise ValueError("not found in animation set '%s': %s" %
                         (target.GetName(), name))
    ch = None
    rch = lch = None
    try:
        if el.HasAttribute("channel"):
            ch = el.channel
    except Exception:
        ch = None
    try:
        if el.HasAttribute("rightvaluechannel"):
            rch = el.rightvaluechannel
            lch = el.leftvaluechannel
    except Exception:
        rch = None

    def _do_write():
        val = float(value)
        if ch is not None:
            log = ch.GetLog()
            log.SetKey(ch.GetCurrentTime(), val)
            path = "existing flex channel (renders)"
        elif rch is not None and lch is not None:
            rch.log.SetKey(rch.GetCurrentTime(), val)
            lch.log.SetKey(lch.GetCurrentTime(), val)
            path = "stereo R/L channels (renders)"
        else:
            el.SetValue("value", val)
            path = "direct value write (DATA-ONLY, does not render)"
        sfmApp.SetHeadTimeInFrames(sfmApp.GetHeadTimeInFrames())
        return {"flex": str(name), "kind": kind, "path": path,
                "value": val, "undoable": bool(undoable)}

    return _with_undo("sfm-mcp: flex %s" % name, _do_write, undoable)


def t_get_flex(name, anim_set=None):
    """Read a flex/value control: current value, path, key count."""
    target = _resolve_anim_set(anim_set)
    el, kind = _find_element_by_name(target, name)
    if el is None:
        raise ValueError("not found in animation set '%s': %s" %
                         (target.GetName(), name))
    out = {"name": str(name), "type": el.GetTypeString()}
    ch = None
    try:
        if el.HasAttribute("channel"):
            ch = el.channel
    except Exception:
        ch = None
    if ch is not None:
        out["path"] = "channel"
        out["value"] = ch.log.GetValue(ch.GetCurrentTime())
        out["keys"] = ch.log.GetKeyCount()
    elif el.HasAttribute("value"):
        out["path"] = "value attr"
        try:
            out["value"] = el.GetAttribute("value").GetValue()
        except Exception as e:
            out["value"] = "error: %s" % e
    else:
        out["path"] = "none"
    return out


# ---------------------------------------------------------------------------
# Material/skin operations (MDL studiohdr parsing, loaded on demand)
# ---------------------------------------------------------------------------
MATERIAL_OPS_SCRIPT = os.path.join(MCP_HOME, "tools", "material_ops.py")


def _material_ops_ns():
    """Load tools/material_ops.py, reloading when its file changes."""
    cached = getattr(__builtin__, "_SFM_MCP_MATERIAL_OPS_NS", None)
    mtime = (os.path.getmtime(MATERIAL_OPS_SCRIPT)
             if os.path.isfile(MATERIAL_OPS_SCRIPT) else 0)
    if cached is not None and cached.get("_mtime") == mtime:
        return cached
    ns = {"__name__": "sfm_mcp_material_ops",
          "__file__": MATERIAL_OPS_SCRIPT}
    execfile(MATERIAL_OPS_SCRIPT, ns)
    ns["_mtime"] = mtime
    _bb_set("_SFM_MCP_MATERIAL_OPS_NS", ns)
    return ns


def _material_resolve_texture(ns, texture):
    """Resolve a VMT/VTF path to a $basetexture value and verify the VTF."""
    texture = str(texture or "").strip()
    if not texture:
        raise ValueError("texture path/name required")
    fs = vs.g_pFullFileSystem
    ext = os.path.splitext(texture)[1].lower()
    vmt = None
    if ext == ".vmt":
        vmt = str(fs.RelativePathToFullPath(texture, "GAME"))
        if not vmt or not os.path.isfile(vmt):
            raise ValueError("VMT not found: %s (resolved: %s)" %
                             (texture, vmt))
        base = ns["basetexture_from_vmt"](vmt)
    else:
        base = ns["normalize_basetexture"](texture)
    base = ns["normalize_basetexture"](base)
    vtf_rel = "materials/" + base + ".vtf"
    vtf = str(fs.RelativePathToFullPath(vtf_rel, "GAME"))
    if not vtf or not os.path.isfile(vtf):
        raise ValueError("VTF not found: %s (input %r)" % (vtf_rel, texture))
    return {
        "input": texture,
        "vmt": vmt,
        "basetexture": base,
        "vtf": vtf,
    }


def _material_read_overrides(gm, keys=None):
    """Read gameModel.materials into simple JSON-safe dicts."""
    attrs = ["mtlName", "groupName", "$basetexture", "$detail"]
    for key in (keys or []):
        key = str(key)
        if key not in attrs:
            attrs.append(key)
    out = []
    if gm is None or not hasattr(gm, "materials"):
        return out
    for material in gm.materials:
        entry = {}
        try:
            entry["name"] = str(material.GetName())
        except Exception:
            entry["name"] = None
        for attr in attrs:
            try:
                if material.HasAttribute(attr):
                    entry[attr] = str(material.GetValue(attr))
            except Exception:
                pass
        out.append(entry)
    return out


def _material_full_names(hdr, names):
    """Expand MDL texture names into engine material names.

    Some models store the full material path in the texture name (TF2
    player models). Others store only the basename and a separate
    cdtexture path (workshop models). The override system needs the
    full path, so build it the same way SFM's proxy-slider script does.
    """
    if hdr is None or not names:
        return list(names)
    try:
        count = int(hdr.numcdtextures)
    except Exception:
        count = 0
    path = None
    for i in range(count):
        try:
            candidate = str(hdr.pCdtexture(i)).replace("\\", "/").strip()
        except Exception:
            continue
        if candidate:
            if not candidate.endswith("/"):
                candidate += "/"
            path = candidate
            break
    out = []
    for name in names:
        name = str(name)
        if "/" in name or "\\" in name or path is None:
            out.append(name)
            continue
        combined = path + name
        if combined.startswith(path + path):
            combined = combined[len(path):]
        if combined.startswith("/"):
            combined = combined[1:]
        out.append(combined)
    return out


def _material_resolve_targets(names, material, families, current):
    """Resolve the material slots an override should apply to."""
    specified = str(material or "").strip()
    if not specified or specified.lower() in ("auto", "current", "primary"):
        if current is not None and 0 <= current < len(families):
            candidates = families[current].get("primary", [])
        elif families:
            candidates = families[0].get("primary", [])
        else:
            candidates = []
    elif specified.lower() in ("all", "*"):
        candidates = list(names)
    else:
        candidates = [x.strip() for x in specified.split(",") if x.strip()]

    resolved = []
    for candidate in candidates:
        if candidate in names:
            target = candidate
        else:
            base = os.path.basename(candidate).lower()
            exact = [n for n in names if os.path.basename(n).lower() == base]
            if exact:
                target = exact[0]
            else:
                partial = [n for n in names
                           if os.path.basename(n).lower().startswith(base)]
                if len(partial) != 1:
                    raise ValueError("material not found in MDL: %r" %
                                     candidate)
                target = partial[0]
        if target not in resolved:
            resolved.append(target)
    if not resolved:
        raise ValueError("no material slots selected")
    return resolved


def _parse_material_params(params=None, key=None, value=None):
    """Parse set_param values from a JSON object or a key/value pair."""
    values = {}
    if params:
        try:
            data = json.loads(str(params))
        except Exception as exc:
            raise ValueError("params must be a JSON object: %s" % exc)
        if not isinstance(data, dict):
            raise ValueError("params must be a JSON object, got %s" %
                             type(data).__name__)
        for name, item in data.items():
            values[str(name)] = str(item)
    if key:
        name = str(key).strip()
        if not name.startswith("$"):
            name = "$" + name
        if value is None:
            raise ValueError("set_param requires value when key is given")
        values[name] = str(value)
    if not values:
        raise ValueError("set_param requires params JSON or key/value")
    return values


def t_material_ops(op="list_skins", anim_set=None, model_path=None,
                   skin=None, texture=None, material=None, params=None,
                   key=None, value=None, undoable=True):
    """Inspect or change a model's materials, skins, and texture overrides.

    list_skins      skin families + material names, read from the MDL file
    list_materials  all material names in the MDL
    get_skin        current skin index and selected family
    set_skin        guarded gameModel.SetSkin(index); Ctrl+Z-able
    list_overrides  current gameModel.materials entries
    set_texture     override $basetexture on one/more material slots
    set_param       set arbitrary VMT params on one/more material slots
    clear_overrides remove gameModel.materials override entries
    """
    op = str(op or "list_skins").strip().lower()
    allowed = ("list_skins", "list_materials", "get_skin", "set_skin",
               "list_overrides", "set_texture", "set_param", "clear_overrides")
    if op not in allowed:
        raise ValueError("unsupported op %r (expected: %s)" %
                         (op, ", ".join(allowed)))

    gm = None
    target = None
    if not model_path or op in ("get_skin", "set_skin", "list_overrides",
                                "set_texture", "set_param", "clear_overrides"):
        target = _resolve_anim_set(anim_set)
        gm = target.gameModel
        if gm is None:
            raise RuntimeError("animation set '%s' has no gameModel" %
                               target.GetName())
        rel = str(gm.GetModelName())
    else:
        rel = str(model_path)

    if os.path.isabs(rel):
        full = rel
    else:
        full = vs.g_pFullFileSystem.RelativePathToFullPath(rel, "GAME")
    if not full or not os.path.isfile(str(full)):
        raise ValueError("MDL not found: %s (resolved: %s)" % (rel, full))
    full = str(full)

    hdr = gm.GetStudioHdr() if gm is not None else None
    if hdr is None:
        raise RuntimeError("no studiohdr available for %s" % rel)
    texture_index = int(hdr.textureindex)
    num_textures = int(hdr.numtextures)
    skin_index = int(hdr.skinindex)
    num_skin_refs = int(hdr.numskinref)
    num_families = int(hdr.numskinfamilies)

    expected = []
    for i in range(min(num_textures, 4)):
        try:
            expected.append(str(hdr.pTexture(i).pszName()))
        except Exception:
            break

    ns = _material_ops_ns()
    table = ns["material_table"](full, texture_index, num_textures, expected)
    full_names = _material_full_names(hdr, table["names"])
    base = {
        "op": op,
        "model": rel,
        "file": full,
        "material_count": len(table["names"]),
        "skin_count": num_families,
    }
    if op == "list_materials":
        base["texture_stride"] = table["stride"]
        base["materials"] = table["names"]
        base["full_materials"] = full_names
        return base

    families = ns["skins_from_table"](
        table, skin_index, num_skin_refs, num_families)
    current = int(gm.GetSkin()) if gm is not None else None
    skin_control = None
    if target is not None:
        try:
            for control in target.controls:
                if (control is not None and
                        str(control.GetName()).lower() == "skin"):
                    skin_control = str(control.GetName())
                    break
        except Exception:
            pass
    base["current_skin"] = current
    base["skin_control"] = skin_control

    if op == "list_skins":
        base["skins"] = families
        return base

    if op == "get_skin":
        base["skin"] = current
        base["selected"] = (families[current]
                            if current is not None and
                            0 <= current < len(families) else None)
        return base

    if op == "list_overrides":
        base["overrides"] = _material_read_overrides(gm)
        return base

    if op == "set_texture":
        if gm is None or target is None:
            raise RuntimeError("set_texture needs an animation set with "
                               "a gameModel")
        texture_info = _material_resolve_texture(ns, texture)
        targets = _material_resolve_targets(
            full_names, material, families, current)
        file_id = target.GetFileId() if hasattr(target, "GetFileId") else 0

        def _write_texture():
            if not hasattr(gm, "materials"):
                gm.AddAttribute("materials", vs.AT_ELEMENT_ARRAY)
            arr = gm.materials
            removed = []
            for i in range(len(arr) - 1, -1, -1):
                old = arr[i]
                try:
                    mtl = str(old.GetValue("mtlName"))
                except Exception:
                    mtl = None
                if mtl in targets:
                    arr.remove(i)
                    removed.append(i)
            added = []
            for mtl in targets:
                newmat = vs.CreateElement(
                    "DmeMaterial", "sfm_mcp texture override", file_id)
                newmat.SetValue("groupName", "Model textures")
                newmat.SetValue("mtlName", mtl)
                newmat.AddAttributeAsString("$basetexture")
                newmat.SetValue("$basetexture", texture_info["basetexture"])
                arr.AddToTail(newmat)
                added.append(str(newmat.GetName()))
            return {"removed": removed, "added": added}

        out = _with_undo(
            "sfm-mcp: texture %s -> %s" % (rel, texture_info["basetexture"]),
            _write_texture, undoable)
        out.update(base)
        out["texture"] = texture_info
        out["targets"] = targets
        out["overrides"] = _material_read_overrides(gm)
        return out

    if op == "set_param":
        if gm is None or target is None:
            raise RuntimeError("set_param needs an animation set with "
                               "a gameModel")
        param_values = _parse_material_params(params, key, value)
        targets = _material_resolve_targets(
            full_names, material, families, current)
        file_id = target.GetFileId() if hasattr(target, "GetFileId") else 0

        def _write_param():
            if not hasattr(gm, "materials"):
                gm.AddAttribute("materials", vs.AT_ELEMENT_ARRAY)
            arr = gm.materials
            touched = []
            for mtl in targets:
                material_element = None
                for element in arr:
                    try:
                        existing = str(element.GetValue("mtlName"))
                    except Exception:
                        existing = None
                    if existing == mtl:
                        material_element = element
                        break
                if material_element is None:
                    material_element = vs.CreateElement(
                        "DmeMaterial", "sfm_mcp material override", file_id)
                    material_element.SetValue("groupName", "Model textures")
                    material_element.SetValue("mtlName", mtl)
                    arr.AddToTail(material_element)
                for name, item in param_values.items():
                    if not material_element.HasAttribute(name):
                        material_element.AddAttributeAsString(name)
                    material_element.SetValue(name, item)
                touched.append(str(material_element.GetName()))
            return {"targets": targets, "elements": touched,
                    "values": param_values}

        out = _with_undo("sfm-mcp: material params on %s" % rel,
                         _write_param, undoable)
        out.update(base)
        out["targets"] = targets
        out["params"] = param_values
        out["overrides"] = _material_read_overrides(
            gm, list(param_values.keys()))
        return out

    if op == "clear_overrides":
        if gm is None:
            raise RuntimeError("clear_overrides needs a gameModel")
        clear_targets = None
        if material:
            clear_targets = _material_resolve_targets(
                full_names, material, families, current)

        def _clear():
            if not hasattr(gm, "materials"):
                return {"removed": 0}
            arr = gm.materials
            removed = []
            for i in range(len(arr) - 1, -1, -1):
                old = arr[i]
                try:
                    mtl = str(old.GetValue("mtlName"))
                except Exception:
                    mtl = None
                if clear_targets is None or mtl in clear_targets:
                    arr.remove(i)
                    removed.append(i)
            return {"removed": len(removed), "indices": removed}

        out = _with_undo("sfm-mcp: clear texture overrides %s" % rel,
                         _clear, undoable)
        out.update(base)
        out["overrides"] = _material_read_overrides(gm)
        return out

    if skin is None:
        raise ValueError("set_skin requires skin=<index>")
    index = int(skin)
    if index < 0 or index >= num_families:
        raise ValueError("skin index %d out of range (0..%d)" %
                         (index, num_families - 1))
    if gm is None:
        raise RuntimeError("set_skin needs an animation set with a gameModel")

    def _write():
        before = int(gm.GetSkin())
        gm.SetSkin(index)
        return {"before": before, "after": int(gm.GetSkin())}

    out = _with_undo("sfm-mcp: set skin %s" % rel, _write, undoable)
    out.update(base)
    out["selected"] = families[index]
    if skin_control:
        out["note"] = ("a skin control exists; it may override the direct "
                       "gameModel skin write")
    return out


# ---------------------------------------------------------------------------
# Bodygroup operations (session-local gameModel body mask)
# ---------------------------------------------------------------------------
def _bodygroup_parts(gm):
    """List MDL bodygroups with their current packed-body values."""
    body = int(gm.GetBody())
    parts = []
    for i in range(int(gm.GetBodyPartCount())):
        part = gm.GetBodyPart(i)
        nummodels = int(part.nummodels)
        base = int(part.base)
        models = []
        for j in range(nummodels):
            try:
                models.append(str(part.pModel(j).pszName()))
            except Exception:
                models.append("")
        current = (body // base) % nummodels if base and nummodels else None
        parts.append({
            "index": i,
            "name": str(part.pszName()),
            "nummodels": nummodels,
            "base": base,
            "current": current,
            "models": models,
        })
    return parts


def _resolve_bodygroup_value(part, value):
    """Resolve 'blank' / 'default' / integer to a bodygroup submodel index."""
    if value is None:
        raise ValueError("bodygroup value required")
    text = str(value).strip().lower()
    if text in ("blank", "none", "empty"):
        for i, name in enumerate(part["models"]):
            if not name:
                return i
        raise ValueError("bodygroup '%s' has no blank submodel" %
                         part["name"])
    if text in ("default", "first"):
        return 0
    try:
        index = int(text)
    except Exception:
        raise ValueError("bodygroup value must be an int, 'blank', or "
                         "'default': %r" % value)
    if index < 0 or index >= part["nummodels"]:
        raise ValueError("bodygroup '%s' value %d out of range (0..%d)" %
                         (part["name"], index, part["nummodels"] - 1))
    return index


def t_bodygroup_ops(op="list", anim_set=None, group=None, value=None,
                    undoable=True):
    """Inspect or set a model's bodygroups.

    list  show bodygroup names, submodels, and current values
    set   set `group` (name or index) to `value` (int, 'blank', 'default')
    """
    op = str(op or "list").strip().lower()
    allowed = ("list", "set")
    if op not in allowed:
        raise ValueError("unsupported op %r (expected: %s)" %
                         (op, ", ".join(allowed)))

    target = _resolve_anim_set(anim_set)
    gm = target.gameModel
    if gm is None:
        raise RuntimeError("animation set '%s' has no gameModel" %
                           target.GetName())

    parts = _bodygroup_parts(gm)
    result = {
        "op": op,
        "anim_set": str(target.GetName()),
        "model": str(gm.GetModelName()),
        "body": int(gm.GetBody()),
    }
    if op == "list":
        result["bodygroups"] = parts
        return result

    if group is None:
        raise ValueError("set requires group=<name or index>")
    spec = str(group).strip()
    match = None
    for part in parts:
        if spec.isdigit() and int(spec) == part["index"]:
            match = part
            break
        if spec.lower() == part["name"].lower():
            match = part
            break
    if match is None:
        for part in parts:
            if spec.lower() in part["name"].lower():
                match = part
                break
    if match is None:
        raise ValueError("bodygroup not found: %r (available: %s)" %
                         (group, ", ".join(p["name"] for p in parts)))

    index = _resolve_bodygroup_value(match, value)
    body = result["body"]
    base = int(match["base"])
    current = int(match["current"])
    new_body = body - current * base + index * base

    def _write():
        gm.SetBody(new_body)
        return {"before": body, "after": int(gm.GetBody())}

    out = _with_undo("sfm-mcp: bodygroup %s=%s" % (match["name"], index),
                     _write, undoable)
    out.update(result)
    out["changed"] = {
        "group": match["name"],
        "index": match["index"],
        "value": index,
        "model": match["models"][index] or "<blank>",
        "body": new_body,
    }
    out["bodygroups"] = _bodygroup_parts(gm)
    return out


# ---------------------------------------------------------------------------
# Generic light spawning (session-specific helper, loaded on demand)
# ---------------------------------------------------------------------------
LIGHT_SPAWN_SCRIPT = os.path.join(MCP_HOME, "tools", "light_spawn.py")


def _light_spawn_ns():
    """Load light_spawn.py once and keep its functions cached.

    The script is the single source of truth for the proven light recipe, so
    editing it takes effect without reloading the bridge (clear the cache
    with spawn_light(refresh_script=True) if needed).
    """
    ns = getattr(__builtin__, "_SFM_MCP_LIGHT_SPAWN_NS", None)
    if ns is None:
        ns = {"__name__": "sfm_mcp_light_spawn",
              "__file__": LIGHT_SPAWN_SCRIPT}
        execfile(LIGHT_SPAWN_SCRIPT, ns)
        _bb_set("_SFM_MCP_LIGHT_SPAWN_NS", ns)
    return ns


def _parse_numbers(text, default=None, count=None):
    if text is None or str(text).strip() == "":
        return default
    try:
        vals = [float(x) for x in str(text).replace(",", " ").split()]
    except Exception:
        raise ValueError("expected comma/space separated numbers: %r" % text)
    if count is not None and len(vals) != count:
        raise ValueError("expected %d numbers, got %d: %r" %
                         (count, len(vals), text))
    return tuple(vals)


def t_spawn_light(name, color="255,0,0,255", position="",
                  target="148,344,196", distance=100.0, intensity=500.0,
                  casts_shadows=True, uberlight=False,
                  texture="effects/gobo_radial", refresh_script=False):
    """Spawn a selectable light under the scene's Lights DAG."""
    # JSON string args arrive as unicode in Py2; SWIG needs real str.
    name = str(name)
    if refresh_script:
        _bb_set("_SFM_MCP_LIGHT_SPAWN_NS", None)
    ns = _light_spawn_ns()
    c = _parse_numbers(color, count=None)
    if c is None or len(c) not in (3, 4):
        raise ValueError("color must be 3 or 4 numbers: %r" % color)
    c = tuple(int(x) for x in c)
    if len(c) == 3:
        c = (c[0], c[1], c[2], 255)
    pos = _parse_numbers(position, default=None, count=3)
    tgt = _parse_numbers(target, default=(148.0, 344.0, 196.0), count=3)
    return ns["spawn_light"](name, color=c, position=pos, target=tgt,
                             distance=float(distance),
                             intensity=float(intensity),
                             casts_shadows=bool(casts_shadows),
                             uberlight=bool(uberlight),
                             texture=str(texture))


def t_remove_light(name):
    """Remove a spawned light and its anim set by name."""
    return _light_spawn_ns()["remove_light"](str(name))


def t_list_lights():
    """List children of the scene's Lights DAG."""
    return _light_spawn_ns()["list_lights"]()


# ---------------------------------------------------------------------------
# Native-structure camera spawning (session-specific helper)
# ---------------------------------------------------------------------------
CAMERA_SPAWN_SCRIPT = os.path.join(MCP_HOME, "tools", "camera_spawn.py")


def _camera_spawn_ns(refresh_script=False):
    ns = getattr(__builtin__, "_SFM_MCP_CAMERA_SPAWN_NS", None)
    if ns is None or refresh_script:
        ns = {"__name__": "sfm_mcp_camera_spawn",
              "__file__": CAMERA_SPAWN_SCRIPT}
        execfile(CAMERA_SPAWN_SCRIPT, ns)
        _bb_set("_SFM_MCP_CAMERA_SPAWN_NS", ns)
    return ns


def t_spawn_camera(name, position="40,-180,100", target="0,0,0",
                   fov=30.0, make_active=True, refresh_script=False):
    """Spawn a native-structure camera from scratch (no cloning).

    Requires native channelTrackGroup / animSetEditorChannels to exist;
    refuses to hand-build shared track infrastructure in an empty session.
    """
    ns = _camera_spawn_ns(refresh_script)
    pos = _parse_numbers(position, default=(40.0, -180.0, 100.0), count=3)
    tgt = _parse_numbers(target, default=(0.0, 0.0, 0.0), count=3)
    return ns["spawn_camera"](str(name), position=pos, target=tgt,
                              fov=float(fov), make_active=bool(make_active))


def t_remove_camera(name):
    """Remove a spawned camera, its anim set and its channels clip."""
    return _camera_spawn_ns()["remove_camera"](str(name))


def t_list_cameras():
    """List DmeCamera elements in the scene and the active camera."""
    return _camera_spawn_ns()["list_cameras"]()


# ---------------------------------------------------------------------------
# Native model spawning (clone a UI-created template, no factory calls)
# ---------------------------------------------------------------------------
MODEL_SPAWN_SCRIPT = os.path.join(MCP_HOME, "tools", "model_spawn.py")


def _model_spawn_ns(refresh_script=False):
    ns = getattr(__builtin__, "_SFM_MCP_MODEL_SPAWN_NS", None)
    if ns is None or refresh_script:
        ns = {"__name__": "sfm_mcp_model_spawn",
              "__file__": MODEL_SPAWN_SCRIPT}
        execfile(MODEL_SPAWN_SCRIPT, ns)
        _bb_set("_SFM_MCP_MODEL_SPAWN_NS", ns)
    return ns


def t_spawn_model(template, name, offset="0,0,0", model_path="",
                  fullpath="", refresh_script=False):
    """Clone a UI-created model template into a new native model."""
    ns = _model_spawn_ns(refresh_script)
    off = _parse_numbers(offset, default=(0.0, 0.0, 0.0), count=3)
    kw = {}
    if model_path:
        kw["model_path"] = str(model_path)
    if fullpath:
        kw["fullpath"] = str(fullpath)
    return ns["spawn_model_from_template"](str(template), str(name),
                                           offset=off, **kw)


def t_create_model(name, model_path, fullpath="", position="0,0,0",
                   yaw=None, group_mode="auto", min_coverage=0.5,
                   refresh_script=False):
    """Create any MDL generically (bones, bind pose, flexes, groups)."""
    ns = _model_spawn_ns(refresh_script)
    pos = _parse_numbers(position, default=(0.0, 0.0, 0.0), count=3)
    kw = {"group_mode": str(group_mode),
          "min_coverage": float(min_coverage)}
    if fullpath:
        kw["fullpath"] = str(fullpath)
    if yaw is not None and str(yaw).strip() != "":
        kw["yaw"] = float(yaw)
    return ns["create_model_from_mdl"](str(name), str(model_path),
                                       position=pos, **kw)


def t_remove_model(name):
    """Remove a cloned model wrapper, anim set and channels clip."""
    return _model_spawn_ns()["remove_model"](str(name))


def t_list_models():
    """List DmeGameModel elements in the scene."""
    return _model_spawn_ns()["list_models"]()


# ---------------------------------------------------------------------------
# Native Animation Set Editor rig menu (GUI-driven; MCP approval required
# because it takes control of the mouse)
# ---------------------------------------------------------------------------
ANIM_SET_SELECT_SCRIPT = os.path.join(MCP_HOME, "tools",
                                      "animation_set_select.py")


def _anim_set_select_ns(refresh_script=False):
    ns = getattr(__builtin__, "_SFM_MCP_ANIM_SET_SELECT_NS", None)
    if ns is None or refresh_script:
        ns = {"__name__": "sfm_mcp_anim_set_select",
              "__file__": ANIM_SET_SELECT_SCRIPT}
        execfile(ANIM_SET_SELECT_SCRIPT, ns)
        _bb_set("_SFM_MCP_ANIM_SET_SELECT_NS", ns)
    return ns


def t_apply_native_rig(anim_set, rig_script="rig_biped_simple",
                       wait_ms=2500, refresh_script=False):
    """Apply SFM's native Rig menu. Takes control of the mouse; verify with
    list_dags()."""
    return _anim_set_select_ns(refresh_script)["apply_native_rig"](
        str(anim_set), str(rig_script), int(wait_ms))


def t_anim_set_select_status():
    """Status of a deferred native Animation Set Editor operation."""
    return _anim_set_select_ns()["pending_status"]()


# ---------------------------------------------------------------------------
# Generic animation keying (session-specific helper, loaded on demand)
# ---------------------------------------------------------------------------
ANIMATE_SCRIPT = os.path.join(MCP_HOME, "tools", "animate.py")


def _animate_ns(refresh_script=False):
    """Load animate.py once and cache its functions (like light spawn)."""
    ns = getattr(__builtin__, "_SFM_MCP_ANIMATE_NS", None)
    if ns is None or refresh_script:
        ns = {"__name__": "sfm_mcp_animate"}
        execfile(ANIMATE_SCRIPT, ns)
        _bb_set("_SFM_MCP_ANIMATE_NS", ns)
    return ns


def _parse_anchors(text, per):
    """'0:0,0,0; 12:0,20,0; 24:0,-20,0' -> [(0,0,0,0), (12,0,20,0), ...].

    per = number of value components per anchor (3 rot/pos, 1 value).
    """
    if text is None or str(text).strip() == "":
        raise ValueError("anchors required, e.g. '0:0,0,0; 12:0,20,0'")
    out = []
    for chunk in str(text).split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        if ":" not in chunk:
            raise ValueError("anchor needs frame:values, got %r" % chunk)
        f_part, v_part = chunk.split(":", 1)
        try:
            frame = int(float(f_part.strip()))
        except Exception:
            raise ValueError("bad frame in anchor %r" % chunk)
        try:
            vals = [float(x) for x in
                    v_part.replace(",", " ").split()]
        except Exception:
            raise ValueError("bad values in anchor %r" % chunk)
        if len(vals) != per:
            raise ValueError("anchor %r needs %d values, got %d"
                             % (chunk, per, len(vals)))
        out.append(tuple([frame] + vals))
    if not out:
        raise ValueError("no anchors parsed from %r" % text)
    return out


def _anim_kwargs(anim_set, refresh_script):
    kw = {}
    if anim_set:
        kw["anim_set"] = str(anim_set)
    return kw


def _sample_logged(kind, name, frames, anim_set=None, cap=12):
    """Sample logged poses at anchor frames for animate(..., verify=True)."""
    ns = _animate_ns()
    unique = sorted(set(int(f) for f in (frames or [])))
    samples = []
    for f in unique[:max(0, cap)]:
        kw = {}
        if anim_set:
            kw["anim_set"] = str(anim_set)
        try:
            if kind == "rot":
                value = ns["read_rot"](str(name), f, **kw)
            elif kind == "pos":
                value = ns["read_pos"](str(name), f, **kw)
            else:
                value = ns["read_value"](str(name), f, **kw)
        except Exception as e:
            value = {"frame": f, "error": "%s: %s" % (type(e).__name__, e)}
        samples.append(value)
    return {"samples": samples, "requested": len(unique),
            "sampled": len(samples), "truncated": len(unique) > len(samples)}


def t_animate_rot(name, anchors, ease="cosine", relative=True,
                  anim_set=None, sparse=True, verify=False,
                  refresh_script=False):
    """Key a rotation animation on a transform control."""
    ns = _animate_ns(refresh_script)
    result = ns["animate_rot"](str(name),
                               _parse_anchors(anchors, 3), ease=str(ease),
                               relative=bool(relative),
                               sparse=bool(sparse), **_anim_kwargs(
                                   anim_set, refresh_script))
    if verify:
        frames = [a[0] for a in _parse_anchors(anchors, 3)]
        result = {"result": result,
                  "verify": _sample_logged("rot", str(name), frames,
                                           anim_set)}
    return result


def t_animate_pos(name, anchors, ease="cosine", relative=True,
                  anim_set=None, sparse=True, verify=False,
                  refresh_script=False):
    """Key a position animation on a transform control."""
    ns = _animate_ns(refresh_script)
    result = ns["animate_pos"](str(name),
                               _parse_anchors(anchors, 3), ease=str(ease),
                               relative=bool(relative),
                               sparse=bool(sparse), **_anim_kwargs(
                                   anim_set, refresh_script))
    if verify:
        frames = [a[0] for a in _parse_anchors(anchors, 3)]
        result = {"result": result,
                  "verify": _sample_logged("pos", str(name), frames,
                                           anim_set)}
    return result


def t_animate_value(name, anchors, ease="cosine", anim_set=None,
                    sparse=True, verify=False, refresh_script=False):
    """Key a float/stereo value control (flexes)."""
    ns = _animate_ns(refresh_script)
    result = ns["animate_value"](str(name),
                                 _parse_anchors(anchors, 1), ease=str(ease),
                                 sparse=bool(sparse), **_anim_kwargs(
                                     anim_set, refresh_script))
    if verify:
        frames = [a[0] for a in _parse_anchors(anchors, 1)]
        result = {"result": result,
                  "verify": _sample_logged("value", str(name), frames,
                                           anim_set)}
    return result


def t_key_rot(name, frame, pitch=0.0, yaw=0.0, roll=0.0, relative=True,
              anim_set=None, refresh_script=False):
    """Single-frame rotation key on a transform control."""
    ns = _animate_ns(refresh_script)
    return ns["key_rot"](str(name), int(frame), float(pitch), float(yaw),
                         float(roll), relative=bool(relative),
                         **_anim_kwargs(anim_set, refresh_script))


def t_key_pos(name, frame, dx=0.0, dy=0.0, dz=0.0, relative=True,
              anim_set=None, refresh_script=False):
    """Single-frame position key on a transform control."""
    ns = _animate_ns(refresh_script)
    return ns["key_pos"](str(name), int(frame), float(dx), float(dy),
                         float(dz), relative=bool(relative),
                         **_anim_kwargs(anim_set, refresh_script))


def t_key_value(name, frame, value, anim_set=None, refresh_script=False):
    """Single-frame value/flex key (stereo aware)."""
    ns = _animate_ns(refresh_script)
    return ns["key_value"](str(name), int(frame), float(value),
                           **_anim_kwargs(anim_set, refresh_script))


def t_read_rot(name, frame, anim_set=None):
    """Read logged orientation at a frame as Euler degrees."""
    out = _animate_ns()["read_rot"](str(name), int(frame),
                                    **_anim_kwargs(anim_set, False))
    if isinstance(out, dict):
        out["units"] = "degrees"
        out["space"] = "local"
    return out


def t_read_pos(name, frame, anim_set=None):
    """Read logged position at a frame."""
    out = _animate_ns()["read_pos"](str(name), int(frame),
                                    **_anim_kwargs(anim_set, False))
    if isinstance(out, dict):
        out["space"] = "local"
    return out


def t_audit_anim(name, anim_set=None, max_frames=12, full=False):
    """Compact log-health summary; full=True returns every frame."""
    kw = _anim_kwargs(anim_set, False)
    kw["max_frames"] = int(max_frames)
    kw["full"] = bool(full)
    return _animate_ns()["audit_anim"](str(name), **kw)


def t_animate_batch(plan, undo_desc=None, refresh_script=False,
                    verify=False):
    """Write a whole animation plan (list of op dicts) in one call."""
    ns = _animate_ns(refresh_script)
    data = _parse_ops(plan, "plan")
    if isinstance(data, dict) and "ops" in data:
        ops = data["ops"]
    else:
        ops = data
    if not isinstance(ops, list):
        raise ValueError("batch plan must be a list of ops")
    result = ns["animate_batch"](ops, undo_desc=undo_desc)
    if verify:
        checks = []
        for op in ops[:8]:
            kind = str(op.get("op", "rot"))
            name = str(op.get("name", ""))
            frames = [a[0] for a in (op.get("anchors") or [])]
            checks.append({
                "name": name, "op": kind,
                "samples": _sample_logged(kind, name, frames,
                                          op.get("anim_set"), cap=6),
            })
        result = {"result": result, "verify": checks}
    return result


# ---------------------------------------------------------------------------
# Session save
# ---------------------------------------------------------------------------
def t_save_session(path=None):
    """Save the current document. Returns {'saved': True, 'path': str}.

    This SFM build's SaveDocument binding is malformed for the bool
    forceSilent arg (both kwarg and positional raise RuntimeError), so
    the single-arg overload is used: SaveDocument(filename) - silent on
    success. Live-verified: the .dmx mtime updates. Confirm via the
    file's mtime after calling.
    """
    if path is None or str(path).strip() == "":
        raise ValueError("session path required, e.g. the full path of "
                         "the running session's .dmx")
    p = str(path)
    sfmApp.SaveDocument(p)
    return {"saved": True, "path": p}


# ---------------------------------------------------------------------------
# Consolidated tools (v0.3): the redundant thin wrappers are still available
# bridge-side for internal use and batch_call, but the MCP surface exposes
# these three families instead.
# ---------------------------------------------------------------------------
def _cap_list(value, cap):
    if isinstance(value, list):
        return value[:cap]
    if isinstance(value, dict):
        return dict((k, (v[:cap] if isinstance(v, list) else v))
                    for k, v in value.items())
    return value


def t_list_elements(kind="all", limit=50):
    """List scene models, lights and/or cameras in one compact response."""
    if not sfmApp.HasDocument():
        raise ToolError(
            "no_document",
            "no document open; call open_session(path) with an absolute "
            ".dmx path, or open a session in SFM first")
    kind = str(kind or "all").lower()
    cap = max(0, int(limit))
    out = {}
    if kind in ("all", "model", "models"):
        out["models"] = _cap_list(t_list_models(), cap)
    if kind in ("all", "light", "lights"):
        out["lights"] = _cap_list(t_list_lights(), cap)
    if kind in ("all", "camera", "cameras"):
        out["cameras"] = _cap_list(t_list_cameras(), cap)
    if not out:
        raise ValueError("kind must be all|model|light|camera (got %r)" % kind)
    out["scope"] = "animation_sets"
    out["note"] = ("session elements only; world/map geometry is not "
                   "listed, so 0 is not proof the map is empty")
    return out


def t_remove_element(kind, name):
    """Remove a model, light or camera and its animation set."""
    kind = str(kind or "").lower()
    if kind in ("model", "models"):
        return t_remove_model(str(name))
    if kind in ("light", "lights"):
        return t_remove_light(str(name))
    if kind in ("camera", "cameras"):
        return t_remove_camera(str(name))
    raise ValueError("kind must be model|light|camera (got %r)" % kind)


def t_animate(op, name, anchors, ease="cosine", relative=True,
              sparse=True, anim_set=None, verify=False):
    """Key rotation/position/value; one-op shortcut for key_* tools."""
    op = str(op or "").lower()
    if op in ("rot", "rotation", "rotate"):
        return t_animate_rot(str(name), anchors, ease=ease,
                             relative=bool(relative), sparse=bool(sparse),
                             anim_set=anim_set, verify=bool(verify))
    if op in ("pos", "position"):
        return t_animate_pos(str(name), anchors, ease=ease,
                             relative=bool(relative), sparse=bool(sparse),
                             anim_set=anim_set, verify=bool(verify))
    if op in ("value", "flex"):
        return t_animate_value(str(name), anchors, ease=ease,
                               sparse=bool(sparse), anim_set=anim_set,
                               verify=bool(verify))
    raise ValueError("op must be rot|pos|value (got %r)" % op)


# ---------------------------------------------------------------------------
# Batched reads / one-call overview (token optimization, v0.2)
# ---------------------------------------------------------------------------
_BATCH_READ_TOOLS = frozenset((
    "ping", "session_info", "list_animation_sets", "list_dags", "find_dag",
    "get_selection", "get_transform", "get_flex", "list_lights",
    "list_cameras", "list_models", "list_elements", "read_rot", "read_pos",
    "audit_anim",
    "anim_set_select_status", "material_ops", "bodygroup_ops",
))


def _batch_read_allowed(name, args):
    if name not in _BATCH_READ_TOOLS:
        return False
    op = str((args or {}).get("op", "") or "").lower()
    if name == "material_ops":
        return op in ("", "list_skins", "list_materials", "get_skin",
                      "list_overrides")
    if name == "bodygroup_ops":
        return op in ("", "list")
    return True


def _parse_ops(value, label):
    """Accept a native list/dict or a JSON string of either."""
    if isinstance(value, (list, tuple, dict)):
        return value
    try:
        return json.loads(str(value))
    except Exception as e:
        raise ValueError("%s must be a JSON list: %s" % (label, e))


def t_batch_call(ops, stop_on_error=False):
    """Run several read-only bridge tools in one request."""
    data = _parse_ops(ops, "ops")
    if isinstance(data, dict) and "ops" in data:
        data = data["ops"]
    if not isinstance(data, list):
        raise ValueError("ops must be a JSON list of {tool, args}")
    out = []
    for item in data:
        name = str((item or {}).get("tool", ""))
        args = (item or {}).get("args") or {}
        if not _batch_read_allowed(name, args):
            out.append({"tool": name, "ok": False,
                        "error": "not a read-only batch tool: %s" % name,
                        "error_code": "not_batch_readable"})
            if stop_on_error:
                break
            continue
        resp = _execute({"tool": name, "args": args})
        entry = {"tool": name, "ok": bool(resp.get("ok"))}
        if resp.get("ok"):
            entry["data"] = resp.get("data")
        else:
            entry["error"] = resp.get("error", "unknown error")
            entry["error_code"] = resp.get("error_code", "tool_error")
            tb = resp.get("traceback")
            if tb:
                _blog("batch_call %s failed: %s" % (name, tb))
        out.append(entry)
        if stop_on_error and not entry["ok"]:
            break
    return out


def _state_id(session, counts, sets):
    """Compact token for "this scene at this moment".

    Changes with the document, head time, map or element counts. Used only
    to let the agent tell a cached read from a stale one; it is not a
    content hash of every pose.
    """
    if not isinstance(session, dict):
        session = {}
    if not isinstance(counts, dict):
        counts = {}
    parts = [
        str(session.get("movie_name") or ""),
        str(session.get("head_time_frames") or ""),
        str(session.get("map") or ""),
        str(len(sets) if isinstance(sets, list) else "?"),
    ]
    for key in ("models", "lights", "cameras"):
        parts.append(str(counts.get(key)))
    raw = "|".join(parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _pose_fields(el):
    """Position/orientation for one control, in local space."""
    pos = _read_vec_attr(el, "valuePosition")
    if pos is None:
        pos = _read_vec_attr(el, "position")
    ori = _read_vec_attr(el, "valueOrientation")
    if ori is None:
        ori = _read_vec_attr(el, "orientation")
    return pos, ori


def _scene_manifest(name_filter="", only_set="", cap=200):
    """Controls and current pose for the session, in one retained read.

    This is the discovery shortcut: names and pose together, so the agent
    does not walk list_dags + get_transform one control at a time.
    """
    needle = str(name_filter or "").lower()
    only = str(only_set or "")
    sets_out = []
    total = 0
    returned = 0
    truncated = False
    for shot, sname, s in _get_anim_sets():
        if only and sname != only:
            continue
        try:
            items = list(s.controls)
        except Exception:
            try:
                items = [s.controls[i] for i in range(s.controls.Count())]
            except Exception:
                items = []
        total += len(items)
        controls = []
        for c in items:
            cname = _name_or_none(c)
            if needle and needle not in str(cname or "").lower():
                continue
            if returned >= cap:
                truncated = True
                break
            info = _dag_info(c)
            info["position"], info["orientation"] = _pose_fields(c)
            controls.append(info)
            returned += 1
        sets_out.append({"shot": shot, "name": sname,
                         "controls_total": len(items),
                         "returned": len(controls),
                         "controls": controls})
        if truncated:
            break
    return {"space": "local", "filter": str(name_filter or ""),
            "limit": cap, "returned": returned, "total_controls": total,
            "truncated": truncated, "animation_sets": sets_out}


def t_scene_snapshot(filter="", limit=20, detail="summary"):
    """Health + session + sets + counts + filtered dags in one compact read.

    detail="manifest" also returns every control with its current local
    pose (position/orientation), so callers can start posing without a
    list_dags + get_transform walk. detail="pose" restricts the manifest
    to the current animation set. The manifest is capped at 200 controls.
    """
    detail = str(detail or "summary").lower()
    if detail not in ("summary", "manifest", "pose"):
        raise ValueError("detail must be summary|manifest|pose")
    out = {}

    def safe(key, fn):
        try:
            out[key] = fn()
        except Exception as e:
            out[key] = "error: %s" % e

    if not sfmApp.HasDocument():
        return {
            "ping": t_ping(),
            "session": t_session_info(),
            "counts": None,
            "animation_sets": [],
            "dags": None,
            "state_id": None,
            "detail": detail,
            "next": (
                "No document is open. Call paths() to list the sessions "
                "folder, ask the user which .dmx to use, then call "
                "open_session(path) with an absolute path. "
                "NewDocument/LoadMap do not open an existing scene or "
                "attach a map in this build."),
        }

    safe("ping", t_ping)
    safe("session", t_session_info)
    try:
        sets = [{"shot": shot, "name": name}
                for shot, name, _el in _get_anim_sets()]
    except Exception as e:
        sets = "error: %s" % e
    out["animation_sets"] = sets

    def _counts():
        counts = {"animation_sets": len(sets) if isinstance(sets, list)
                  else None}
        for key, fn in (("models", t_list_models), ("lights", t_list_lights),
                        ("cameras", t_list_cameras)):
            try:
                value = fn()
                count = None
                if isinstance(value, list):
                    count = len(value)
                elif isinstance(value, dict):
                    for field in ("total", "count"):
                        if field in value:
                            count = value[field]
                            break
                    if count is None:
                        for item in value.values():
                            if isinstance(item, list):
                                count = len(item)
                                break
                counts[key] = count
            except Exception as e:
                counts[key] = "error: %s" % e
        return counts

    safe("counts", _counts)
    if isinstance(out.get("counts"), dict):
        out["counts"]["scope"] = "animation_set_elements"
        out["counts"]["note"] = "not world/map geometry"
    out["state_id"] = _state_id(out.get("session"), out.get("counts"), sets)
    out["detail"] = detail

    if detail in ("manifest", "pose"):
        only = ""
        if detail == "pose":
            session = out.get("session")
            if isinstance(session, dict):
                only = str(session.get("current_animation_set") or "")
            if not only and isinstance(sets, list) and sets:
                only = str(sets[0].get("name") or "")
        try:
            out["manifest"] = _scene_manifest(
                name_filter=filter, only_set=only)
        except Exception as e:
            out["manifest"] = "error: %s" % e
    else:
        safe("dags", lambda: t_list_dags(
            None, limit=int(limit), filter=str(filter or "")))
    return out


TOOL_TABLE = {
    "ping": t_ping,
    "session_info": t_session_info,
    "open_session": t_open_session,
    "attach_map": t_attach_map,
    "list_animation_sets": t_list_animation_sets,
    "list_dags": t_list_dags,
    "find_dag": t_find_dag,
    "select": t_select,
    "get_selection": t_get_selection,
    "get_transform": t_get_transform,
    "move": t_move,
    "rotate": t_rotate,
    "set_flex": t_set_flex,
    "get_flex": t_get_flex,
    "material_ops": t_material_ops,
    "bodygroup_ops": t_bodygroup_ops,
    "run_console_command": t_run_console_command,
    "set_head_time": t_set_head_time,
    "refresh_frame": t_refresh_frame,
    "execute_python": t_execute_python,
    "spawn_light": t_spawn_light,
    "remove_light": t_remove_light,
    "list_lights": t_list_lights,
    "spawn_camera": t_spawn_camera,
    "remove_camera": t_remove_camera,
    "list_cameras": t_list_cameras,
    "spawn_model": t_spawn_model,
    "create_model": t_create_model,
    "remove_model": t_remove_model,
    "list_models": t_list_models,
    "apply_native_rig": t_apply_native_rig,
    "anim_set_select_status": t_anim_set_select_status,
    "animate_rot": t_animate_rot,
    "animate_pos": t_animate_pos,
    "animate_value": t_animate_value,
    "key_rot": t_key_rot,
    "key_pos": t_key_pos,
    "key_value": t_key_value,
    "read_rot": t_read_rot,
    "read_pos": t_read_pos,
    "audit_anim": t_audit_anim,
    "animate_batch": t_animate_batch,
    "save_session": t_save_session,
    "batch_call": t_batch_call,
    "scene_snapshot": t_scene_snapshot,
    "list_elements": t_list_elements,
    "remove_element": t_remove_element,
    "animate": t_animate,
}


# ---------------------------------------------------------------------------
# Dispatch (main thread only)
# ---------------------------------------------------------------------------
def _execute(payload):
    tool = payload.get("tool")
    args = payload.get("args") or {}
    fn = TOOL_TABLE.get(tool)
    if fn is None:
        return {
            "ok": False,
            "error": "unknown tool: %s" % tool,
            "error_code": "unknown_tool",
            "available": sorted(TOOL_TABLE.keys()),
        }
    try:
        return {"ok": True, "data": to_jsonable(fn(**args))}
    except Exception as e:
        response = {
            "ok": False,
            "error": "%s: %s" % (type(e).__name__, e),
            "traceback": traceback.format_exc(),
        }
        code = getattr(e, "code", None)
        if not code:
            text = str(e).lower()
            if "no document" in text:
                code = "no_document"
            elif isinstance(e, KeyError) or "not found" in text:
                code = "not_found"
            elif isinstance(e, ValueError):
                code = "invalid_argument"
            else:
                code = "tool_error"
        response["error_code"] = code
        data = getattr(e, "data", None)
        if data is not None:
            response["data"] = data
        return response


def _retry_deferred(payload, response_q, attempt):
    """Retry an operation after its queued native bootstrap has run."""
    try:
        response = _execute(payload)
    except Exception:
        response = {"ok": False, "error": traceback.format_exc(),
                    "error_code": "tool_error"}
    if (response.get("error_code") == "native_track_bootstrap_queued" and
            attempt < 3):
        QtCore.QTimer.singleShot(
            500, lambda: _retry_deferred(payload, response_q, attempt + 1))
        return
    response_q.put(response)


def _pump():
    while True:
        try:
            payload, response_q = _WORK.get_nowait()
        except Queue.Empty:
            return
        try:
            response = _execute(payload)
            if response.get("error_code") == "native_track_bootstrap_queued":
                # Return from the pump before the native QAction runs.  A
                # later timer retries the original request on the main thread.
                QtCore.QTimer.singleShot(
                    500, lambda: _retry_deferred(payload, response_q, 1))
            else:
                response_q.put(response)
        except Exception:
            # never let one bad response kill the pump
            traceback.print_exc()


# ---------------------------------------------------------------------------
# Socket layer (background threads only; never touches sfm/vs objects)
# ---------------------------------------------------------------------------
class _Handler(SocketServer.StreamRequestHandler):
    def handle(self):
        with _CLIENTS_LOCK:
            _CLIENTS.add(self.connection)
        try:
            while True:
                try:
                    line = self.rfile.readline()
                except Exception:
                    return
                if not line:
                    return
                try:
                    payload = json.loads(line)
                except Exception:
                    resp = {"ok": False, "error": "invalid JSON request",
                            "error_code": "invalid_request"}
                else:
                    response_q = Queue.Queue()
                    _WORK.put((payload, response_q))
                    try:
                        resp = response_q.get(timeout=REQUEST_TIMEOUT)
                    except Queue.Empty:
                        resp = {
                            "ok": False,
                            "error": "bridge main-thread timeout (%ss) - SFM "
                                     "may be blocked or busy" % REQUEST_TIMEOUT,
                            "error_code": "bridge_timeout",
                        }
                try:
                    self.wfile.write(json.dumps(resp) + "\n")
                    self.wfile.flush()
                except Exception:
                    return
        finally:
            with _CLIENTS_LOCK:
                _CLIENTS.discard(self.connection)


class _Server(SocketServer.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def _close_clients():
    """Close live client sockets so a reload is visible immediately.

    Without this, a client that holds a long-lived socket (the Python 3 MCP
    server does) keeps waiting on the old handler until the request timeout.
    """
    with _CLIENTS_LOCK:
        clients = list(_CLIENTS)
        _CLIENTS.clear()
    for client in clients:
        try:
            client.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass
        try:
            client.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Runtime controls used by the SFM MCP Config menu
# ---------------------------------------------------------------------------
def _status():
    return {
        "active": bool(getattr(__builtin__, "_SFM_MCP_ACTIVE", False)),
        "host": HOST,
        "port": int(PORT),
        "autoinit": bool(_load_bridge_config().get("autoinit", True)),
        "poll_ms": POLL_MS,
        "version": VERSION,
    }


def _stop():
    global _TIMER, _SERVER
    _close_clients()
    if _TIMER is not None:
        try:
            _TIMER.stop()
        except Exception:
            pass
    if _SERVER is not None:
        try:
            _SERVER.shutdown()
            _SERVER.server_close()
        except Exception:
            pass
    _TIMER = None
    _SERVER = None
    _bb_set("_SFM_MCP_ACTIVE", False)
    _bb_set("_SFM_MCP_TIMER", None)
    _bb_set("_SFM_MCP_SERVER", None)
    _blog("stop: bridge stopped")
    return _status()


def _restart():
    _stop()
    _start()
    return _status()


def _set_port(value):
    global PORT
    value = int(value)
    if value < 1 or value > 65535:
        raise ValueError("port must be between 1 and 65535")
    config = _load_bridge_config()
    config["port"] = value
    config.setdefault("autoinit", True)
    _save_bridge_config(config)
    PORT = value
    return _status()


def _set_autoinit(enabled):
    config = _load_bridge_config()
    config["autoinit"] = bool(enabled)
    config.setdefault("port", PORT)
    _save_bridge_config(config)
    return _status()


# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------
def _start():
    global _TIMER, _SERVER

    _blog("start: invoked (active=%s, version=%s)" %
          (getattr(__builtin__, "_SFM_MCP_ACTIVE", False), VERSION))
    if getattr(__builtin__, "_SFM_MCP_ACTIVE", False):
        # v0.1.1 hot-reload: stop the previous instance, keep going.
        _close_clients()
        try:
            if _PREV_TIMER is not None:
                _PREV_TIMER.stop()
                _blog("start: previous timer stopped")
        except Exception as e:
            _blog("start: prev timer stop error: %s" % e)
        try:
            if _PREV_SERVER is not None:
                _PREV_SERVER.shutdown()
                _PREV_SERVER.server_close()
                _blog("start: previous server stopped")
        except Exception as e:
            _blog("start: prev server stop error: %s" % e)
        print("SFM MCP bridge: previous instance stopped; reloading...")

    _SERVER = _Server((HOST, PORT), _Handler)
    _blog("start: server bound to %s:%d" % (HOST, PORT))
    t = threading.Thread(target=_SERVER.serve_forever)
    t.daemon = True
    t.start()
    _blog("start: serve thread running")

    _TIMER = QtCore.QTimer()
    _TIMER.timeout.connect(_pump)
    _TIMER.start(POLL_MS)
    _blog("start: pump timer started (%dms)" % POLL_MS)

    _bb_set("_SFM_MCP_ACTIVE", True)
    _bb_set("_SFM_MCP_TIMER", _TIMER)
    _bb_set("_SFM_MCP_SERVER", _SERVER)
    _blog("start: OK - listening on %s:%d" % (HOST, PORT))
    print(" --- SFM MCP bridge listening on %s:%d --- " % (HOST, PORT))
    print(" Tools: %s" % ", ".join(sorted(TOOL_TABLE.keys())))


# ---------------------------------------------------------------------------
# Namespace normalization
# ---------------------------------------------------------------------------
# When this file is execfile'd from a context where globals() and
# locals() are DISTINCT dicts (both SFM's Script Editor script runner and
# the autorun hook's find_module frame do this), module-level definitions
# land in locals() while function bodies resolve names through globals()
# - producing NameErrors like "_blog is not defined" inside _start().
# Copy every module-level name into globals() so function bodies see
# them under either exec semantic. Under a normal module import this is
# a harmless self-assignment.
_l = dict(locals())
_EXEC_DUNDERS = ("__name__", "__file__", "__doc__", "__builtins__",
                 "__package__", "__path__", "__loader__")
# v0.4.1 fix: the old per-key loop rebound `_l` through globals() when
# `_k` hit '_l' on a second exec into the same namespace (autoinit +
# hot-reload), then read stale keys and raised KeyError: '_k'. Snapshot
# once, filter in place, update in one shot - no rebinding mid-iteration.
for _k in _EXEC_DUNDERS:
    _l.pop(_k, None)
_l.pop("_l", None)
globals().update(_l)


_bb_set("_SFM_MCP_CONTROL", {
    "status": _status,
    "run": _start,
    "stop": _stop,
    "restart": _restart,
    "set_port": _set_port,
    "set_autoinit": _set_autoinit,
})

# v0.2: helper signatures changed (audit_anim, read_value). Hot-reloading
# the bridge must re-read tools/*.py instead of reusing namespaces cached
# by an older bridge instance.
for _helper_ns in ("_SFM_MCP_MATERIAL_OPS_NS", "_SFM_MCP_LIGHT_SPAWN_NS",
                   "_SFM_MCP_CAMERA_SPAWN_NS", "_SFM_MCP_MODEL_SPAWN_NS",
                   "_SFM_MCP_ANIM_SET_SELECT_NS", "_SFM_MCP_ANIMATE_NS"):
    _bb_set(_helper_ns, None)

try:
    _blog("exec: bridge script executing (python %s)" % sys.version.split()[0])
    if os.environ.get("SFM_MCP_NO_AUTOSTART", "") != "1":
        _start()
except Exception:
    _blog("exec: FAILED to start")
    try:
        _blog(traceback.format_exc())
    except Exception:
        pass
    print("SFM MCP bridge: FAILED to start (port %d in use by something "
          "else, or reload raced). If a previous instance is still bound, "
          "wait a second and re-run this execfile." % PORT)
    traceback.print_exc()
