import ctypes
import ctypes.wintypes as wt

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

@ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
def enum_proc(hwnd, lparam):
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if "Source Filmmaker" in buf.value:
        print(hwnd, pid.value, repr(buf.value),
              bool(user32.IsWindowVisible(hwnd)), bool(user32.IsIconic(hwnd)))
    return True

user32.EnumWindows(enum_proc, 0)
