#!/usr/bin/env python3
r"""Build the path list that SFM's Workshop upload box accepts.

SFM's "Publish Scripts to Steam" dialog has a single-line edit box that
takes semicolon-separated absolute file paths. The file picker next to it
only offers Python scripts, which is why ``.md``, ``.json``, ``.txt`` and
other files appear to be impossible to publish. The edit box itself is not
filtered: paste a list such as

    D:\\...\\sfm_mcp\\version.json;D:\\...\\sfm_mcp\\AGENTS.md;...

and SFM uploads every listed file, whatever its extension.

This development script walks the installed addon and prints exactly that
line: everything under ``<game>\workshop\sfm_mcp``, the menu scripts in
``<game>\workshop\scripts\sfm\mainmenu\SFM MCP`` and the autoinit shim
``<game>\workshop\scripts\sfm\autoinit\sfm_mcp.py``. A full addon can then
be published without the file picker and without the Unrestricted Uploader
plugin.

    py -3 dev/make_publish_list.py
    py -3 dev/make_publish_list.py --clipboard
    py -3 dev/make_publish_list.py --root "D:\\...\\workshop\\sfm_mcp"
    py -3 dev/make_publish_list.py --out publish-list.txt

``--no-menu`` and ``--no-autoinit`` drop the optional trees.

The script is development-only: ``dev/`` is not part of the packaged addon.
"""

import argparse
import ctypes
import os
import re
import sys
from pathlib import Path

SKIP_DIRS = {".git", ".svn", ".hg", "__pycache__", "logs", "node_modules"}
SKIP_SUFFIXES = (".pyc", ".pyo")
MARKER = "sfm_bridge.py"
MENU_DIR = ("scripts", "sfm", "mainmenu", "SFM MCP")
AUTOINIT_FILE = ("scripts", "sfm", "autoinit", "sfm_mcp.py")


def iter_files(root):
    """Yield every publishable file under *root*.

    Top-level files come first, then files in subfolders, each group sorted
    by path. The first entries are therefore the addon's own files
    (``version.json``, ``AGENTS.md``, ``sfm_bridge.py`` ...), which matters
    if SFM's edit box is ever length-limited.
    """
    root = Path(root).absolute()
    top, nested = [], []
    for dirpath, dirnames, filenames in os.walk(str(root)):
        dirnames[:] = sorted(
            name for name in dirnames if name.lower() not in SKIP_DIRS)
        for name in sorted(filenames):
            if name.lower().endswith(SKIP_SUFFIXES):
                continue
            path = Path(dirpath, name)
            (top if path.parent == root else nested).append(path)
    key = lambda path: path.as_posix().lower()  # noqa: E731
    top.sort(key=key)
    nested.sort(key=key)
    return top + nested


def build_list(root):
    """Return the semicolon-separated absolute path line for *root*."""
    return ";".join(str(path.absolute()) for path in collect(root))


def collect(root, with_menu=True, with_autoinit=True, warn=None):
    """All files that make up the Workshop item, in upload order.

    The item is installed under ``<game>/workshop``, so it owns both
    ``workshop/sfm_mcp/**`` and the menu scripts in
    ``workshop/scripts/sfm/mainmenu/SFM MCP/**`` (plus the autoinit shim).
    """
    root = Path(root).absolute()
    files = iter_files(root)
    share = root.parent

    menu = share.joinpath(*MENU_DIR)
    if with_menu:
        if menu.is_dir():
            files.extend(iter_files(menu))
        elif warn:
            warn("menu folder not found, skipping: %s" % menu)

    shim = share.joinpath(*AUTOINIT_FILE)
    if with_autoinit:
        if shim.is_file():
            files.append(shim)
        elif warn:
            warn("autoinit shim not found, skipping: %s" % shim)
    return files


def _registry_steam_path():
    if os.name != "nt":
        return ""
    try:
        import winreg
    except Exception:
        return ""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Valve\Steam") as key:
            value, _kind = winreg.QueryValueEx(key, "SteamPath")
    except Exception:
        return ""
    return str(value).replace("/", "\\")


def _steam_libraries():
    """Best-effort list of Steam library roots (the ``Steam`` folders)."""
    candidates = []
    for value in (_registry_steam_path(), os.environ.get("STEAM_PATH", ""),
                  r"C:\Program Files (x86)\Steam",
                  r"C:\Program Files\Steam"):
        if value:
            candidates.append(Path(value))
    libraries = []
    for steam in candidates:
        if not steam.is_dir():
            continue
        if steam not in libraries:
            libraries.append(steam)
        vdf = steam / "steamapps" / "libraryfolders.vdf"
        try:
            text = vdf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in re.finditer(r'"path"\s+"([^"]+)"', text):
            library = Path(match.group(1).replace("\\\\", "\\"))
            if library.is_dir() and library not in libraries:
                libraries.append(library)
    return libraries


def find_addon_root():
    """Resolve the installed addon folder, newest layout first."""
    tried = []
    env_addon = os.environ.get("SFM_MCP_ADDON", "").strip()
    if env_addon:
        tried.append(Path(env_addon))
    game = os.environ.get("SFM_GAME_DIR", "").strip()
    if game:
        tried.append(Path(game, "workshop", "sfm_mcp"))
    home = os.environ.get("SFM_MCP_HOME", "").strip()
    if home and "workshop" in home.lower().replace("/", "\\"):
        tried.append(Path(home))
    for library in _steam_libraries():
        tried.append(Path(library, "steamapps", "common", "SourceFilmmaker",
                          "game", "workshop", "sfm_mcp"))
    for candidate in tried:
        if (candidate / MARKER).is_file():
            # Resolve so the emitted paths use the on-disk folder casing.
            return candidate.resolve()
    lines = ["Could not find the installed SFM MCP addon.",
             "Pass --root <game>/workshop/sfm_mcp, or set SFM_MCP_ADDON.",
             "Tried:"]
    lines.extend("  " + str(path) for path in tried)
    raise SystemExit("\n".join(lines))


def copy_to_clipboard(text):
    """Copy *text* as CF_UNICODETEXT. Windows only; raises on failure."""
    if os.name != "nt":
        raise RuntimeError("clipboard copy is Windows-only")
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.restype = wintypes.BOOL

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL

    data = str(text).encode("utf-16-le") + b"\x00\x00"
    handle = kernel32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
    if not handle:
        raise RuntimeError("GlobalAlloc failed")
    pointer = kernel32.GlobalLock(handle)
    if not pointer:
        kernel32.GlobalFree(handle)
        raise RuntimeError("GlobalLock failed")
    ctypes.memmove(pointer, data, len(data))
    kernel32.GlobalUnlock(handle)

    if not user32.OpenClipboard(None):
        kernel32.GlobalFree(handle)
        raise RuntimeError("OpenClipboard failed")
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(13, handle):  # CF_UNICODETEXT
            kernel32.GlobalFree(handle)
            raise RuntimeError("SetClipboardData failed")
    finally:
        user32.CloseClipboard()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Print the semicolon-separated file list for SFM's "
                    "Workshop upload box.")
    parser.add_argument("--root", default="",
                        help="addon folder to scan (default: installed addon)")
    parser.add_argument("--out", default="",
                        help="also write the line to this file")
    parser.add_argument("--clipboard", action="store_true",
                        help="copy the line to the clipboard")
    parser.add_argument("--no-menu", action="store_true",
                        help="skip scripts/sfm/mainmenu/SFM MCP/*.py")
    parser.add_argument("--no-autoinit", action="store_true",
                        help="skip scripts/sfm/autoinit/sfm_mcp.py")
    parser.add_argument("--quiet", action="store_true",
                        help="write nothing to stderr")
    args = parser.parse_args(argv)

    def warn(message):
        if not args.quiet:
            sys.stderr.write(message + "\n")

    root = Path(args.root).resolve() if args.root else find_addon_root()
    if not (root / MARKER).is_file():
        raise SystemExit("Not an SFM MCP addon folder (no %s): %s"
                         % (MARKER, root))

    files = collect(root, with_menu=not args.no_menu,
                    with_autoinit=not args.no_autoinit, warn=warn)
    if not files:
        raise SystemExit("No files found under %s" % root)
    line = ";".join(str(path.absolute()) for path in files)

    if args.out:
        Path(args.out).write_text(line + "\n", encoding="utf-8")
    if args.clipboard:
        copy_to_clipboard(line)

    if not args.quiet:
        total = sum(path.stat().st_size for path in files)
        kinds = sorted({path.suffix.lower() or "(none)" for path in files})
        sys.stderr.write("root: %s\n" % root)
        sys.stderr.write("files: %d, %.1f KiB, types: %s\n"
                         % (len(files), total / 1024.0, ", ".join(kinds)))
        if args.out:
            sys.stderr.write("written: %s\n" % args.out)
        if args.clipboard:
            sys.stderr.write("copied to clipboard\n")
    sys.stdout.write(line + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
