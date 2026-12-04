# -*- coding: utf-8 -*-
"""Stable MCP entry point for SFM MCP.

Installed by the Workshop installer at:
    %LOCALAPPDATA%\\SFM-MCP\\bin\\launcher.py
and referenced by mcp-connection.json. It survives Workshop addon updates:
it resolves the current runtime, reconciles Python dependencies, and then
runs the runtime's sfm_mcp_server.py.

Runtime precedence:
    1. SFM_MCP_HOME environment variable (development checkout)
    2. state/dev.json {"runtime": "..."} (development override)
    3. <game>\\workshop\\sfm_mcp (Steam-managed Workshop addon)
"""

import hashlib
import json
import os
import runpy
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.path.dirname(HERE)


def _state_dir():
    return os.environ.get("SFM_MCP_STATE_DIR") or STATE_DIR


def _read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            value = json.load(handle)
        return value if isinstance(value, dict) else (default or {})
    except Exception:
        return default or {}


def _state_value(key):
    return _read_json(os.path.join(_state_dir(), "install.json")).get(key) or ""


def _runtime():
    home = os.environ.get("SFM_MCP_HOME", "")
    if home and os.path.isfile(os.path.join(home, "sfm_mcp_server.py")):
        return os.path.abspath(home)
    dev = _read_json(os.path.join(_state_dir(), "dev.json"))
    runtime = dev.get("runtime", "")
    if runtime and os.path.isfile(
            os.path.join(runtime, "sfm_mcp_server.py")):
        return os.path.abspath(runtime)
    game = os.environ.get("SFM_MCP_GAME_DIR") or _state_value("game")
    if game:
        addon = os.path.join(game, "workshop", "sfm_mcp")
        if os.path.isfile(os.path.join(addon, "sfm_mcp_server.py")):
            return addon
    return ""


def _in_state_venv():
    venv = os.path.join(_state_dir(), "venv")
    try:
        return os.path.commonpath(
            [os.path.abspath(sys.prefix), os.path.abspath(venv)]
        ) == os.path.abspath(venv)
    except Exception:
        return False


def _requirements_hash(runtime):
    path = os.path.join(runtime, "requirements.txt")
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            digest.update(handle.read())
    except Exception:
        return ""
    return digest.hexdigest()


def _reconcile_requirements(runtime):
    """Install changed requirements once, only inside the managed venv."""
    requirements = os.path.join(runtime, "requirements.txt")
    if not os.path.isfile(requirements):
        return
    current = _requirements_hash(runtime)
    stamp = os.path.join(_state_dir(), "requirements.sha256")
    try:
        with open(stamp, "r", encoding="utf-8") as handle:
            recorded = handle.read().strip()
    except Exception:
        recorded = ""
    if not current or current == recorded:
        return
    if not _in_state_venv():
        sys.stderr.write(
            "sfm-mcp: requirements changed but this Python is not the "
            "managed venv; run Scripts > SFM MCP > Repair.\n")
        return
    try:
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "-r", requirements])
    except Exception as exc:
        sys.stderr.write("sfm-mcp: dependency install failed: %s\n" % exc)
        return
    try:
        with open(stamp, "w", encoding="utf-8") as handle:
            handle.write(current + "\n")
    except Exception:
        pass


def main():
    runtime = _runtime()
    if not runtime:
        sys.stderr.write(
            "sfm-mcp: runtime not found. Subscribe to the SFM MCP Workshop "
            "addon, or set SFM_MCP_HOME to a development checkout.\n")
        return 2
    state = _state_dir()
    os.environ["SFM_MCP_HOME"] = runtime
    os.environ["SFM_MCP_STATE_DIR"] = state
    os.environ["SFM_MCP_CONFIG"] = os.path.join(state, "config.py")
    game = os.environ.get("SFM_MCP_GAME_DIR") or _state_value("game")
    if game:
        os.environ["SFM_MCP_GAME_DIR"] = game
    _reconcile_requirements(runtime)
    sys.path.insert(0, runtime)
    runpy.run_path(os.path.join(runtime, "sfm_mcp_server.py"),
                   run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
