"""phonelink.py - the PC side of the uAndroid Webcam phone app (android/).

Forwards a local port to the phone app's loopback-only server with adb (USB, or
wireless debugging), starts the app, and decodes its H.264 stream with PyAV.
The message format is described in android/src/.../Link.java.

Only the newest decoded frame is kept, so a slow consumer skips frames instead
of falling behind.
"""
import collections
import ctypes
import json
import os
import shutil
import socket
import struct
import subprocess
import threading
import time

try:
    import av
    HAS_AV = True
except Exception:
    HAS_AV = False

PACKAGE = "io.github.akilluminati47.androidwebcam"
ACTIVITY = PACKAGE + "/.MainActivity"
PHONE_PORT = 27184
HERE = os.path.dirname(os.path.abspath(__file__))
APK = os.path.join(HERE, "android", "build", "android-webcam.apk")
if not os.path.exists(APK):     # not built here: use the copy shipped in the repo
    APK = os.path.join(HERE, "prebuilt", "android-webcam.apk")
NO_WINDOW = 0x08000000 if os.name == "nt" else 0     # no console flash under pythonw
# adb fetched on first use (Google's licence does not allow shipping it), into the app's data
# folder; versions before uAndroid kept it in "AndroidWebcam"
LOCAL = os.environ.get("LOCALAPPDATA") or HERE
TOOLS_DIR = os.path.join(LOCAL, "uAndroid Webcam")
OLD_TOOLS_DIR = os.path.join(LOCAL, "AndroidWebcam")
PLATFORM_TOOLS_URL = "https://dl.google.com/android/repository/platform-tools-latest-windows.zip"


class PhoneError(Exception):
    pass


def boost_adb():
    """adb carries the video from the cable to this app. Like the app, it must not wait its turn
    behind a busy PC (a game): its server runs above normal priority from here on."""
    if os.name != "nt":
        return
    try:
        from ctypes import wintypes

        class Entry(ctypes.Structure):      # PROCESSENTRY32W
            _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                        ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                        ("parent", wintypes.DWORD), ("base", wintypes.LONG), ("flags", wintypes.DWORD),
                        ("exe", wintypes.WCHAR * 260)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateToolhelp32Snapshot.restype = k32.OpenProcess.restype = wintypes.HANDLE
        k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
        k32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        snap = k32.CreateToolhelp32Snapshot(2, 0)       # TH32CS_SNAPPROCESS
        entry = Entry(size=ctypes.sizeof(Entry))
        more = k32.Process32FirstW(snap, ctypes.byref(entry))
        while more:
            if entry.exe.lower() == "adb.exe":
                proc = k32.OpenProcess(0x0200, False, entry.pid)        # PROCESS_SET_INFORMATION
                if proc:
                    k32.SetPriorityClass(proc, 0x00008000)              # ABOVE_NORMAL_PRIORITY_CLASS
                    k32.CloseHandle(proc)
            more = k32.Process32NextW(snap, ctypes.byref(entry))
        k32.CloseHandle(snap)
    except Exception:
        pass


def find_adb():
    found = shutil.which("adb")
    if found:
        return found
    exe = "adb.exe" if os.name == "nt" else "adb"
    roots = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT"),
             os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk"),
             os.path.expanduser("~/Android/Sdk"), os.path.expanduser("~/Library/Android/sdk"), TOOLS_DIR,
             OLD_TOOLS_DIR, HERE]
    for root in roots:
        if root:
            path = os.path.join(root, "platform-tools", exe)
            if os.path.exists(path):
                return path
    return None


def fetch_adb(dest=TOOLS_DIR):
    """Download Google's platform-tools (adb) into dest/platform-tools, once. Returns adb's path.
    Windows' own curl.exe does the download (Windows 10 1803 and later), so the app carries no
    TLS library of its own."""
    import zipfile
    os.makedirs(dest, exist_ok=True)
    part = os.path.join(dest, "platform-tools.zip.part")
    curl = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe")
    try:
        r = subprocess.run([curl, "-sSfL", "--retry", "2", "-A", "uAndroidWebcam", "-o", part, PLATFORM_TOOLS_URL],
                           capture_output=True, text=True, timeout=300, creationflags=NO_WINDOW)
        if r.returncode != 0:
            raise PhoneError(f"could not download adb: {(r.stderr or '').strip() or f'curl exit {r.returncode}'}")
        root = os.path.realpath(dest)
        with zipfile.ZipFile(part) as z:
            for name in z.namelist():
                target = os.path.realpath(os.path.join(dest, name))
                if not name.startswith("platform-tools/") or not target.startswith(root + os.sep):
                    raise PhoneError("unexpected file in the platform-tools download")
            z.extractall(dest)
    except PhoneError:
        raise
    except Exception as e:
        raise PhoneError(f"could not download adb: {e}")
    finally:
        try:
            os.remove(part)
        except OSError:
            pass
    path = os.path.join(dest, "platform-tools", "adb.exe" if os.name == "nt" else "adb")
    if not os.path.exists(path):
        raise PhoneError("adb download had no adb in it")
    return path


def adb(args, serial=None, timeout=15):
    exe = find_adb()
    if not exe:
        raise PhoneError("adb not found - restart uAndroid Webcam to download it")
    cmd = [exe] + (["-s", serial] if serial else []) + list(args)
    try:
        # started from its own folder: the adb server it may spawn keeps that as its working
        # folder for hours, and must not pin a user's folder (it could not be deleted)
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW,
                           cwd=os.path.dirname(exe))
    except subprocess.TimeoutExpired:
        raise PhoneError(f"adb {args[0]} timed out")
    return r.returncode, (r.stdout + r.stderr).strip()


def pick_device():
    _, out = adb(["devices"])
    states = {}
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            states[parts[0]] = parts[1]
    ready = [s for s, st in states.items() if st == "device"]
    if ready:
        return ready[0]
    if "unauthorized" in states.values():
        raise PhoneError("tap Allow USB debugging on the phone")
    if states:
        raise PhoneError(f"phone is {next(iter(states.values()))} - replug the USB cable")
    raise PhoneError("no phone found - plug it in by USB with USB debugging on")


def installed(serial):
    rc, out = adb(["shell", "pm", "path", PACKAGE], serial)
    return rc == 0 and "package:" in out


def install(apk=APK):
    if not os.path.exists(apk):
        raise PhoneError("no APK yet - run: python android/build.py")
    serial = pick_device()
    rc, out = adb(["install", "-r", apk], serial, timeout=180)
    if "INSTALL_FAILED_UPDATE_INCOMPATIBLE" in out:
        # the phone app on the phone has another signing key (1.4.1 and before: the old PC's):
        # Android won't update it in place, so it goes and the new one goes on (its settings reset)
        adb(["uninstall", PACKAGE], serial, timeout=60)
        rc, out = adb(["install", apk], serial, timeout=180)
    if rc != 0 or "Success" not in out:
        raise PhoneError("install failed: " + (out.splitlines()[-1] if out else f"adb exit {rc}"))
    adb(["shell", "pm", "grant", PACKAGE, "android.permission.CAMERA"], serial)
    return serial


def _read_exact(sock, n):
    buf = bytearray(n)
    view = memoryview(buf)
    got = 0
    while got < n:
        k = sock.recv_into(view[got:])
        if not k:
            raise PhoneError("phone closed the link")
        got += k
    return bytes(buf)


def _recv(sock):
    head = _read_exact(sock, 5)
    n = struct.unpack(">I", head[1:])[0]
    if n > 64 << 20:
        raise PhoneError("bad message from phone")
    return head[:1], _read_exact(sock, n) if n else b""


class Sync:
    """Keeps the picture live. Every video message carries the moment the phone took the picture.
    The quickest trip seen so far is how long it takes when nothing queues; a picture older than
    that is video waiting somewhere: on the phone, in adb, in this PC's buffers, behind a busy
    decoder. Left alone it would stay that far behind for good, because nothing in the chain
    ever skips. So when it is behind by LIMIT for HOLD seconds, or by HARD at all, the link
    jumps: the phone drops what it has queued and sends a key frame, and this side throws away
    what is still on its way until that key frame comes. A short skip, never a growing delay.

    The phone's clock and this PC's are compared, so the quickest trip is allowed to creep up by
    DRIFT (the most two such clocks drift apart); a queue grows a frame at a time, far faster."""

    LIMIT, HOLD, HARD = 0.08, 0.3, 0.25
    DRIFT = 100e-6          # seconds a second
    PAUSE = 1.0             # at least this long between jumps
    GIVE_UP = 1.5           # no key frame after a jump: decode what comes

    def __init__(self):
        self.best = None        # the quickest trip: PC clock minus phone clock, with nothing queued
        self.at = 0.0           # when it was last brought up to date
        self.lag = 0.0          # how far behind the newest picture is, seconds
        self.jumps = 0
        self.skipping = False
        self._since = None      # behind since
        self._jumped = -10.0
        self._settle = 0        # pictures after a jump that may still set a new quickest trip

    def late(self, pts_us, now):
        """Takes one picture's time. True when the link should jump now."""
        trip = now - pts_us / 1e6
        if self.best is None:
            self.best = trip
        else:
            self.best = min(self.best + self.DRIFT * (now - self.at), trip)
        self.at = now
        self.lag = trip - self.best
        if self.skipping:
            return False
        if self._settle:
            # right after a jump nothing is queued: a picture that still looks late means the
            # clocks moved (the phone's was reset), not that video waits
            self._settle -= 1
            if self.lag > self.LIMIT / 2:
                self._low = min(self._low, trip)
                if not self._settle:
                    self.best, self.lag = self._low, trip - self._low
            else:
                self._settle = 0
            return False
        if self.lag <= self.LIMIT:
            self._since = None
            return False
        if self._since is None:
            self._since = now
        return (self.lag > self.HARD or now - self._since >= self.HOLD) and now - self._jumped >= self.PAUSE

    def jump(self, now):
        self.skipping, self._jumped, self._since = True, now, None
        self.jumps += 1

    def landed(self):
        """The key frame after a jump is here."""
        self.skipping, self._settle, self._low = False, 8, float("inf")

    def overdue(self, now):
        return self.skipping and now - self._jumped > self.GIVE_UP


class PhoneLink:
    """One connection to the phone app."""

    def __init__(self):
        self.sync = Sync()
        self.serial = None
        self.port = None
        self.sock = None
        self.hello = {}
        self.fmt = {}
        self.fmt_seq = 0        # bumps on every format message
        self.view = None        # newest view sent by the phone; the app takes it and sets None
        self.profile_cmds = collections.deque()     # profile actions picked on the phone
        self.error = None       # why the link died
        self.alive = False
        self.decoded = 0
        self._fps = 0.0
        self._last_frame = 0.0
        self._cond = threading.Condition()
        self._frame = None
        self._frame_seq = 0
        self._read_seq = 0
        self._send_lock = threading.Lock()
        self._thread = None

    # ----- setup -----
    def connect(self, want=None, timeout=10.0):
        """Blocking: find the phone, start the app, read its hello. Raises PhoneError."""
        if not HAS_AV:
            raise PhoneError("PyAV missing - pip install av")
        self.serial = pick_device()
        if not installed(self.serial):
            raise PhoneError("phone app not installed - MENU > INSTALL PHONE APP")
        # forwards left by an earlier run that was killed rather than closed
        _, listed = adb(["forward", "--list"], self.serial)
        for line in listed.splitlines():
            parts = line.split()
            if len(parts) == 3 and parts[0] == self.serial and parts[2] == f"tcp:{PHONE_PORT}":
                adb(["forward", "--remove", parts[1]], self.serial)
        rc, out = adb(["forward", "tcp:0", f"tcp:{PHONE_PORT}"], self.serial)
        if rc != 0:
            raise PhoneError("adb forward failed: " + out)
        port = int(out.split()[-1])
        adb(["shell", "am", "start", "-n", ACTIVITY], self.serial)
        boost_adb()
        self._attach(port, want, timeout)

    def _attach(self, port, want=None, timeout=10.0):
        """The link itself, on a local port that leads to the phone app (dev/fakephone.py too)."""
        self.port = port
        deadline = time.time() + timeout
        while True:
            # adb accepts the local connection even when the app is not listening yet;
            # then it just closes it, so keep trying until the hello arrives
            s = None
            try:
                s = socket.create_connection(("127.0.0.1", self.port), timeout=2)
                s.settimeout(3)
                kind, payload = _recv(s)
                if kind == b"H":
                    self.hello = json.loads(payload)
                    break
            except (OSError, PhoneError, ValueError):
                pass
            if s is not None:
                s.close()
            if time.time() > deadline:
                self._unforward()
                raise PhoneError("phone app did not answer - unlock the phone")
            time.sleep(0.3)
        s.settimeout(None)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
        self.sock = s
        self.alive = True
        if want:
            self.send_config(*want)
        self._thread = threading.Thread(target=self._reader, daemon=True)
        self._thread.start()

    def close(self):
        self.alive = False
        if self.sock is not None:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.sock.close()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self._unforward()

    def _unforward(self):
        if self.port and self.serial:
            try:
                adb(["forward", "--remove", f"tcp:{self.port}"], self.serial)
            except PhoneError:
                pass
        self.port = None

    # ----- what the app uses -----
    def cameras(self):
        return self.hello.get("cams", [])

    @property
    def fps(self):
        """Frames per second arriving from the phone (0 when it stalls)."""
        return self._fps if time.time() - self._last_frame < 1.0 else 0.0

    def read(self, timeout=0.5):
        """(True, newest av.VideoFrame not handed out yet, clockwise turn that makes it upright),
        or (False, None, 0) if none came in time. Turning and colour are media.Renderer's job."""
        with self._cond:
            if self._frame_seq == self._read_seq and self.alive:
                self._cond.wait(timeout)
            if self._frame_seq == self._read_seq or self._frame is None:
                return False, None, 0
            self._read_seq = self._frame_seq
            return (True,) + self._frame

    release = close     # same name as media.Webcam

    def send_config(self, cam, w, h, fps):
        self._send(b"C", {"cam": str(cam), "w": int(w), "h": int(h), "fps": int(fps)})

    def send_options(self, light, autoclose=False):
        """Phone options set on the PC. light: keep the camera light bright while shaded.
        autoclose: quit the phone app when the PC side goes away."""
        self._send(b"O", {"light": bool(light), "autoclose": bool(autoclose)})

    def send_view(self, zoom, px, py, mirror, follow=False):
        self._send(b"S", {"z": float(zoom), "px": float(px), "py": float(py), "m": bool(mirror),
                          "f": bool(follow)})

    def send_profiles(self, names, current):
        """The PC's profiles, for the phone's profile chip and list."""
        self._send(b"P", {"names": list(names), "current": str(current)})

    def request_key_frame(self):
        """A fresh key frame; the phone also drops the video it has queued, so it arrives live."""
        self._send(b"K", None)

    def send_quit(self):
        self._send(b"Q", None)

    def _send(self, kind, obj):
        if not self.alive:
            return
        payload = json.dumps(obj).encode() if obj is not None else b""
        try:
            with self._send_lock:
                self.sock.sendall(kind + struct.pack(">I", len(payload)) + payload)
        except OSError as e:
            self.error = str(e)
            self.alive = False

    # ----- reader thread -----
    @staticmethod
    def _decoder(fps):
        """One decode thread up to 60 fps (lowest delay). Above that a 1080p frame at 50 Mbit/s
        takes ~9 ms on one thread, too slow for 120; two frame threads cost one frame of delay."""
        codec = av.CodecContext.create("h264", "r")
        if fps > 60:
            codec.thread_type = "FRAME"
            codec.thread_count = 2
        else:
            codec.flags |= av.codec.context.Flags.low_delay
        return codec

    def _reader(self):
        codec, fast = None, None
        count, t0 = 0, time.time()
        sync = self.sync
        try:
            while self.alive:
                kind, p = _recv(self.sock)
                if kind == b"V":
                    if len(p) <= 9:
                        continue
                    flags = p[8]                        # 1: key frame, 2: codec configuration
                    if not flags & 2:
                        now = time.perf_counter()
                        if sync.late(struct.unpack(">q", p[:8])[0], now):
                            sync.jump(now)
                            self._send(b"K", None)      # the phone drops its queue and sends a key frame
                        if sync.skipping:
                            if flags & 1:
                                sync.landed()
                            elif sync.overdue(now):
                                sync.skipping = False
                            else:
                                continue                # on its way since before the jump: not decoded
                    if codec is None:
                        codec, fast = self._decoder(60), False
                    try:
                        frames = codec.decode(av.Packet(p[9:]))
                    except av.error.FFmpegError:
                        self._send(b"K", None)          # damaged: ask for a fresh key frame
                        continue
                    rot = int(self.fmt.get("rot", 0)) % 360
                    for fr in frames:
                        with self._cond:
                            self._frame = (fr, rot)
                            self._frame_seq += 1
                            self._cond.notify_all()
                        count += 1
                        self.decoded += 1
                        self._last_frame = time.time()
                elif kind == b"F":
                    self.fmt = json.loads(p)
                    self.fmt_seq += 1
                    want_fast = int(self.fmt.get("fps", 0)) > 60
                    if not self.fmt.get("paused") and want_fast != fast:
                        # a new format starts with a key frame, so a fresh decoder loses nothing
                        codec, fast = self._decoder(120 if want_fast else 60), want_fast
                elif kind == b"S":
                    self.view = json.loads(p)
                elif kind == b"P":
                    self.profile_cmds.append(json.loads(p))
                elif kind == b"H":
                    self.hello = json.loads(p)
                now = time.time()
                if now - t0 >= 1.0:
                    self._fps = count / (now - t0)
                    count, t0 = 0, now
        except Exception as e:
            if self.alive:
                self.error = str(e) or type(e).__name__
        finally:
            self.alive = False
            with self._cond:
                self._cond.notify_all()
