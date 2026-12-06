# -*- coding: utf-8 -*-
"""SFM MCP installation core (Steam Workshop only).

The Workshop addon is the runtime: it is never copied, so Steam updates take
effect on the next SFM launch. This module writes only per-user state:

    %LOCALAPPDATA%\\SFM-MCP\\
        bin\\launcher.py          stable MCP entry point
        config.py                 machine paths
        bridge_config.json        port / autoinit
        install.json              installed version + paths
        mcp-connection.json       client snippet
        venv\\                     Python 3 environment
        logs\\

It runs from Python 3 (tests) and from SFM's Python 2.7 menu scripts, so it
uses only the standard library and Python 2-compatible syntax.

Nothing is written into the game folder: the addon, its menu scripts and its
autoinit entry are Steam-owned. Uninstalling only disables autostart; it
never deletes settings. Unsubscribing removes the addon but leaves settings,
and Repair treats both cases separately.
"""

from __future__ import print_function

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

MENU_NAMES = ("Install.py", "Repair.py", "Uninstall.py", "Config.py")
REQUIRED_BUNDLE_FILES = (
    "sfm_bridge.py",
    "sfm_mcp_server.py",
    "requirements.txt",
    "sfm_startup/installer_core.py",
    "sfm_startup/launcher.py",
)
WORKSHOP_ID = "3400621327"
WORKSHOP_URL = ("https://steamcommunity.com/sharedfiles/filedetails/?id=" +
                WORKSHOP_ID)
STEAM_URL = "steam://url/CommunityFilePage/" + WORKSHOP_ID


# ---------------------------------------------------------------------------
# Small filesystem helpers
# ---------------------------------------------------------------------------
def _abs(path):
    return os.path.abspath(os.path.expanduser(str(path)))


def _ensure_dir(path):
    if path and not os.path.isdir(path):
        os.makedirs(path)


def _read(path, default=""):
    try:
        with open(path, "r") as handle:
            return handle.read()
    except Exception:
        return default


def _write(path, text):
    _ensure_dir(os.path.dirname(path))
    with open(path, "w") as handle:
        handle.write(text)


def _write_json(path, value):
    _write(path, json.dumps(value, indent=2, sort_keys=True) + "\n")


def _load_json(path, default=None):
    try:
        with open(path, "r") as handle:
            value = json.load(handle)
        if isinstance(value, dict):
            return value
    except Exception:
        pass
    return default if default is not None else {}


def _sha256(path):
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            digest.update(handle.read())
    except Exception:
        return ""
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# Locations
# ---------------------------------------------------------------------------
def default_state_dir():
    """Per-user state folder; never inside the game or the addon."""
    override = os.environ.get("SFM_MCP_STATE_DIR", "")
    if override:
        return _abs(override)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "SFM-MCP")
    if sys.platform == "darwin":
        return os.path.expanduser(
            os.path.join("~", "Library", "Application Support", "SFM-MCP"))
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser(
        os.path.join("~", ".local", "share"))
    return os.path.join(base, "SFM-MCP")


def addon_dir(game):
    return os.path.join(_abs(game), "workshop", "sfm_mcp")


def bundle_from_menu(menu_file):
    """<game>\\workshop\\scripts\\sfm\\mainmenu\\SFM MCP\\Install.py"""
    addon = os.path.abspath(os.path.join(
        os.path.dirname(menu_file), "..", "..", "..", ".."))
    return os.path.join(addon, "sfm_mcp")


def _state_paths(state):
    state = _abs(state)
    return {
        "state": state,
        "launcher": os.path.join(state, "bin", "launcher.py"),
        "config": os.path.join(state, "config.py"),
        "bridge_config": os.path.join(state, "bridge_config.json"),
        "install": os.path.join(state, "install.json"),
        "connection": os.path.join(state, "mcp-connection.json"),
        "requirements": os.path.join(state, "requirements.sha256"),
        "venv": os.path.join(state, "venv"),
        "logs": os.path.join(state, "logs"),
    }


# ---------------------------------------------------------------------------
# Validation and detection
# ---------------------------------------------------------------------------
def validate_game(path):
    path = _abs(path)
    if not os.path.isdir(path):
        raise RuntimeError("SFM game folder does not exist: " + path)
    if not os.path.isdir(os.path.join(path, "usermod")):
        raise RuntimeError("not an SFM game folder (missing usermod): " + path)
    if sys.platform == "win32":
        if not os.path.isfile(os.path.join(path, "sfm.exe")):
            raise RuntimeError("not an SFM game folder (missing sfm.exe): " +
                               path)
    return path


def validate_bundle(path):
    path = _abs(path)
    for name in REQUIRED_BUNDLE_FILES:
        candidate = os.path.join(path, *name.split("/"))
        if not os.path.isfile(candidate):
            raise RuntimeError("addon is missing %s: %s" % (name, path))
    if not os.path.isdir(os.path.join(path, "tools")):
        raise RuntimeError("addon is missing tools/: " + path)
    return path


def detect_autoinit(game):
    """Report whether KiwifruitDev's Autoinit Manager is installed.

    Read-only. SFM MCP never edits sfm_init.py or enables the manager; this
    only decides whether to show the 'add this addon' prompt.
    """
    path = os.path.join(_abs(game), "workshop", "scripts", "sfm",
                        "sfm_init_local.py")
    installed = os.path.isfile(path)
    if installed:
        try:
            with open(path, "r") as handle:
                installed = handle.readline().strip().startswith(
                    "# SFM Autoinit Script")
        except Exception:
            installed = False
    return {"installed": bool(installed),
            "path": path if installed else "",
            "workshop_url": WORKSHOP_URL,
            "steam_url": STEAM_URL}


def detect_python3():
    """Return (command, prefix) for a Python >= 3.10, or None."""
    override = os.environ.get("SFM_MCP_PYTHON", "")
    candidates = []
    if override:
        candidates.append((override, []))
    candidates.extend((("py", ["-3"]), ("python3", []), ("python", [])))
    code = ("import sys;sys.exit(0 if sys.version_info >= (3, 10) else 1)")
    for command, prefix in candidates:
        try:
            subprocess.check_call(
                [command] + prefix + ["-c", code],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            return command, prefix
        except Exception:
            continue
    return None


def addon_version(bundle):
    value = _load_json(os.path.join(bundle, "version.json"))
    return str(value.get("version") or "0")


# ---------------------------------------------------------------------------
# Python environment
# ---------------------------------------------------------------------------
def _venv_python(state):
    if sys.platform == "win32":
        return os.path.join(state, "venv", "Scripts", "python.exe")
    return os.path.join(state, "venv", "bin", "python")


def _run_logged(command, log_path):
    _ensure_dir(os.path.dirname(log_path))
    with open(log_path, "a") as handle:
        handle.write("\n$ %s\n" % " ".join(command))
        handle.flush()
        try:
            subprocess.check_call(command, stdout=handle,
                                  stderr=subprocess.STDOUT,
                                  cwd=os.path.dirname(log_path) or None)
        except Exception as exc:
            raise RuntimeError(
                "command failed: %s\nSee %s" % (" ".join(command), log_path))


def ensure_environment(state, bundle, python_command, python_prefix,
                       create_venv=True):
    """Create the venv if needed and install changed requirements.

    Returns the Python executable used for the MCP server. With
    create_venv=False (tests) the provided interpreter is used as-is.
    """
    paths = _state_paths(state)
    if not create_venv:
        if not python_command:
            raise RuntimeError("no Python 3 interpreter supplied")
        return python_command

    venv_python = _venv_python(state)
    if not os.path.isfile(venv_python):
        if not python_command:
            found = detect_python3()
            if not found:
                raise RuntimeError(
                    "Python 3.10 or newer is required. Install it from "
                    "https://www.python.org/downloads/ and run Install again.")
            python_command, python_prefix = found
        _run_logged(
            [python_command] + list(python_prefix or []) +
            ["-m", "venv", paths["venv"]],
            os.path.join(paths["logs"], "install.log"))
        if not os.path.isfile(venv_python):
            raise RuntimeError("venv creation did not produce " +
                               venv_python)

    requirements = os.path.join(bundle, "requirements.txt")
    current = _sha256(requirements)
    recorded = _read(paths["requirements"]).strip()
    if current and current != recorded:
        _run_logged(
            [venv_python, "-m", "pip", "install", "-r", requirements],
            os.path.join(paths["logs"], "install.log"))
        _write(paths["requirements"], current + "\n")
    return venv_python


# ---------------------------------------------------------------------------
# Generated files
# ---------------------------------------------------------------------------
def ensure_config(state, game, default_session=""):
    paths = _state_paths(state)
    existing = _read(paths["config"])
    match = re.search(r"^\s*DEFAULT_SESSION\s*=\s*(.+?)\s*$", existing, re.M)
    if not default_session and match:
        default_session = match.group(1)
    text = '''# -*- coding: utf-8 -*-
"""Generated by the SFM MCP Workshop installer. Machine-local paths."""

import os

SFM_GAME_DIR = %r
SFM_EXE = os.path.join(SFM_GAME_DIR, "sfm.exe")
DEFAULT_SESSION = %s
''' % (_abs(game), default_session or "''")
    _write(paths["config"], text)
    return paths["config"]


def ensure_bridge_config(state, enable_autoinit=False):
    paths = _state_paths(state)
    config = _load_json(paths["bridge_config"])
    config.setdefault("port", 7250)
    config.setdefault("autoinit", True)
    if enable_autoinit:
        config["autoinit"] = True
    _write_json(paths["bridge_config"], config)
    return config


def write_launcher(state, bundle):
    paths = _state_paths(state)
    source = os.path.join(bundle, "sfm_startup", "launcher.py")
    if not os.path.isfile(source):
        raise RuntimeError("addon is missing sfm_startup/launcher.py")
    _ensure_dir(os.path.dirname(paths["launcher"]))
    shutil.copy2(source, paths["launcher"])
    return paths["launcher"]


def write_connection(state, python_path, launcher_path):
    paths = _state_paths(state)
    value = {
        "mcpServers": {
            "sfm": {
                "command": python_path,
                "args": [launcher_path],
            }
        }
    }
    _write_json(paths["connection"], value)
    return paths["connection"]


def write_install_state(state, game, bundle, version, python_path,
                        autoinit):
    paths = _state_paths(state)
    value = {
        "channel": "workshop",
        "game": _abs(game),
        "addon": _abs(bundle),
        "version": version,
        "python": python_path,
        "state": _abs(state),
        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "autoinit_installed": bool(autoinit.get("installed")),
    }
    _write_json(paths["install"], value)
    return value


# ---------------------------------------------------------------------------
# Public operations
# ---------------------------------------------------------------------------
def install_workshop(game, bundle_root=None, state=None, python_command=None,
                     python_prefix=None, create_venv=True,
                     default_session="", enable_autoinit=False):
    """Install/reinstall per-user state for the Workshop addon.

    Never writes into the game folder and never copies the addon.
    enable_autoinit=True is used by the explicit Install action; Repair
    preserves the user's current autoinit choice.
    """
    game = validate_game(game)
    bundle = validate_bundle(bundle_root or addon_dir(game))
    state = _abs(state or default_state_dir())
    paths = _state_paths(state)
    for key in ("state", "logs"):
        _ensure_dir(paths[key])
    _ensure_dir(os.path.dirname(paths["launcher"]))

    venv_python = ensure_environment(
        state, bundle, python_command, python_prefix,
        create_venv=create_venv)
    write_launcher(state, bundle)
    ensure_config(state, game, default_session=default_session)
    bridge_config = ensure_bridge_config(
        state, enable_autoinit=enable_autoinit)
    version = addon_version(bundle)
    autoinit = detect_autoinit(game)
    connection = write_connection(state, venv_python, paths["launcher"])
    install_state = write_install_state(
        state, game, bundle, version, venv_python, autoinit)
    return {
        "ok": True,
        "channel": "workshop",
        "game": game,
        "addon": bundle,
        "version": version,
        "state": state,
        "python": venv_python,
        "launcher": paths["launcher"],
        "connection": connection,
        "bridge_config": bridge_config,
        "autoinit": autoinit,
        "install_state": install_state,
    }


def repair(game, state=None, bundle_root=None, python_command=None,
           python_prefix=None, create_venv=True):
    """Recreate missing state; never recreate the addon.

    Unsubscribing removes the addon but leaves %LOCALAPPDATA%\\SFM-MCP
    untouched, so a Resubscribe + Repair restores the setup. If the addon is
    missing this returns addon_missing and keeps the existing state.
    """
    state = _abs(state or default_state_dir())
    bundle = _abs(bundle_root or addon_dir(game))
    if not os.path.isfile(os.path.join(bundle, "sfm_mcp_server.py")):
        return {
            "ok": False,
            "addon_missing": True,
            "game": _abs(game),
            "addon": bundle,
            "state": state,
            "state_kept": os.path.isdir(state),
            "message": (
                "The SFM MCP Workshop addon is not installed. Subscribe to "
                "it again, restart SFM, then run Repair. Your settings in "
                + state + " were not changed."),
        }
    return install_workshop(
        game, bundle, state=state, python_command=python_command,
        python_prefix=python_prefix, create_venv=create_venv)


def _stop_state_processes(state):
    """Best-effort stop of MCP server processes running from state\\venv.

    Windows only. Returns the number of processes asked to stop. The MCP
    client may relaunch the server, so uninstall retries the delete once.
    """
    state = _abs(state)
    venv = os.path.join(state, "venv")
    if os.name != "nt" or not os.path.isdir(venv):
        return 0
    root = os.environ.get("SystemRoot", r"C:\Windows")
    powershell = os.path.join(root, "System32", "WindowsPowerShell", "v1.0",
                              "powershell.exe")
    if not os.path.isfile(powershell):
        powershell = "powershell.exe"
    safe = state.replace("'", "''")
    script = (
        "$p = '%s'; "
        "Get-Process -ErrorAction SilentlyContinue | "
        "Where-Object { $_.Path -and $_.Path.StartsWith($p, "
        "[System.StringComparison]::OrdinalIgnoreCase) } | "
        "ForEach-Object { Stop-Process -Id $_.Id -Force "
        "-ErrorAction SilentlyContinue; $_.Id }" % safe)
    try:
        proc = subprocess.Popen(
            [powershell, "-NoProfile", "-NonInteractive", "-WindowStyle",
             "Hidden", "-Command", script],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=0x08000000)
        out = proc.communicate()[0]
    except Exception:
        return 0
    if hasattr(out, "decode"):
        out = out.decode("utf-8", "replace")
    count = len([line for line in str(out).splitlines() if line.strip()])
    if count:
        time.sleep(0.8)
    return count


def _remove_state(state):
    """Stop the MCP server, delete the state folder, retry once."""
    for _attempt in (0, 1):
        if not os.path.isdir(state):
            return True
        _stop_state_processes(state)
        shutil.rmtree(state, ignore_errors=True)
    return not os.path.isdir(state)


def uninstall(game, state=None, remove_local=False):
    """Disable autostart; settings and the addon stay unless asked."""
    state = _abs(state or default_state_dir())
    paths = _state_paths(state)
    if os.path.isdir(state) and not remove_local:
        config = _load_json(paths["bridge_config"])
        config.setdefault("port", 7250)
        config["autoinit"] = False
        _write_json(paths["bridge_config"], config)

    removed = False
    if remove_local:
        removed = _remove_state(state)

    remnants = []
    if remove_local and not removed and os.path.isdir(state):
        try:
            remnants = sorted(os.listdir(state))
        except Exception:
            remnants = []
    venv_only = (remove_local and not removed and len(remnants) == 1 and
                 remnants[0].lower() == "venv")

    if not remove_local:
        settings_kept = True
        message = (
            "Autostart disabled. Unsubscribe in Steam to remove the addon; "
            "settings remain in " + state + ".")
    elif removed:
        settings_kept = False
        message = (
            "Autostart disabled. Local settings and the Python environment "
            "were deleted from " + state + ". Unsubscribe in Steam to "
            "remove the Workshop addon.")
    elif venv_only:
        settings_kept = False
        message = (
            "Autostart disabled. Local settings were deleted. The Python "
            "environment remains at " + state + "\\venv because it is in "
            "use; close your IDE or agent that is using SFM MCP, then "
            "delete that folder.")
    else:
        settings_kept = True
        message = (
            "Autostart disabled. Some local files could not be deleted from "
            + state + " (still in use): " + ", ".join(remnants) +
            ". Close SFM and your IDE or agent that is using SFM MCP, then "
            "run Uninstall again.")

    return {
        "ok": True,
        "autoinit_disabled": True,
        "state": state,
        "settings_kept": settings_kept,
        "state_removed": removed,
        "venv_kept": venv_only,
        "remnants": remnants,
        "addon_kept": True,
        "message": message,
    }


def status(game, state=None):
    """Read-only install status used by Repair/Config and tests."""
    game = _abs(game)
    state = _abs(state or default_state_dir())
    paths = _state_paths(state)
    install_state = _load_json(paths["install"])
    bundle = addon_dir(game)
    addon_present = os.path.isfile(
        os.path.join(bundle, "sfm_mcp_server.py"))
    config = _load_json(paths["bridge_config"])
    return {
        "ok": addon_present,
        "game": game,
        "addon": bundle,
        "addon_present": addon_present,
        "addon_version": (addon_version(bundle) if addon_present else ""),
        "installed_version": install_state.get("version", ""),
        "state": state,
        "state_present": os.path.isdir(state),
        "venv_present": os.path.isfile(_venv_python(state)),
        "config_present": os.path.isfile(paths["config"]),
        "connection_present": os.path.isfile(paths["connection"]),
        "port": int(config.get("port", 7250)),
        "autoinit": bool(config.get("autoinit", True)),
        "autoinit_manager": detect_autoinit(game),
    }


# ---------------------------------------------------------------------------
# SFM Scripts-menu entry point
# ---------------------------------------------------------------------------
def _copy_connection_to_clipboard(text):
    try:
        from PySide import QtGui
        QtGui.QApplication.clipboard().setText(text)
        return True
    except Exception:
        return False


def _open_url(url):
    try:
        from PySide import QtCore, QtGui
        return QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))
    except Exception:
        return False


def _ask_autoinit(game):
    autoinit = detect_autoinit(game)
    if autoinit["installed"]:
        return autoinit
    from PySide import QtGui
    answer = QtGui.QMessageBox.question(
        None, "SFM MCP",
        "Autoinit Manager is not installed.\n\n"
        "SFM MCP uses it to start the bridge when SFM launches. Without it, "
        "start the bridge from Scripts > SFM MCP > Config > Run.\n\n"
        "Open its Workshop page now?",
        QtGui.QMessageBox.Yes | QtGui.QMessageBox.No)
    if answer == QtGui.QMessageBox.Yes:
        _open_url(STEAM_URL)
    return detect_autoinit(game)


def _show_install_result(result):
    from PySide import QtGui
    connection = _read(result["connection"])
    _copy_connection_to_clipboard(connection)

    dialog = QtGui.QDialog()
    dialog.setWindowTitle("SFM MCP")
    dialog.resize(560, 430)
    layout = QtGui.QVBoxLayout(dialog)

    label = QtGui.QLabel(
        "SFM MCP is set up.\n\n"
        "Addon:  %s\n"
        "State:  %s\n"
        "Python: %s\n\n"
        "The MCP client connection snippet was copied to the clipboard:"
        % (result["addon"], result["state"], result["python"]), dialog)
    label.setWordWrap(True)
    layout.addWidget(label)

    text = QtGui.QTextEdit(dialog)
    text.setReadOnly(True)
    text.setPlainText(connection)
    text.setMinimumHeight(150)
    layout.addWidget(text)

    row = QtGui.QHBoxLayout()
    row.addStretch(1)
    ok = QtGui.QPushButton("OK", dialog)
    ok.clicked.connect(dialog.accept)
    row.addWidget(ok)
    layout.addLayout(row)

    dialog.exec_()


def _install(game, bundle, default_session=""):
    from PySide import QtGui
    found = detect_python3()
    if found is None:
        QtGui.QMessageBox.critical(
            None, "SFM MCP",
            "Python 3.10 or newer is required for the MCP server.\n\n"
            "Install it from https://www.python.org/downloads/ and run "
            "Install again.")
        return {"error": "python3 missing"}
    autoinit = _ask_autoinit(game)
    try:
        result = install_workshop(
            game, bundle, python_command=found[0], python_prefix=found[1],
            default_session=default_session, enable_autoinit=True)
    except Exception as exc:
        QtGui.QMessageBox.critical(None, "SFM MCP", str(exc))
        return {"error": str(exc)}
    if not autoinit["installed"]:
        from PySide import QtGui as _QtGui
        _QtGui.QMessageBox.warning(
            None, "SFM MCP",
            "Setup finished, but autostart is not available until Autoinit "
            "Manager is installed. Restart SFM after subscribing; no need "
            "to run Install again.")
    _show_install_result(result)
    return result


def run(mode, menu_file=None, game_dir=None):
    """Entry point used by the four SFM Scripts-menu wrappers.

    SFM executes mainmenu scripts without __file__, so wrappers pass None and
    the addon is resolved from the game folder (or SFM_MCP_HOME in dev).
    """
    from PySide import QtGui
    game = validate_game(game_dir or os.getcwd())
    bundle = os.environ.get("SFM_MCP_HOME") or (
        bundle_from_menu(menu_file) if menu_file else addon_dir(game))

    if mode == "install":
        try:
            bundle = validate_bundle(bundle)
        except Exception as exc:
            QtGui.QMessageBox.critical(None, "SFM MCP", str(exc))
            return {"error": str(exc)}
        return _install(game, bundle)

    if mode == "repair":
        result = repair(game, bundle_root=bundle)
        if not result.get("ok"):
            QtGui.QMessageBox.warning(
                None, "SFM MCP", result.get("message", "Repair failed."))
        else:
            _show_install_result(result)
        return result

    if mode == "uninstall":
        # Always disable autostart on uninstall; no keep/disable question.
        result = uninstall(game)
        answer = QtGui.QMessageBox.question(
            None, "SFM MCP Uninstall",
            "Autostart has been disabled.\n\n"
            "Also delete local settings and the Python environment?\n\n"
            "Close your IDE or agent that is using SFM MCP first. If the "
            "MCP server is still running, the Python environment cannot be "
            "deleted.\n\n"
            "This removes:\n%s\n\nChoose No to keep them for later."
            % result["state"],
            QtGui.QMessageBox.Yes | QtGui.QMessageBox.No)
        if answer == QtGui.QMessageBox.Yes:
            result = uninstall(game, remove_local=True)
        QtGui.QMessageBox.information(None, "SFM MCP", result["message"])
        return result

    raise ValueError("unknown installer mode: " + str(mode))
