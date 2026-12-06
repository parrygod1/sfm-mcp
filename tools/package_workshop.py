# -*- coding: utf-8 -*-
"""Build the Steam Workshop addon tree for SFM MCP.

Output is exactly what gets published:

    <out>/
      scripts/sfm/autoinit/sfm_mcp.py
      scripts/sfm/mainmenu/SFM MCP/{Install,Repair,Uninstall,Config}.py
      sfm_mcp/
        sfm_bridge.py, sfm_mcp_server.py, requirements.txt, version.json
        tools/
        docs/
        agent/AGENTS.md, agent/skills/<id>/SKILL.md
        sfm_startup/{installer_core.py,launcher.py}

The repo itself is never modified. Run from the repo root:

    py -3 tools/package_workshop.py            # writes artifacts/
    py -3 tools/package_workshop.py --out build/workshop
"""

import argparse
import json
import os
import shutil
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUT = os.path.join(REPO, "artifacts")

RUNTIME_FILES = ("sfm_bridge.py", "sfm_mcp_server.py", "requirements.txt")
RUNTIME_DIRS = ("docs",)
TOOL_EXCLUDE = {"list_sfm_windows.py", "minimize_sfm_windows.py",
                "package_workshop.py"}
STARTUP_FILES = ("installer_core.py", "launcher.py")
SKIP_DIRS = {"__pycache__", ".git", "ghidra", "tests", "logs", "shots",
             "tmp", ".tmp", ".ghidra-home"}
SKIP_EXTS = {".pyc", ".pyo", ".mdmp", ".dmp"}
VERSION_FILE = os.path.join(REPO, "VERSION")
MANIFEST = {
    "name": "sfm-mcp",
    "schema": 1,
    "description": "Model Context Protocol bridge for Source Filmmaker",
}


def read_version():
    """Return the release version from the root VERSION file."""
    try:
        with open(VERSION_FILE, "r", encoding="utf-8") as handle:
            version = handle.read().strip()
    except OSError:
        raise SystemExit("missing version file: " + VERSION_FILE)
    if not version:
        raise SystemExit("empty version file: " + VERSION_FILE)
    return version


def _ignore(_directory, names):
    return [name for name in names
            if name in SKIP_DIRS or os.path.splitext(name)[1] in SKIP_EXTS]


def _copy_file(source, target):
    target_dir = os.path.dirname(target)
    if not os.path.isdir(target_dir):
        os.makedirs(target_dir)
    shutil.copy2(source, target)


def _copy_tree(source, target):
    shutil.copytree(source, target, ignore=_ignore)


def build(out):
    out = os.path.abspath(out)
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(out)

    runtime = os.path.join(out, "sfm_mcp")
    os.makedirs(runtime)

    for name in RUNTIME_FILES:
        source = os.path.join(REPO, name)
        if not os.path.isfile(source):
            raise SystemExit("missing runtime file: " + name)
        _copy_file(source, os.path.join(runtime, name))

    for name in RUNTIME_DIRS:
        source = os.path.join(REPO, name)
        if not os.path.isdir(source):
            raise SystemExit("missing runtime directory: " + name)
        _copy_tree(source, os.path.join(runtime, name))

    version = read_version()
    manifest = {"name": MANIFEST["name"], "schema": MANIFEST["schema"],
                "version": version, "description": MANIFEST["description"]}
    with open(os.path.join(runtime, "version.json"), "w",
              encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2)
        handle.write("\n")

    tools_src = os.path.join(REPO, "tools")
    tools_dst = os.path.join(runtime, "tools")
    os.makedirs(tools_dst)
    for name in sorted(os.listdir(tools_src)):
        if (name.endswith(".py") and name not in TOOL_EXCLUDE
                and os.path.isfile(os.path.join(tools_src, name))):
            _copy_file(os.path.join(tools_src, name),
                       os.path.join(tools_dst, name))

    startup = os.path.join(runtime, "sfm_startup")
    os.makedirs(startup)
    for name in STARTUP_FILES:
        source = os.path.join(REPO, "sfm_startup", name)
        if not os.path.isfile(source):
            raise SystemExit("missing startup file: " + name)
        _copy_file(source, os.path.join(startup, name))

    agent = os.path.join(runtime, "agent")
    os.makedirs(agent)
    _copy_file(os.path.join(REPO, "AGENTS.md"),
               os.path.join(runtime, "AGENTS.md"))
    skills_src = os.path.join(REPO, ".agents", "skills")
    skills_dst = os.path.join(agent, "skills")
    for name in sorted(os.listdir(skills_src)):
        source = os.path.join(skills_src, name)
        if os.path.isdir(source):
            _copy_tree(source, os.path.join(skills_dst, name))

    _copy_file(os.path.join(REPO, "sfm_startup", "autoinit", "sfm_mcp.py"),
               os.path.join(out, "scripts", "sfm", "autoinit", "sfm_mcp.py"))
    menu_src = os.path.join(REPO, "sfm_startup", "menu", "SFM MCP")
    menu_dst = os.path.join(out, "scripts", "sfm", "mainmenu", "SFM MCP")
    for name in sorted(os.listdir(menu_src)):
        if name.endswith(".py"):
            _copy_file(os.path.join(menu_src, name),
                       os.path.join(menu_dst, name))

    _validate(out)
    return out


def _validate(out):
    required = [
        "sfm_mcp/sfm_bridge.py",
        "sfm_mcp/sfm_mcp_server.py",
        "sfm_mcp/requirements.txt",
        "sfm_mcp/version.json",
        "sfm_mcp/sfm_startup/installer_core.py",
        "sfm_mcp/sfm_startup/launcher.py",
        "sfm_mcp/AGENTS.md",
        "scripts/sfm/autoinit/sfm_mcp.py",
        "scripts/sfm/mainmenu/SFM MCP/Install.py",
        "scripts/sfm/mainmenu/SFM MCP/Repair.py",
        "scripts/sfm/mainmenu/SFM MCP/Uninstall.py",
        "scripts/sfm/mainmenu/SFM MCP/Config.py",
    ]
    for relative in required:
        path = os.path.join(out, *relative.split("/"))
        if not os.path.isfile(path):
            raise SystemExit("package is missing " + relative)
    if not os.path.isdir(os.path.join(out, "sfm_mcp", "tools")):
        raise SystemExit("package is missing sfm_mcp/tools")
    if not os.path.isdir(os.path.join(out, "sfm_mcp", "agent", "skills")):
        raise SystemExit("package is missing sfm_mcp/agent/skills")
    version = json.load(open(os.path.join(
        out, "sfm_mcp", "version.json"), "r", encoding="utf-8"))
    if not version.get("version"):
        raise SystemExit("version.json has no version")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build the SFM MCP Workshop addon")
    parser.add_argument("--out", default=DEFAULT_OUT,
                        help="output folder (default: artifacts)")
    args = parser.parse_args(argv)
    out = build(args.out)
    version = read_version()
    files = sum(len(names) for _root, _dirs, names in os.walk(out))
    print("Built SFM MCP %s Workshop addon at:" % version)
    print("  " + out)
    print("  %d files" % files)
    print("Publish this folder through SFM's Steam Workshop dialog.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
