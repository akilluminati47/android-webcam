"""camdevice.py - the "uAndroid Camera" that OBS, Discord, browsers and the Windows Camera app pick.

Two kinds of camera, both named uAndroid Camera and fed the same picture:

* The Windows camera (Media Foundation, camera/mf): a real camera device, listed in Windows
  Settings > Cameras and in every app. Installing it takes one administrator prompt, because
  Windows' camera service only loads camera code installed machine-wide. Windows shares its
  one stream between all the apps that open it; MFCameraOut feeds it through shared memory
  (camera/mf/shared.h), in exactly the size and format that stream has.

* The DirectShow camera (camera/src, from softcam, MIT): installed for this Windows user only,
  no administrator rights. OBS sees it; Media Foundation apps (Settings, Discord) do not. Used
  until the Windows camera is installed, then removed so OBS does not list the camera twice.
  CameraOut feeds it the canvas (the selected resolution, panned and cropped, never letterboxed).

Pictures arrive already rendered (media.py): NV12 (or BGRA) for the Windows camera, BGR for
DirectShow.
"""
import ctypes
import os
import shutil
import sys
import winreg
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
CAMERA_NAME = "uAndroid Camera"


def _built(name):
    """camera/build/<name> when built here, else the copy shipped in prebuilt/."""
    path = os.path.join(HERE, "camera", "build", name)
    return path if os.path.exists(path) else os.path.join(HERE, "prebuilt", name)


# ---------------------------------------------------------------- DirectShow camera (per user)
BUILT = _built("android-webcam-camera.dll")
LOCAL = os.environ.get("LOCALAPPDATA", HERE)
INSTALL_DIR = os.path.join(LOCAL, "uAndroid Webcam")       # the app's data folder
OLD_INSTALL_DIR = os.path.join(LOCAL, "AndroidWebcam")     # before the uAndroid name
INSTALLED = os.path.join(INSTALL_DIR, "android-webcam-camera.dll")
CLSID = "{8C9D5F64-44C6-4B6B-A72D-6924BD48A8DA}"
WIDTH, HEIGHT, FPS = 1920, 1080, 60

# ---------------------------------------------------------------- Windows camera (Media Foundation)
MF_CLSID = "{F9AC11BC-4487-4345-80AA-7F34B834C7AC}"
MF_DLL = _built("uandroid-camera.dll")
MF_SETUP = _built("uandroid-camera-setup.exe")
MF_DATA = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), CAMERA_NAME)


class CameraError(Exception):
    pass


def _inproc_path(root, clsid):
    try:
        with winreg.OpenKey(root, rf"Software\Classes\CLSID\{clsid}\InprocServer32") as k:
            return winreg.QueryValueEx(k, "")[0] or None
    except OSError:
        return None


def registered_path():
    """The DLL the DirectShow camera is registered with (this user or machine-wide), or None."""
    return _inproc_path(winreg.HKEY_CURRENT_USER, CLSID) or _inproc_path(winreg.HKEY_LOCAL_MACHINE, CLSID)


def install(dll=BUILT):
    """Install the DirectShow camera for this Windows user (no administrator rights)."""
    if not os.path.exists(dll):
        raise CameraError("camera not built yet - python camera/build.py")
    previous = registered_path()
    if previous and os.path.exists(previous):
        # its list entry is keyed by its name: remove it, so a renamed camera leaves no stale entry
        try:
            ctypes.WinDLL(previous).AndroidWebcamUnregisterUser()
        except (OSError, AttributeError):
            pass
    os.makedirs(INSTALL_DIR, exist_ok=True)
    # OBS (or uAndroid Webcam) may have the current DLL loaded, which locks the file: then the new
    # one goes next to it under another name and the registration points there instead
    target = None
    for n in range(0, 20):
        path = INSTALLED if n == 0 else INSTALLED.replace(".dll", f"-{n}.dll")
        try:
            shutil.copy2(dll, path)
            target = path
            break
        except PermissionError:
            continue
    if target is None:
        raise CameraError("the camera files are all in use - close OBS and try again")
    hr = ctypes.WinDLL(target).AndroidWebcamRegisterUser()
    if hr < 0:
        raise CameraError(f"registering the camera failed (0x{hr & 0xFFFFFFFF:08X})")
    _remove_copies(keep=target)
    return target


def _remove_copies(keep=None):
    """Delete camera DLL copies nothing has open any more, here and in the old folder."""
    for folder in (INSTALL_DIR, OLD_INSTALL_DIR):
        if not os.path.isdir(folder):
            continue
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            if path != keep and name.startswith("android-webcam-camera") and name.endswith(".dll"):
                try:
                    os.remove(path)
                except OSError:
                    pass        # still loaded somewhere; it is unregistered, so nothing uses it again
        try:
            if folder == OLD_INSTALL_DIR:
                os.rmdir(folder)    # only when empty
        except OSError:
            pass


def remember_format(width, height, fps):
    """The DirectShow camera opens at this size/rate while uAndroid Webcam is not sending."""
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\AndroidWebcam\Camera") as k:
        winreg.SetValueEx(k, "Width", 0, winreg.REG_DWORD, int(width))
        winreg.SetValueEx(k, "Height", 0, winreg.REG_DWORD, int(height))
        winreg.SetValueEx(k, "Fps", 0, winreg.REG_DWORD, int(round(fps)))


def uninstall():
    """Remove the DirectShow camera."""
    path = registered_path() or INSTALLED
    if os.path.exists(path):
        hr = ctypes.WinDLL(path).AndroidWebcamUnregisterUser()
        if hr < 0:
            raise CameraError(f"unregistering the camera failed (0x{hr & 0xFFFFFFFF:08X})")
    _remove_copies()
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\AndroidWebcam\Camera")
    except OSError:
        pass


# ---------------------------------------------------------------- Windows camera: install

def mf_installed():
    """True when the Windows camera is installed (registered machine-wide, file present)."""
    path = _inproc_path(winreg.HKEY_LOCAL_MACHINE, MF_CLSID)
    return bool(path and os.path.exists(path))


def mf_outdated():
    """True when the installed Windows camera differs from the one this app carries."""
    path = _inproc_path(winreg.HKEY_LOCAL_MACHINE, MF_CLSID)
    if not (path and os.path.exists(path) and os.path.exists(MF_DLL)):
        return False
    try:
        with open(path, "rb") as a, open(MF_DLL, "rb") as b:
            return a.read() != b.read()
    except OSError:
        return False


class _ShellExecuteInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]


def _run_setup(args):
    """Run uandroid-camera-setup.exe elevated (one Windows prompt) and wait. Returns its exit code."""
    if not os.path.exists(MF_SETUP):
        raise CameraError("camera setup not built - python camera/build.py")
    info = _ShellExecuteInfo(cbSize=ctypes.sizeof(_ShellExecuteInfo), fMask=0x40,     # SEE_MASK_NOCLOSEPROCESS
                             lpVerb="runas", lpFile=MF_SETUP, lpParameters=args, nShow=0)
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    shell.ShellExecuteExW.argtypes = [ctypes.POINTER(_ShellExecuteInfo)]
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        if ctypes.get_last_error() == 1223:                                             # ERROR_CANCELLED
            raise CameraError("the Windows prompt was declined")
        raise CameraError(f"could not start the camera setup ({ctypes.get_last_error()})")
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
    code = wintypes.DWORD()
    k32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
    k32.CloseHandle(info.hProcess)
    return code.value


def install_mf():
    """Install the Windows camera (asks for administrator rights once), then drop the
    DirectShow camera so apps do not list uAndroid Camera twice."""
    if sys.getwindowsversion().build < 22000:
        raise CameraError("the Windows camera needs Windows 11")
    if not os.path.exists(MF_DLL):
        raise CameraError("camera not built yet - python camera/build.py")
    code = _run_setup(f'install "{MF_DLL}"')
    if code != 0:
        raise CameraError(f"camera setup failed ({code:#x}) - see {os.path.join(MF_DATA, 'setup.log')}")
    if registered_path():
        try:
            uninstall()
        except CameraError:
            pass


def uninstall_mf():
    code = _run_setup("uninstall")
    if code != 0:
        raise CameraError(f"camera removal failed ({code:#x})")


def write_canvas(width, height, fps):
    """Tell the Windows camera the canvas, so apps are offered that size first."""
    try:
        with open(os.path.join(MF_DATA, "canvas.txt"), "w") as f:
            f.write(f"{int(width)} {int(height)} {int(round(fps))}\n")
    except OSError:
        pass        # not installed (the setup creates the folder)


# ---------------------------------------------------------------- Windows camera: frames

class _Header(ctypes.Structure):
    """camera/mf/shared.h UacamHeader."""
    _fields_ = [("magic", ctypes.c_uint32), ("version", ctypes.c_uint32), ("want_w", ctypes.c_uint32),
                ("want_h", ctypes.c_uint32), ("want_fps", ctypes.c_uint32), ("w", ctypes.c_uint32),
                ("h", ctypes.c_uint32), ("fmt", ctypes.c_uint32), ("seq", ctypes.c_int64),
                ("writer_tick", ctypes.c_int64), ("reader_tick", ctypes.c_int64),
                ("want_fmt", ctypes.c_uint32), ("reserved", ctypes.c_uint32)]


SHARED_NAMES = ("Global\\uAndroidCamera.Frames", "Local\\uAndroidCamera.Frames")
SHARED_MAGIC = 0x46434155
SHARED_HEADER = 4096
MAX_W, MAX_H = 3840, 2160
SHARED_SIZE = SHARED_HEADER + MAX_W * MAX_H * 4
FORMATS = ("bgra", "nv12")      # UACAM_BGRA, UACAM_NV12: the pixel formats the camera hands to apps

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.OpenFileMappingW.restype = wintypes.HANDLE
_k32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_k32.MapViewOfFile.restype = ctypes.c_void_p
_k32.MapViewOfFile.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]
_k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.OpenEventW.restype = wintypes.HANDLE
_k32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_k32.SetEvent.argtypes = [wintypes.HANDLE]
_k32.GetTickCount64.restype = ctypes.c_uint64


def _address(data):
    """(address, keep-alive) of a bytes object or a writable buffer, for a C call; no copy."""
    if isinstance(data, bytes):
        return ctypes.cast(ctypes.c_char_p(data), ctypes.c_void_p).value, data
    view = memoryview(data)
    arr = (ctypes.c_char * view.nbytes).from_buffer(view)
    return ctypes.addressof(arr), arr


class MFCameraOut:
    """Feeds the Windows camera. The camera creates the shared memory when an app opens it;
    until then there is nothing to send to and target() is None."""

    def __init__(self):
        self._map = None
        self._view = None
        self._hdr = None
        self._new = None        # the camera's "a new picture is there" event (1.3.1 and later)
        self._retry_at = 0

    def _open(self):
        if self._view:
            return True
        now = _k32.GetTickCount64()
        if now < self._retry_at:
            return False
        self._retry_at = now + 250      # cheap; the first app to open the camera gets its picture sooner
        for name in SHARED_NAMES:
            handle = _k32.OpenFileMappingW(0x0006, False, name)         # FILE_MAP_READ | FILE_MAP_WRITE
            if not handle:
                continue
            view = _k32.MapViewOfFile(handle, 0x0006, 0, 0, SHARED_SIZE)
            if not view:
                _k32.CloseHandle(handle)
                continue
            hdr = _Header.from_address(view)
            if hdr.magic != SHARED_MAGIC:
                _k32.UnmapViewOfFile(view)
                _k32.CloseHandle(handle)
                continue
            self._map, self._view, self._hdr = handle, view, hdr
            self._new = _k32.OpenEventW(0x0002, False, name + ".New") or None       # EVENT_MODIFY_STATE
            return True
        return False

    def active(self):
        """True while some app is reading the camera."""
        return self._open() and _k32.GetTickCount64() - self._hdr.reader_tick < 3000

    def target(self):
        """(w, h, pixel format, fps) of the stream the apps reading the camera share, or None
        while no app reads it. A camera from before 1.3 names no format: it takes BGRA."""
        if not self.active():
            return None
        hdr = self._hdr
        w = max(2, min(hdr.want_w or 1920, MAX_W)) & ~1
        h = max(2, min(hdr.want_h or 1080, MAX_H)) & ~1
        return w, h, FORMATS[hdr.want_fmt] if hdr.want_fmt < len(FORMATS) else FORMATS[0], hdr.want_fps

    def write(self, target, planes):
        """planes: the picture for target = target(), as packed buffers (media.planes)."""
        w, h, fmt = target[:3]
        parts = [_address(p) for p in planes]
        sizes = [memoryview(p).nbytes for p in planes]
        if sum(sizes) != (w * h * 3 // 2 if fmt == "nv12" else w * h * 4):
            return
        hdr = self._hdr
        hdr.seq += 1                                    # odd: the camera skips a half-written frame
        at = self._view + SHARED_HEADER
        for (src, _), n in zip(parts, sizes):
            ctypes.memmove(at, src, n)
            at += n
        hdr.w, hdr.h, hdr.fmt = w, h, FORMATS.index(fmt)
        hdr.writer_tick = _k32.GetTickCount64()
        hdr.seq += 1
        if self._new:
            _k32.SetEvent(self._new)                    # the camera hands it to the apps at once

    def close(self):
        view, handle, new = self._view, self._map, self._new
        self._view = self._map = self._hdr = self._new = None
        if view:
            _k32.UnmapViewOfFile(view)
        for h in (handle, new):
            if h:
                _k32.CloseHandle(h)


# ---------------------------------------------------------------- DirectShow camera: frames

class CameraOut:
    """Sends frames to the DirectShow camera (one sender per system)."""

    def __init__(self, width=WIDTH, height=HEIGHT, fps=FPS):
        path = registered_path()
        if not path or not os.path.exists(path):
            raise CameraError("camera not installed")
        lib = self._lib = ctypes.CDLL(path)
        lib.scCreateCamera.restype = ctypes.c_void_p
        lib.scCreateCamera.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_float]
        lib.scSendFrame.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        lib.scDeleteCamera.argtypes = [ctypes.c_void_p]
        lib.scIsConnected.restype = ctypes.c_bool
        lib.scIsConnected.argtypes = [ctypes.c_void_p]
        self.size = (width, height)
        self.fps = fps
        self._cam = lib.scCreateCamera(width, height, 0.0)    # unpaced; the caller paces
        if not self._cam:
            raise CameraError("camera busy (another sender, or an app still closing the last size)")
        try:
            remember_format(width, height, fps)
        except OSError:
            pass

    def send(self, bgr):
        """bgr: width*height*3 bytes (or a buffer), top row first (ctypes releases the GIL)."""
        if self._cam:
            src, keep = _address(bgr)
            self._lib.scSendFrame(self._cam, src)
            del keep

    def connected(self):
        """True while some app (OBS) has the camera open."""
        return bool(self._cam) and bool(self._lib.scIsConnected(self._cam))

    def close(self):
        cam, self._cam = self._cam, None
        if cam:
            self._lib.scDeleteCamera(cam)
