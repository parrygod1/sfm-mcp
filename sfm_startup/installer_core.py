# -*- coding: utf-8 -*-
"""Cross-platform SFM MCP installation core.

This file intentionally uses only Python 2/3 standard-library modules so the
same code can run from the external Python 3 repo installer and from SFM's
embedded Python 2.7 menu scripts.
"""

from __future__ import print_function

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time


BEGIN_MARKER = "# BEGIN SFM MCP"
END_MARKER = "# END SFM MCP"
MENU_NAMES = ("Install.py", "Repair.py", "Uninstall.py", "Config.py")
RUNTIME_MARKER = ".sfm-mcp-runtime"
REQUIRED_RUNTIME_FILES = (
    "sfm_bridge.py",
    "sfm_mcp_server.py",
    "requirements.txt",
    "config.example.py",
)
RUNTIME_OPTIONAL_FILES = ("README.md", "opencode.jsonc.example")
RUNTIME_DIRECTORIES = ("tools", "sfm_startup")


def _abs(path):
    return os.path.abspath(os.path.expanduser(str(path)))


def _ensure_dir(path):
    if not os.path.isdir(path):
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
            return json.load(handle)
    except Exception:
        return default if default is not None else {}


def default_mcp_dir(kind="repo"):
    """Return a per-user runtime location without client-specific paths."""
    override = os.environ.get("SFM_MCP_DIR", "")
    if override:
        return _abs(override)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "SFM-MCP", kind)
    if sys.platform == "darwin":
        return os.path.expanduser(
            os.path.join("~", "Library", "Application Support", "SFM-MCP",
                         kind))
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser(
        os.path.join("~", ".local", "share"))
    return os.path.join(base, "SFM-MCP", kind)


def validate_sfm_dir(path):
    path = _abs(path)
    if not os.path.isdir(path):
        raise RuntimeError("SFM game folder does not exist: " + path)
    usermod = os.path.join(path, "usermod")
    if not os.path.isdir(usermod):
        raise RuntimeError("not an SFM game folder (missing usermod): " + path)
    if sys.platform == "win32":
        exe = os.path.join(path, "sfm.exe")
        if not os.path.isfile(exe):
            raise RuntimeError("not an SFM game folder (missing sfm.exe): "
                               + path)
    return path


def validate_runtime(path):
    path = _abs(path)
    for name in REQUIRED_RUNTIME_FILES:
        candidate = os.path.join(path, name)
        if not os.path.isfile(candidate):
            raise RuntimeError("runtime is missing %s: %s" % (name, path))
    if not os.path.isdir(os.path.join(path, "tools")):
        raise RuntimeError("runtime is missing tools/: " + path)
    return path


def _ignore_runtime(path, names):
    ignored = []
    for name in names:
        if name in ("__pycache__", ".git", "logs", "shots", "tmp", ".tmp"):
            ignored.append(name)
        elif name.endswith((".pyc", ".pyo", ".mdmp", ".dmp")):
            ignored.append(name)
        elif name in ("config.py", "opencode.jsonc"):
            ignored.append(name)
    return ignored


def _copy_runtime_payload(source, target):
    """Copy only the runtime payload, never tests/docs/logs/screenshots."""
    _ensure_dir(target)
    for name in REQUIRED_RUNTIME_FILES + RUNTIME_OPTIONAL_FILES:
        candidate = os.path.join(source, name)
        if os.path.isfile(candidate):
            shutil.copy2(candidate, os.path.join(target, name))
    for name in RUNTIME_DIRECTORIES:
        candidate = os.path.join(source, name)
        if os.path.isdir(candidate):
            shutil.copytree(candidate, os.path.join(target, name),
                            ignore=_ignore_runtime)


def copy_runtime(source, target, kind):
    """Copy a repo/Workshop bundle into an installer-owned runtime folder."""
    source = validate_runtime(source)
    target = _abs(target)
    if os.path.normcase(source) == os.path.normcase(target):
        return source

    if os.path.exists(target):
        owned = os.path.isfile(os.path.join(target, RUNTIME_MARKER))
        entries = []
        try:
            entries = [name for name in os.listdir(target)
                       if name != RUNTIME_MARKER]
        except Exception:
            pass
        if entries and not owned:
            raise RuntimeError(
                "runtime folder is not empty and was not created by this "
                "installer: " + target)
        shutil.rmtree(target)

    _ensure_dir(os.path.dirname(target))
    staging = target + ".installing-%d" % os.getpid()
    backup = target + ".old-%d" % int(time.time())
    try:
        if os.path.exists(staging):
            shutil.rmtree(staging)
        _copy_runtime_payload(source, staging)
        _write(os.path.join(staging, RUNTIME_MARKER),
               "kind=%s\nsource=%s\n" % (kind, source))
        if os.path.exists(target):
            os.rename(target, backup)
        os.rename(staging, target)
        if os.path.exists(backup):
            shutil.rmtree(backup)
    finally:
        if os.path.exists(staging):
            shutil.rmtree(staging)
    return target


def _state_paths(game):
    state_dir = os.path.join(game, "sfmmcp")
    return {
        "state_dir": state_dir,
        "state": os.path.join(state_dir, "install_state.json"),
        "marker": os.path.join(state_dir, "sfm_mcp_home.txt"),
        "installer": os.path.join(state_dir, "installer.py"),
        "connection": os.path.join(state_dir, "mcp-connection.json"),
        "command": os.path.join(state_dir, "mcp-command.txt"),
        "startup": os.path.join(game, "usermod", "scripts", "sfm",
                                "sfm_init.py"),
        "menu": os.path.join(game, "workshop", "scripts", "sfm", "mainmenu",
                             "SFM MCP"),
    }


def write_marker(game, runtime):
    paths = _state_paths(game)
    _write(paths["marker"], runtime + "\n")
    return paths["marker"]


def install_startup_hook(game, runtime):
    paths = _state_paths(game)
    block = '''%s
try:
    import os
    import json
    _sfm_mcp_marker = os.path.join(
        os.getcwd(), "sfmmcp", "sfm_mcp_home.txt")
    _sfm_mcp_home = open(_sfm_mcp_marker).read().strip()
    _sfm_mcp_config = os.path.join(
        os.getcwd(), "sfmmcp", "bridge_config.json")
    try:
        _sfm_mcp_autoinit = bool(json.load(
            open(_sfm_mcp_config)).get("autoinit", True))
    except Exception:
        _sfm_mcp_autoinit = True
    if _sfm_mcp_autoinit:
        execfile(os.path.join(_sfm_mcp_home, "sfm_bridge.py"))
except Exception:
    import traceback
    try:
        print "sfm-mcp: bridge startup failed"
        traceback.print_exc()
    except Exception:
        pass
%s
''' % (BEGIN_MARKER, END_MARKER)
    pattern = re.compile(re.escape(BEGIN_MARKER) + r".*?" +
                         re.escape(END_MARKER), re.S)
    text = _read(paths["startup"])
    text = pattern.sub("", text).rstrip()
    if not text:
        text = "# Initial Script after SFM started up"
    _write(paths["startup"], text + "\n\n" + block)
    return paths["startup"]


def remove_startup_hook(game):
    paths = _state_paths(game)
    if not os.path.isfile(paths["startup"]):
        return False
    pattern = re.compile(re.escape(BEGIN_MARKER) + r".*?" +
                         re.escape(END_MARKER), re.S)
    before = _read(paths["startup"])
    after = pattern.sub("", before).rstrip() + "\n"
    _write(paths["startup"], after)
    return before != after


def install_menu_scripts(game, runtime):
    paths = _state_paths(game)
    source_menu = os.path.join(runtime, "sfm_startup", "menu", "SFM MCP")
    _ensure_dir(paths["menu"])
    for name in MENU_NAMES:
        source = os.path.join(source_menu, name)
        if not os.path.isfile(source):
            raise RuntimeError("runtime is missing menu script: " + source)
        shutil.copy2(source, os.path.join(paths["menu"], name))
    shutil.copy2(os.path.join(runtime, "sfm_startup", "installer_core.py"),
                 paths["installer"])
    return paths["menu"]


def ensure_config(runtime, game, default_session=""):
    path = os.path.join(runtime, "config.py")
    existing = _read(path)
    session_match = re.search(
        r"^\s*DEFAULT_SESSION\s*=\s*(.+?)\s*$", existing, re.M)
    session = default_session
    if session_match and not default_session:
        session = session_match.group(1)
    text = '''# -*- coding: utf-8 -*-
"""Generated by the SFM MCP installer. Machine-local paths."""

import os

MCP_HOME = %r
SFM_GAME_DIR = %r
SFM_EXE = os.path.join(SFM_GAME_DIR, "sfm.exe")
DEFAULT_SESSION = %s
''' % (runtime, game, session or "''")
    _write(path, text)
    return path


def detect_python3():
    override = os.environ.get("SFM_MCP_PYTHON", "")
    candidates = []
    if override:
        candidates.append((override, []))
    candidates.extend((("py", ["-3"]), ("python3", []), ("python", [])))
    for command, prefix in candidates:
        try:
            code = "import sys;sys.exit(0 if sys.version_info[0]==3 else 1)"
            subprocess.check_call([command] + prefix + ["-c", code],
                                  stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE)
            return command, prefix
        except Exception:
            continue
    return "py", ["-3"]


def write_mcp_connection(game, runtime, python_command=None,
                         python_prefix=None):
    paths = _state_paths(game)
    if python_command is None:
        python_command, python_prefix = detect_python3()
    if python_prefix is None:
        python_prefix = []
    server = os.path.join(runtime, "sfm_mcp_server.py")
    value = {
        "mcpServers": {
            "sfm": {
                "command": python_command,
                "args": list(python_prefix) + [server],
            }
        }
    }
    _write_json(paths["connection"], value)
    _write_json(os.path.join(runtime, "mcp-connection.json"), value)
    command = " ".join([python_command] + list(python_prefix) +
                       ['"%s"' % server])
    _write(paths["command"], command + "\n")
    return paths["connection"]


def _write_state(game, kind, source, runtime, installed=True):
    paths = _state_paths(game)
    value = {
        "kind": kind,
        "source": source,
        "runtime": runtime,
        "sfm_dir": game,
        "installed": bool(installed),
    }
    _write_json(paths["state"], value)
    return value


def ensure_bridge_config(game):
    path = os.path.join(game, "sfmmcp", "bridge_config.json")
    config = _load_json(path, {})
    config.setdefault("port", 7250)
    config.setdefault("autoinit", True)
    _write_json(path, config)
    return path


def install_common(game, kind, source, runtime, python_command=None,
                   python_prefix=None, default_session=""):
    game = validate_sfm_dir(game)
    runtime = validate_runtime(runtime)
    write_marker(game, runtime)
    ensure_bridge_config(game)
    install_startup_hook(game, runtime)
    install_menu_scripts(game, runtime)
    ensure_config(runtime, game, default_session=default_session)
    connection = write_mcp_connection(game, runtime, python_command,
                                      python_prefix)
    state = _write_state(game, kind, source, runtime, installed=True)
    return {
        "kind": kind,
        "source": source,
        "runtime": runtime,
        "sfm_dir": game,
        "marker": _state_paths(game)["marker"],
        "connection": connection,
        "state": state,
    }


def install_repo(repo_root, sfm_dir, mcp_dir=None, in_place=False,
                 python_command=None, python_prefix=None,
                 default_session=""):
    repo_root = validate_runtime(repo_root)
    sfm_dir = validate_sfm_dir(sfm_dir)
    if in_place:
        if mcp_dir:
            raise ValueError("--in-place and --mcp-dir are mutually exclusive")
        runtime = repo_root
    else:
        runtime = copy_runtime(repo_root, mcp_dir or default_mcp_dir("repo"),
                               "repo")
    if python_command is None:
        command, prefix = sys.executable, []
    else:
        command = python_command
        prefix = python_prefix or []
    return install_common(sfm_dir, "repo", repo_root, runtime,
                          command, prefix, default_session)


def install_workshop(bundle_root, sfm_dir, mcp_dir=None,
                     python_command=None, python_prefix=None,
                     default_session=""):
    bundle_root = validate_runtime(bundle_root)
    sfm_dir = validate_sfm_dir(sfm_dir)
    runtime = copy_runtime(bundle_root, mcp_dir or default_mcp_dir("workshop"),
                           "workshop")
    if python_command is None:
        command, prefix = detect_python3()
    else:
        command = python_command
        prefix = python_prefix or []
    return install_common(sfm_dir, "workshop", bundle_root, runtime,
                          command, prefix, default_session)


def repair(game, python_command=None, python_prefix=None):
    game = validate_sfm_dir(game)
    paths = _state_paths(game)
    state = _load_json(paths["state"])
    if not state.get("runtime"):
        raise RuntimeError("no installation state found; run Install first")
    kind = state.get("kind", "repo")
    source = state.get("source", "")
    runtime = state.get("runtime")
    if kind == "workshop" and source and os.path.isdir(source):
        runtime = copy_runtime(source, runtime, "workshop")
    return install_common(game, kind, source, runtime,
                          python_command, python_prefix)


def uninstall(game):
    game = validate_sfm_dir(game)
    paths = _state_paths(game)
    removed = remove_startup_hook(game)
    for key in ("marker", "connection", "command"):
        try:
            os.remove(paths[key])
        except Exception:
            pass
    state = _load_json(paths["state"])
    if state:
        state["installed"] = False
        _write_json(paths["state"], state)
    # Keep menu scripts, installer copy, state and runtime so Repair remains
    # available. Client configuration is never modified.
    return {"startup_removed": removed,
            "menu_kept": os.path.isdir(paths["menu"]),
            "runtime_kept": bool(state.get("runtime"))}


def _workshop_bundle_from_menu(menu_file):
    addon = os.path.abspath(os.path.join(
        os.path.dirname(menu_file), "..", "..", ".."))
    return os.path.join(addon, "sfm_mcp")


def _find_core(game, menu_file, allow_prompt=True):
    paths = _state_paths(game)
    candidates = [paths["installer"]]
    home = os.environ.get("SFM_MCP_HOME", "")
    if home:
        candidates.append(os.path.join(home, "sfm_startup",
                                       "installer_core.py"))
    marker = _read(paths["marker"]).strip()
    if marker:
        candidates.append(os.path.join(marker, "sfm_startup",
                                       "installer_core.py"))
    candidates.append(os.path.join(_workshop_bundle_from_menu(menu_file),
                                   "sfm_startup", "installer_core.py"))
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    if not allow_prompt:
        return None
    from PySide import QtGui
    selected = QtGui.QFileDialog.getExistingDirectory(
        None, "Select the sfm-mcp repo or Workshop sfm_mcp folder", game)
    if selected:
        for candidate in (
                os.path.join(selected, "sfm_startup", "installer_core.py"),
                os.path.join(selected, "sfm_mcp", "sfm_startup",
                             "installer_core.py")):
            if os.path.isfile(candidate):
                return candidate
    return None


def run(mode, menu_file, game_dir=None):
    """Entry point used by the SFM Scripts-menu wrappers."""
    from PySide import QtGui
    game = validate_sfm_dir(game_dir or os.getcwd())
    paths = _state_paths(game)
    state = _load_json(paths["state"])

    if mode == "uninstall":
        answer = QtGui.QMessageBox.question(
            None, "SFM MCP Uninstall",
            "Disable the SFM MCP bridge and remove its startup marker?\n\n"
            "The menu scripts and runtime will remain so Repair can "
            "re-enable them.",
            QtGui.QMessageBox.Yes | QtGui.QMessageBox.No)
        if answer != QtGui.QMessageBox.Yes:
            return {"cancelled": True}
        result = uninstall(game)
        QtGui.QMessageBox.information(None, "SFM MCP", "Bridge uninstalled.")
        return result

    core = _find_core(game, menu_file, allow_prompt=(mode == "install"))
    if core is None:
        QtGui.QMessageBox.critical(
            None, "SFM MCP", "Could not locate installer_core.py")
        return {"error": "installer core not found"}

    namespace = {"__name__": "sfm_mcp_installer", "__file__": core}
    execfile(core, namespace)

    if mode == "repair":
        try:
            result = namespace["repair"](game)
            QtGui.QMessageBox.information(
                None, "SFM MCP", "Installation repaired.\n\nRuntime:\n" +
                result["runtime"])
            return result
        except Exception as exc:
            QtGui.QMessageBox.critical(None, "SFM MCP", str(exc))
            return {"error": str(exc)}

    if mode != "install":
        raise ValueError("unknown installer mode: " + str(mode))

    # Reinstall from remembered state when possible.
    try:
        if state.get("source") and state.get("runtime"):
            if state.get("kind") == "workshop":
                result = namespace["install_workshop"](
                    state["source"], game, state["runtime"])
            else:
                result = namespace["install_repo"](
                    state["source"], game, state["runtime"])
        else:
            workshop = _workshop_bundle_from_menu(menu_file)
            if os.path.isfile(os.path.join(workshop, "sfm_bridge.py")):
                source = workshop
                kind = "workshop"
            else:
                from PySide import QtGui
                source = QtGui.QFileDialog.getExistingDirectory(
                    None, "Select the downloaded sfm-mcp repo", game)
                if not source:
                    return {"cancelled": True}
                kind = "repo"
            default_dir = namespace["default_mcp_dir"](kind)
            runtime, ok = QtGui.QInputDialog.getText(
                None, "SFM MCP runtime location",
                "Where should the MCP files be installed?", text=default_dir)
            if not ok or not str(runtime).strip():
                return {"cancelled": True}
            runtime = namespace["_abs"](str(runtime))
            if kind == "workshop":
                result = namespace["install_workshop"](
                    source, game, runtime)
            else:
                result = namespace["install_repo"](
                    source, game, runtime)
        QtGui.QMessageBox.information(
            None, "SFM MCP", "Installation complete.\n\nRuntime:\n" +
            result["runtime"] + "\n\nMCP connection:\n" +
            result["connection"])
        return result
    except Exception as exc:
        QtGui.QMessageBox.critical(None, "SFM MCP", str(exc))
        return {"error": str(exc)}
