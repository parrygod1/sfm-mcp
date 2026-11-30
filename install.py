#!/usr/bin/env python3
"""One-shot, cross-platform SFM MCP repo installer."""

import argparse
import os
import sys

from sfm_startup.installer_core import (
    default_mcp_dir,
    install_repo,
    validate_runtime,
    validate_sfm_dir,
)


def _steam_library_candidates():
    roots = []
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Valve\Steam") as key:
                roots.append(os.path.expandvars(
                    winreg.QueryValueEx(key, "SteamPath")[0]))
        except Exception:
            pass
        roots.extend([
            os.path.expandvars(r"%ProgramFiles(x86)%\Steam"),
            os.path.expandvars(r"%ProgramFiles%\Steam"),
        ])
    elif sys.platform == "darwin":
        roots.append(os.path.expanduser(
            "~/Library/Application Support/Steam"))
    else:
        roots.extend([
            os.path.expanduser("~/.steam/steam"),
            os.path.expanduser("~/.local/share/Steam"),
        ])

    found = []
    for root in roots:
        if not root:
            continue
        found.append(os.path.join(
            root, "steamapps", "common", "SourceFilmmaker", "game"))
        libraries = os.path.join(root, "steamapps", "libraryfolders.vdf")
        try:
            text = open(libraries, "r", encoding="utf-8",
                        errors="ignore").read()
        except Exception:
            continue
        # Works with both old and new Valve libraryfolders.vdf layouts.
        import re
        for match in re.finditer(r'"path"\s+"([^"]+)"', text):
            path = match.group(1).replace(r"\\", "\\")
            found.append(os.path.join(
                path, "steamapps", "common", "SourceFilmmaker", "game"))
    return found


def detect_sfm_dir():
    override = os.environ.get("SFM_GAME_DIR", "")
    if override and os.path.isdir(override):
        return os.path.abspath(override)
    for candidate in _steam_library_candidates():
        if os.path.isfile(os.path.join(candidate, "sfm.exe")):
            return os.path.abspath(candidate)
    return None


def ask_sfm_dir(detected=None, assume_yes=False):
    if detected:
        if assume_yes:
            return detected
        answer = input("SFM folder [%s]: " % detected).strip()
        return answer or detected
    while True:
        value = input("Enter the SourceFilmmaker 'game' folder: ").strip()
        if not value:
            continue
        value = os.path.abspath(os.path.expanduser(value))
        try:
            return validate_sfm_dir(value)
        except RuntimeError as exc:
            print("ERROR: %s" % exc)


def ask_mcp_dir(default, assume_yes=False):
    if assume_yes:
        return default
    answer = input("MCP files folder [%s]: " % default).strip()
    return os.path.abspath(os.path.expanduser(answer or default))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Install SFM MCP from this repo")
    parser.add_argument("--sfm-dir", help="SourceFilmmaker game folder")
    parser.add_argument("--mcp-dir", help="runtime folder for MCP files")
    parser.add_argument("--in-place", action="store_true",
                        help="use this repo as the runtime instead of copying")
    parser.add_argument("--session", default="",
                        help="optional default .dmx session path")
    parser.add_argument("--yes", action="store_true",
                        help="accept detected/default folders without prompts")
    args = parser.parse_args(argv)

    if args.in_place and args.mcp_dir:
        parser.error("--in-place and --mcp-dir are mutually exclusive")

    repo = os.path.dirname(os.path.abspath(__file__))
    try:
        validate_runtime(repo)
        detected_sfm = args.sfm_dir or detect_sfm_dir()
        if not detected_sfm and args.yes:
            parser.error("--yes requires --sfm-dir or a detected SFM install")
        sfm_dir = validate_sfm_dir(
            detected_sfm or ask_sfm_dir(None, assume_yes=args.yes))
        if args.in_place:
            mcp_dir = None
        else:
            mcp_dir = os.path.abspath(os.path.expanduser(
                args.mcp_dir or ask_mcp_dir(default_mcp_dir("repo"),
                                            assume_yes=args.yes)))
        result = install_repo(
            repo, sfm_dir, mcp_dir=mcp_dir, in_place=args.in_place,
            python_command=sys.executable, python_prefix=[],
            default_session=args.session)
    except (RuntimeError, ValueError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 1

    print("SFM MCP installed successfully.")
    print("Runtime:       %s" % result["runtime"])
    print("SFM folder:    %s" % result["sfm_dir"])
    print("MCP connection:%s" % result["connection"])
    print("Menu scripts:  Scripts > SFM MCP > Config / Install / Repair / Uninstall")
    print("Restart SFM if it is currently running.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
