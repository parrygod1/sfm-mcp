"""Capture the SFM main window via Windows GDI (screen-level grab).

Why this exists: QPixmap.grabWidget on SFM's viewport widget returns
stale 3D content - the engine renders through D3D, not Qt paint events,
so bridge screenshots don't reflect camera/scene changes (verified
2026-11-29: a user camera move produced no pixel diff in grabWidget
captures). A GDI grab of the on-screen window pixels always shows the
current frame.

Usage:
    python tools/grab_window.py [output.png]

Requires the SFM window to be visible on screen (not minimized,
not fully covered).
"""

import ctypes
import ctypes.wintypes as wt
import os
import sys

from PIL import ImageGrab

_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(os.path.dirname(_HERE), "shots", "sfwindow.png")


def find_sfm_windows():
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def enum_proc(hwnd, lparam):
        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0 and user32.IsWindowVisible(hwnd) and \
                not user32.IsIconic(hwnd):
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if ("Source Filmmaker [Beta]" in buf.value and
                    "OpenCode" not in buf.value):
                found.append((hwnd, buf.value))
        return True

    user32.EnumWindows(enum_proc, 0)
    return found


def main():
    # avoid DPI-scaled coordinates
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

    out = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_OUT
    d = os.path.dirname(out)
    if d and not os.path.isdir(d):
        os.makedirs(d)

    wins = find_sfm_windows()
    if not wins:
        print("ERROR: no visible window titled *Source Filmmaker* found")
        return 1

    user32 = ctypes.windll.user32
    best = None
    for hwnd, title in wins:
        rect = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        if rect.right - rect.left < 50 or rect.bottom - rect.top < 50:
            continue
        area = (rect.right - rect.left) * (rect.bottom - rect.top)
        if best is None or area > best[0]:
            best = (area, hwnd, title, rect)

    _area, hwnd, title, rect = best
    bbox = (max(0, rect.left), max(0, rect.top), rect.right, rect.bottom)
    img = ImageGrab.grab(bbox=bbox)
    img.save(out)
    print("saved: %s %s" % (out, img.size))
    print("window: %r" % title[:80])
    return 0


if __name__ == "__main__":
    sys.exit(main())
