"""
OS-specific helpers (Windows + macOS). Everything is best-effort: if a call fails (for example a missing macOS
permission) it returns None and the agent keeps working with less detail.

  active_window()      -> (application name, window title)
  os_idle_seconds()    -> seconds since the last keyboard/mouse input, as reported by the OS
  capture_screenshot() -> JPEG bytes of the main screen (optionally blurred), or None
"""
import sys
from io import BytesIO
from typing import Optional, Tuple

IS_WIN, IS_MAC = sys.platform == "win32", sys.platform == "darwin"


# ═════════════════════════ Windows ═════════════════════════════════════════════
def _win_active() -> Tuple[Optional[str], Optional[str]]:
    import ctypes
    from ctypes import wintypes
    import psutil
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None, None
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        name = psutil.Process(pid.value).name()
    except Exception:
        name = None
    return name, buf.value


def _win_idle() -> Optional[float]:
    import ctypes
    from ctypes import wintypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(info)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return None
    return ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0


# ═════════════════════════ macOS ═══════════════════════════════════════════════
def _mac_active() -> Tuple[Optional[str], Optional[str]]:
    from AppKit import NSWorkspace
    from Quartz import (CGWindowListCopyWindowInfo, kCGNullWindowID, kCGWindowListExcludeDesktopElements,
                        kCGWindowListOptionOnScreenOnly)
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    if app is None:
        return None, None
    name, pid, title = str(app.localizedName() or ""), app.processIdentifier(), ""
    # Window titles of other apps need the "Screen Recording" permission; without it the title stays empty.
    for w in CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements, kCGNullWindowID) or []:
        if w.get("kCGWindowOwnerPID") == pid and w.get("kCGWindowLayer") == 0:
            title = str(w.get("kCGWindowName") or "")
            if title:
                break
    return name or None, title


def _mac_idle() -> Optional[float]:
    from Quartz import CGEventSourceSecondsSinceLastEventType, kCGAnyInputEventType, kCGEventSourceStateCombinedSessionState
    return float(CGEventSourceSecondsSinceLastEventType(kCGEventSourceStateCombinedSessionState, kCGAnyInputEventType))


# ═════════════════════════ public API ═════════════════════════════════════════
def active_window() -> Tuple[Optional[str], Optional[str]]:
    try:
        if IS_WIN:
            return _win_active()
        if IS_MAC:
            return _mac_active()
    except Exception:
        pass
    return None, None


def os_idle_seconds() -> Optional[float]:
    try:
        if IS_WIN:
            return _win_idle()
        if IS_MAC:
            return _mac_idle()
    except Exception:
        pass
    return None


def capture_screenshot(max_width: int = 1280, quality: int = 45, blur: bool = True) -> Optional[bytes]:
    """Main screen as a small JPEG. Returns None if capture failed or came back blank (e.g. permission missing)."""
    try:
        import mss
        from PIL import Image, ImageFilter
        with mss.mss() as sct:
            mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        if not any(hi for _, hi in img.getextrema()):
            return None                              # all black: the OS refused to give us the screen
        if img.width > max_width:
            img = img.resize((max_width, int(img.height * max_width / img.width)))
        if blur:
            img = img.filter(ImageFilter.GaussianBlur(6))   # layout stays visible, text becomes unreadable
        buf = BytesIO()
        img.save(buf, "JPEG", quality=quality, optimize=True)
        return buf.getvalue()
    except Exception:
        return None
