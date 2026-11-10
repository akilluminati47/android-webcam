"""android_webcam.py - Android Webcam: lightweight phone-as-webcam preview + profile GUI.

Runs on Windows. Uses OpenCV for capture, tkinter for UI, and feeds the "Android Webcam"
camera (camera/, camdevice.py) that OBS and other apps pick; OBS's own virtual
camera (pyvirtualcam) is the fallback. The output is exactly the selected canvas:
the chosen resolution, panned and cropped, never letterboxed.
Fonts: Fusion Pixel 8px Mono (headers) + RIPPS2 Sleek Case (detail text).
No effects, no filters - raw full color, pan/zoom, profiles.

The whole UI lives inside the viewer: the feed fills the window and a thin
overlay (drawn on the same canvas) fades away when the mouse is still.
"""
import ctypes
import json
import math
import os
import sys
import threading
import time
import webbrowser

import cv2
import numpy as np
from PIL import Image, ImageTk

import tkinter as tk

try:
    import pyvirtualcam
    HAS_VCAM = True
except Exception:
    HAS_VCAM = False

try:    # the Android Webcam phone app link (needs adb + PyAV); webcams work without it
    import phonelink
except Exception:
    phonelink = None

try:    # the "Android Webcam" camera other apps pick (camera/, installed per user)
    import camdevice
except Exception:
    camdevice = None

try:    # close to the system tray
    import pystray
except Exception:
    pystray = None

# BASE holds user state (next to the script or exe); RES holds bundled assets
# (same folder from source, the unpack dir in a PyInstaller one-file build).
FROZEN = getattr(sys, "frozen", False)
BASE = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
RES = getattr(sys, "_MEIPASS", BASE)
FONT_DIR = os.path.join(RES, "fonts")
PROFILES_FILE = os.path.join(BASE, "profiles.json")
CAPS_FILE = os.path.join(BASE, "capabilities.json")
SETTINGS_FILE = os.path.join(BASE, "settings.json")

RIPPS2_FONT = os.path.join(FONT_DIR, "RIPPS2Sleek-BoldCase.ttf")
PIXEL_FONT = os.path.join(FONT_DIR, "fusion-pixel-8px-monospaced-latin.ttf")

GITHUB_URL = "https://github.com/akilluminati47"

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
UNSAVED = "unsaved"         # profile label after deleting the current profile
CONNECTIONS = ["USB cable (recommended)", "Wi-Fi", "Bluetooth (not recommended)"]

# ---------- look ----------
BG = "#000000"
DRAWER_BG = "#0e0e0e"
INK = "#e8e8e8"
DIM = "#8a8a8a"
OFF = "#505050"
GREEN = "#7fff7f"
RED = "#ff7f7f"
CYAN = "#7fffff"
BAR_H = 40          # bottom overlay strip
TOP_H = 34          # top overlay strip
DRAWER_W = 280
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

try:  # own taskbar identity, so the Android Webcam icon shows instead of Python's
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("akilluminati47.AndroidWebcam")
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


def mix(c1, c2, t):
    """Colour between two '#rrggbb' colours (t = 0..1), for fades."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def launch_command():
    if FROZEN:
        return f'"{sys.executable}"'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    exe = pyw if os.path.exists(pyw) else sys.executable
    return f'"{exe}" "{os.path.join(BASE, "android_webcam.py")}"'


class AndroidWebcamApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Android Webcam")
        try:
            self.iconbitmap(os.path.join(RES, "android-webcam.ico"))
        except Exception:
            pass
        self.geometry("960x600")
        self.configure(bg=BG)
        self.minsize(760, 520)

        self.settings = read_json(SETTINGS_FILE)

        # capture state (plain attributes: the capture thread reads these,
        # and it must never touch tk objects)
        self.cap = None
        self.running = False
        self.frame = None
        self.lock = threading.Lock()
        self.out = None             # ("androidwebcam" | "obs", sender): the camera other apps see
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
        self._shown = -1            # last frame drawn in the preview
        self._photo = None
        self._tray = None           # pystray icon while hidden in the tray
        self._tray_cmd = None
        self._name_popup = None
        self._panel = None          # the open list/slider box above a chip
        self._zoom_var = None
        self._zoom_job = None
        self._about_shown = None

        # cam_index: an int is a Windows camera (0-9); "phone:<id>" is the Android Webcam phone app
        self.cam_index = "phone:" if phonelink else 0
        self.res = "1920x1080"
        self.fps = 60
        self.zoom = 1.0
        self.pan_x = 0.0        # in source-frame pixels
        self.pan_y = 0.0
        self.mirror = False
        self.connection = CONNECTIONS[0]
        self.status = "idle"
        self.measured_fps = 0.0
        self._size = (1920, 1080)   # the canvas: what OBS gets (the selected resolution)
        self._src = (1920, 1080)    # size the camera actually delivers (upright)
        self._scale = 1.0           # preview pixels per output pixel
        self._drag = None
        self._hover = None
        self._hud_on = True

        # the few values that are bound to real widgets in the drawer
        self.filter_supported = tk.BooleanVar(value=self.settings.get("filter_supported", True))
        self.tray = tk.BooleanVar(value=self.settings.get("tray", False))
        self.startup = tk.BooleanVar(value=self.settings.get("startup", False))
        self.autostart = tk.BooleanVar(value=self.settings.get("autostart", True))
        self.phone_light = tk.BooleanVar(value=self.settings.get("phone_light", True))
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

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        if self.startup.get():
            self._set_startup(True)
        self._paint()
        self._out_thread = threading.Thread(target=self._out_loop, daemon=True)
        self._out_thread.start()
        if self.autostart.get():        # a camera source: up as soon as Android Webcam is
            self.after(300, self._user_start)

    # ================= viewer + overlay =================
    def _build(self):
        c = self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0, cursor="fleur")
        c.pack(fill="both", expand=True)
        self.img_item = c.create_image(0, 0, anchor="center")

        # idle screen
        c.create_text(0, 0, text="ANDROID WEBCAM", font=(FONT_TITLE, -48), fill=INK, tags=("idle", "idle_title"))
        c.create_text(0, 0, text="", font=(FONT_UI, 10), fill=DIM, tags=("idle", "idle_sub"))
        c.create_text(0, 0, text="free software that keeps spare phones out of the heap",
                      font=(FONT_UI, 10), fill="#3a3a3a", tags=("idle", "idle_tag"))

        # overlay: top line
        c.create_text(14, 10, anchor="nw", text="ANDROID WEBCAM", font=(FONT_TITLE, -16), fill=INK, tags=("hud", "title"))
        c.create_text(0, 13, anchor="nw", text="", font=(FONT_UI, 10), fill=DIM, tags=("hud", "status"))
        c.create_text(0, 8, anchor="ne", text="", font=(FONT_TITLE, -16), fill=GREEN, tags=("hud", "fps_read"))

        # overlay: bottom line of clickable "chips"
        self.left_chips = ["run", "cam", "aspect", "res", "fps", "zoom"]
        self.right_chips = ["menu", "mirror", "profile"]     # laid out right-to-left
        actions = {
            "run": lambda e: self.toggle_run(),
            "cam": self._menu_cam, "aspect": self._menu_aspect, "res": self._menu_res, "fps": self._menu_fps,
            "zoom": self._menu_zoom,
            "profile": self._menu_profile,
            "mirror": lambda e: self.toggle_mirror(),
            "menu": lambda e: self.toggle_drawer(),
        }
        for name, fn in actions.items():
            c.create_text(0, 0, anchor="w", text=name, font=(FONT_UI, 10), fill=DIM, tags=("hud", "chip", name))
            c.tag_bind(name, "<Button-1>", fn)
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
        c.bind("<Double-Button-1>", lambda e: None if self._on_chip(e) else self.reset_view())
        c.bind("<MouseWheel>", self._wheel)

        self._build_drawer()

    def _build_drawer(self):
        """Slide-in panel on the right edge of the viewer (not a window)."""
        d = self.drawer = tk.Frame(self, bg=DRAWER_BG, width=DRAWER_W)
        d.pack_propagate(False)
        self.drawer_open = False

        def head(text):
            tk.Label(d, text=text, font=(FONT_TITLE, -16), fg=INK, bg=DRAWER_BG, anchor="w").pack(fill="x", padx=14, pady=(12, 3))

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
                           activeforeground="#ffffff", bd=0, highlightthickness=0).pack(anchor="w", padx=10)

        head("PROFILE")
        row = tk.Frame(d, bg=DRAWER_BG)
        row.pack(fill="x", padx=14)
        ent = tk.Entry(row, textvariable=self.profile_name, font=(FONT_UI, 10), width=16, bg="#1c1c1c",
                       fg=INK, insertbackground=INK, relief="flat", bd=4)
        ent.pack(side="left")
        ent.bind("<Return>", lambda e: self.save_profile())
        button(row, "SAVE", self.save_profile).pack(side="left", padx=6)
        note("Saves camera, resolution, fps, pan/zoom and mirror under this name.")

        head("CAMERA")
        row = tk.Frame(d, bg=DRAWER_BG)
        row.pack(fill="x", padx=14, pady=(0, 2))
        button(row, "PROBE CAPABILITIES", self.probe_capabilities).pack(side="left")
        row = tk.Frame(d, bg=DRAWER_BG)
        row.pack(fill="x", padx=14, pady=(2, 2))
        button(row, "INSTALL CAMERA", self.install_camera).pack(side="left")
        check("Only list supported modes", self.filter_supported, self._filter_changed)
        self.conn_btn = button(d, "", self._cycle_connection)
        self.conn_btn.configure(anchor="w")
        self.conn_btn.pack(fill="x", padx=14, pady=(2, 0))

        head("PHONE")
        row = tk.Frame(d, bg=DRAWER_BG)
        row.pack(fill="x", padx=14, pady=(0, 2))
        button(row, "INSTALL PHONE APP", self.install_phone_app).pack(side="left")
        note("The Android Webcam phone app streams the phone camera over the USB cable (USB debugging on). "
             "Pick PHONE under CAM. Galaxy S20+ front camera: 1080p at 30, 60 or 120 fps; bigger sizes at 30.")

        head("SETTINGS")
        check("Start with Windows", self.startup, lambda: self._set_startup(self.startup.get()))
        check("Close to system tray", self.tray, self._save_settings)
        check("Start phone app on launch", self.autostart, self._save_settings)
        check("Phone light on while shaded", self.phone_light, self._phone_light_changed)

        # ABOUT folds away when the window is too short for it, and fades back in when there is room
        a = self.about = tk.Frame(d, bg=DRAWER_BG)
        self._about_items = []

        def about_label(text, fg, font, wrap=True):
            lab = tk.Label(a, text=text, font=font, fg=DRAWER_BG, bg=DRAWER_BG, justify="left", anchor="w",
                           wraplength=DRAWER_W - 28 if wrap else 0)
            lab.pack(fill="x", padx=14, pady=(12, 3) if not wrap else 0)
            self._about_items.append((lab, fg))
            return lab

        about_label("ABOUT", INK, (FONT_TITLE, -16), wrap=False)
        about_label("Free, lightweight phone-as-webcam. Raw full color, pan/zoom, profiles. "
                    "OBS sees it as a camera: add a Video Capture Device and pick 'Android Webcam'.", "#6a6a6a", (FONT_UI, 9))
        about_label("Above 30 fps a phone camera runs in its high-speed mode, which needs good light. "
                    "The fps shown is what really arrives.", "#6a6a6a", (FONT_UI, 9))
        about_label("Space start/stop   M mirror   R reset view   F fullscreen   1-9 profiles   Esc close",
                    "#555555", (FONT_UI, 9))
        link = about_label("github.com/akilluminati47 - you can tell everybody.", "#44aaff", (FONT_UI, 9))
        link.configure(cursor="hand2")
        link.bind("<Button-1>", lambda e: webbrowser.open(GITHUB_URL))
        d.bind("<Configure>", lambda e: self.after_idle(self._fit_about))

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
            "menu": ("MENU", INK if self.drawer_open else DIM),
        }
        for name, (text, colour) in vals.items():
            c.itemconfigure(name, text=text, fill="#ffffff" if name == self._hover else colour)
        status = self.status
        if self.out_status:
            status += "  /  " + self.out_status
        c.itemconfigure("status", text=status)
        c.itemconfigure("fps_read", text=f"{self.measured_fps:.1f} FPS" if self.running else "")
        idle_msg = "click or press space to start" if self.status in ("idle", "stopped") else self.status
        c.itemconfigure("idle_sub", text=idle_msg)
        c.itemconfigure("idle", state="hidden" if self.running else "normal")
        c.itemconfigure("hud", state="normal" if self._hud_on else "hidden")
        if not (self._hud_on and self.running and self.zoom > 1.0):
            c.itemconfigure("map", state="hidden")
        self.conn_btn.configure(text=self.connection)
        self._layout()

    def _layout(self):
        c = self.canvas
        W, H = c.winfo_width(), c.winfo_height()
        right = W - (DRAWER_W if self.drawer_open else 0)
        c.coords(self.img_item, W // 2, H // 2)
        c.coords("idle_title", W // 2, H // 2 - 30)
        c.coords("idle_sub", W // 2, H // 2 + 22)
        c.coords("idle_tag", W // 2, H // 2 + 46)

        if not self._hud_on:
            return          # hidden items have no bbox to lay out against
        c.coords("status", c.bbox("title")[2] + 12, 13)
        c.coords("fps_read", right - 14, 8)

        y = H - BAR_H // 2
        x = 14
        for name in self.left_chips:
            c.coords(name, x, y)
            b = c.bbox(name)
            x = (b[2] if b else x) + 20
        x = right - 14
        for name in self.right_chips:
            b = c.bbox(name)
            width = (b[2] - b[0]) if b else 0
            c.coords(name, x - width, y)
            x -= width + 20

        # minimap: outer = whole frame, inner = the crop on screen
        sw, sh = self._src
        mw = 72
        mh = max(1, int(mw * sh / sw))
        mx, my = right - 14 - mw, H - BAR_H - 10 - mh
        cx, cy, cw, ch = self._crop_rect(sw, sh)
        k = mw / sw
        c.coords("map_out", mx, my, mx + mw, my + mh)
        c.coords("map_in", mx + cx * k, my + cy * k, mx + (cx + cw) * k, my + (cy + ch) * k)

    def _wake(self):
        """Show the overlay and (re)start its hide timer."""
        if self._hide_id is not None:
            self.after_cancel(self._hide_id)
        self._hide_id = self.after(HUD_HIDE_MS, self._sleep)
        if not self._hud_on:
            self._hud_on = True
            self.canvas.configure(cursor="fleur")
            self._paint()

    def _sleep(self):
        self._hide_id = None
        # stay visible while idle, while the menu is open, or under the pointer
        if not self.running or self.drawer_open or self._hover or self._drag:
            return
        self._hud_on = False
        self.canvas.configure(cursor="none")
        self._paint()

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

    def _fit_about(self):
        """Show ABOUT only when the drawer has room for all of it; fade it in when it appears."""
        d = self.drawer
        others = [w for w in d.pack_slaves() if w is not self.about]
        if not others or d.winfo_height() < 50:
            return
        bottom = max(w.winfo_y() + w.winfo_height() for w in others)    # end of SETTINGS
        fits = d.winfo_height() - bottom >= self.about.winfo_reqheight() + 8
        if fits == self._about_shown:
            return
        self._about_shown = fits
        if not fits:
            self.about.pack_forget()
            return
        for lab, _ in self._about_items:
            lab.configure(fg=DRAWER_BG)
        self.about.pack(fill="x", side="top")
        self._fade_about(0)

    def _fade_about(self, step, steps=12):
        if not self._about_shown:
            return
        t = (step + 1) / steps
        for lab, fg in self._about_items:
            lab.configure(fg=mix(DRAWER_BG, fg, t))
        if step + 1 < steps:
            self.after(30, lambda: self._fade_about(step + 1, steps))

    def _slide(self, offset, opening):
        offset += -56 if opening else 56
        if opening and offset <= 0:
            offset = 0
        if not opening and offset >= DRAWER_W:
            self.drawer.place_forget()
            return
        self.drawer.place(relx=1.0, x=offset, y=0, anchor="ne", relheight=1.0)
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
                self._labeled(m, pairs or [("phone:", "PHONE  (Android Webcam app over USB)")], self.cam_index, self.set_cam)
                m.add_separator()
            self._labeled(m, [(i, f"CAM {i}") for i in range(10)], self.cam_index, self.set_cam)
        self._popup(e, build)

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
        once (the capture thread reads self.zoom); the phone and the overlay catch up 30x a second."""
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
    def _res_options(self, aspect=None):
        """Resolutions offered for this source, largest first, optionally one aspect only.
        For the phone: [(res, max fps)]; for a webcam: [(res, None)]."""
        modes = self._phone_modes()
        if modes:
            out = [(f"{x['w']}x{x['h']}", max(x["fps"])) for x in modes]
        else:
            out = [(r, None) for r in (self._supported("resolutions") or ALL_RESOLUTIONS)]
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

    def _supported(self, kind):
        if not self.filter_supported.get():
            return []
        return self.capabilities.get(str(self.cam_index), {}).get(kind, [])

    def _fps_values(self):
        for x in self._phone_modes():
            if f"{x['w']}x{x['h']}" == self.res:
                return x["fps"]
        if self._is_phone():
            return [30, 60, 120]
        return self._supported("fps") or FPS_OPTIONS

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
            return f"CAM {cam}"
        info = self._phone_info(cam)
        return f"PHONE {info['label']}" if info else "PHONE"

    def _res_tuple(self):
        return tuple(int(x) for x in self.res.split("x"))

    def _filter_changed(self):
        supported = self._supported("resolutions")
        if supported and self.res not in supported and not self._is_phone():
            self.set_res(supported[0])
        self._save_settings()

    def _cycle_connection(self):
        self.connection = CONNECTIONS[(CONNECTIONS.index(self.connection) + 1) % len(CONNECTIONS)]
        self._paint()

    # ----- capture settings (changing one while running reopens capture) -----
    def set_cam(self, v):
        self.cam_index = v if self._is_phone(v) else int(v)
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
    def _on_chip(self, e):
        """Was this click on a chip? Checked at the click's own position: Tk's 'current' item
        can flip to the video picture while frames keep arriving."""
        c = self.canvas
        if not self._hud_on:
            return False
        return any("chip" in c.gettags(i) for i in c.find_overlapping(e.x - 1, e.y - 1, e.x + 1, e.y + 1))

    def _press(self, e):
        self.focus_set()
        if self._on_chip(e):
            self._drag = None
            return
        self._close_panel()
        if self.drawer_open:
            self.toggle_drawer(False)
        self._drag = (e.x, e.y, self.pan_x, self.pan_y, False)

    def _drag_move(self, e):
        if not self._drag:
            return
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
        self.zoom, self.pan_x, self.pan_y = 1.0, 0.0, 0.0
        self._show_zoom()
        self._push_view()
        self._paint()

    def toggle_mirror(self):
        self.mirror = not self.mirror
        self._push_view()
        self._paint()

    def _phone_light_changed(self):
        """Keep the phone's camera light (Android's green dot) bright while it is shaded, or let
        the shade turn the screen down, dimming the dot too."""
        self._save_settings()
        link = self._phone
        if link is not None and link.alive:
            link.send_options(self.phone_light.get())

    def _push_view(self):
        """Pan/zoom/mirror changed here: the phone shows the same crop."""
        link = self._phone
        if link is not None and link.alive:
            sw, sh = self._src
            link.send_view(self.zoom, self.pan_x / sw, self.pan_y / sh, self.mirror)

    def _take_phone_view(self, v):
        """Pan/zoom/mirror changed on the phone (pinch, drag, double-tap)."""
        sw, sh = self._src
        self.zoom = max(1.0, min(4.0, float(v.get("z", 1.0))))
        self.pan_x = float(v.get("px", 0.0)) * sw
        self.pan_y = float(v.get("py", 0.0)) * sh
        self.mirror = bool(v.get("m", False))
        self._clamp_pan()
        self._wake()
        self._paint()

    def _take_phone_format(self, fmt):
        if fmt.get("paused"):
            self.status = "phone camera paused - open Android Webcam on the phone"
            self._paint()
            return
        w, h, fps = int(fmt["w"]), int(fmt["h"]), int(fmt["fps"])
        self.cam_index = f"phone:{fmt['cam']}"
        self.res = f"{w}x{h}"
        self.fps = fps
        self._size = (w, h)
        self._clamp_pan()
        sensor = f"  (sensor {fmt['sensor_fps']})" if fmt.get("high_speed") else ""
        self.status = f"phone {fmt.get('facing', '')} {w}x{h} at {fps}{sensor}"
        self._paint()

    def _window(self, w, h):
        """Size of the canvas window in a w*h source: the canvas' shape, as large as fits at 1x
        (a phone held upright gives a landscape window you can pan up and down), / zoom."""
        a = self._size[0] / self._size[1]
        bw, bh = (h * a, h) if w / h > a else (w, w / a)
        return bw / self.zoom, bh / self.zoom

    def _crop_rect(self, w, h):
        """The canvas window (x, y, w, h) in a w*h source frame, moved by the pan."""
        fw, fh = self._window(w, h)
        cw, ch = max(1, min(w, int(round(fw)))), max(1, min(h, int(round(fh))))
        x0 = int(max(0, min(w - cw, w / 2 - self.pan_x - cw / 2)))
        y0 = int(max(0, min(h - ch, h / 2 - self.pan_y - ch / 2)))
        return x0, y0, cw, ch

    def _apply_view(self, frame):
        """Source frame -> the canvas: mirror, crop the window, scale to the selected size."""
        if self.mirror:
            frame = cv2.flip(frame, 1)
        h, w = frame.shape[:2]
        W, H = self._size
        x0, y0, cw, ch = self._crop_rect(w, h)
        if (x0, y0, cw, ch, w, h) == (0, 0, w, h, W, H):
            return frame
        crop = frame[y0:y0 + ch, x0:x0 + cw]
        return cv2.resize(crop, (W, H), interpolation=cv2.INTER_AREA if cw > W else cv2.INTER_LINEAR)

    # ================= keys =================
    def _bind_keys(self):
        keys = {"<space>": self.toggle_run, "m": self.toggle_mirror,
                "r": self.reset_view, "f": self.toggle_fullscreen, "<F11>": self.toggle_fullscreen,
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
        """The phone dropped out (cable, app closed, phone locked): keep trying, like a webcam would."""
        if not (self._want_run and self._is_phone()):
            return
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
                "pan_x": self.pan_x, "pan_y": self.pan_y, "mirror": self.mirror}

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
        cam = p.get("cam", 0)
        self.cam_index = cam if self._is_phone(cam) else int(cam)
        self.res = p.get("res", "1280x960") if "x" in str(p.get("res", "")) else "1280x960"
        self.fps = int(p.get("fps", 60))
        self.zoom = max(1.0, min(4.0, float(p.get("zoom", 1.0))))
        self.pan_x = float(p.get("pan_x", 0.0))
        self.pan_y = float(p.get("pan_y", 0.0))
        self.mirror = bool(p.get("mirror", False))
        self.profile = name
        self.profile_name.set(name)
        if quiet:
            return
        self._save_settings()
        self.status = f"loaded '{name}'" if not self.running else "running"
        self._push_view()
        if (self.cam_index, self.res, self.fps) != before:
            self._changed()
        else:
            self._paint()

    def _save_settings(self):
        try:
            write_json(SETTINGS_FILE, {"tray": self.tray.get(),
                                       "startup": self.startup.get(),
                                       "filter_supported": self.filter_supported.get(),
                                       "autostart": self.autostart.get(),
                                       "phone_light": self.phone_light.get(),
                                       "last_profile": self.profile})
        except Exception:
            pass

    def _set_startup(self, on):
        import winreg
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                 r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE)
            if on:
                winreg.SetValueEx(key, "AndroidWebcam", 0, winreg.REG_SZ, launch_command())
            else:
                try:
                    winreg.DeleteValue(key, "AndroidWebcam")
                except FileNotFoundError:
                    pass
            winreg.CloseKey(key)
        except Exception:
            pass
        self._save_settings()

    # ================= capabilities probe =================
    def probe_capabilities(self):
        if self._is_phone():
            self.set_status("the phone app lists its own modes - nothing to probe")
            return
        if self.running:
            self.set_status("stop capture before probing")
            return
        self.set_status(f"probing cam {self.cam_index}...")
        threading.Thread(target=self._probe_worker, args=(self.cam_index,), daemon=True).start()

    def _probe_worker(self, idx):
        caps = {"resolutions": [], "fps": []}
        cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap.release()
            self.after(0, lambda: self.set_status(f"probe: cam {idx} open failed"))
            return
        for res in ALL_RESOLUTIONS:
            w, h = (int(x) for x in res.split("x"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
            time.sleep(0.05)
            aw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            ah = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            if abs(aw - w) <= 4 and abs(ah - h) <= 4:
                caps["resolutions"].append(res)
        for fps in FPS_OPTIONS:     # best effort; measured fps stays the source of truth
            cap.set(cv2.CAP_PROP_FPS, fps)
            time.sleep(0.05)
            af = cap.get(cv2.CAP_PROP_FPS)
            if af > 0 and abs(af - fps) <= 3:
                caps["fps"].append(fps)
        cap.release()
        self.after(0, lambda: self._probe_done(idx, caps))

    def _probe_done(self, idx, caps):
        self.capabilities[str(idx)] = caps
        try:
            write_json(CAPS_FILE, self.capabilities)
        except Exception:
            pass
        self.status = f"probed cam {idx}: {len(caps['resolutions'])} resolutions"
        self._filter_changed()
        self._paint()

    # ================= camera =================
    def _open_cam(self):
        w, h = self._size
        cap = cv2.VideoCapture(self.cam_index, cv2.CAP_DSHOW)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
        cap.set(cv2.CAP_PROP_FPS, self.fps)
        if not cap.isOpened():
            cap.release()
            return None
        return cap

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
        self._size = self._src = self._res_tuple()
        if self._is_phone():
            self._start_phone()
            return
        self.set_status(f"opening cam {self.cam_index}...")
        self.update_idletasks()
        cap = self._open_cam()
        if cap is None:
            self.set_status(f"cam {self.cam_index} did not open - pick another CAM below")
            return
        self._begin(cap, phone=False)

    def _start_phone(self):
        if phonelink is None:
            self.set_status("phone link needs: pip install av")
            return
        self._connecting = True
        self._abort_connect = False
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
            self.capabilities["phone"] = {"model": link.hello.get("model", ""), "cams": link.cameras()}
            try:
                write_json(CAPS_FILE, self.capabilities)
            except Exception:
                pass
            self._begin(link, phone=True)
            self._push_view()
            link.send_options(self.phone_light.get())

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
            self.frame = None
        self._thread = threading.Thread(target=self._loop, args=(cap, phone), daemon=True)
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
        self._photo = None
        self.canvas.itemconfigure(self.img_item, image="")
        self.status = "stopped"
        self._wake()
        self._paint()

    # ================= the camera other apps see =================
    def install_camera(self):
        if camdevice is None:
            self.set_status("the Android Webcam camera needs Windows")
            return
        if camdevice.registered_path():
            self.set_status("the Android Webcam camera is already installed - pick 'Android Webcam' in OBS")
            return
        self.set_status("installing the Android Webcam camera...")

        def done(_, err):
            if err is not None:
                self.set_status(f"camera install: {err}")
                return
            self._out_reopen = True
            self.set_status("camera installed - in OBS add a Video Capture Device, pick 'Android Webcam'")

        self._bg(camdevice.install, done)

    def _open_out(self, w, h, fps):
        """Output thread only. The Android Webcam camera when installed, else OBS's virtual camera,
        at the canvas size and rate."""
        self._out_mode = (w, h, fps)
        if camdevice is not None and camdevice.registered_path():
            try:
                self.out = ("androidwebcam", camdevice.CameraOut(w, h, fps))
                self.out_status = f"camera 'Android Webcam' {w}x{h} {fps}"
            except Exception as e:
                self.out_status = f"camera 'Android Webcam': {e}"
            return
        if HAS_VCAM:
            try:
                # I420 converted by OpenCV (no GIL) is ~10x cheaper than handing pyvirtualcam RGB
                cam = pyvirtualcam.Camera(width=w, height=h, fps=fps, backend="obs",
                                          fmt=pyvirtualcam.PixelFormat.I420)
                self.out = ("obs", cam)
                self.out_status = f"camera 'OBS Virtual Camera' {w}x{h} {fps}"
            except Exception as e:
                self.out_status = f"obs camera failed: {e}"
            return
        self.out_status = "no camera output - MENU > INSTALL CAMERA"

    def _close_out(self):
        out, self.out = self.out, None
        if out is not None:
            try:
                out[1].close()
            except Exception:
                pass

    def _out_loop(self):
        """Feeds the camera for Android Webcam's whole run with the canvas: the selected size and rate,
        panned and cropped. Each new frame goes out as it arrives (a 60 fps phone reaches OBS
        frame for frame), never faster than the selected rate, and the last picture 10 times
        a second when nothing new comes, so the camera stays live. Black while stopped.
        A new size or rate reopens the camera. Only this thread touches the sender."""
        sent_seq, packed, last_send = None, None, 0.0
        while not self._closing:
            w, h = self._size
            fps = max(1, int(self.fps))
            want = (w, h, fps)
            if (self._out_reopen or (self.out is not None and self._out_mode != want)
                    or (self.out is None and time.time() >= self._out_retry_at)):
                self._out_reopen = False
                self._close_out()
                self._open_out(*want)
                packed = None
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
            period = 1.0 / fps - 0.004
            wait = last_send + period - time.time()
            if wait > 0:
                time.sleep(wait)
            deadline = time.time() + 0.1
            with self._frame_cv:
                if not self.running:
                    self._frame_cv.wait(0.1)
                while self.running and self._seq == sent_seq and not self._closing:
                    left = deadline - time.time()
                    if left <= 0:
                        break
                    self._frame_cv.wait(left)
                f, seq = (self.frame, self._seq) if self.running else (None, -1)
            if seq != sent_seq or packed is None:
                if f is None or f.shape[:2] != (h, w):
                    f = np.zeros((h, w, 3), np.uint8)     # stopped, or the canvas is changing
                packed = cv2.cvtColor(f, cv2.COLOR_RGB2BGR if kind == "androidwebcam" else cv2.COLOR_RGB2YUV_I420)
                sent_seq = seq
            try:
                cam.send(packed)
                last_send = time.time()
            except Exception as e:
                self.out_status = f"camera output failed: {e}"
                time.sleep(0.5)
        self._close_out()

    def _loop(self, cap, phone):
        # capture thread: no tk calls in here. Frames are RGB from here on.
        while self.running:
            ok, frame = cap.read()      # the phone link waits for its next frame itself
            if not ok:
                if not phone:
                    time.sleep(0.01)
                continue
            if not phone:
                frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            self._src = (frame.shape[1], frame.shape[0])
            frame = self._apply_view(frame)         # always exactly the canvas size
            with self._frame_cv:
                self.frame = frame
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
            self.set_status(f"phone link lost ({err})")
            self._retry_later(f"phone link lost ({err})", delay=1000)
            return False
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
        with self.lock:
            f, seq = self.frame, self._seq
        if f is not None and seq != self._shown and self.state() != "iconic":
            self._shown = seq
            # fit inside the window, keeping the aspect ratio
            W, H = max(self.canvas.winfo_width(), 2), max(self.canvas.winfo_height(), 2)
            fh, fw = f.shape[:2]
            s = self._scale = min(W / fw, H / fh)
            iw, ih = max(1, int(fw * s)), max(1, int(fh * s))
            f = cv2.resize(f, (iw, ih), interpolation=cv2.INTER_LINEAR)
            if self._hud_on:
                # dim the strips under the overlay text so it stays readable
                y0 = (H - ih) // 2
                top, bot = TOP_H - y0, BAR_H - y0
                if top > 0:
                    f[:top] >>= 1
                if bot > 0:
                    f[ih - bot:] >>= 1
            img = Image.fromarray(f)
            if self._photo is not None and (self._photo.width(), self._photo.height()) == (iw, ih):
                self._photo.paste(img)          # cheaper than a new photo every frame
            else:
                self._photo = ImageTk.PhotoImage(img)
                self.canvas.itemconfigure(self.img_item, image=self._photo)
            if self._hud_on and self.zoom > 1.0:
                self.canvas.itemconfigure("map", state="normal")
                self._layout()
        now = time.time()
        dt = now - self._t0
        if dt >= 1.0:
            # the phone link counts what arrives over USB; a webcam counts frames read
            self.measured_fps = self._phone.fps if self._phone is not None else self._frames / dt
            self._frames = 0
            self._t0 = now
            self.canvas.itemconfigure("fps_read", text=f"{self.measured_fps:.1f} FPS")
        self._tick_id = self.after(16, self._tick)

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
            try:
                image = Image.open(os.path.join(RES, "android-webcam.ico"))
            except Exception:
                image = Image.new("RGB", (32, 32), GREEN)
            menu = pystray.Menu(pystray.MenuItem("Show Android Webcam", lambda: self._tray_say("show"), default=True),
                                pystray.MenuItem("Quit", lambda: self._tray_say("quit")))
            self._tray = pystray.Icon("AndroidWebcam", image, "Android Webcam", menu)
            self._tray.run_detached()
        self.withdraw()
        self.after(200, self._tray_poll)
        return True

    def _tray_say(self, cmd):
        self._tray_cmd = cmd        # tray thread: no tk calls, the poll picks it up

    def _tray_poll(self):
        cmd, self._tray_cmd = self._tray_cmd, None
        if cmd == "show":
            self._tray_stop()
            self.deiconify()
            self.lift()
            self.focus_force()
        elif cmd == "quit":
            self.quit_app()
        elif self._tray is not None:
            self.after(200, self._tray_poll)

    def _tray_stop(self):
        tray, self._tray = self._tray, None
        if tray is not None:
            try:
                tray.stop()
            except Exception:
                pass

    def quit_app(self):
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


if __name__ == "__main__":
    app = AndroidWebcamApp()
    app.mainloop()
