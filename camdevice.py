"""camdevice.py - the "Android Webcam" camera that OBS (or any camera app) can pick.

camera/ builds a DirectShow source filter DLL (from softcam, MIT). install() copies
it to %LOCALAPPDATA%\\Android Webcam and registers it for this Windows user only, so no
administrator rights are needed. CameraOut feeds it the canvas Android Webcam shows (the
selected resolution, panned and cropped, never letterboxed). The size and rate are
remembered, so an app that opens the camera before Android Webcam starts gets the same format.
"""
import ctypes
import os
import shutil
import winreg

HERE = os.path.dirname(os.path.abspath(__file__))
BUILT = os.path.join(HERE, "camera", "build", "android-webcam-camera.dll")
if not os.path.exists(BUILT):   # not built here: use the copy shipped in the repo
    BUILT = os.path.join(HERE, "prebuilt", "android-webcam-camera.dll")
INSTALL_DIR = os.path.join(os.environ.get("LOCALAPPDATA", HERE), "AndroidWebcam")
INSTALLED = os.path.join(INSTALL_DIR, "android-webcam-camera.dll")
CLSID = "{8C9D5F64-44C6-4B6B-A72D-6924BD48A8DA}"
WIDTH, HEIGHT, FPS = 1920, 1080, 60


class CameraError(Exception):
    pass


def registered_path():
    """The DLL the Android Webcam camera is registered with (this user or machine-wide), or None."""
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, rf"Software\Classes\CLSID\{CLSID}\InprocServer32") as k:
                path = winreg.QueryValueEx(k, "")[0]
                if path:
                    return path
        except OSError:
            pass
    return None


def install(dll=BUILT):
    if not os.path.exists(dll):
        raise CameraError("camera not built yet - python camera/build.py")
    os.makedirs(INSTALL_DIR, exist_ok=True)
    # OBS (or Android Webcam) may have the current DLL loaded, which locks the file: then the new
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
        raise CameraError("the Android Webcam camera files are all in use - close OBS and try again")
    hr = ctypes.WinDLL(target).AndroidWebcamRegisterUser()
    if hr < 0:
        raise CameraError(f"registering the camera failed (0x{hr & 0xFFFFFFFF:08X})")
    for old in os.listdir(INSTALL_DIR):     # tidy older copies nothing has open any more
        old = os.path.join(INSTALL_DIR, old)
        if old != target and old.endswith(".dll"):
            try:
                os.remove(old)
            except OSError:
                pass
    return target


def remember_format(width, height, fps):
    """The camera opens at this size/rate while Android Webcam is not sending (read by the DLL)."""
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\AndroidWebcam\Camera") as k:
        winreg.SetValueEx(k, "Width", 0, winreg.REG_DWORD, int(width))
        winreg.SetValueEx(k, "Height", 0, winreg.REG_DWORD, int(height))
        winreg.SetValueEx(k, "Fps", 0, winreg.REG_DWORD, int(round(fps)))


def uninstall():
    path = registered_path() or INSTALLED
    if os.path.exists(path):
        hr = ctypes.WinDLL(path).AndroidWebcamUnregisterUser()
        if hr < 0:
            raise CameraError(f"unregistering the camera failed (0x{hr & 0xFFFFFFFF:08X})")
    if os.path.isdir(INSTALL_DIR):
        for old in os.listdir(INSTALL_DIR):
            try:
                os.remove(os.path.join(INSTALL_DIR, old))
            except OSError:
                pass    # still loaded somewhere; it is unregistered, so nothing uses it again
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\AndroidWebcam\Camera")
    except OSError:
        pass


class CameraOut:
    """Sends frames to the Android Webcam camera (one sender per system)."""

    def __init__(self, width=WIDTH, height=HEIGHT, fps=FPS):
        path = registered_path()
        if not path or not os.path.exists(path):
            raise CameraError("Android Webcam camera not installed")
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
        """bgr: contiguous uint8 (height, width, 3), top row first. Waits to keep the frame rate
        steady (ctypes releases the GIL meanwhile)."""
        if self._cam:
            self._lib.scSendFrame(self._cam, bgr.ctypes.data)

    def connected(self):
        """True while some app (OBS) has the camera open."""
        return bool(self._cam) and bool(self._lib.scIsConnected(self._cam))

    def close(self):
        cam, self._cam = self._cam, None
        if cam:
            self._lib.scDeleteCamera(cam)
