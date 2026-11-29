"""Bring Source Filmmaker foreground and verify it before screen capture.

No mouse input. Exits nonzero unless a Source Filmmaker window is foreground,
so callers never accidentally screenshot the game or another application.
"""

import ctypes
import ctypes.wintypes as wt
import sys
import time

user32 = ctypes.windll.user32
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.AttachThreadInput.restype = wt.BOOL
user32.SwitchToThisWindow.argtypes = [wt.HWND, wt.BOOL]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.SetForegroundWindow.restype = wt.BOOL


def window_title(hwnd):
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


targets = []


@ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
def enum_proc(hwnd, lparam):
    title = window_title(hwnd)
    if "Source Filmmaker [Beta]" in title and "OpenCode" not in title:
        targets.append((hwnd, title))
    return True


user32.EnumWindows(enum_proc, 0)
if not targets:
    raise SystemExit("SFM window not found")

target = max(targets, key=lambda item: len(item[1]))
hwnd, title = target
pid = wt.DWORD()
target_thread = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
attached = False
foreground_now = 0

try:
    for _ in range(8):
        foreground_now = user32.GetForegroundWindow()
        current_title = window_title(foreground_now) if foreground_now else ""
        if "Source Filmmaker [Beta]" in current_title:
            break
        fg_thread = user32.GetWindowThreadProcessId(foreground_now, None)
        if fg_thread and target_thread and fg_thread != target_thread:
            attached = bool(user32.AttachThreadInput(fg_thread, target_thread, True))
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.BringWindowToTop(hwnd)
        user32.SwitchToThisWindow(hwnd, True)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.12)
        if attached:
            user32.AttachThreadInput(fg_thread, target_thread, False)
            attached = False
finally:
    if attached:
        user32.AttachThreadInput(fg_thread, target_thread, False)

foreground_now = user32.GetForegroundWindow()
foreground_title = window_title(foreground_now) if foreground_now else ""
result = {"hwnd": hwnd, "pid": pid.value, "title": title,
          "foreground_now": foreground_now,
          "foreground_title": foreground_title,
          "verified": "Source Filmmaker [Beta]" in foreground_title}
print(result)
if not result["verified"]:
    sys.exit(2)
