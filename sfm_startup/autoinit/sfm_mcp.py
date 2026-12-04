# SFM MCP startup entry for KiwifruitDev's Autoinit Manager.
#
# Shipped in the Workshop addon as:
#   <game>\workshop\scripts\sfm\autoinit\sfm_mcp.py
#
# Autoinit Manager executes this file at SFM startup. It only resolves the
# runtime and execs sfm_bridge.py; all logic lives in the runtime so Workshop
# updates take effect without touching this file.
#
# Dev override (checked first): SFM_MCP_HOME points at a repo checkout.
# Runtime precedence otherwise: <game>\workshop\sfm_mcp.
#
# This file intentionally uses Python 2 syntax: it runs inside SFM.

import os
import time
import traceback

BRIDGE = "sfm_bridge.py"


def _state_dir():
    path = os.environ.get("SFM_MCP_STATE_DIR", "")
    if path:
        return path
    base = os.environ.get("LOCALAPPDATA", "")
    if not base:
        base = os.path.expanduser(os.path.join("~", ".local", "share"))
    return os.path.join(base, "SFM-MCP")


def _log(message):
    try:
        directory = os.path.join(_state_dir(), "logs")
        if not os.path.isdir(directory):
            os.makedirs(directory)
        with open(os.path.join(directory, "autorun.log"), "a") as handle:
            handle.write("%s %s\n" %
                         (time.strftime("%Y-%m-%d %H:%M:%S"), message))
    except Exception:
        pass


def _runtime():
    game = os.getcwd()
    candidates = []
    home = os.environ.get("SFM_MCP_HOME", "")
    if home:
        candidates.append(home)
    candidates.append(os.path.join(game, "workshop", "sfm_mcp"))
    try:
        marker = os.path.join(game, "sfmmcp", "sfm_mcp_home.txt")
        if os.path.isfile(marker):
            candidates.append(open(marker).read().strip())
    except Exception:
        pass
    for candidate in candidates:
        if candidate and os.path.isfile(os.path.join(candidate, BRIDGE)):
            return candidate
    return ""


def _config():
    try:
        import json
        path = os.path.join(_state_dir(), "bridge_config.json")
        with open(path) as handle:
            value = json.load(handle)
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


try:
    import __builtin__
except ImportError:  # pragma: no cover - Py3 only used by tests
    import builtins as __builtin__

if getattr(__builtin__, "_SFM_MCP_ACTIVE", False):
    _log("autoinit: bridge already active; skipping")
else:
    runtime = _runtime()
    if not runtime:
        _log("autoinit: runtime not found (workshop addon missing?)")
        print("sfm-mcp: runtime not found - is the Workshop addon installed?")
    elif not _config().get("autoinit", True):
        _log("autoinit: disabled by bridge_config.json")
    else:
        _log("autoinit: executing bridge from %s" % runtime)
        try:
            execfile(os.path.join(runtime, BRIDGE))
            _log("autoinit: bridge executed")
        except Exception as exc:
            _log("autoinit: bridge FAILED: %s" % exc)
            _log(traceback.format_exc())
            print("sfm-mcp: bridge failed to start - see logs/autorun.log")
