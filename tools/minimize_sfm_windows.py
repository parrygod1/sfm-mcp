"""UNSAFE diagnostic helper: minimize/hide Source Filmmaker windows.

Do not use during live SFM sessions. On 2026-11-29 both Win32 minimize and
hide left the primary viewport on an empty gray map after restore. Keep SFM
visible and switch away with Alt-Tab instead. Pass --allow-unsafe only for an
explicit diagnostic experiment.
"""

import ctypes
import ctypes.wintypes as wt
import sys

if "--allow-unsafe" not in sys.argv:
    raise SystemExit("refusing unsafe SFM minimize/hide; use Alt-Tab instead")

user32 = ctypes.windll.user32
targets = []

@ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
def enum_proc(hwnd, lparam):
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    if "Source Filmmaker [Beta]" in buf.value and "OpenCode" not in buf.value:
        targets.append((hwnd, buf.value))
    return True

user32.EnumWindows(enum_proc, 0)
WM_SYSCOMMAND = 0x0112
SC_MINIMIZE = 0xF020
states = []
for hwnd, title in targets:
    # Qt/SFM's native frame does not consistently honor minimize.  Prefer a
    # real minimize; otherwise hide the window so the desktop/game is visible.
    user32.ShowWindow(hwnd, 7)  # SW_SHOWMINNOACTIVE
    user32.PostMessageW(hwnd, WM_SYSCOMMAND, SC_MINIMIZE, 0)
    iconic = bool(user32.IsIconic(hwnd))
    hidden = False
    if not iconic:
        user32.ShowWindow(hwnd, 0)  # SW_HIDE fallback
        hidden = not bool(user32.IsWindowVisible(hwnd))
    states.append({"title": title, "iconic": iconic, "hidden": hidden})
print({"states": states})
