"""android_webcam.py - uAndroid Webcam: lightweight phone-as-webcam preview + profile GUI.

Runs on Windows. Shows the phone app's stream (phonelink.py) or a webcam and feeds it to
"uAndroid Camera" (camera/, camdevice.py), which Discord, OBS and other apps pick. Pictures
are turned, cropped and scaled by FFmpeg filter graphs (media.py). The output is exactly the
selected canvas: the chosen resolution, panned and cropped, never letterboxed.
Fonts: Fusion Pixel 8px Mono (headers) + RIPPS2 Sleek Case (detail text).
No effects, no filters - raw full color, pan/zoom, profiles.

The whole UI lives inside the viewer: the feed fills the window and a thin
overlay (drawn on the same canvas) fades away when the mouse is still.
"""
import ctypes
import json
import math
import os
import re
import sys
import threading
import time
import webbrowser
from ctypes import wintypes

from PIL import Image, ImageDraw, ImageTk

import tkinter as tk
import tkinter.font as tkfont

import media

try:    # the phone app link (needs adb); webcams work without it
    import phonelink
except Exception:
    phonelink = None

try:    # the "uAndroid Camera" other apps pick (camera/)
    import camdevice
except Exception:
    camdevice = None
CAMERA = "uAndroid Camera"

try:    # close to the system tray
    import pystray
except Exception:
    pystray = None

try:    # FOLLOW: Windows' face detection keeps people in frame
    import follow
except Exception:
    follow = None

APP = "uAndroid Webcam"
VERSION = "1.4.6"           # the app and the setup (build_windows.py and make_site.py read it)
# the phone app this release carries (prebuilt/android-webcam.apk; android/build.py reads it): it moves
# with VERSION when the phone app changes, and stays when only the PC app did
PHONE_VERSION = "1.4.5"
# RES holds bundled assets; DATA the user's profiles and settings: %LOCALAPPDATA%\uAndroid Webcam
# for the installed app (updates and uninstalls leave it alone), next to the script from source.
FROZEN = getattr(sys, "frozen", False)
BASE = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
RES = getattr(sys, "_MEIPASS", BASE)
DATA = os.path.join(os.environ.get("LOCALAPPDATA") or BASE, APP) if FROZEN else BASE
os.makedirs(DATA, exist_ok=True)
FONT_DIR = os.path.join(RES, "fonts")
PROFILES_FILE = os.path.join(DATA, "profiles.json")
CAPS_FILE = os.path.join(DATA, "capabilities.json")
SETTINGS_FILE = os.path.join(DATA, "settings.json")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME, OLD_RUN_NAME = "uAndroidWebcam", "AndroidWebcam"
# one copy at a time: a second launch shows the first one; the installer asks it to quit
INSTANCE_MUTEX = "Local\\uAndroidWebcam.Instance"
SHOW_EVENT = "Local\\uAndroidWebcam.Show"
QUIT_EVENT = "Local\\uAndroidWebcam.Quit"

RIPPS2_FONT = os.path.join(FONT_DIR, "RIPPS2Sleek-BoldCase.ttf")
PIXEL_FONT = os.path.join(FONT_DIR, "fusion-pixel-8px-monospaced-latin.ttf")

SITE_URL = "https://uandroid-webcam.pages.dev/"

# ---------- resolutions and aspect ratios ----------
ALL_RESOLUTIONS = ["640x480", "800x600", "960x720", "1024x768", "1280x960", "1440x1080", "1600x1200",
                   "1920x1440", "2048x1536", "2560x1920",
                   "640x360", "854x480", "960x540", "1280x720", "1600x900", "1920x1080", "2560x1440",
                   "3840x2160", "1280x800", "1920x1200", "2560x1600", "2560x1080", "3440x1440",
                   "1920x804", "2560x1072", "720x720", "1080x1080"]
ASPECTS = [("1:1", 1.0), ("5:4", 1.25), ("4:3", 4 / 3), ("3:2", 1.5), ("16:10", 1.6), ("16:9", 16 / 9),
           ("2:1", 2.0), ("20:9", 20 / 9), ("21:9", 7 / 3), ("2.39:1", 2.39)]


def aspect_of(w, h):
    """'16:9', '4:3', ... for a size (within 2%), else the reduced ratio like '11:9'."""
    w, h = int(w), int(h)
    r = w / h
    name, val = min(ASPECTS, key=lambda a: abs(a[1] - r))
    if abs(val - r) / val < 0.02:
        return name
    g = math.gcd(w, h)
    return f"{w // g}:{h // g}"


def aspect_value(name):
    a, b = name.split(":")
    return float(a) / float(b)


def size_of(res):
    w, h = res.split("x")
    return int(w), int(h)

FPS_OPTIONS = [15, 24, 30, 60, 120]
# The ABOUT section, line by line: lead (white), body (grey), key (green, one hotkey a line),
# link (blue). {camera} is the camera's name, {version} the app's.
ABOUT = [
    ("body", "Version {version}"),
    ("lead", "Your phone as a real webcam, over USB."),
    ("body", "It charges while it streams: no battery worries."),
    ("body", "Front camera: you see yourself on the phone, framed like the stream."),
    ("body", "Double-tap to shade the screen, pinch to zoom, drag to pan."),
    ("body", "Pick '{camera}' in any app. 60 and 120 fps need good light."),
    ("key", "F  fullscreen"),
    ("key", "1-9  profiles"),
    ("key", "Esc  close a menu"),
    ("link", "uandroid-webcam.pages.dev"),
    ("link", "links.akilluminati47.pages.dev"),
]
UNSAVED = "unsaved"         # profile label after deleting the current profile

# ---------- look ----------
BG = "#000000"
DRAWER_BG = "#0e0e0e"
INK = "#e8e8e8"
DIM = "#8a8a8a"
OFF = "#505050"
GREEN = "#7fff7f"
RED = "#ff7f7f"
CYAN = "#7fffff"
BLUE = "#44aaff"
BAR_H = 40          # bottom overlay strip
TOP_H = 34          # top overlay strip
MIN_W, MIN_H = 360, 520     # smallest window: tall pictures can be narrow (the chip bar thins out);
                            # the MENU drawer scrolls when it is taller than the window
BEZEL = 46          # black bar above and below the picture, room for the overlay text
                    # (what the smallest window shows at 16:9)
DRAWER_W = 280
DRAWER_NOTCH = 60   # px the drawer's list scrolls per wheel notch
PILL_W, PILL_MIN = 8, 32        # the drawer's scroll pill: width, shortest length
PILL_STRIP, PILL_EDGE = 14, 4   # its strip over the list's right margin, its gap to the edges
PILL_IDLE, PILL_LIT = "#4a4a4a", "#9a9a9a"
HUD_HIDE_MS = 2500


def register_font(path):
    if not os.path.exists(path):
        return False
    try:
        ctypes.windll.gdi32.AddFontResourceExW(path, 0x10, 0)
        return True
    except Exception:
        return False

register_font(RIPPS2_FONT)
register_font(PIXEL_FONT)

# headers: Fusion Pixel (sizes are negative = pixels, multiples of its 8px grid)
# detail text: RIPPS2 Sleek Case
FONT_TITLE = "Fusion Pixel 8px Mono latin" if os.path.exists(PIXEL_FONT) else "Consolas"
FONT_UI = "RIPPS2 Sleek Case" if os.path.exists(RIPPS2_FONT) else "Consolas"

try:  # own taskbar identity (the installer's shortcuts carry the same one)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("akilluminati47.uAndroidWebcam")
except Exception:
    pass


def read_json(path):
    """Load a JSON object; a corrupted file is kept as <name>.bak, not lost."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path) as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    try:
        os.replace(path, path + ".bak")
    except OSError:
        pass
    return {}


def write_json(path, data):
    with open(path, "w") as f:
        json.dump(data, f, indent=2)


def set_window_icons(root, ico_path):
    """Give Windows the .ico's own small (16 px) and large (32 px) images. Tk hands it the
    32 px one for both, which Windows then shrinks into a soft title bar and taskbar icon."""
    try:
        u = ctypes.windll.user32
        u.GetParent.restype = ctypes.c_void_p
        u.GetParent.argtypes = [ctypes.c_void_p]
        u.LoadImageW.restype = ctypes.c_void_p
        u.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_uint]
        u.SendMessageW.restype = ctypes.c_void_p
        u.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        root.update_idletasks()
        hwnd = u.GetParent(root.winfo_id())
        for which, metric in ((1, 11), (0, 49)):        # ICON_BIG / SM_CXICON, ICON_SMALL / SM_CXSMICON
            n = u.GetSystemMetrics(metric)
            icon = u.LoadImageW(None, ico_path, 1, n, n, 0x10)      # IMAGE_ICON, LR_LOADFROMFILE
            if icon:
                u.SendMessageW(hwnd, 0x80, which, icon)             # WM_SETICON
    except Exception:
        pass


def tray_image():
    """The all-white tray icon at exactly the size the tray draws (16 px at 100% scaling)."""
    want = 16
    try:
        want = ctypes.windll.user32.GetSystemMetrics(49)            # SM_CXSMICON
    except Exception:
        pass
    try:
        ico = Image.open(os.path.join(RES, "android-webcam-tray.ico"))
        sizes = sorted(s[0] for s in ico.info.get("sizes", ()))
        ico.size = (min((s for s in sizes if s >= want), default=sizes[-1]),) * 2
        return ico.convert("RGBA")
    except Exception:
        return Image.new("RGBA", (want, want), (255, 255, 255, 255))


# ---------- the tray icon's menu ----------
# pystray (pystray/_win32.py) opens the menu at the click, so on the taskbar its lower part (Quit)
# lies over the taskbar. Both are always-on-top windows and whichever came forward last is drawn
# above: when the taskbar did, Quit was tucked under it. TrayIcon opens the menu at the click all
# the same, like the other tray icons' menus, from the window it really brings to the front, and
# puts the menu back above the taskbar for as long as it is open. Over a fullscreen game the
# taskbar can come back over the menu again and again, or sit where no app's window can go above
# it: then (only then) the menu moves up to rest on the taskbar's edge, so Quit is never hidden.
_TPM_RIGHTALIGN, _TPM_BOTTOMALIGN, _TPM_RETURNCMD = 0x0008, 0x0020, 0x0100
_WM_TIMER, _WM_ENTERIDLE, _MSGF_MENU = 0x0113, 0x0121, 2
_MENU_TIMER = 0x7A11        # while the menu is open: check it is still on top every 15 ms
_MENU_TICK_MS = 15
_TASKBARS = ("Shell_TrayWnd", "Shell_SecondaryTrayWnd")
_TASKBAR_FIGHTS = 4         # times the taskbar came back over the menu within half a second: move it
_TRAY_U32 = None


def _tray_user32():
    """user32 of the tray's own, so its argtypes don't touch ctypes.windll's."""
    global _TRAY_U32
    if _TRAY_U32 is None:
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        u.GetForegroundWindow.restype = wintypes.HWND
        u.SetForegroundWindow.argtypes = [wintypes.HWND]
        u.GetWindowThreadProcessId.restype = wintypes.DWORD
        u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
        u.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        u.TrackPopupMenuEx.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                       ctypes.c_void_p]
        u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.SetTimer.restype = ctypes.c_size_t
        u.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
        u.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
        u.IsWindow.argtypes = [wintypes.HWND]
        u.GetWindow.restype = wintypes.HWND
        u.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
        u.SetWindowPos.argtypes = [wintypes.HWND, ctypes.c_ssize_t, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, wintypes.UINT]
        u.DefWindowProcW.restype = ctypes.c_ssize_t
        u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u.IsWindowVisible.argtypes = [wintypes.HWND]
        u.FindWindowExW.restype = wintypes.HWND
        u.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
        _TRAY_U32 = u
    return _TRAY_U32


def _to_front(u, hwnd):
    """Make hwnd the foreground window, as TrackPopupMenuEx needs of a tray menu's owner. The tray
    click lets the icon's app come forward, but that can arrive late (another app was in front):
    then borrow the window in front's right to (the taskbar's), just for the call."""
    if u.GetForegroundWindow() == hwnd:
        return
    u.SetForegroundWindow(hwnd)
    front = u.GetForegroundWindow()
    if front == hwnd:
        return
    theirs = u.GetWindowThreadProcessId(front, None) if front else 0
    mine = ctypes.windll.kernel32.GetCurrentThreadId()
    if theirs and theirs != mine and u.AttachThreadInput(mine, theirs, True):
        try:
            u.SetForegroundWindow(hwnd)
        finally:
            u.AttachThreadInput(mine, theirs, False)


def _menu_on_top(u, menu):
    """The open menu back above the taskbar (and anything else) if something came over it."""
    if u.IsWindow(menu) and u.GetWindow(menu, 3):       # GW_HWNDPREV: a window is above it
        u.SetWindowPos(menu, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0200)
        # HWND_TOPMOST; SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_NOOWNERZORDER


def _rect(u, hwnd):
    r = wintypes.RECT()
    return r if u.GetWindowRect(hwnd, ctypes.byref(r)) else None


def _taskbar_over(u, menu):
    """The rect of a taskbar that is above the menu in z-order and covers part of it, else None."""
    mr = _rect(u, menu)
    if mr is None:
        return None
    name = ctypes.create_unicode_buffer(32)
    h = u.GetWindow(menu, 3)                            # GW_HWNDPREV, up to the top
    for _ in range(4096):                               # few windows: the menu is topmost
        if not h:
            break
        if u.IsWindowVisible(h) and u.GetClassNameW(h, name, 32) and name.value in _TASKBARS:
            tr = _rect(u, h)
            if tr and tr.left < mr.right and tr.right > mr.left and tr.top < mr.bottom and tr.bottom > mr.top:
                return tr
        h = u.GetWindow(h, 3)
    return None


def _menu_off_taskbar(u, menu, bar):
    """The menu moved to rest on the taskbar's edge, out from under it (same size, same items)."""
    mr = _rect(u, menu)
    if mr is None:
        return
    x, y = mr.left, mr.top
    if bar.right - bar.left >= bar.bottom - bar.top:    # along the bottom (or top) of the screen
        y = bar.top - (mr.bottom - mr.top) if bar.top + bar.bottom >= mr.top + mr.bottom else bar.bottom
    else:                                               # along a side
        x = bar.left - (mr.right - mr.left) if bar.left + bar.right >= mr.left + mr.right else bar.right
    u.SetWindowPos(menu, 0, x, y, 0, 0, 0x0001 | 0x0004 | 0x0010 | 0x0200)
    # SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOOWNERZORDER


def _own_menu_window(u):
    """This thread's open menu window, for when no WM_ENTERIDLE named it."""
    me = ctypes.windll.kernel32.GetCurrentThreadId()
    h = u.FindWindowExW(None, None, "#32768", None)
    while h:
        if u.IsWindowVisible(h) and u.GetWindowThreadProcessId(h, None) == me:
            return h
        h = u.FindWindowExW(None, h, "#32768", None)
    return None


class _TrayHandlers(dict):
    """pystray's window answers 0 to every message it has no handler for, never DefWindowProc.
    While that window owns the open menu, the rest go to DefWindowProc: Windows draws and sizes
    the menu's items through its owner (otherwise a dark menu is a blank box, 1.4.4 and 1.4.5)."""

    def __init__(self, icon, handlers):
        super().__init__(handlers)
        self._icon = icon

    def get(self, msg, default=None):
        handler = dict.get(self, msg)
        if handler is not None or not self._icon._menu_open:
            return default if handler is None else handler
        hwnd = self._icon._hwnd
        return lambda wparam, lparam: _tray_user32().DefWindowProcW(hwnd, msg, wparam, lparam)


def tray_icon_class():
    """pystray's Win32 icon with a right-click menu that stays above the taskbar (pystray as it
    is on any other backend, or if its internals ever change)."""
    base = pystray.Icon
    if not all(hasattr(base, a) for a in ("_on_notify", "_create_menu", "_create_window")):
        return base

    class TrayIcon(base):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._menu_window = None        # the menu's own window while it is open
            self._menu_open = False
            self._menu_fights = []          # when the taskbar came over the open menu (last 0.5 s)
            self._message_handlers = _TrayHandlers(self, self._message_handlers)
            self._message_handlers[_WM_ENTERIDLE] = self._on_enter_idle
            self._message_handlers[_WM_TIMER] = self._on_timer

        def _on_notify(self, wparam, lparam):
            handle = getattr(self, "_menu_handle", None)
            owner = getattr(self, "_hwnd", None)        # our messages come here: the menu's owner
            if not (handle and owner and lparam == 0x0205):          # WM_RBUTTONUP
                return super()._on_notify(wparam, lparam)
            u = _tray_user32()
            hmenu, callbacks = handle
            pt = wintypes.POINT()
            u.GetCursorPos(ctypes.byref(pt))
            _to_front(u, owner)
            self._menu_fights = []
            u.SetTimer(owner, _MENU_TIMER, _MENU_TICK_MS, None)
            self._menu_open = True
            try:
                chosen = u.TrackPopupMenuEx(hmenu, _TPM_RIGHTALIGN | _TPM_BOTTOMALIGN | _TPM_RETURNCMD,
                                            pt.x, pt.y, owner, None)
            finally:
                self._menu_open = False
                u.KillTimer(owner, _MENU_TIMER)
                self._menu_window = None
            u.PostMessageW(owner, 0, 0, 0)      # WM_NULL: else the next menu can open and close at once
            if chosen > 0:
                callbacks[chosen - 1](self)

        def _on_enter_idle(self, wparam, lparam):
            if wparam == _MSGF_MENU and lparam:     # the menu is up: lparam is its window
                self._menu_window = lparam
                self._keep_menu_up(lparam)

        def _on_timer(self, wparam, lparam):
            if wparam != _MENU_TIMER or not self._menu_open:
                return
            u = _tray_user32()
            if not self._menu_window:               # no WM_ENTERIDLE (yet): find the menu itself
                self._menu_window = _own_menu_window(u)
            if self._menu_window:
                self._keep_menu_up(self._menu_window)

        def _keep_menu_up(self, menu):
            """The menu above everything; out from under the taskbar if the taskbar keeps coming
            back over it, or can't be put under it."""
            u = _tray_user32()
            if not u.IsWindow(menu):
                return
            covered = _taskbar_over(u, menu)
            _menu_on_top(u, menu)
            if covered is None:
                return
            now = time.monotonic()
            self._menu_fights = [t for t in self._menu_fights if now - t < 0.5] + [now]
            still = _taskbar_over(u, menu)
            if still is not None or len(self._menu_fights) >= _TASKBAR_FIGHTS:
                _menu_off_taskbar(u, menu, still or covered)

    return TrayIcon


def launch_command():
    if FROZEN:
        return f'"{sys.executable}"'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    exe = pyw if os.path.exists(pyw) else sys.executable
    return f'"{exe}" "{os.path.join(BASE, "android_webcam.py")}"'


def stay_quick():
    """A camera must not slow down because its window is hidden or another app has the screen.
    Windows treats a hidden app as background work: coarser timers, and when the PC is busy
    (a game) its threads wait their turn, so pictures queue up and the video falls behind.
    This app needs little CPU, but needs it on time: above-normal priority, and no power
    throttling of its speed or its timers."""
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        me = k32.GetCurrentProcess()
        k32.SetPriorityClass(me, 0x00008000)                    # ABOVE_NORMAL_PRIORITY_CLASS
        # ProcessPowerThrottling, version 1: execution speed (1) and timer resolution (4) are ours to
        # decide (the mask), and neither is throttled (the state)
        state = (wintypes.ULONG * 3)(1, 0x1 | 0x4, 0)
        k32.SetProcessInformation(me, 4, state, ctypes.sizeof(state))
    except Exception:
        pass


_KEEP = []      # window procedures handed to Windows: alive for the whole run


class LiveThumbnails:
    """The taskbar thumbnail and the peek (hover the thumbnail: the window shows in place) stay
    live while the window is minimised. Windows does not draw a minimised window, so by itself it
    shows the last picture before minimising. This hands it pictures instead, the way browsers do
    for their tabs ("iconic bitmaps"): while minimised the window says it supplies its own, the
    app asks for fresh ones with each new picture, and Windows takes one only while a thumbnail
    or a peek is on screen, so nobody hovering costs nothing. Shown normally, Windows draws the
    real window as always.

    picture(w, h, frame): BGRA bytes of the picture fitted into w x h (frame: with the window's
    black bars), or None. Runs inside the window's message handling: no tk calls there."""

    SEND_THUMBNAIL, SEND_PEEK = 0x0323, 0x0326     # WM_DWMSENDICONICTHUMBNAIL, ...LIVEPREVIEWBITMAP

    def __init__(self, hwnd, picture, client):
        self.hwnd, self.picture, self.client = hwnd, picture, client
        self.on = False
        self._dwm = ctypes.WinDLL("dwmapi")
        self._gdi = ctypes.WinDLL("gdi32")
        self._u = ctypes.WinDLL("user32")
        self._cc = ctypes.WinDLL("comctl32")
        vp, ui = ctypes.c_void_p, wintypes.UINT
        self._dwm.DwmSetWindowAttribute.argtypes = [vp, wintypes.DWORD, vp, wintypes.DWORD]
        self._dwm.DwmSetIconicThumbnail.argtypes = [vp, vp, wintypes.DWORD]
        self._dwm.DwmSetIconicLivePreviewBitmap.argtypes = [vp, vp, vp, wintypes.DWORD]
        self._dwm.DwmInvalidateIconicBitmaps.argtypes = [vp]
        self._gdi.CreateDIBSection.restype = vp
        self._gdi.CreateDIBSection.argtypes = [vp, vp, ui, ctypes.POINTER(vp), vp, wintypes.DWORD]
        self._gdi.DeleteObject.argtypes = [vp]
        self._proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, vp, ui, ctypes.c_size_t, ctypes.c_ssize_t,
                                             ctypes.c_size_t, ctypes.c_size_t)
        self._cc.DefSubclassProc.restype = ctypes.c_ssize_t
        self._cc.DefSubclassProc.argtypes = [vp, ui, ctypes.c_size_t, ctypes.c_ssize_t]
        self._cc.SetWindowSubclass.argtypes = [vp, self._proc_type, ctypes.c_size_t, ctypes.c_size_t]
        self._cc.RemoveWindowSubclass.argtypes = [vp, self._proc_type, ctypes.c_size_t]
        self._proc = self._proc_type(self._handle)      # kept: Windows calls it for the window's life
        if not self._cc.SetWindowSubclass(hwnd, self._proc, 0x5541, 0):
            raise OSError("no window subclass")

    def mode(self, minimised):
        """Supply the pictures while minimised; Windows' own of the real window otherwise."""
        if minimised == self.on:
            return
        self.on = minimised
        flag = wintypes.BOOL(minimised)
        for attr in (7, 10):        # DWMWA_FORCE_ICONIC_REPRESENTATION, DWMWA_HAS_ICONIC_BITMAP
            self._dwm.DwmSetWindowAttribute(self.hwnd, attr, ctypes.byref(flag), 4)
        if minimised:
            self.refresh()

    def refresh(self):
        """A new picture: Windows asks for it if a thumbnail or peek is showing."""
        if self.on:
            self._dwm.DwmInvalidateIconicBitmaps(self.hwnd)

    def close(self):
        self.mode(False)
        self._cc.RemoveWindowSubclass(self.hwnd, self._proc, 0x5541)

    def _bitmap(self, w, h, frame):
        data = self.picture(w, h, frame)
        if data is None:
            return None

        class Header(ctypes.Structure):     # BITMAPINFOHEADER: 32-bit, top row first
            _fields_ = [("size", wintypes.DWORD), ("w", wintypes.LONG), ("h", wintypes.LONG),
                        ("planes", wintypes.WORD), ("bits", wintypes.WORD), ("rest", wintypes.DWORD * 6)]

        bits = ctypes.c_void_p()
        bmp = self._gdi.CreateDIBSection(None, ctypes.byref(Header(40, w, -h, 1, 32)), 0, ctypes.byref(bits), None, 0)
        if not bmp:
            return None
        ctypes.memmove(bits, data, w * h * 4)
        return bmp

    def _handle(self, hwnd, msg, wp, lp, sub, ref):
        try:
            if msg == self.SEND_THUMBNAIL:
                bmp = self._bitmap(max(2, (lp >> 16) & 0xFFFF), max(2, lp & 0xFFFF), False)
                if bmp:
                    self._dwm.DwmSetIconicThumbnail(hwnd, bmp, 0)
                    self._gdi.DeleteObject(bmp)
                return 0
            if msg == self.SEND_PEEK:
                (w, h), offset = self.client()
                bmp = self._bitmap(w, h, True)
                if bmp:
                    self._dwm.DwmSetIconicLivePreviewBitmap(hwnd, bmp, ctypes.byref(offset), 1)  # with the frame
                    self._gdi.DeleteObject(bmp)
                return 0
        except Exception:
            pass
        return self._cc.DefSubclassProc(hwnd, msg, wp, lp)


class BootSplash:
    """The project page's camera animation, played once in the middle of the screen while the app
    starts, on a see-through window of its own: no frame, nothing around the camera, clicks pass
    through, the focus stays where it was. The frames are splash/NN.png, rendered from the
    animation's source by make_site.py; order.txt gives the frames a second, then the pose each
    frame shows. Anything missing or failing: no splash, the app just starts. done() runs once,
    when it is over; close() ends it early without that."""

    FADE = 6            # frames of fading out at the end

    def __init__(self, root, folder, done):
        self.root, self.folder, self.done = root, folder, done
        self.hwnd = self.dc = self.bitmap = self.old = None
        self.shown = self.t0 = None
        self.made = time.perf_counter()
        try:
            with open(os.path.join(folder, "order.txt")) as f:
                nums = [int(n) for n in f.read().split()]
            self.fps, self.order = nums[0], nums[1:]
            self._open()
            self._show(0, 255)
            ctypes.windll.user32.ShowWindow(ctypes.c_void_p(self.hwnd), 4)      # SW_SHOWNOACTIVATE
            root.after(10, self._tick)
        except Exception:
            self._end()
            root.after(0, self._finish)

    def _open(self):
        u, g = ctypes.windll.user32, ctypes.windll.gdi32
        with Image.open(os.path.join(self.folder, f"{self.order[0]:02d}.png")) as first:
            w, h = self.size = first.size
        area = wintypes.RECT()
        u.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)     # SPI_GETWORKAREA: the main screen less the taskbar
        u.CreateWindowExW.restype = ctypes.c_void_p
        u.CreateWindowExW.argtypes = ([wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
                                      + [ctypes.c_int] * 4 + [ctypes.c_void_p] * 4)
        # layered (per-pixel see-through), topmost, no taskbar button, click-through, never active; WS_POPUP
        self.hwnd = u.CreateWindowExW(0x00080000 | 0x8 | 0x80 | 0x20 | 0x08000000, "Static", APP, 0x80000000,
                                      area.left + (area.right - area.left - w) // 2,
                                      area.top + (area.bottom - area.top - h) // 2, w, h, None, None, None, None)
        if not self.hwnd:
            raise OSError("no splash window")

        class Header(ctypes.Structure):     # BITMAPINFOHEADER: 32-bit, top row first
            _fields_ = [("size", wintypes.DWORD), ("w", wintypes.LONG), ("h", wintypes.LONG),
                        ("planes", wintypes.WORD), ("bits", wintypes.WORD), ("rest", wintypes.DWORD * 6)]

        g.CreateCompatibleDC.restype = g.CreateDIBSection.restype = g.SelectObject.restype = ctypes.c_void_p
        g.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
        g.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT,
                                       ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, wintypes.DWORD]
        g.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        pixels = ctypes.c_void_p()
        self.dc = g.CreateCompatibleDC(None)
        self.bitmap = g.CreateDIBSection(self.dc, ctypes.byref(Header(40, w, -h, 1, 32)), 0, ctypes.byref(pixels),
                                         None, 0)
        if not self.bitmap:
            raise OSError("no splash bitmap")
        self.old = g.SelectObject(self.dc, self.bitmap)
        self.pixels = pixels.value

    def _show(self, index, alpha):
        """Frame `index` on screen, the whole of it at `alpha` (255 = as drawn)."""
        pose = self.order[index]
        if (pose, alpha) == self.shown:
            return
        if self.shown is None or pose != self.shown[0]:
            with Image.open(os.path.join(self.folder, f"{pose:02d}.png")) as im:
                data = im.convert("RGBA").convert("RGBa").tobytes("raw", "BGRa")    # what Windows blends
            ctypes.memmove(self.pixels, data, len(data))
        self.shown = (pose, alpha)
        blend = (ctypes.c_ubyte * 4)(0, 0, alpha, 1)        # AC_SRC_OVER, 0, the whole window's alpha, AC_SRC_ALPHA
        size, origin = wintypes.SIZE(*self.size), wintypes.POINT(0, 0)
        update = ctypes.windll.user32.UpdateLayeredWindow
        update.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                           ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        update(self.hwnd, None, None, ctypes.byref(size), self.dc, ctypes.byref(origin), 0, blend, 2)   # ULW_ALPHA

    def _tick(self):
        if self.hwnd is None:
            return
        now = time.perf_counter()
        if self.t0 is None:
            # the first pose stood there while the app was built: that counts, up to its own hold
            hold = next((i for i, p in enumerate(self.order) if p != self.order[0]), 0) / self.fps
            self.t0 = now - min(now - self.made, hold)
        i, n = int((now - self.t0) * self.fps), len(self.order)
        try:
            if i < n:
                self._show(i, 255)
            elif i < n + self.FADE:
                self._show(n - 1, 255 * (n + self.FADE - i) // (self.FADE + 1))
            else:
                raise StopIteration
        except Exception:               # over, or a frame would not load
            self._finish()
            return
        self.root.after(max(1, int((self.t0 + (i + 1) / self.fps - time.perf_counter()) * 1000)), self._tick)

    def _finish(self):
        self._end()
        done, self.done = self.done, None
        if done is not None:
            done()

    def close(self):
        """Off the screen at once; done() is not called."""
        self.done = None
        self._end()

    def _end(self):
        u, g = ctypes.windll.user32, ctypes.windll.gdi32
        hwnd, self.hwnd = self.hwnd, None
        for fn in (g.DeleteObject, g.DeleteDC, u.DestroyWindow):
            fn.argtypes = [ctypes.c_void_p]
        if self.dc:
            g.SelectObject(self.dc, self.old)
            g.DeleteObject(self.bitmap)
            g.DeleteDC(self.dc)
            self.dc = self.bitmap = None
        if hwnd:
            u.DestroyWindow(hwnd)


class WebcamApp(tk.Tk):
    def __init__(self):
        super().__init__()
        stay_quick()
        self.withdraw()             # the boot splash plays first; then the window, or the tray
        self._boot = BootSplash(self, os.path.join(RES, "splash"), self._booted)
        self.settings = read_json(SETTINGS_FILE)
        self.title(APP)
        try:
            self.iconbitmap(os.path.join(RES, "android-webcam.ico"))
        except Exception:
            pass
        set_window_icons(self, os.path.join(RES, "android-webcam.ico"))
        self.geometry("960x600")
        self.configure(bg=BG)
        self.minsize(MIN_W, MIN_H)

        # capture state (plain attributes: the capture thread reads these,
        # and it must never touch tk objects)
        self.cap = None             # the source: a PhoneLink or a media.Webcam
        self.running = False
        self._src_frame = None      # (newest av.VideoFrame, rotation) from the capture thread
        self._src_time = 0.0        # when it came; a source quiet for a moment gets the splash
        self._wait_line = ""        # what the splash says while reconnecting
        self._nudged = 0.0
        self.lock = threading.Lock()
        self.out = None             # ("windows" | "directshow", sender): the camera other apps see
        self.out_status = ""
        self._out_mode = None       # (w, h, fps) the sender was opened with
        self._out_reopen = False
        self._out_retry_at = 0.0
        self._closing = False
        self._frame_cv = threading.Condition(self.lock)    # signals each new frame
        self._thread = None
        self._tick_id = None
        self._restart_id = None
        self._hide_id = None
        self._frames = 0
        self._t0 = 0.0
        self._phone = None          # PhoneLink while the phone is the source
        self._connecting = False
        self._abort_connect = False
        self._fmt_seq = -1
        self._want_run = False      # the user wants the camera running (drives reconnects)
        self._retry_id = None
        self._seq = 0               # frames produced by the capture thread
        self._shown = None          # what the preview shows now
        self._photo = None
        self._preview = media.Renderer("rgb24")
        self._splash = media.Splash(PIXEL_FONT)
        self._webcams = []          # [(name, DirectShow id)], uAndroid Camera left out
        self._tray = None           # pystray icon while hidden in the tray
        self._tray_cmd = None
        self._name_popup = None
        self._panel = None          # the open list/slider box above a chip
        self._chip_click = False
        self._zoom_var = None
        self._zoom_job = None
        self._cam_outdated = False  # the installed Windows camera is older than the one this app carries
        self._phone_outdated = False    # so is the phone app (its hello names another version, or none)
        self._thumbs = None         # LiveThumbnails, once the window exists
        self._thumb_geo = (960, 600, True)  # picture area w, h and black bars, read on the UI thread
        self._thumb_seq = None      # the picture the thumbnail was last refreshed for
        self._thumb = media.Renderer("bgra")     # thumbnail and peek pictures (the UI thread only)
        self._told = None           # the update notice the tray has shown
        self._jumps = (0, [])       # the phone link's jumps back to live: how many seen, when the last few were

        # cam_index: "phone:<id>" is the phone app's camera <id> ("" = its front camera);
        # "cam:<name>" a webcam by its Windows name
        self.cam_index = "phone:"
        self.res = "1920x1080"
        self.fps = 60
        self.zoom = 1.0
        self.pan_x = 0.0        # in source-frame pixels
        self.pan_y = 0.0
        self.mirror = False
        self.follow = False     # FOLLOW: the view keeps the people in frame (drives zoom and pan)
        self._follow = follow.Follow(self._follow_grab, self._follow_gray) if follow else None
        self._gray = media.Renderer("gray")     # the follow thread's own
        self._follow_sent = 0.0     # when the phone last got the followed view
        self._follow_zoom = None    # the zoom text the overlay last showed while following
        self._follow_painted = 0.0
        self.status = "idle"
        self.measured_fps = 0.0
        self._size = (1920, 1080)   # the canvas: what OBS gets (the selected resolution)
        self._src = (1920, 1080)    # size the camera actually delivers (upright)
        self._scale = 1.0           # preview pixels per output pixel
        self._fitting = False       # the window is being resized to the picture
        self._fit_id = None
        self._settled = None        # client size after the last fit
        self._fit_pending = False   # the shape changed while maximised or fullscreen: fit on restore
        self._fit_queued = None     # a fit asked for while one was still animating
        self._drag = None
        self._hover = None
        self._hud_on = True

        # the few values that are bound to real widgets in the drawer
        self.tray = tk.BooleanVar(value=self.settings.get("tray", False))
        self.startup = tk.BooleanVar(value=self.settings.get("startup", False))
        self.start_tray = tk.BooleanVar(value=self.settings.get("start_tray", False))
        self.autostart = tk.BooleanVar(value=self.settings.get("autostart", True))
        self.phone_autoclose = tk.BooleanVar(value=self.settings.get("phone_autoclose", False))
        self.phone_light = tk.BooleanVar(value=self.settings.get("phone_light", True))
        # MENU > SETTINGS > "Resize window to aspect ratio": no black bars at all (off: bars above and below)
        self.fit_strict = tk.BooleanVar(value=self.settings.get("fit_strict", False))
        # MENU > SETTINGS > "Lower crop for 16:9 apps": an app that reads a taller canvas (4:3) at
        # 16:9 gets its lower part (off: the middle). _crop_low is the copy other threads read.
        self.crop_low = tk.BooleanVar(value=self.settings.get("crop_low", True))
        self._crop_low = self.crop_low.get()
        self._reader = None         # (w, h) the apps reading the Windows camera share, or None
        self.profile_name = tk.StringVar(value="default")

        self.profile = "default"
        self.profiles = read_json(PROFILES_FILE)
        if "default" not in self.profiles:
            self.profiles["default"] = self._profile_data()
        self.capabilities = read_json(CAPS_FILE)

        self._build()
        self._bind_keys()

        last = self.settings.get("last_profile")      # auto-load last profile
        self._load_profile(last if last in self.profiles else "default", quiet=True)
        if "mirror" in self.settings:                 # then MIRROR and FOLLOW as they were left
            self.mirror = bool(self.settings["mirror"])
        if "follow" in self.settings:
            self._set_follow(bool(self.settings["follow"]), remember=False)
        try:        # opens in the middle of the main screen, already in the picture's shape
            self._size = self._res_tuple()
            self.geometry(self._centred())
        except Exception:
            pass

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        if self.startup.get():
            self._set_startup(True)
        self._paint()
        self._out_thread = threading.Thread(target=self._out_loop, daemon=True)
        self._out_thread.start()
        self._events = [(self._event(SHOW_EVENT), self._show_window), (self._event(QUIT_EVENT), self.quit_app)]
        self.after(250, self._poll_events)
        self._refresh_webcams()
        self.after(1500, self._tidy_cameras)
        self.bind("<Configure>", self._on_root_configure, add="+")
        self.after(400, lambda: self._fit_window("width"))
        self.bind("<Unmap>", self._thumb_mode, add="+")
        self.bind("<Map>", self._thumb_mode, add="+")
        if self.autostart.get():        # a camera source: up as soon as the app is
            self.after(300, self._user_start)

    def _booted(self):
        """The boot splash is over: the window, or with "Start in system tray" straight to the
        tray (the camera has been starting all the while)."""
        self._boot = None
        if not (self.start_tray.get() and self._to_tray()):
            self.deiconify()

    def _centred(self):
        """The opening geometry: the size the first fit would give, centred on the main screen."""
        u = ctypes.windll.user32
        area, frame = wintypes.RECT(), wintypes.RECT()
        u.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)             # SPI_GETWORKAREA
        u.AdjustWindowRectEx(ctypes.byref(frame), 0x00CF0000, False, 0)     # what a title bar and borders add
        work = (area.left, area.top, area.right, area.bottom)
        extra = (frame.right - frame.left, frame.bottom - frame.top)
        w, h = self._fit_target("width", work, extra, (960, 600))
        return f"{w}x{h}+{(work[0] + work[2] - w - extra[0]) // 2}+{(work[1] + work[3] - h - extra[1]) // 2}"

    # ================= viewer + overlay =================
    def _build(self):
        c = self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0, cursor="hand2")     # see _cursor
        c.pack(fill="both", expand=True)
        self.img_item = c.create_image(0, 0, anchor="center")

        # idle screen
        c.create_text(0, 0, text="uANDROID WEBCAM", font=(FONT_TITLE, -48), fill=INK, tags=("idle", "idle_title"))
        c.create_text(0, 0, text="", font=(FONT_UI, 10), fill=DIM, tags=("idle", "idle_sub"))
        c.create_text(0, 0, text="free software that keeps spare phones out of the heap",
                      font=(FONT_UI, 10), fill="#3a3a3a", tags=("idle", "idle_tag"))

        # overlay: top line
        c.create_text(14, 10, anchor="nw", text="uANDROID WEBCAM", font=(FONT_TITLE, -16), fill=INK, tags=("hud", "title"))
        c.create_text(0, 13, anchor="nw", text="", font=(FONT_UI, 10), fill=DIM, tags=("hud", "status"))
        self._status_text = ""
        self._ui_font = tkfont.Font(family=FONT_UI, size=10)     # to trim the status line
        c.create_text(0, 8, anchor="ne", text="", font=(FONT_TITLE, -16), fill=GREEN, tags=("hud", "fps_read"))

        # overlay: bottom line of clickable "chips"
        self.left_chips = ["run", "cam", "aspect", "res", "fps", "zoom"]
        self.right_chips = ["menu", "mirror", "follow", "profile"]     # laid out right-to-left
        actions = {
            "run": lambda e: self.toggle_run(),
            "cam": self._menu_cam, "aspect": self._menu_aspect, "res": self._menu_res, "fps": self._menu_fps,
            "zoom": self._menu_zoom,
            "profile": self._menu_profile,
            "mirror": lambda e: self.toggle_mirror(),
            "follow": lambda e: self.toggle_follow(),
            "menu": lambda e: self.toggle_drawer(),
        }
        def chip_click(fn):
            def handler(e):
                self._chip_click = True     # tells the canvas binding, which runs next, to stay out
                return fn(e)
            return handler

        for name, fn in actions.items():
            c.create_text(0, 0, anchor="w", text=name, font=(FONT_UI, 10), fill=DIM, tags=("hud", "chip", name))
            c.tag_bind(name, "<Button-1>", chip_click(fn))
            c.tag_bind(name, "<Enter>", lambda e, n=name: self._set_hover(n))
            c.tag_bind(name, "<Leave>", lambda e: self._set_hover(None))
        c.tag_bind("profile", "<Button-3>", self._profile_actions)
        c.tag_bind("zoom", "<Button-3>", lambda e: self.reset_view())

        # overlay: crop minimap, only while zoomed in
        c.create_rectangle(0, 0, 1, 1, outline="#444", tags=("hud", "map", "map_out"))
        c.create_rectangle(0, 0, 1, 1, outline=INK, tags=("hud", "map", "map_in"))

        c.bind("<Configure>", lambda e: self._layout())
        c.bind("<Motion>", lambda e: self._wake())
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._drag_move)
        c.bind("<ButtonRelease-1>", self._release)
        c.bind("<Double-Button-1>", self._double)
        c.bind("<MouseWheel>", self._wheel)

        self._build_drawer()

    def _build_drawer(self):
        """Slide-in panel on the right edge of the viewer (not a window). Its list scrolls when the
        window is too short for all of it: the wheel anywhere over it, or the pill on its right edge."""
        outer = self.drawer = tk.Frame(self, bg=DRAWER_BG, width=DRAWER_W)
        outer.pack_propagate(False)
        view = self._drawer_view = tk.Canvas(outer, bg=DRAWER_BG, highlightthickness=0, bd=0)
        view.pack(fill="both", expand=True)
        d = self._drawer_body = tk.Frame(view, bg=DRAWER_BG)
        self._drawer_item = view.create_window(0, 0, window=d, anchor="nw", width=DRAWER_W)
        self._drawer_y = 0.0        # how far the list is scrolled, px
        self._drawer_to = 0.0       # where the wheel's glide is heading
        self._drawer_glide = None
        # the pill: drawn over the list's right margin, only while there is more than fits
        p = self._pill = tk.Canvas(outer, bg=DRAWER_BG, highlightthickness=0, bd=0, width=PILL_STRIP,
                                   cursor="hand2")
        self._pill_item = p.create_image(PILL_STRIP - PILL_EDGE - PILL_W, 0, anchor="nw")
        self._pill_box = (0, 0)     # the pill's top and height on the strip
        self._pill_key = None       # (height, colour) of the pill picture
        self._pill_photo = None
        self._pill_hot = False      # the pointer is on the strip
        self._pill_drag = None      # (pointer y, scroll) where a drag began
        p.bind("<Enter>", lambda e: self._pill_hover(True))
        p.bind("<Leave>", lambda e: self._pill_hover(False))
        p.bind("<ButtonPress-1>", self._pill_press)
        p.bind("<B1-Motion>", self._pill_move)
        p.bind("<ButtonRelease-1>", self._pill_release)
        self.drawer_open = False

        def head(text):
            lab = tk.Label(d, text=text, font=(FONT_TITLE, -16), fg=INK, bg=DRAWER_BG, anchor="w")
            lab.pack(fill="x", padx=14, pady=(12, 3))
            return lab

        def note(text, fg="#6a6a6a"):
            lab = tk.Label(d, text=text, font=(FONT_UI, 9), fg=fg, bg=DRAWER_BG, justify="left",
                           anchor="w", wraplength=DRAWER_W - 28)
            lab.pack(fill="x", padx=14)
            return lab

        def button(parent, text, cmd):
            return tk.Button(parent, text=text, font=(FONT_UI, 10), command=cmd, bg="#1c1c1c", fg="#cccccc",
                             activebackground="#2a2a2a", activeforeground="#ffffff", relief="flat", bd=0,
                             padx=8, pady=3, cursor="hand2")

        def check(text, var, cmd):
            tk.Checkbutton(d, text=text, variable=var, command=cmd, font=(FONT_UI, 10), fg="#aaaaaa",
                           bg=DRAWER_BG, selectcolor="#1c1c1c", activebackground=DRAWER_BG,
                           activeforeground="#ffffff", bd=0, highlightthickness=0,
                           cursor="hand2").pack(anchor="w", padx=10)

        head("PROFILE")
        row = tk.Frame(d, bg=DRAWER_BG)
        row.pack(fill="x", padx=14)
        ent = tk.Entry(row, textvariable=self.profile_name, font=(FONT_UI, 10), width=16, bg="#1c1c1c",
                       fg=INK, insertbackground=INK, relief="flat", bd=4)
        ent.pack(side="left")
        ent.bind("<Return>", lambda e: self.save_profile())
        button(row, "SAVE", self.save_profile).pack(side="left", padx=6)
        note("Saves camera, resolution, fps, pan/zoom, mirror and follow under this name.")

        head("CAMERA")
        row = tk.Frame(d, bg=DRAWER_BG)
        row.pack(fill="x", padx=14, pady=(0, 2))
        button(row, "INSTALL CAMERA", self.install_camera).pack(side="left")

        head("PHONE")
        row = tk.Frame(d, bg=DRAWER_BG)
        row.pack(fill="x", padx=14, pady=(0, 2))
        button(row, "INSTALL PHONE APP", self.install_phone_app).pack(side="left")
        note("Streams over the USB cable (USB debugging on). Pick PHONE under CAM.")
        # what is plugged in, folded away by default so SETTINGS stays in view
        self.connected_head = tk.Label(d, text="", font=(FONT_UI, 10), fg="#aaaaaa", bg=DRAWER_BG, anchor="w",
                                       cursor="hand2")
        self.connected_head.pack(fill="x", padx=14, pady=(6, 0))
        self.connected_head.bind("<Button-1>", lambda e: self._toggle_connected())
        self.connected_head.bind("<Enter>", lambda e: self.connected_head.configure(fg="#ffffff"))
        self.connected_head.bind("<Leave>", lambda e: self.connected_head.configure(fg="#aaaaaa"))
        self.phone_info = tk.Text(d, font=(FONT_UI, 9), bg=DRAWER_BG, fg="#6a6a6a", bd=0, highlightthickness=0,
                                  wrap="word", height=1, width=1, cursor="arrow", takefocus=0)
        self.phone_info.tag_configure("name", foreground=GREEN, font=(FONT_UI, 10))
        self.phone_info.tag_configure("num", foreground=BLUE)
        self.phone_info.bind("<Configure>", lambda e: self._fit_phone_info())
        self._connected_open = False
        self._toggle_connected(False)

        self._settings_head = head("SETTINGS")
        check("Start with Windows", self.startup, lambda: self._set_startup(self.startup.get()))
        check("Start in system tray", self.start_tray, self._save_settings)
        check("Close to system tray", self.tray, self._save_settings)
        check("Resize window to aspect ratio", self.fit_strict, self._fit_strict_changed)
        check("Phone app auto-close", self.phone_autoclose, self._phone_options_changed)
        check("Phone app auto-start", self.autostart, self._save_settings)
        check("Phone light on while shaded", self.phone_light, self._phone_options_changed)
        check("Lower crop for 16:9 apps", self.crop_low, self._crop_low_changed)

        # ABOUT: last in the list (scroll down to it in a short window)
        a = self.about = tk.Frame(d, bg=DRAWER_BG)
        a.pack(fill="x", side="top", pady=(0, 12))

        def about_label(text, fg, font, pady=(0, 0)):
            lab = tk.Label(a, text=text, font=font, fg=fg, bg=DRAWER_BG, justify="left", anchor="w",
                           wraplength=DRAWER_W - 28)
            lab.pack(fill="x", padx=14, pady=pady)
            return lab

        about_label("ABOUT", INK, (FONT_TITLE, -16), pady=(12, 3))
        styles = {"lead": (INK, (FONT_UI, 10), (0, 3)), "body": ("#8a8a8a", (FONT_UI, 9), (0, 3)),
                  "key": (GREEN, (FONT_UI, 9), (0, 0)), "link": (BLUE, (FONT_UI, 9), (0, 0))}
        last = None
        for kind, text in ABOUT:
            fg, font, pady = styles[kind]
            if kind in ("key", "link") and last != kind:
                pady = (4, 0)
            lab = about_label(text.format(camera=CAMERA, version=VERSION), fg, font, pady)
            if kind == "link":      # each opens its own address
                lab.configure(cursor="hand2")
                lab.bind("<Button-1>", lambda e, url=f"https://{text}/": webbrowser.open(url))
            last = kind
        d.bind("<Configure>", lambda e: self._drawer_fit())
        view.bind("<Configure>", lambda e: self._drawer_fit())
        # the wheel over anything in the drawer scrolls the list (before a widget's own wheel binding)
        self.bind_class("DrawerWheel", "<MouseWheel>", self._drawer_wheel)
        self._wheel_tag(outer)

    def _wheel_tag(self, w):
        w.bindtags(("DrawerWheel",) + tuple(w.bindtags()))
        for child in w.winfo_children():
            self._wheel_tag(child)

    def _phone_lines(self):
        """[(text, tag)] for the PHONE section: the phone's name, then per camera the sizes and
        rates it really streams (from its last hello), numbers tagged for colour."""
        phone = self.capabilities.get("phone") or {}
        name = phone.get("name") or phone.get("model")
        out = [(name, "name"), ("\n", None)] if name else [("No phone yet.", None), ("\n", None)]
        cams = []       # the main front and back camera
        for facing in ("front", "back"):
            cams += [c for c in phone.get("cams", []) if c.get("facing") == facing][:1]
        for c in cams:
            modes = c.get("modes", [])
            fast = [m for m in modes if max(m["fps"]) > 30]
            rest = [m for m in modes if max(m["fps"]) <= 30]
            out.append((c.get("facing", "").capitalize() + ": ", None))
            if fast:
                sizes = ", ".join(f"{m['w']}x{m['h']}" for m in fast)
                rates = ", ".join(str(r) for r in sorted({r for m in fast for r in m["fps"]}))
                out += [(sizes, "num"), (" at ", None), (rates, "num"), (" fps", None)]
            if rest:
                big = max(rest, key=lambda m: m["w"] * m["h"])
                top = max(r for m in rest for r in m["fps"])
                out += [("; " if fast else "", None), ("up to ", None), (f"{big['w']}x{big['h']}", "num"),
                        (" at ", None), (str(top), "num"), (" fps", None)]
            out.append(("\n", None))
        if self._webcams:
            out.append(("Webcams: ", None))
            for i, (n, _) in enumerate(self._webcams):
                out += [(", " if i else "", None), (n, "name")]
            out.append(("\n", None))
        if out[-1][0] == "\n":
            out.pop()
        return out

    def _toggle_connected(self, show=None):
        """Open or close the "What's connected?" line (closed at start, so SETTINGS is in view)."""
        self._connected_open = (not self._connected_open) if show is None else show
        self.connected_head.configure(text=("-  " if self._connected_open else "+  ") + "What's connected?")
        if self._connected_open:
            self._show_phone_info()
            self.phone_info.pack(fill="x", padx=14, pady=(2, 0), after=self.connected_head)
        else:
            self.phone_info.pack_forget()

    def _show_phone_info(self):
        t = self.phone_info
        t.configure(state="normal")
        t.delete("1.0", "end")
        for text, tag in self._phone_lines():
            t.insert("end", text, tag or ())
        t.configure(state="disabled")
        self.after_idle(self._fit_phone_info)

    def _fit_phone_info(self):
        """As tall as its wrapped lines, once it knows its width (and again when that changes)."""
        t = self.phone_info
        if t.winfo_width() < 20:
            return
        lines = t.count("1.0", "end", "displaylines")
        n = max(1, lines[0] if isinstance(lines, tuple) else (lines or 1))
        if int(t.cget("height")) != n:
            t.configure(height=n)

    # ----- overlay drawing -----
    def _set_hover(self, name):
        self._hover = name
        self._wake()
        self._paint()

    def _paint(self):
        """Refresh every overlay text/colour from state, then lay it out."""
        self._show_zoom()
        c = self.canvas
        vals = {
            "run": ("STOP" if self.running else "START", RED if self.running else GREEN),
            "cam": (self._cam_label(self.cam_index), DIM),
            "aspect": (aspect_of(*size_of(self.res)), DIM),
            "res": (self.res, DIM),
            "fps": (f"{self.fps} FPS", DIM),
            "zoom": (f"{self.zoom:.2f}x", DIM if self.zoom > 1.0 else OFF),
            "profile": (self.profile, DIM),
            "mirror": ("MIRROR", INK if self.mirror else OFF),
            "follow": ("FOLLOW", INK if self.follow else OFF),
            "menu": ("MENU", INK if self.drawer_open else DIM),
        }
        for name, (text, colour) in vals.items():
            c.itemconfigure(name, text=text, fill="#ffffff" if name == self._hover else colour)
        # while stopped the status sits under the big title, so the top line leaves it out
        top = [self.status, self.out_status] if self.running else [self.out_status]
        self._status_text = "  /  ".join(t for t in top if t)
        c.itemconfigure("status", text=self._status_text)
        c.itemconfigure("fps_read", text=f"{self.measured_fps:.1f} FPS" if self.running else "")
        idle_msg = "click to start" if self.status in ("idle", "stopped") else self.status
        c.itemconfigure("idle_sub", text=idle_msg)
        c.itemconfigure("idle", state="hidden" if self.running else "normal")
        c.itemconfigure("hud", state="normal" if self._hud_on else "hidden")
        if not (self._hud_on and self.running and self.zoom > 1.0):
            c.itemconfigure("map", state="hidden")
        self._cursor()
        self._layout()

    def _cursor(self):
        """The pointer says what a click does where it is: a hand on the chips and on the idle
        screen (a click starts the camera), the move arrows only where dragging pans the picture
        (zoomed in, or a window narrower than the source), else the plain arrow. Hidden with the
        overlay."""
        if not self._hud_on:
            want = "none"
        elif self._drag and self._drag[4] and self._can_pan():
            want = "fleur"          # mid-drag, passing over a chip
        elif self._hover or not self.running:
            want = "hand2"
        elif self._can_pan():
            want = "fleur"
        else:
            want = "arrow"
        if self.canvas.cget("cursor") != want:
            self.canvas.configure(cursor=want)

    def _can_pan(self):
        sw, sh = self._src
        cw, ch = self._window(sw, sh)
        return cw < sw - 1 or ch < sh - 1

    def _layout(self):
        c = self.canvas
        W, H = c.winfo_width(), c.winfo_height()
        right = W               # the drawer opens between the bars, so nothing here moves
        c.coords(self.img_item, W // 2, H // 2)
        size = -48 if W >= 560 else -32 if W >= 400 else -24      # a tall picture can make the window narrow
        if c.itemcget("idle_title", "font") != str((FONT_TITLE, size)):
            c.itemconfigure("idle_title", font=(FONT_TITLE, size))
        c.coords("idle_title", W // 2, H // 2 - 30)
        c.coords("idle_sub", W // 2, H // 2 + 22)
        c.coords("idle_tag", W // 2, H // 2 + 46)

        if not self._hud_on:
            return          # hidden items have no bbox to lay out against
        c.coords("fps_read", right - 14, 8)
        tx = c.bbox("title")[2] + 12
        c.coords("status", tx, 13)
        fb = c.bbox("fps_read")
        self._trim_status((fb[0] if fb and fb[2] - fb[0] > 2 else right - 14) - 12 - tx)

        # the chip bar: when the window is too narrow for all of them, the least needed drop out
        # (zoom, fps, size, shape, profile, follow, mirror, camera); START/STOP and MENU always stay
        y = H - BAR_H // 2
        widths = {}
        for name in self.left_chips + self.right_chips:
            c.itemconfigure(name, state="normal")
            b = c.bbox(name)
            widths[name] = (b[2] - b[0]) if b else 0
        left, right_side = list(self.left_chips), list(self.right_chips)

        def room():
            return 28 + sum(widths[n] + 20 for n in left + right_side) - 20

        for name in ("zoom", "fps", "res", "aspect", "profile", "follow", "mirror", "cam"):
            if room() <= right:
                break
            (left if name in left else right_side).remove(name)
        for name in self.left_chips + self.right_chips:
            if name not in left and name not in right_side:
                c.itemconfigure(name, state="hidden")
        x = 14
        for name in left:
            c.coords(name, x, y)
            x += widths[name] + 20
        x = right - 14
        for name in right_side:
            c.coords(name, x - widths[name], y)
            x -= widths[name] + 20

        # minimap: outer = whole frame, inner = the crop on screen
        sw, sh = self._src
        mw = 72
        mh = max(1, int(mw * sh / sw))
        mx, my = right - 14 - mw, H - BAR_H - 10 - mh
        cx, cy, cw, ch = self._view_box(sw, sh)
        k = mw / sw
        c.coords("map_out", mx, my, mx + mw, my + mh)
        c.coords("map_in", mx + cx * k, my + cy * k, mx + (cx + cw) * k, my + (cy + ch) * k)

    def _trim_status(self, room):
        """The top line's status, cut with "..." to the room left between the title and the fps."""
        full = self._status_text
        if room < 24:
            text = ""
        elif self._ui_font.measure(full) <= room:
            text = full
        else:
            text = full
            while text and self._ui_font.measure(text + "...") > room:
                text = text[:-1]
            text = text.rstrip() + "..." if text else ""
        if self.canvas.itemcget("status", "text") != text:
            self.canvas.itemconfigure("status", text=text)

    def _wake(self):
        """Show the overlay and (re)start its hide timer."""
        if self._hide_id is not None:
            self.after_cancel(self._hide_id)
        self._hide_id = self.after(HUD_HIDE_MS, self._sleep)
        if not self._hud_on:
            self._hud_on = True
            self._paint()           # the pointer comes back with it (_cursor)

    def _sleep(self):
        self._hide_id = None
        # stay visible while idle, while the menu is open, or under the pointer
        if not self.running or self.drawer_open or self._hover or self._drag:
            return
        self._hud_on = False
        self._paint()               # and hides the pointer

    def set_status(self, text):
        self.status = text
        self._paint()

    # ----- drawer -----
    def toggle_drawer(self, want=None):
        want = (not self.drawer_open) if want is None else want
        if want == self.drawer_open:
            return
        self.drawer_open = want
        if want:
            self.profile_name.set(self.profile)
            self.drawer.lift()
        else:
            self.focus_set()
        self._slide(DRAWER_W if want else 0, want)
        self._wake()
        self._paint()

    # the drawer's list scrolls: the wheel glides it, the pill follows and can be dragged
    def _drawer_span(self):
        """(list height, drawer height, furthest scroll), px."""
        content = self._drawer_body.winfo_reqheight()
        view = self._drawer_view.winfo_height()
        return content, view, max(0, content - view)

    def _drawer_fit(self):
        """The list or the drawer changed height: keep the scroll in range, redraw the pill."""
        most = self._drawer_span()[2]
        self._drawer_to = min(self._drawer_to, most)
        self._drawer_scroll(min(self._drawer_y, most))

    def _drawer_scroll(self, y, settle=False):
        """Scroll the list to y (px from its top). settle: no glide left to finish (a drag)."""
        most = self._drawer_span()[2]
        self._drawer_y = max(0.0, min(float(most), y))
        if settle:
            self._drawer_to = self._drawer_y
        self._drawer_view.coords(self._drawer_item, 0, -round(self._drawer_y))
        self._draw_pill()

    def _drawer_wheel(self, e):
        most = self._drawer_span()[2]
        if most > 0:
            self._drawer_to = max(0.0, min(float(most), self._drawer_to - e.delta / 120 * DRAWER_NOTCH))
            if self._drawer_glide is None:
                self._drawer_glide_step()
        return "break"

    def _drawer_glide_step(self):
        """A third of the way to where the wheel sent it, every frame: quick, then soft at the end."""
        gap = self._drawer_to - self._drawer_y
        if abs(gap) < 0.5:
            self._drawer_glide = None
            self._drawer_scroll(self._drawer_to)
            return
        self._drawer_glide = self.after(12, self._drawer_glide_step)
        self._drawer_scroll(self._drawer_y + gap / 3)

    def _stop_glide(self):
        if self._drawer_glide is not None:
            self.after_cancel(self._drawer_glide)
            self._drawer_glide = None

    def _draw_pill(self):
        """The pill's length is the share of the list in view, its place the scroll. Lit while
        pointed at, dragged or gliding. Hidden when the whole list fits."""
        content, view, most = self._drawer_span()
        p = self._pill
        if most <= 0 or view < 4 * PILL_MIN:
            if p.winfo_ismapped():
                p.place_forget()
            return
        if not p.winfo_ismapped():
            p.place(relx=1.0, x=0, y=0, anchor="ne", width=PILL_STRIP, relheight=1.0)
        track = view - 2 * PILL_EDGE
        h = max(PILL_MIN, round(track * view / content))
        top = PILL_EDGE + round((track - h) * self._drawer_y / most)
        self._pill_box = (top, h)
        lit = self._pill_hot or self._pill_drag is not None or self._drawer_glide is not None
        p.itemconfigure(self._pill_item, image=self._pill_image(h, PILL_LIT if lit else PILL_IDLE))
        p.coords(self._pill_item, PILL_STRIP - PILL_EDGE - PILL_W, top)

    def _pill_image(self, h, colour):
        """A smooth pill (drawn 4x and scaled down) on the drawer's colour."""
        if self._pill_key != (h, colour):
            s = 4
            img = Image.new("RGB", (PILL_W * s, h * s), DRAWER_BG)
            ImageDraw.Draw(img).rounded_rectangle((0, 0, PILL_W * s - 1, h * s - 1), radius=PILL_W * s // 2,
                                                  fill=colour)
            self._pill_photo = ImageTk.PhotoImage(img.resize((PILL_W, h), Image.Resampling.LANCZOS))
            self._pill_key = (h, colour)
        return self._pill_photo

    def _pill_hover(self, on):
        self._pill_hot = on
        self._draw_pill()

    def _pill_press(self, e):
        """On the pill: drag it. Elsewhere on its strip: it jumps there (centred on the pointer)."""
        self._stop_glide()
        top, h = self._pill_box
        if not top <= e.y <= top + h:
            self._drawer_scroll(self._pill_scroll(e.y - h / 2), settle=True)
        self._pill_drag = (e.y, self._drawer_y)
        self._draw_pill()

    def _pill_move(self, e):
        if self._pill_drag is not None:
            y0, s0 = self._pill_drag
            top0 = self._pill_top(s0)
            self._drawer_scroll(self._pill_scroll(top0 + e.y - y0), settle=True)

    def _pill_release(self, e):
        self._pill_drag = None
        self._draw_pill()

    def _pill_top(self, scroll):
        """Where the pill's top sits for a scroll."""
        content, view, most = self._drawer_span()
        h = self._pill_box[1]
        return PILL_EDGE + (view - 2 * PILL_EDGE - h) * scroll / max(1, most)

    def _pill_scroll(self, top):
        """The scroll that puts the pill's top there."""
        content, view, most = self._drawer_span()
        room = max(1, view - 2 * PILL_EDGE - self._pill_box[1])
        return (top - PILL_EDGE) / room * most

    def _slide(self, offset, opening):
        offset += -56 if opening else 56
        if opening and offset <= 0:
            offset = 0
        if not opening and offset >= DRAWER_W:
            self.drawer.place_forget()
            return
        self.drawer.place(relx=1.0, x=offset, y=TOP_H, anchor="ne", relheight=1.0, height=-(TOP_H + BAR_H))
        if offset:
            self.after(12, lambda: self._slide(offset, opening))

    # ----- chip menus -----
    def _popup(self, event, build):
        m = tk.Menu(self, tearoff=0, bg="#141414", fg="#cccccc", activebackground="#2a2a4a",
                    activeforeground="#ffffff", font=(FONT_UI, 10), bd=0, relief="flat")
        build(m)
        if getattr(event.widget, "master", None) is not self._panel:
            self._close_panel()
        try:
            m.tk_popup(event.x_root, event.y_root)
        finally:
            m.grab_release()

    @staticmethod
    def _items(menu, values, current, setter):
        for v in values:
            mark = "> " if v == current else "  "
            menu.add_command(label=f"{mark}{v}", command=lambda v=v: setter(v))

    @staticmethod
    def _labeled(menu, pairs, current, setter):
        for value, label in pairs:
            mark = "> " if value == current else "  "
            menu.add_command(label=mark + label, command=lambda v=value: setter(v))

    def _menu_cam(self, e):
        def build(m):
            if phonelink:
                cams = self.capabilities.get("phone", {}).get("cams", [])
                pairs = [(f"phone:{c['id']}", self._cam_label(f"phone:{c['id']}")) for c in cams]
                self._labeled(m, pairs or [("phone:", "PHONE  (uAndroid Webcam app over USB)")], self.cam_index, self.set_cam)
                m.add_separator()
            if self._webcams:
                self._labeled(m, [(f"cam:{n}", n) for n, _ in self._webcams], self.cam_index, self.set_cam)
            else:
                m.add_command(label="  no other cameras found", state="disabled")
        self._popup(e, build)
        self._refresh_webcams()     # a camera plugged in since shows next time

    def _menu_fps(self, e):
        self._popup(e, lambda m: self._items(m, self._fps_values(), self.fps, self.set_fps))

    # ----- boxes above a chip (drawn in the window, so their rows take any click) -----
    def _close_panel(self):
        panel, self._panel = self._panel, None
        self._zoom_var = None
        if panel is not None:
            panel.destroy()

    def _open_panel(self, chip):
        """An empty box above a chip, or None when that chip's box was open (the click closes it)."""
        was = getattr(self._panel, "chip", None)
        self._close_panel()
        if was == chip:
            return None
        f = self._panel = tk.Frame(self, bg="#141414", highlightthickness=1,
                                   highlightbackground="#333333", highlightcolor="#333333")
        f.chip = chip
        b = self.canvas.bbox(chip)
        if chip in self.right_chips:
            f.place(x=b[2], y=b[1] - 6, anchor="se")
        else:
            f.place(x=b[0], y=b[1] - 6, anchor="sw")
        return f

    def _menu_profile(self, e):
        f = self._open_panel("profile")
        if f is None:
            return
        for name in sorted(self.profiles):
            row = tk.Label(f, text=("> " if name == self.profile else "  ") + name, font=(FONT_UI, 10),
                           fg="#cccccc", bg="#141414", anchor="w", padx=8, pady=2, cursor="hand2")
            row.pack(fill="x")
            row.bind("<Enter>", lambda ev, r=row: r.configure(bg="#2a2a4a", fg="#ffffff"))
            row.bind("<Leave>", lambda ev, r=row: r.configure(bg="#141414", fg="#cccccc"))
            row.bind("<Button-1>", lambda ev, n=name: (self._close_panel(), self._load_profile(n)))
            row.bind("<Button-3>", lambda ev, n=name: self._profile_actions(ev, n))
        tk.Label(f, text="right-click a name: save, rename, delete", font=(FONT_UI, 9), fg="#6a6a6a",
                 bg="#141414", anchor="w", padx=8, pady=4).pack(fill="x")

    def _profile_actions(self, e, name=None):
        """Right-click menu for a profile: the chip's own, or a name in the open list."""
        name = self.profile if name is None else name
        b = self.canvas.bbox("profile")
        at = (b[2], b[1] - 6) if b else (e.x, e.y)
        saved = name in self.profiles

        def build(m):
            m.add_command(label=f"  save into '{name}'", command=lambda: self._profile_save_here(name),
                          state="normal" if saved else "disabled")
            m.add_command(label="  save as new...",
                          command=lambda: self._ask_name("save as", "", self._profile_save_as, at))
            m.add_command(label=f"  rename '{name}'...", state="normal" if saved else "disabled",
                          command=lambda: self._ask_name("rename to", name,
                                                         lambda new: self._profile_rename(name, new), at))
            m.add_command(label=f"  delete '{name}'", command=lambda: self._profile_delete(name),
                          state="normal" if saved and len(self.profiles) > 1 else "disabled")
        self._popup(e, build)
        self._close_panel()

    def _menu_zoom(self, e):
        """Slider plus a typed value, for fine framing."""
        f = self._open_panel("zoom")
        if f is None:
            return
        row = tk.Frame(f, bg="#141414")
        row.pack(padx=8, pady=(8, 4))
        var = tk.StringVar(value=f"{self.zoom:.2f}")
        # own slider on a canvas: it follows the pointer exactly and costs almost nothing to move
        width, pad, mid = 240, 8, 11
        bar = tk.Canvas(row, width=width, height=2 * mid, bg="#141414", highlightthickness=0, cursor="hand2")
        bar.create_line(pad, mid, width - pad, mid, fill="#3a3a3a", width=2)
        bar.create_line(pad, mid, pad, mid, fill=INK, width=2, tags="fill")
        bar.create_rectangle(0, 0, 0, 0, fill=INK, outline="", tags="knob")
        bar.pack(side="left")

        def draw():
            x = pad + (self.zoom - 1.0) / 3.0 * (width - 2 * pad)
            bar.coords("fill", pad, mid, x, mid)
            bar.coords("knob", x - 4, mid - 8, x + 4, mid + 8)

        def drag(ev):
            self.set_zoom(1.0 + 3.0 * (ev.x - pad) / (width - 2 * pad))

        bar.bind("<Button-1>", drag)
        bar.bind("<B1-Motion>", drag)
        f.draw = draw
        self._zoom_var = var
        draw()
        ent = tk.Entry(row, textvariable=var, font=(FONT_UI, 10), width=5, justify="right", bg="#1c1c1c",
                       fg=INK, insertbackground=INK, relief="flat", bd=4)
        ent.pack(side="left", padx=(8, 2))
        tk.Label(row, text="x", font=(FONT_UI, 10), fg=DIM, bg="#141414").pack(side="left")

        def typed(ev=None):
            try:
                self.set_zoom(float(var.get().lower().rstrip("x ").replace(",", ".")))
            except ValueError:
                pass
            var.set(f"{self.zoom:.2f}")
            ent.select_range(0, "end")
            return "break"

        ent.bind("<Return>", typed)
        ent.bind("<Escape>", lambda ev: (self._close_panel(), self.focus_set()))
        reset = tk.Label(row, text="RESET", font=(FONT_UI, 9), fg=DIM, bg="#141414", cursor="hand2", padx=8)
        reset.pack(side="left")
        reset.bind("<Button-1>", lambda ev: self.reset_view())
        tk.Label(f, text="zoom: wheel, left/right keys, pinch phone\npan: drag when zoomed", font=(FONT_UI, 9), fg="#6a6a6a",
                 bg="#141414", justify="left", anchor="w", padx=8).pack(fill="x", pady=(0, 6))

    def set_zoom(self, z):
        """Cheap on purpose, so dragging and key repeat stay smooth: the picture follows at
        once (the capture thread reads self.zoom); the phone and the overlay catch up 30x a second.
        Zooming by hand ends FOLLOW, from the zoom it had."""
        if self.follow:
            self._set_follow(False)
            self._push_view()
            self._paint()
        z = max(1.0, min(4.0, round(z, 2)))
        if z == self.zoom:
            return
        self.zoom = z
        self._clamp_pan()
        self._show_zoom()
        self.canvas.itemconfigure("zoom", text=f"{z:.2f}x")
        if self._zoom_job is None:
            self._zoom_job = self.after(33, self._zoom_settle)

    def _zoom_settle(self):
        self._zoom_job = None
        self._push_view()
        self._wake()
        self._paint()

    def nudge_zoom(self, step):
        self.set_zoom(self.zoom + step)

    def _show_zoom(self):
        """Keep the open zoom box in step with the zoom (wheel, keys, phone pinch, profile)."""
        panel = self._panel
        if self._zoom_var is None or panel is None:
            return
        self._zoom_var.set(f"{self.zoom:.2f}")
        panel.draw()

    def _ask_name(self, title, initial, done, at):
        """A small tooltip-style box above the profile chip: type, Enter to confirm, Esc to cancel."""
        if self._name_popup is not None:
            self._name_popup.destroy()
        f = self._name_popup = tk.Frame(self, bg="#141414", highlightthickness=1,
                                        highlightbackground="#333333", highlightcolor="#333333")
        tk.Label(f, text=title, font=(FONT_UI, 9), fg=DIM, bg="#141414").pack(anchor="w", padx=8, pady=(6, 2))
        var = tk.StringVar(value=initial)
        ent = tk.Entry(f, textvariable=var, font=(FONT_UI, 10), width=20, bg="#1c1c1c", fg=INK,
                       insertbackground=INK, relief="flat", bd=4)
        ent.pack(padx=8, pady=(0, 8))
        f.place(x=at[0], y=at[1], anchor="se")
        ent.focus_set()
        ent.select_range(0, "end")

        def finish(ok):
            if self._name_popup is not f:
                return "break"
            self._name_popup = None
            name = var.get().strip()
            f.destroy()
            self.focus_set()
            if ok and name:
                done(name)
            return "break"

        ent.bind("<Return>", lambda ev: finish(True))
        ent.bind("<Escape>", lambda ev: finish(False))
        ent.bind("<FocusOut>", lambda ev: finish(False))

    def _write_profiles(self, msg):
        try:
            write_json(PROFILES_FILE, self.profiles)
        except Exception as e:
            self.set_status(f"profiles not saved: {e}")
            return
        self._save_settings()
        self.set_status(msg)
        self._push_profiles()

    def _push_profiles(self):
        """The phone shows the profile and lists them (tap loads, hold: save/rename/delete)."""
        link = self._phone
        if link is not None and link.alive:
            link.send_profiles(sorted(self.profiles), self.profile)

    def _phone_profile(self, cmd):
        """A profile action picked on the phone."""
        what, name, to = cmd.get("do"), str(cmd.get("name", "")).strip(), str(cmd.get("to") or "").strip()
        if not name:
            return
        if what == "load":
            self._load_profile(name)
        elif what == "save":
            self._profile_save_here(name)
        elif what == "save_as":
            self._profile_save_as(name)
        elif what == "rename" and to:
            self._profile_rename(name, to)
        elif what == "delete":
            self._profile_delete(name)
        self._push_profiles()

    def _profile_save_here(self, name=None):
        name = self.profile if name is None else name
        self.profiles[name] = self._profile_data()
        self.profile = name
        self.profile_name.set(name)
        self._write_profiles(f"saved '{name}'")

    def _profile_save_as(self, name):
        self.profiles[name] = self._profile_data()
        self.profile = name
        self.profile_name.set(name)
        self._write_profiles(f"saved '{name}'")

    def _profile_rename(self, old, name):
        if name == old:
            return
        if name in self.profiles:
            self.set_status(f"'{name}' already exists")
            return
        self.profiles[name] = self.profiles.pop(old, self._profile_data())
        if self.profile == old:
            self.profile = name
            self.profile_name.set(name)
        self._write_profiles(f"renamed '{old}' to '{name}'")

    def _profile_delete(self, old=None):
        """Deletes the profile only: what is streaming stays as it is, marked unsaved."""
        old = self.profile if old is None else old
        if len(self.profiles) <= 1 or old not in self.profiles:
            return
        self.profiles.pop(old)
        if self.profile != old:
            self._write_profiles(f"deleted '{old}'")
            return
        self.profile = UNSAVED
        self.profile_name.set("")
        self._write_profiles(f"deleted '{old}' - right-click the profile to save these settings")

    # ----- aspect ratio and resolution -----
    def _cam_modes(self):
        """[{"w", "h", "fps": [...]}] the current source offers: the phone lists its own; a
        webcam's come from Windows when it is first picked (empty until then)."""
        if self._is_phone():
            return self._phone_modes()
        out = []
        for w, h, top in self.capabilities.get(self.cam_index, {}).get("modes", []):
            rates = sorted({f for f in FPS_OPTIONS if f <= top} | {top})
            out.append({"w": w, "h": h, "fps": rates})
        return out

    def _res_options(self, aspect=None):
        """Resolutions offered for this source, largest first, optionally one aspect only:
        [(res, max fps or None)]."""
        modes = self._cam_modes()
        if modes:
            out = [(f"{x['w']}x{x['h']}", max(x["fps"])) for x in modes]
        else:
            out = [(r, None) for r in ALL_RESOLUTIONS]
        if aspect:
            out = [o for o in out if aspect_of(*size_of(o[0])) == aspect]
        return sorted(out, key=lambda o: -size_of(o[0])[0] * size_of(o[0])[1])

    def _menu_aspect(self, e):
        aspects = sorted({aspect_of(*size_of(r)) for r, _ in self._res_options()}, key=aspect_value)
        current = aspect_of(*size_of(self.res))
        self._popup(e, lambda m: self._items(m, aspects, current, self.set_aspect))

    def set_aspect(self, aspect):
        """Pick the size in this aspect closest to the current height, preferring ones that
        keep the current fps (4:3 on a phone usually tops out at 30)."""
        options = self._res_options(aspect)
        if not options:
            return
        _, h = size_of(self.res)
        keeps = [o for o in options if o[1] is None or o[1] >= self.fps] or options
        res, top = min(keeps, key=lambda o: (abs(size_of(o[0])[1] - h), -size_of(o[0])[1]))
        if top is not None and top < self.fps:
            self.status = f"{aspect} goes up to {top} fps on this camera"
        self.set_res(res)

    def _menu_res(self, e):
        aspect = aspect_of(*size_of(self.res))
        options = self._res_options(aspect) or self._res_options()
        pairs = [(r, f"{r}   {top} fps max" if top else r) for r, top in options]
        self._popup(e, lambda m: self._labeled(m, pairs, self.res, self.set_res))

    def _fps_values(self):
        for x in self._cam_modes():
            if f"{x['w']}x{x['h']}" == self.res:
                return x["fps"]
        return [30, 60, 120] if self._is_phone() else FPS_OPTIONS

    # ----- the phone source -----
    def _is_phone(self, cam=None):
        cam = self.cam_index if cam is None else cam
        return isinstance(cam, str) and cam.startswith("phone")

    def _phone_cam(self):
        """Phone camera id ('' = let the phone pick its front camera)."""
        return self.cam_index.split(":", 1)[1] if self._is_phone() else ""

    def _phone_info(self, cam=None):
        cam_id = (cam if cam is not None else self.cam_index).split(":", 1)[1]
        cams = self.capabilities.get("phone", {}).get("cams", [])
        for c in cams:
            if c["id"] == cam_id:
                return c
        return next((c for c in cams if c["facing"] == "front"), None)

    def _phone_modes(self):
        if not self._is_phone():
            return []
        info = self._phone_info()
        return info["modes"] if info else []

    def _cam_label(self, cam):
        if not self._is_phone(cam):
            name = str(cam).split(":", 1)[-1]
            return name if len(name) <= 24 else name[:23] + "."
        info = self._phone_info(cam)
        return f"PHONE {info['label']}" if info else "PHONE"

    def _refresh_webcams(self):
        """List the webcams in the background (FFmpeg asks DirectShow; ~0.3 s)."""
        def done(cams, err):
            if err is None:
                self._webcams = cams
                if self._connected_open:
                    self._show_phone_info()
        self._bg(media.list_webcams, done)

    def _learn_modes(self, cam, open_id):
        """A webcam's sizes and rates, asked once and kept in capabilities.json."""
        def done(modes, err):
            if err is not None or not modes:
                return
            self.capabilities[cam] = {"modes": [list(m) for m in modes]}
            try:
                write_json(CAPS_FILE, self.capabilities)
            except Exception:
                pass
            self._modes_changed()
        self._bg(lambda: media.webcam_modes(open_id), done)

    def _res_tuple(self):
        return tuple(int(x) for x in self.res.split("x"))

    def _modes_changed(self):
        options = [r for r, _ in self._res_options()]
        if options and self.res not in options and not self._is_phone():
            self.set_res(options[0])
        self._save_settings()
        self._paint()

    # ----- capture settings (changing one while running reopens capture) -----
    def set_cam(self, v):
        self.cam_index = v
        self._changed()

    def set_res(self, v):
        self.res = v
        self._changed()

    def set_fps(self, v):
        self.fps = int(v)
        self._changed()

    def _changed(self):
        self._paint()
        if self.running and self._phone is not None and self._is_phone():
            # the phone switches in place; its format message updates the chips
            w, h = self._res_tuple()
            self._phone.send_config(self._phone_cam(), w, h, self.fps)
            return
        if self.running:
            if self._restart_id is not None:
                self.after_cancel(self._restart_id)
            self._restart_id = self.after(250, self._restart)

    def _restart(self):
        self._restart_id = None
        if self.running:
            self.stop()
            self.start()

    # ================= pan / zoom / mirror =================
    def _took_chip_click(self):
        """True once after a chip handled the click: its binding runs before the canvas's."""
        took, self._chip_click = self._chip_click, False
        return took

    def _press(self, e):
        self.focus_set()
        if self._took_chip_click():
            self._drag = None
            return
        self._close_panel()
        if self.drawer_open:
            self.toggle_drawer(False)
        self._drag = (e.x, e.y, self.pan_x, self.pan_y, False)

    def _double(self, e):
        if not self._took_chip_click():
            self.reset_view()

    def _drag_move(self, e):
        if not self._drag:
            return
        if self.follow:     # a hand on the view ends FOLLOW; the drag starts from where it was
            self._set_follow(False)
            self._drag = (e.x, e.y, self.pan_x, self.pan_y, True)
            self._paint()
        sx, sy, px, py, _ = self._drag
        self._drag = (sx, sy, px, py, True)
        # preview pixels -> source pixels, so the picture follows the pointer
        cw, _ = self._window(*self._src)
        k = cw / (self._size[0] * self._scale)
        self.pan_x = px + (e.x - sx) * k
        self.pan_y = py + (e.y - sy) * k
        self._clamp_pan()
        self._push_view()
        self._wake()
        self._paint()

    def _release(self, e):
        drag, self._drag = self._drag, None
        self._cursor()
        if drag and not drag[4] and not self.running:
            self._user_start()      # a plain click on the idle screen starts capture

    def _wheel(self, e):
        self.set_zoom(self.zoom + (0.25 if e.delta > 0 else -0.25))

    def _clamp_pan(self):
        w, h = self._src
        cw, ch = self._window(w, h)
        mx, my = (w - cw) / 2, (h - ch) / 2
        self.pan_x = max(-mx, min(mx, self.pan_x))
        self.pan_y = max(-my, min(my, self.pan_y))

    def reset_view(self):
        self._set_follow(False)
        self.zoom, self.pan_x, self.pan_y = 1.0, 0.0, 0.0
        self._show_zoom()
        self._push_view()
        self._paint()

    def toggle_mirror(self):
        self.mirror = not self.mirror
        self._save_settings()
        self._push_view()
        self._paint()

    def toggle_follow(self):
        if self._follow is None:
            self.set_status("FOLLOW needs Windows 10 or later")
            return
        self._set_follow(not self.follow)
        self._push_view()
        self._paint()

    def _set_follow(self, on, remember=True):
        """FOLLOW on: the view eases from where it is to the people in front of the camera.
        Off: the view stays where FOLLOW left it (pan and zoom by hand from there).
        remember: the app opens with it next time (not for a profile load or an error)."""
        if self._follow is None or on == self.follow:
            return
        if on:
            sw, sh = self._src
            cx, cy = 0.5 - self.pan_x / sw, 0.5 - self.pan_y / sh
            self._follow.canvas = self._size
            self._follow.start(self.zoom, 1 - cx if self.mirror else cx, cy)
            self.follow = True
            self._follow_zoom = None
        else:
            self._take_followed_view()
            self.follow = False
            self._follow.stop()
        if remember:
            self._save_settings()

    def _take_followed_view(self):
        """The followed framing becomes the view's own zoom and pan."""
        sw, sh = self._src
        z, px, py = self._view_now(sw, sh)
        self.zoom = max(1.0, min(4.0, z))
        self.pan_x, self.pan_y = px, py
        self._clamp_pan()

    def _follow_tick(self):
        """UI thread, every tick while FOLLOW is on: the overlay and the phone see the framing
        (the cameras and the preview read it straight from the follower on every frame)."""
        f = self._follow
        if f.error:
            err, f.error = f.error, None
            self._set_follow(False, remember=False)
            self.set_status(f"FOLLOW off: {err}")
            self._push_view()
            self._paint()
            return
        self._take_followed_view()
        now = time.time()
        if now - self._follow_sent >= 0.033:
            self._follow_sent = now
            self._push_view()
        shown = f"{self.zoom:.2f}"
        if shown != self._follow_zoom and now - self._follow_painted >= 0.066:    # the zoom chip, 15x a second
            self._follow_zoom = shown
            self._follow_painted = now
            self._show_zoom()
            self._paint()

    def _follow_grab(self):
        """The follow thread's picture: the newest one, while running."""
        with self.lock:
            return self._src_frame if self.running else None

    def _follow_gray(self, frame, rot, w, h):
        """Follow thread: the whole upright picture, unmirrored, small and grey."""
        sw, sh = media.upright(frame.width, frame.height, rot)
        return bytes(media.planes(self._gray.render(frame, rot, False, (0, 0, sw & ~1, sh & ~1), (w, h)))[0])

    def _view_now(self, w, h):
        """(zoom, pan_x, pan_y) for a w*h upright source: FOLLOW's framing at this moment, or the
        view set by hand. Any thread."""
        f = self._follow
        if self.follow and f is not None:
            f.canvas = self._size
            z, cx, cy = f.view()
            if self.mirror:
                cx = 1 - cx
            return z, (0.5 - cx) * w, (0.5 - cy) * h
        return self.zoom, self.pan_x, self.pan_y

    def _phone_options_changed(self):
        """Settings the phone app carries out. Light: keep its camera light (Android's green dot)
        bright while shaded, or let the shade turn the screen down, dimming the dot too.
        Auto-close: it leaves when uAndroid Webcam does (8 s after losing it, if it was ended)."""
        self._save_settings()
        link = self._phone
        if link is not None and link.alive:
            link.send_options(self.phone_light.get(), self.phone_autoclose.get())

    def _push_view(self):
        """Pan/zoom/mirror/follow changed here: the phone shows the same crop."""
        link = self._phone
        if link is not None and link.alive:
            sw, sh = self._src
            link.send_view(self.zoom, self.pan_x / sw, self.pan_y / sh, self.mirror, self.follow)

    def _take_phone_view(self, v):
        """Pan/zoom/mirror/follow changed on the phone (pinch, drag, double-tap, a chip). While
        following, the phone's zoom and pan are only the framing it was sent; a pinch or drag
        there ends FOLLOW and its view counts (a phone app without FOLLOW never sends "f")."""
        sw, sh = self._src
        mirror = bool(v.get("m", False))
        if mirror != self.mirror:
            self.mirror = mirror
            self._save_settings()
        want = bool(v.get("f", False))
        if not (self.follow and want):
            if self.follow:
                self._set_follow(False)
            self.zoom = max(1.0, min(4.0, float(v.get("z", 1.0))))
            self.pan_x = float(v.get("px", 0.0)) * sw
            self.pan_y = float(v.get("py", 0.0)) * sh
            self._clamp_pan()
            self._set_follow(want)
        self._show_zoom()
        self._wake()
        self._paint()

    def _take_phone_format(self, fmt):
        if fmt.get("paused"):
            self.status = "phone: " + (fmt.get("error") or "camera paused - open uAndroid Webcam on the phone")
            self._paint()
            return
        w, h, fps = int(fmt["w"]), int(fmt["h"]), int(fmt["fps"])
        self.cam_index = f"phone:{fmt['cam']}"
        self.res = f"{w}x{h}"
        self.fps = fps
        self._set_size((w, h))
        self._clamp_pan()
        sensor = f"  (sensor {fmt['sensor_fps']})" if fmt.get("high_speed") else ""
        self.status = f"phone {fmt.get('facing', '')} {w}x{h} at {fps}{sensor}"
        self._paint()

    def _window(self, w, h):
        """Size of the canvas window in a w*h source (see media.window)."""
        return media.window(w, h, self._size[0], self._size[1], self.zoom)

    def _view_box(self, w, h, aspect=None):
        """The canvas window (x, y, w, h) in an upright w*h source, moved by the pan; with aspect,
        the part an app of that shape gets (see _crop_keep)."""
        z, px, py = self._view_now(w, h)
        return media.crop_box(w, h, self._size[0], self._size[1], z, px, py, aspect, self._crop_keep())

    def _crop_keep(self):
        """Where an app that reads the canvas at a wider shape (a 4:3 canvas at 16:9) is cut:
        the lower crop, else the middle. While FOLLOW frames the view, faces stay on its eye
        line (the cut at that fraction leaves them at the same height). Any thread."""
        if self.follow and self._follow is not None:
            return follow.EYE_LINE
        return 1.0 if self._crop_low else 0.5

    def _crop_low_changed(self):
        self._crop_low = self.crop_low.get()
        self._save_settings()
        self._shown = None                      # the preview's mark moves with it

    # ================= keys =================
    def _bind_keys(self):
        # few keys on purpose: a stray Space, M or R must not stop or change a live stream
        keys = {"f": self.toggle_fullscreen, "<F11>": self.toggle_fullscreen,
                "<Escape>": self._escape,
                "<Left>": lambda: self.nudge_zoom(-0.01), "<Right>": lambda: self.nudge_zoom(0.01),
                "<Shift-Left>": lambda: self.nudge_zoom(-0.1), "<Shift-Right>": lambda: self.nudge_zoom(0.1)}
        for key, fn in keys.items():
            self.bind(key, lambda e, fn=fn: self._key(e, fn))
        for n in range(1, 10):
            self.bind(str(n), lambda e, n=n: self._key(e, lambda: self._quick_profile(n)))

    def _key(self, e, fn):
        # keys typed into the profile-name box are text, not shortcuts
        if isinstance(e.widget, (tk.Entry, tk.Button, tk.Checkbutton)) and fn != self._escape:
            return
        fn()

    def _escape(self):
        if self._panel is not None:
            self._close_panel()
        elif self.drawer_open:
            self.toggle_drawer(False)
        elif self.attributes("-fullscreen"):
            self.attributes("-fullscreen", False)

    def toggle_fullscreen(self):
        self.attributes("-fullscreen", not self.attributes("-fullscreen"))

    def _quick_profile(self, n):
        names = sorted(self.profiles)
        if n <= len(names):
            self._load_profile(names[n - 1])

    def toggle_run(self):
        if self.running or self._connecting:
            self._want_run = False
            self._cancel_retry()
            self.stop()
        else:
            self._user_start()

    def _user_start(self):
        self._want_run = True
        self._cancel_retry()
        self.start()

    def _cancel_retry(self):
        if self._retry_id is not None:
            self.after_cancel(self._retry_id)
            self._retry_id = None

    def _retry_later(self, why, delay=3000):
        """The source dropped out (cable, phone app closed, phone locked, webcam unplugged):
        keep trying, and meanwhile the camera shows the splash, not a frozen picture."""
        if not self._want_run:
            return
        self._wait_line = "reconnecting to the phone" if self._is_phone() else "reconnecting to the camera"
        self.set_status(f"{why} - retrying")
        self._cancel_retry()
        self._retry_id = self.after(delay, self._retry)

    def _retry(self):
        self._retry_id = None
        if self._want_run and not self.running and not self._connecting:
            self.start()

    # ================= profiles / settings =================
    def _profile_data(self):
        return {"cam": self.cam_index, "res": self.res, "fps": self.fps, "zoom": self.zoom,
                "pan_x": self.pan_x, "pan_y": self.pan_y, "mirror": self.mirror, "follow": self.follow}

    def save_profile(self):
        name = self.profile_name.get().strip() or "default"
        self.profiles[name] = self._profile_data()
        try:
            write_json(PROFILES_FILE, self.profiles)
        except Exception as e:
            self.set_status(f"save failed: {e}")
            return
        self.profile = name
        self._save_settings()
        self.focus_set()
        self.set_status(f"saved '{name}'")

    def _load_profile(self, name, quiet=False):
        p = self.profiles.get(name)
        if not isinstance(p, dict):
            return
        before = (self.cam_index, self.res, self.fps)
        cam = str(p.get("cam", "phone:"))
        # older profiles numbered webcams 0-9; those numbers meant nothing stable, so the phone
        self.cam_index = cam if cam.startswith(("phone:", "cam:")) else "phone:"
        self.res = p.get("res", "1280x960") if "x" in str(p.get("res", "")) else "1280x960"
        self.fps = int(p.get("fps", 60))
        # a profile's MIRROR and FOLLOW win over the remembered ones (saved before FOLLOW existed: off)
        self._set_follow(False, remember=False)
        self.zoom = max(1.0, min(4.0, float(p.get("zoom", 1.0))))
        self.pan_x = float(p.get("pan_x", 0.0))
        self.pan_y = float(p.get("pan_y", 0.0))
        self.mirror = bool(p.get("mirror", False))
        self._set_follow(bool(p.get("follow", False)), remember=False)
        self.profile = name
        self.profile_name.set(name)
        if quiet:
            return
        self._save_settings()
        self.status = f"loaded '{name}'" if not self.running else "running"
        self._push_view()
        self._push_profiles()
        if (self.cam_index, self.res, self.fps) != before:
            self._changed()
        else:
            self._paint()

    def _save_settings(self):
        try:
            write_json(SETTINGS_FILE, {"tray": self.tray.get(),
                                       "startup": self.startup.get(),
                                       "start_tray": self.start_tray.get(),
                                       "autostart": self.autostart.get(),
                                       "phone_autoclose": self.phone_autoclose.get(),
                                       "phone_light": self.phone_light.get(),
                                       "fit_strict": self.fit_strict.get(),
                                       "crop_low": self.crop_low.get(),
                                       "last_profile": self.profile,
                                       "mirror": self.mirror, "follow": self.follow})
        except Exception:
            pass

    def _set_startup(self, on):
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                for name in (OLD_RUN_NAME,) + (() if on else (RUN_NAME,)):
                    try:
                        winreg.DeleteValue(key, name)
                    except FileNotFoundError:
                        pass
                if on:
                    winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, launch_command())
        except Exception:
            pass
        self._save_settings()

    # ================= camera =================
    def _bg(self, work, done):
        """Run work() on a thread; done(result, error) then runs on the UI thread."""
        box = {}

        def run():
            try:
                box["ok"] = work()
            except Exception as e:
                box["err"] = e
            box["done"] = True

        def poll():
            if "done" not in box:
                self.after(100, poll)
                return
            done(box.get("ok"), box.get("err"))

        threading.Thread(target=run, daemon=True).start()
        self.after(100, poll)

    def start(self):
        if self.running or self._connecting:
            return
        self._src = self._res_tuple()
        self._set_size(self._src)
        if self._is_phone():
            self._start_phone()
        else:
            self._start_webcam()

    def _start_webcam(self):
        """Opened on a worker thread (a camera can take seconds), and retried like the phone."""
        cam = self.cam_index
        name = cam.split(":", 1)[1]
        w, h = self._size
        fps = self.fps
        self._connecting = True
        self._abort_connect = False
        self._wait_line = "connecting to the camera"
        self.set_status(f"opening {name}...")

        def work():
            cams = media.list_webcams()
            ids = dict(cams)
            if name not in ids:
                raise OSError(f"{name} not found - plugged in?")
            return cams, ids[name], media.Webcam(ids[name], w, h, fps)

        def done(res, err):
            self._connecting = False
            if self._abort_connect:
                if res:
                    res[2].close()
                self.set_status("stopped")
                if self._want_run and not self.running:
                    self._retry_later("restarting", delay=100)
                return
            if err is not None:
                self._retry_later(str(err))
                return
            self._webcams, open_id, webcam = res
            self._begin(webcam, phone=False)
            if cam not in self.capabilities:
                self._learn_modes(cam, open_id)

        self._bg(work, done)

    def _start_phone(self):
        if phonelink is None:
            self.set_status("phone link needs: pip install av")
            return
        self._connecting = True
        self._abort_connect = False
        self._wait_line = "connecting to the phone"
        need_adb = phonelink.find_adb() is None
        self.set_status("getting adb from Google (first run only)..." if need_adb else "connecting to the phone...")
        w, h = self._size
        want = (self._phone_cam(), w, h, self.fps)
        link = phonelink.PhoneLink()

        def done(_, err):
            self._connecting = False
            if self._abort_connect:         # stopped, or settings changed while connecting
                link.close()
                self.set_status("stopped")
                if self._want_run and not self.running:
                    self._retry_later("restarting", delay=100)
                return
            if err is not None:
                link.close()
                self.set_status(str(err))
                self._retry_later(str(err))
                return
            self._phone = link
            self._fmt_seq = -1
            self._jumps = (0, [])
            if (link.hello.get("version") != PHONE_VERSION) != self._phone_outdated:
                self._phone_outdated = not self._phone_outdated
                self._out_reopen = True         # the top line says it
            self.capabilities["phone"] = {"model": link.hello.get("model", ""), "name": link.hello.get("name", ""),
                                          "cams": link.cameras()}
            self._show_phone_info()
            try:
                write_json(CAPS_FILE, self.capabilities)
            except Exception:
                pass
            self._begin(link, phone=True)
            self._push_view()
            link.send_options(self.phone_light.get(), self.phone_autoclose.get())
            self._push_profiles()

        def work():
            if need_adb:
                phonelink.fetch_adb()
            link.connect(want)

        self._bg(work, done)

    def _begin(self, cap, phone):
        self.cap = cap
        self.running = True
        self.status = "running"
        self.measured_fps = 0.0
        self._t0 = time.time()
        self._frames = 0
        with self.lock:
            self._src_frame = None
            self._src_time = time.time()
        self._thread = threading.Thread(target=self._loop, args=(cap,), daemon=True)
        self._thread.start()
        self._wake()
        self._paint()
        self._tick()

    def install_phone_app(self):
        if phonelink is None:
            self.set_status("phone link needs: pip install av")
            return
        need_adb = phonelink.find_adb() is None
        self.set_status("getting adb, then installing the phone app..." if need_adb else "installing the phone app...")

        def done(_, err):
            if err is None and self._phone_outdated:
                self._phone_outdated = False
                self._out_reopen = True
            self.set_status(f"install: {err}" if err is not None else "phone app installed - pick PHONE under CAM")

        self._bg(lambda: (phonelink.fetch_adb() if need_adb else None, phonelink.install())[1], done)

    def stop(self):
        if self._connecting:
            self._abort_connect = True
        self.running = False
        if self._tick_id is not None:
            self.after_cancel(self._tick_id)
            self._tick_id = None
        # let the capture thread finish its read before the device is released
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        if self.cap is not None:
            self.cap.release()
            self.cap = None
        self._phone = None
        with self.lock:
            self._src_frame = None
        self._photo = None
        self._shown = None
        self.canvas.itemconfigure(self.img_item, image="")
        self.status = "stopped"
        self._wake()
        self._paint()

    # ================= the camera other apps see =================
    def install_camera(self):
        """MENU > INSTALL CAMERA: the Windows camera (one administrator prompt). If that is declined
        or fails, the DirectShow camera instead, which needs no rights but only OBS sees."""
        if camdevice is None:
            self.set_status(f"{CAMERA} needs Windows")
            return
        if camdevice.mf_installed() and not camdevice.mf_outdated():
            self.set_status(f"{CAMERA} is installed - pick it in any app")
            return
        self.set_status(f"installing {CAMERA} - accept the Windows prompt")

        def work():
            try:
                camdevice.install_mf()
                return f"{CAMERA} installed - pick it in any app"
            except camdevice.CameraError as e:
                if not camdevice.registered_path():
                    camdevice.install()
                return f"{e} - {CAMERA} installed for OBS only"

        def done(msg, err):
            self._cam_outdated = camdevice.mf_outdated()
            self._out_reopen = True
            self.set_status(f"camera install: {err}" if err is not None else msg)

        self._bg(work, done)

    def _open_out(self, w, h, fps):
        """Output thread only. The Windows camera when installed, else the DirectShow camera;
        at the canvas size and rate."""
        self._out_mode = (w, h, fps)
        if camdevice is not None and camdevice.mf_installed():
            # apps open it at the size they ask for; the canvas is the size offered first
            camdevice.write_canvas(w, h, fps)
            self.out = ("windows", camdevice.MFCameraOut())
            self.out_status = self._update_note() or f"camera '{CAMERA}' {w}x{h} {fps}"
            return
        if camdevice is not None and camdevice.registered_path():
            try:
                self.out = ("directshow", camdevice.CameraOut(w, h, fps))
                self.out_status = f"camera '{CAMERA}' {w}x{h} {fps}"
            except Exception as e:
                self.out_status = f"camera '{CAMERA}': {e}"
            return
        self.out_status = "no camera yet - MENU > INSTALL CAMERA"

    def _update_note(self):
        """What came with this version and still needs the user's click, or ""."""
        parts = (["INSTALL CAMERA"] if self._cam_outdated else []) + (["INSTALL PHONE APP"] if self._phone_outdated else [])
        return "update: MENU > " + ", ".join(parts) if parts else ""

    def _tray_tell(self):
        """In the tray nobody sees the top line: the update notice comes as a tray notification,
        once (the tray poll calls this; an icon that is not up yet is tried again)."""
        note = self._update_note()
        if note and note != self._told and self._tray is not None:
            try:
                self._tray.notify(f"Open {APP}: " + note.split(": ", 1)[1], f"{APP} {VERSION} update")
                self._told = note
            except Exception:
                pass

    def _close_out(self):
        out, self.out = self.out, None
        self._reader = None
        if out is not None:
            try:
                out[1].close()
            except Exception:
                pass

    def _splash_line(self):
        """Why the camera shows the splash instead of a picture, or None. Any thread."""
        now = time.time()
        if not self.running:
            return (self._wait_line or "reconnecting") if self._want_run else None
        link = self._phone
        if link is not None:
            if link.fmt.get("paused"):
                return "phone: " + (link.fmt.get("error") or "open uAndroid Webcam on the phone")
            if now - self._src_time > 1.0:
                return "waiting for the phone camera"
        elif now - self._src_time > 1.5:
            return "waiting for the camera"
        return None

    def _picture(self, renderers, src, size, pix_fmt, stills):
        """Planes for a camera output: the canvas from the newest picture, else the splash, else
        black (stopped). size and pix_fmt are what the camera hands to apps; another shape than
        the canvas is cropped to."""
        line = self._splash_line()
        if src is not None and line is None:
            frame, rot = src
            sw, sh = media.upright(frame.width, frame.height, rot)
            box = self._view_box(sw, sh, aspect=size[0] / size[1])
            renderer = renderers.get(pix_fmt)
            if renderer is None:
                renderer = renderers[pix_fmt] = media.Renderer(pix_fmt)
            try:
                return media.planes(renderer.render(frame, rot, self.mirror, box, size))
            except Exception:
                line = "picture error - retrying"
        key = (size, pix_fmt, line)
        data = stills.get(key)
        if data is None:
            if len(stills) > 4:
                stills.clear()
            img = self._splash.image(size, line) if line else Image.new("RGB", size)
            data = stills[key] = media.still(img, pix_fmt)
        return data

    def _out_loop(self):
        """Feeds the camera for the app's whole run. Each new picture goes out as it arrives
        (a 60 fps phone reaches the app frame for frame), never faster than the selected rate
        or than the apps reading the camera take them, and again 10 times a second when nothing
        new comes, so the camera stays live: the splash while a source reconnects, black while
        stopped. Nothing is rendered while no app has the camera open. A new size or rate
        reopens the camera. Only this thread touches the sender."""
        sent_seq, last_send = None, 0.0
        renderers, stills = {}, {}      # per pixel format; the splash and black, ready to send
        stream = None                   # the Windows camera's (w, h, pixel format, fps) while apps read it
        while not self._closing:
            w, h = self._size
            fps = max(1, int(self.fps))
            want = (w, h, fps)
            if (self._out_reopen or (self.out is not None and self._out_mode != want)
                    or (self.out is None and time.time() >= self._out_retry_at)):
                self._out_reopen = False
                self._close_out()
                self._open_out(*want)
                if self.out is None:
                    # a new size waits for the app holding the old one to let go: retry soon
                    self._out_retry_at = time.time() + 0.5
            out = self.out
            if out is None:
                time.sleep(0.1)
                continue
            kind, cam = out
            # slack below the frame period: a 60 fps source arrives with a few ms of jitter and
            # must still pass one for one; at 60 a 120 fps source still sends every other frame
            rate = min(fps, stream[3]) if stream and stream[3] else fps
            period = 1.0 / rate - 0.004
            # Same rate on both sides: every picture goes out; one that comes early (two close
            # together after a hiccup) waits out the rest of its frame time, it is not dropped.
            # A stream slower than the source (an app asks 30 fps of a 60 fps phone): a picture
            # goes when it arrives a frame time after the last one and the ones before it are
            # skipped, so the stream gets every second picture, evenly spaced.
            thin = rate < fps
            wait = last_send + period - time.time()
            if wait > 0 and not thin:
                time.sleep(wait)
            deadline = time.time() + 0.1
            with self._frame_cv:
                if not self.running:
                    self._frame_cv.wait(0.1)
                while self.running and not self._closing:
                    now = time.time()
                    if self._seq != sent_seq:
                        if not thin or now - last_send >= period:
                            break
                        sent_seq = self._seq            # too soon for the slower stream: skipped
                    if now >= deadline:
                        break
                    self._frame_cv.wait(deadline - now)
                src, seq = (self._src_frame, self._seq) if self.running else (None, -1)
            try:
                if kind == "windows":
                    stream = cam.target()           # None while no app has the camera open
                    self._reader = stream[:2] if stream is not None else None
                    if stream is not None:
                        cam.write(stream, self._picture(renderers, src, stream[:2], stream[2], stills))
                else:
                    cam.send(self._picture(renderers, src, (w, h), "bgr24", stills)[0])
                sent_seq = seq
                last_send = time.time()
            except Exception as e:
                self.out_status = f"camera output failed: {e}"
                time.sleep(0.5)
        self._close_out()

    def _loop(self, cap):
        """Capture thread (no tk calls): publishes the newest source picture."""
        while self.running:
            ok, frame, rot = cap.read()     # waits up to 0.5 s for the next picture
            if not ok:
                if not cap.alive:
                    time.sleep(0.1)         # gone; the UI notices and reconnects
                continue
            self._src = media.upright(frame.width, frame.height, rot)
            with self._frame_cv:
                self._src_frame = (frame, rot)
                self._src_time = time.time()
                self._seq += 1
                self._frame_cv.notify_all()
            self._frames += 1

    def _sync_phone(self):
        """UI thread: pick up what the phone changed. False when the link is gone."""
        link = self._phone
        if link is None:
            return True
        if not link.alive:
            err = link.error or "link closed"
            self.stop()
            self._retry_later(f"phone link lost ({err})", delay=1000)
            return False
        # a quiet phone that is not reporting a camera problem: first ask for a fresh key frame
        # (the decoder resyncs on it), and after 6 s start the link over
        quiet = time.time() - self._src_time
        if not link.fmt.get("paused") and quiet > 2.0:
            if quiet > 6.0:
                self.stop()
                self._retry_later("phone stopped sending", delay=300)
                return False
            if time.time() - self._nudged > 2.0:
                self._nudged = time.time()
                link.request_key_frame()
        # the link jumps back to live when video queues up; three jumps in ten seconds mean this PC
        # is too busy for the stream as it is, and the top line says so until that is over
        seen, when = self._jumps
        now = time.time()
        if link.sync.jumps != seen:
            when = [t for t in when if now - t < 10.0] + [now]
            self._jumps = (link.sync.jumps, when)
            if len(when) >= 3 and not link.fmt.get("paused"):
                self.set_status("PC busy - skipping to stay live")
        elif when and now - when[-1] >= 10.0:
            self._jumps = (seen, [])
            if self.status.startswith("PC busy") and link.fmt:
                self._take_phone_format(link.fmt)
        while link.profile_cmds:
            self._phone_profile(link.profile_cmds.popleft())
        if link.fmt_seq != self._fmt_seq and link.fmt:
            self._fmt_seq = link.fmt_seq
            self._take_phone_format(link.fmt)
        v = link.view
        if v is not None:
            link.view = None
            self._take_phone_view(v)
        return True

    def _tick(self):
        if not self.running:
            return
        if not self._sync_phone():
            return
        if self.follow:
            self._follow_tick()
        cap = self.cap
        if self._phone is None and cap is not None and not cap.alive:
            err = cap.error or "camera stopped"
            self.stop()
            self._retry_later(err, delay=1000)
            return
        self._draw_preview()
        now = time.time()
        dt = now - self._t0
        if dt >= 1.0:
            # what really arrives: the phone link counts pictures over USB, a webcam decoded ones
            self.measured_fps = cap.fps if cap is not None else 0.0
            self._frames = 0
            self._t0 = now
            self.canvas.itemconfigure("fps_read", text=f"{self.measured_fps:.1f} FPS")
        self._tick_id = self.after(16, self._tick)

    def _draw_preview(self):
        """The canvas, fitted to the window: rendered straight from the source picture at the
        preview size (cheaper than scaling a full canvas), or the splash while it is quiet."""
        state = self.state()
        if state in ("iconic", "withdrawn"):        # minimised, or hidden in the tray
            if state == "iconic" and self._thumbs is not None and self._seq != self._thumb_seq:
                self._thumb_seq = self._seq
                self._thumbs.refresh()              # the taskbar thumbnail and the peek stay live
            return
        with self.lock:
            src, seq = self._src_frame, self._seq
        line = self._splash_line()
        W, H = max(self.canvas.winfo_width(), 2), max(self.canvas.winfo_height(), 2)
        cw, ch = self._size
        if self._bezels():
            H_pic = max(2, H - 2 * BEZEL)       # the overlay keeps its black bars, whatever the window
        else:
            H_pic = H
        s = self._scale = min(W / cw, H_pic / ch)
        iw, ih = max(2, int(cw * s)) & ~1, max(2, int(ch * s)) & ~1
        key = (seq if line is None else line, iw, ih, self._hud_on, self.zoom, self.pan_x, self.pan_y, self.mirror,
               self._reader, self._crop_keep())
        if key == self._shown:
            return
        self._shown = key
        img = None
        if line is None and src is not None:
            frame, rot = src
            box = self._view_box(*media.upright(frame.width, frame.height, rot))
            try:
                img = media.to_image(self._preview.render(frame, rot, self.mirror, box, (iw, ih)))
            except Exception:
                line = "picture error - retrying"
        if img is None:
            img = self._splash.image((iw, ih), line or "starting").copy()
        if self._hud_on:
            # dim the strips under the overlay text so it stays readable, and the part of the
            # picture the apps reading the camera at another shape do not get (one dim for both)
            y0 = (H - ih) // 2
            boxes = [b for b in ((0, 0, iw, TOP_H - y0), (0, ih - (BAR_H - y0), iw, ih)) if b[3] > b[1]]
            cut = self._cut_boxes(iw, ih) if line is None else []
            if cut:
                mask = Image.new("L", (iw, ih))
                draw = ImageDraw.Draw(mask)
                for b in boxes + cut:
                    draw.rectangle((b[0], b[1], b[2] - 1, b[3] - 1), fill=255)
                img.paste(img.point(lambda v: v >> 1), None, mask)
            else:
                for box in boxes:
                    img.paste(img.crop(box).point(lambda v: v >> 1), box)
        if self._photo is not None and (self._photo.width(), self._photo.height()) == (iw, ih):
            self._photo.paste(img)          # cheaper than a new photo every frame
        else:
            self._photo = ImageTk.PhotoImage(img)
            self.canvas.itemconfigure(self.img_item, image=self._photo)
        if self._hud_on and self.zoom > 1.0:
            self.canvas.itemconfigure("map", state="normal")
            self._layout()

    def _cut_boxes(self, iw, ih):
        """While the apps reading the Windows camera share another shape than the canvas (a 4:3
        canvas read at 16:9): the parts of an iw*ih preview of the canvas they do not get."""
        reader = self._reader
        cw, ch = self._size
        if reader is None or abs(reader[0] / reader[1] - cw / ch) < 0.01:
            return []
        x0, y0, x1, y1 = media.kept(cw, ch, reader[0] / reader[1], self._crop_keep())
        X0, Y0, X1, Y1 = round(x0 * iw), round(y0 * ih), round(x1 * iw), round(y1 * ih)
        boxes = ((0, 0, iw, Y0), (0, Y1, iw, ih), (0, Y0, X0, Y1), (X1, Y0, iw, Y1))
        return [b for b in boxes if b[2] > b[0] and b[3] > b[1]]

    # ================= live taskbar thumbnail =================
    def _thumb_mode(self, e=None):
        """Minimised: the thumbnail and peek come from here, live. Shown: Windows' own."""
        if e is not None and e.widget is not self:
            return
        try:
            state = self.state()
            # what the thumbnail and peek need from tk, read here: Windows asks for them from
            # inside its message handling, where tk must not be called
            self._thumb_geo = (max(2, self.canvas.winfo_width()), max(2, self.canvas.winfo_height()),
                               self._bezels())
            if self._thumbs is None:
                if state == "withdrawn":
                    return
                thumbs = LiveThumbnails(int(self.wm_frame(), 16), self._thumb_picture, self._thumb_client)
                _KEEP.append(thumbs)        # Windows calls it until the window is gone: never freed
                self._thumbs = thumbs
            self._thumbs.mode(state == "iconic")
            self._thumb_seq = None
        except Exception:
            pass

    def _thumb_client(self):
        """The window's picture area and where it sits inside the window, for the peek."""
        frame = wintypes.RECT()
        ctypes.windll.user32.AdjustWindowRectEx(ctypes.byref(frame), 0x00CF0000, False, 0)
        return self._thumb_geo[:2], wintypes.POINT(-frame.left, -frame.top)

    def _thumb_picture(self, w, h, frame):
        """BGRA bytes: the picture fitted into w x h; with frame, inside the window's black bars."""
        with self.lock:
            src = self._src_frame
        line = self._splash_line()
        cw, ch = self._size
        room = h - 2 * BEZEL if frame and self._thumb_geo[2] else h
        s = min(w / cw, max(2, room) / ch)
        iw, ih = max(2, int(cw * s)) & ~1, max(2, int(ch * s)) & ~1
        pic = None
        if line is None and src is not None and self.running:
            f, rot = src
            box = self._view_box(*media.upright(f.width, f.height, rot))
            try:
                pic = Image.frombuffer("RGBA", (iw, ih), bytes(media.planes(self._thumb.render(
                    f, rot, self.mirror, box, (iw, ih)))[0]), "raw", "BGRA", 0, 1)
            except Exception:
                pic = None
        if pic is None:
            pic = self._splash.image((iw, ih), line or "click to start").convert("RGBA")
        if (iw, ih) != (w, h):
            whole = Image.new("RGBA", (w, h), (0, 0, 0, 255))
            whole.paste(pic, ((w - iw) // 2, (h - ih) // 2))
            pic = whole
        return pic.tobytes("raw", "BGRA")

    # ================= window fitted to the picture =================
    # Built in: the window always takes the picture's shape plus a black bar above and below that carries
    # the overlay text; never black at the sides, whatever shape the window is dragged to (only fullscreen
    # and maximised, which cannot change shape, may show side bars).
    # MENU > SETTINGS > "Resize window to aspect ratio" (off by default): the same, with no bars: the window
    # is exactly the picture, no black anywhere; the overlay goes over the picture (on its dimmed strips).

    def _set_size(self, size):
        """The canvas (what the cameras get). A new shape refits the window, keeping the picture's size."""
        old, self._size = self._size, size
        if old[0] * size[1] != old[1] * size[0]:
            self.after_idle(self._fit_window, "area")

    @property
    def _fullscreen(self):
        return bool(int(self.attributes("-fullscreen")))

    def _bezels(self):
        """The picture never goes under the overlay: a black bar stays above and below it (not with
        "Resize window to aspect ratio", and not fullscreen, where the screen sets the shape)."""
        return not self.fit_strict.get() and not self._fullscreen

    def _bezel(self):
        return 0 if self.fit_strict.get() else BEZEL

    def _fit_strict_changed(self):
        self._save_settings()
        self._shown = None                      # redraw the picture at its new size
        self._fit_window("width")

    def _on_root_configure(self, e):
        if e.widget is not self or self._fitting:
            return
        if self._fit_pending and self.state() == "normal" and not self._fullscreen:
            if self._fit_id is not None:
                self.after_cancel(self._fit_id)
            self._fit_id = self.after(200, lambda: self._fit_window("area"))
            return
        if (e.width, e.height) == self._settled:
            return
        if self._fit_id is not None:
            self.after_cancel(self._fit_id)
        self._fit_id = self.after(300, self._fit_after_drag)

    def _fit_after_drag(self):
        """After the user resized it: keep the side they dragged, fit the other one."""
        self._fit_id = None
        u = ctypes.windll.user32
        if (u.GetAsyncKeyState(0x01) | u.GetAsyncKeyState(0x02)) & 0x8000:     # still dragging
            self._fit_id = self.after(150, self._fit_after_drag)
            return
        W, H = self.winfo_width(), self.winfo_height()
        W0, H0 = self._settled or (W, H)
        mode = "width" if abs(W - W0) / max(W0, 1) >= abs(H - H0) / max(H0, 1) else "height"
        self._fit_window(mode)

    def _frame_rect(self):
        """(screen work area of the window's monitor, extra width and height of the title bar and borders)."""
        u = ctypes.windll.user32
        hwnd = int(self.wm_frame(), 16)
        r = wintypes.RECT()
        u.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
        extra = (max(0, r.right - r.left - self.winfo_width()), max(0, r.bottom - r.top - self.winfo_height()))

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD)]

        u.MonitorFromWindow.restype = wintypes.HANDLE
        u.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        mon = u.MonitorFromWindow(wintypes.HWND(hwnd), 2)        # MONITOR_DEFAULTTONEAREST
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(mi)
        if mon and u.GetMonitorInfoW(mon, ctypes.byref(mi)):
            w = mi.rcWork
            work = (w.left, w.top, w.right, w.bottom)
        else:
            work = (0, 0, self.winfo_screenwidth(), self.winfo_screenheight())
        return work, extra

    def _fit_target(self, mode, work, extra, now=None):
        """Client size for the picture's shape. mode: "width" or "height" keeps that side,
        "area" keeps the picture as big as it is. now: the size to start from (the window's)."""
        cw, ch = self._size
        a = cw / ch
        b = self._bezel()
        min_w, min_h = MIN_W, MIN_H
        W, H = now or (self.winfo_width(), self.winfo_height())
        if mode == "area":
            ih = math.sqrt(W * max(1, H - 2 * b) / a)
            iw = ih * a
        elif mode == "height":
            ih = max(1, H - 2 * b)
            iw = ih * a
        else:
            iw = W
            ih = iw / a
        # never below the smallest window: grow both sides to keep the shape
        if iw < min_w:
            iw, ih = min_w, min_w / a
        if ih + 2 * b < min_h:
            ih = min_h - 2 * b
            iw = ih * a
        tw, th = iw, ih + 2 * b
        maxw, maxh = work[2] - work[0] - extra[0], work[3] - work[1] - extra[1]
        if th > maxh:               # too tall for the screen: as tall as fits
            th = maxh
            tw = (th - 2 * b) * a
        if tw > maxw:
            tw = maxw
            th = tw / a + 2 * b
        # a very tall picture (9:16) at the smallest width still gets side bars: the overlay needs the room
        return max(min_w, round(tw)), max(min_h, round(min(th, maxh)))

    def _fit_window(self, mode, check=True):
        if self._fitting:
            self._fit_queued = mode             # run once this one has finished
            return
        if self.state() != "normal" or self._fullscreen:
            self._fit_pending = True        # done when the window is restored
            return
        self._fit_pending = False
        self._fit_id = None
        self.update_idletasks()
        try:
            work, extra = self._frame_rect()
        except Exception:
            return
        tw, th = self._fit_target(mode, work, extra)
        W, H = self.winfo_width(), self.winfo_height()
        if abs(tw - W) <= 1 and abs(th - H) <= 1:
            self._settled = (W, H)
            return
        m = re.match(r"\d+x\d+\+(-?\d+)\+(-?\d+)$", self.wm_geometry())     # X, Y of the outer frame
        x0, y0 = (int(m.group(1)), int(m.group(2))) if m else (self.winfo_x(), self.winfo_y())
        x = max(work[0], min(x0, work[2] - tw - extra[0]))      # stay on its screen
        y = max(work[1], min(y0, work[3] - th - extra[1]))
        self._fitting = True
        steps = 9                                                # ~150 ms, easing out

        def step(i):
            k = 1 - (1 - i / steps) ** 3
            self.geometry(f"{round(W + (tw - W) * k)}x{round(H + (th - H) * k)}"
                          f"+{round(x0 + (x - x0) * k)}+{round(y0 + (y - y0) * k)}")
            if i < steps:
                self.after(16, step, i + 1)
            else:
                self._settled = (tw, th)
                self.after(150, self._fit_done, check)

        step(1)

    def _fit_done(self, check=True):
        self._fitting = False
        if self._fit_queued:
            mode, self._fit_queued = self._fit_queued, None
            self._fit_window(mode)
        elif check:
            # Windows can refuse or adjust a size (snap, screen edge): look again once
            self.after(200, self._fit_window, "width", False)

    # ================= system tray =================
    def on_close(self):
        if self.tray.get() and self._to_tray():
            return
        self.quit_app()

    def _to_tray(self):
        """Hide the window; the camera keeps running. Tray icon: click to show, menu to quit."""
        if pystray is None:
            self.set_status("close to tray needs: pip install pystray")
            return False
        if self._tray is None:
            image = tray_image()
            menu = pystray.Menu(pystray.MenuItem(f"Show {APP}", lambda: self._tray_say("show"), default=True),
                                pystray.MenuItem("Quit", lambda: self._tray_say("quit")))
            self._tray = tray_icon_class()(RUN_NAME, image, APP, menu)
            self._tray.run_detached()
        self.withdraw()
        self.after(200, self._tray_poll)
        return True

    def _tray_say(self, cmd):
        self._tray_cmd = cmd        # tray thread: no tk calls, the poll picks it up

    def _tray_poll(self):
        cmd, self._tray_cmd = self._tray_cmd, None
        if cmd == "show":
            self._show_window()
        elif cmd == "quit":
            self.quit_app()
        elif self._tray is not None:
            self._tray_tell()
            self.after(200, self._tray_poll)

    def _tray_stop(self):
        tray, self._tray = self._tray, None
        if tray is not None:
            try:
                tray.stop()
            except Exception:
                pass

    def _show_window(self):
        """Out of the tray or the taskbar, to the front (a second launch asks for this)."""
        if self._boot is not None:      # asked for while the boot splash plays: the window now
            self._boot.close()
            self._boot = None
        self._tray_stop()
        self.deiconify()
        if self.state() == "iconic":
            self.state("normal")
        self.lift()
        self.attributes("-topmost", True)
        self.after(100, lambda: self.attributes("-topmost", False))
        self.focus_force()

    @staticmethod
    def _event(name):
        """A named auto-reset event other processes can set (None if Windows refuses)."""
        try:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateEventW.restype = wintypes.HANDLE
            k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
            return k32.CreateEventW(None, False, False, name) or None
        except Exception:
            return None

    def _poll_events(self):
        """A second launch (show) or the installer (quit) signalling this copy."""
        wait = ctypes.windll.kernel32.WaitForSingleObject
        wait.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        for handle, action in self._events:
            if handle and wait(handle, 0) == 0:
                action()
                if action == self.quit_app:
                    return
        self.after(250, self._poll_events)

    def _tidy_cameras(self):
        """With the Windows camera installed, the per-user DirectShow one is a duplicate in
        OBS: remove it (left over from before the Windows camera, or a declined prompt)."""
        if camdevice is None:
            return

        def work():
            if camdevice.mf_installed() and camdevice.registered_path():
                camdevice.uninstall()
            return camdevice.mf_outdated()

        def done(outdated, err):
            if outdated:            # stays in the top line until MENU > INSTALL CAMERA is done
                self._cam_outdated = True
                self._out_reopen = True
        self._bg(work, done)

    def quit_app(self):
        if self._phone is not None and self.phone_autoclose.get():
            self._phone.send_quit()     # "Phone app auto-close": it leaves with us
        if self._boot is not None:
            self._boot.close()
        if self._thumbs is not None:
            self._thumbs.close()        # the object itself stays in _KEEP: a late message finds it
            self._thumbs = None
        self._tray_stop()
        self._want_run = False
        self._cancel_retry()
        self.stop()
        self._closing = True
        with self._frame_cv:
            self._frame_cv.notify_all()
        if self._out_thread.is_alive():
            self._out_thread.join(timeout=2.0)
        self.destroy()


def claim_instance():
    """The first copy gets a handle to keep; a second launch shows the first copy and gets None."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    k32.OpenEventW.restype = wintypes.HANDLE
    k32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    k32.SetEvent.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    mutex = k32.CreateMutexW(None, False, INSTANCE_MUTEX)
    if ctypes.get_last_error() != 183:          # ERROR_ALREADY_EXISTS
        return mutex
    ctypes.windll.user32.AllowSetForegroundWindow(-1)    # let it come to the front
    event = k32.OpenEventW(0x0002, False, SHOW_EVENT)    # EVENT_MODIFY_STATE
    if event:
        k32.SetEvent(event)
        k32.CloseHandle(event)
    return None


if __name__ == "__main__":
    instance = claim_instance()
    if instance is None:
        sys.exit(0)
    app = WebcamApp()
    app.mainloop()
