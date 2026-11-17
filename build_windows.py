"""Builds the Windows download:

    dist/uAndroid-Webcam-Setup.exe   installer: installs, updates in place, adds an uninstaller
    dist/android-webcam.apk          the phone app (from prebuilt/)

    pip install pyinstaller
    python build_windows.py

The app is frozen with PyInstaller (one folder, without what it never uses), packed into one
LZMS blob with Windows' own Compression API and appended to the small installer in installer/
(built with Visual Studio Build Tools, like the camera). No Python is needed on the user's PC.
adb is not shipped (Google's licence); the app downloads it on first use.
"""
import ctypes
import importlib.util
import os
import re
import shutil
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "android_webcam.py"), encoding="utf-8") as _f:     # the app's VERSION
    VERSION = re.search(r'^VERSION = "([\d.]+)"', _f.read(), re.M).group(1)
NAME = "uAndroid Webcam"
WORK = os.path.join(HERE, "build", "windows")
DIST = os.path.join(HERE, "dist")
SETUP = os.path.join(DIST, "uAndroid-Webcam-Setup.exe")

# never used by the app; PyInstaller would otherwise pull them in through other packages
EXCLUDE = ["numpy", "cv2", "pyvirtualcam", "yaml", "ssl", "_ssl", "_hashlib", "http", "email", "urllib.request",
           "_zstd", "compression.zstd", "unittest", "pydoc", "doctest", "sqlite3", "asyncio",
           "multiprocessing", "PIL._avif", "PIL._webp", "PIL._imagingcms", "PIL._imagingmath", "PIL._imagingmorph",
           "PIL.ImageQt", "PIL.ImageCms", "tkinter.ttk"]
# Tcl/Tk data the app never touches (time zones, translations, legacy text encodings, demo images)
PRUNE = ["_tcl_data/tzdata", "_tcl_data/msgs", "_tcl_data/http1.0", "_tcl_data/opt0.4", "_tk_data/msgs",
         "_tk_data/images", "tcl8/8.5/tcltest-2.5.9.tm", "tcl8/8.4/platform"]
KEEP_ENCODINGS = {"ascii.enc", "cp1252.enc", "iso8859-1.enc"}

VERSION_INFO = """VSVersionInfo(
  ffi=FixedFileInfo(filevers=({v}, 0, 0), prodvers=({v}, 0, 0), mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
          StringStruct('CompanyName', 'akilluminati47'),
          StringStruct('FileDescription', '{name}'),
          StringStruct('FileVersion', '{ver}'),
          StringStruct('InternalName', '{name}'),
          StringStruct('OriginalFilename', '{name}.exe'),
          StringStruct('ProductName', '{name}'),
          StringStruct('ProductVersion', '{ver}')])]),
        VarFileInfo([VarStruct('Translation', [1033, 1200])])])
"""

SETUP_RC = """#include <windows.h>
1 ICON "{icon}"
VS_VERSION_INFO VERSIONINFO
FILEVERSION {v}
PRODUCTVERSION {v}
FILEOS VOS_NT_WINDOWS32
FILETYPE VFT_APP
BEGIN
  BLOCK "StringFileInfo"
  BEGIN
    BLOCK "040904B0"
    BEGIN
      VALUE "CompanyName", "akilluminati47"
      VALUE "FileDescription", "{name} Setup"
      VALUE "FileVersion", "{ver}"
      VALUE "ProductName", "{name}"
      VALUE "ProductVersion", "{ver}"
      VALUE "OriginalFilename", "uAndroid-Webcam-Setup.exe"
    END
  END
  BLOCK "VarFileInfo"
  BEGIN
    VALUE "Translation", 0x409, 1200
  END
END
"""


def die(msg):
    sys.exit("build_windows: " + msg)


def freeze():
    """PyInstaller one-folder build of the app; returns the folder."""
    shutil.rmtree(WORK, ignore_errors=True)
    os.makedirs(WORK)
    v = ", ".join(VERSION.split(".") + ["0"] * (2 - len(VERSION.split("."))))
    version_file = os.path.join(WORK, "version.txt")
    with open(version_file, "w") as f:
        f.write(VERSION_INFO.format(v=v, ver=VERSION, name=NAME))
    sep = os.pathsep

    def data(src, dest):
        return ["--add-data", f"{os.path.join(HERE, src)}{sep}{dest}"]

    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", NAME,
           "--icon", os.path.join(HERE, "android-webcam.ico"), "--version-file", version_file,
           "--distpath", os.path.join(WORK, "dist"), "--workpath", os.path.join(WORK, "work"),
           "--specpath", WORK, "--hidden-import", "pystray._win32",
           *[a for m in EXCLUDE for a in ("--exclude-module", m)],
           *data("fonts", "fonts"), *data("android-webcam.ico", "."), *data("android-webcam-tray.ico", "."),
           *data("prebuilt", "prebuilt"), *data("splash", "splash"),
           os.path.join(HERE, "android_webcam.py")]
    print("pyinstaller ...")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        print(r.stdout[-2000:], r.stderr[-4000:])
        die("PyInstaller failed")
    folder = os.path.join(WORK, "dist", NAME)
    for name in ("LICENSE",):
        shutil.copy(os.path.join(HERE, name), folder)
    shutil.copy(os.path.join(HERE, "camera", "LICENSE-softcam"), folder)
    shutil.copy(os.path.join(HERE, "camera", "mf", "LICENSE-VCamSample"), folder)
    return folder


def prune(folder):
    internal = os.path.join(folder, "_internal")
    for rel in PRUNE:
        path = os.path.join(internal, *rel.split("/"))
        if os.path.isdir(path):
            shutil.rmtree(path)
        elif os.path.exists(path):
            os.remove(path)
    enc = os.path.join(internal, "_tcl_data", "encoding")
    if os.path.isdir(enc):
        for name in os.listdir(enc):
            if name not in KEEP_ENCODINGS:
                os.remove(os.path.join(enc, name))


def lzms(data):
    """Compress with Windows' Compression API (LZMS), which the installer undoes."""
    cab = ctypes.WinDLL("cabinet", use_last_error=True)
    cab.CreateCompressor.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    cab.Compress.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
                             ctypes.POINTER(ctypes.c_size_t)]
    cab.CloseCompressor.argtypes = [ctypes.c_void_p]
    handle = ctypes.c_void_p()
    if not cab.CreateCompressor(5, None, ctypes.byref(handle)):        # COMPRESS_ALGORITHM_LZMS
        die("CreateCompressor failed")
    try:
        need = ctypes.c_size_t()
        cab.Compress(handle, data, len(data), None, 0, ctypes.byref(need))
        out = ctypes.create_string_buffer(need.value)
        if not cab.Compress(handle, data, len(data), out, need.value, ctypes.byref(need)):
            die(f"Compress failed ({ctypes.get_last_error()})")
        return out.raw[:need.value]
    finally:
        cab.CloseCompressor(handle)


def pack(folder):
    """The installer's blob: "UAWPACK1", then name length, UTF-8 name, size, bytes per file."""
    parts = [b"UAWPACK1"]
    files = []
    for root, _, names in os.walk(folder):
        for n in names:
            full = os.path.join(root, n)
            files.append((os.path.relpath(full, folder).replace(os.sep, "/"), full))
    for rel, full in sorted(files):
        with open(full, "rb") as f:
            body = f.read()
        name = rel.encode("utf-8")
        parts += [struct.pack("<I", len(name)), name, struct.pack("<Q", len(body)), body]
    raw = b"".join(parts)
    print(f"packing {len(files)} files, {len(raw) // 2**20} MB ...")
    return raw, lzms(raw)


def build_stub():
    """installer/setup.cpp -> build/windows/setup.exe (the camera's MSVC helpers)."""
    spec = importlib.util.spec_from_file_location("camera_build", os.path.join(HERE, "camera", "build.py"))
    cb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cb)
    src = os.path.join(HERE, "installer")
    v = ",".join(VERSION.split(".") + ["0"] * (4 - len(VERSION.split("."))))
    rc = os.path.join(WORK, "setup.rc")
    res = os.path.join(WORK, "setup.res")
    with open(rc, "w") as f:
        f.write(SETUP_RC.format(icon=os.path.join(HERE, "android-webcam.ico").replace("\\", "\\\\"),
                                v=v, ver=VERSION, name=NAME))
    header = os.path.join(WORK, "version.h")
    with open(header, "w") as f:
        f.write(f'#define APP_VERSION L"{VERSION}"\n')
    r = subprocess.run(f'cmd /d /s /c "call "{cb.vcvars()}" >nul && rc /nologo /fo "{res}" "{rc}""',
                       capture_output=True, text=True)
    if r.returncode or not os.path.exists(res):
        print(r.stdout[-2000:])
        die("rc failed")
    stub = os.path.join(WORK, "setup.exe")
    cb.cl("installer", ["/std:c++20", "/W3", "/WX", f'/FI"{header}"'], [os.path.join(src, "setup.cpp"), res],
          f'/SUBSYSTEM:WINDOWS /MANIFEST:EMBED /MANIFESTINPUT:"{os.path.join(src, "setup.manifest")}"', stub)
    return stub


def main():
    os.makedirs(DIST, exist_ok=True)
    folder = freeze()
    prune(folder)
    raw, packed = pack(folder)
    stub = build_stub()
    with open(stub, "rb") as f:
        head = f.read()
    with open(SETUP, "wb") as f:
        f.write(head)
        f.write(packed)
        f.write(struct.pack("<QQQ", len(head), len(packed), len(raw)) + b"UAWSETUP")
    shutil.copy(os.path.join(HERE, "prebuilt", "android-webcam.apk"), DIST)
    old_zip = os.path.join(DIST, "Android-Webcam-windows.zip")
    if os.path.exists(old_zip):
        os.remove(old_zip)
    print(f"built {SETUP}: {os.path.getsize(SETUP) / 2**20:.1f} MB (app {len(raw) / 2**20:.0f} MB installed)")


if __name__ == "__main__":
    main()
