"""Build the "Android Webcam" camera: a DirectShow source filter DLL (based on softcam, MIT).

Needs Visual Studio Build Tools (C++) with a Windows SDK; found with vswhere.

    python camera/build.py              -> camera/build/android-webcam-camera.dll (x64)
    python camera/build.py --install    -> also install it for this Windows user
    python camera/build.py --uninstall  -> remove it again

Installing copies the DLL to %LOCALAPPDATA%\\Android Webcam and registers it for the
current user only (no administrator rights). See camdevice.py.
"""
import argparse
import glob
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "src")
OUT = os.path.join(HERE, "build")
DLL = os.path.join(OUT, "android-webcam-camera.dll")
VSWHERE = os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                       "Microsoft Visual Studio", "Installer", "vswhere.exe")


def die(msg):
    print("build: " + msg, file=sys.stderr)
    sys.exit(1)


def vcvars():
    if not os.path.exists(VSWHERE):
        die("Visual Studio Build Tools not found (needs the C++ workload)")
    path = subprocess.run([VSWHERE, "-latest", "-products", "*", "-requires",
                           "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property",
                           "installationPath"], capture_output=True, text=True).stdout.strip()
    bat = os.path.join(path, "VC", "Auxiliary", "Build", "vcvars64.bat")
    if not path or not os.path.exists(bat):
        die("no C++ x64 toolset in Visual Studio Build Tools")
    return bat


def build():
    os.makedirs(os.path.join(OUT, "obj"), exist_ok=True)
    sources = sorted(glob.glob(os.path.join(SRC, "baseclasses", "*.cpp")) +
                     glob.glob(os.path.join(SRC, "softcamcore", "*.cpp")) +
                     [os.path.join(SRC, "softcam", "softcam.cpp")])
    rsp = os.path.join(OUT, "cl.rsp")
    flags = ["/nologo", "/O2", "/MT", "/EHsc", "/std:c++17", "/W1", "/LD",
             "/DUNICODE", "/D_UNICODE", "/DNDEBUG", "/D_WINDOWS", "/D_USRDLL",
             f'/I"{SRC}"', f'/I"{os.path.join(SRC, "baseclasses")}"',
             f'/Fo"{os.path.join(OUT, "obj")}\\\\"', f'/Fe"{DLL}"']
    flags += [f'"{s}"' for s in sources]
    with open(rsp, "w") as f:
        f.write("\n".join(flags))
    # linker options stay on the command line: cl drops /link options inside a response file
    link = " ".join([f'/DEF:"{os.path.join(SRC, "softcam", "softcam.def")}"',
                     "strmiids.lib", "winmm.lib", "ole32.lib", "oleaut32.lib", "advapi32.lib",
                     "user32.lib", "gdi32.lib", "uuid.lib"])
    cmd = f'call "{vcvars()}" >nul && cl @"{rsp}" /link {link}'
    print(f"compiling {len(sources)} files ...")
    # one raw command line: a list would get its inner quotes escaped for cmd
    r = subprocess.run(f'cmd /d /s /c "{cmd}"', capture_output=True, text=True)
    errors = [l for l in r.stdout.splitlines() if " error " in l or "fatal error" in l]
    if r.returncode or not os.path.exists(DLL):
        print("\n".join(errors or r.stdout.splitlines()[-30:]))
        die(f"cl failed ({r.returncode})")
    print(f"built {DLL} ({os.path.getsize(DLL) // 1024} KB)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--install", action="store_true", help="install the camera for this Windows user")
    ap.add_argument("--uninstall", action="store_true", help="remove the camera")
    args = ap.parse_args()
    sys.path.insert(0, os.path.dirname(HERE))
    import camdevice
    if args.uninstall:
        camdevice.uninstall()
        print("Android Webcam camera removed")
        sys.exit(0)
    build()
    if args.install:
        print("installed:", camdevice.install(DLL))
