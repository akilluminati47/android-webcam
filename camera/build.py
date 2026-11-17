"""Build the uAndroid Camera (needs Visual Studio Build Tools with C++ and a Windows SDK; found with vswhere):

    camera/build/uandroid-camera.dll         the Windows camera (Media Foundation virtual camera
    camera/build/uandroid-camera-setup.exe   source, camera/mf) and its installer; Windows 11
    camera/build/android-webcam-camera.dll   the DirectShow camera (camera/src, from softcam, MIT)

    python camera/build.py                    build all three (x64)
    python camera/build.py --install          + install the Windows camera (one administrator prompt)
    python camera/build.py --install-user     + install only the DirectShow camera, for this user
    python camera/build.py --uninstall        remove both

See camdevice.py for how the two cameras are used.
"""
import argparse
import glob
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "src")
MF = os.path.join(HERE, "mf")
OUT = os.path.join(HERE, "build")
DLL = os.path.join(OUT, "android-webcam-camera.dll")
MF_DLL = os.path.join(OUT, "uandroid-camera.dll")
MF_SETUP = os.path.join(OUT, "uandroid-camera-setup.exe")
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


def cl(name, flags, sources, link, target):
    """Compile with MSVC. Compiler flags and sources go in a response file; the /link options
    stay on the command line (cl drops /link options inside a response file)."""
    obj = os.path.join(OUT, "obj", name)
    os.makedirs(obj, exist_ok=True)
    rsp = os.path.join(OUT, f"{name}.rsp")
    with open(rsp, "w") as f:
        f.write("\n".join(["/nologo", "/O2", "/MT", "/EHsc", "/DUNICODE", "/D_UNICODE", "/DNDEBUG",
                           f'/Fo"{obj}\\\\"', f'/Fe"{target}"'] + flags + [f'"{s}"' for s in sources]))
    cmd = f'call "{vcvars()}" >nul && cl @"{rsp}" /link {link}'
    print(f"compiling {name} ({len(sources)} files) ...")
    # one raw command line: a list would get its inner quotes escaped for cmd
    r = subprocess.run(f'cmd /d /s /c "{cmd}"', capture_output=True, text=True)
    errors = [l for l in r.stdout.splitlines() if " error " in l or " warning " in l]
    if r.returncode or not os.path.exists(target):
        print("\n".join(errors or r.stdout.splitlines()[-30:]))
        die(f"cl failed for {name} ({r.returncode})")
    print(f"built {target} ({os.path.getsize(target) // 1024} KB)")


def build():
    os.makedirs(OUT, exist_ok=True)
    cl("directshow", ["/std:c++17", "/W1", "/LD", "/D_WINDOWS", "/D_USRDLL",
                      f'/I"{SRC}"', f'/I"{os.path.join(SRC, "baseclasses")}"'],
       sorted(glob.glob(os.path.join(SRC, "baseclasses", "*.cpp")) +
              glob.glob(os.path.join(SRC, "softcamcore", "*.cpp")) + [os.path.join(SRC, "softcam", "softcam.cpp")]),
       " ".join([f'/DEF:"{os.path.join(SRC, "softcam", "softcam.def")}"', "strmiids.lib", "winmm.lib",
                 "ole32.lib", "oleaut32.lib", "advapi32.lib", "user32.lib", "gdi32.lib", "uuid.lib"]), DLL)
    cl("windows-camera", ["/std:c++20", "/W3", "/WX", "/LD"], [os.path.join(MF, "uacam.cpp")],
       f'/DEF:"{os.path.join(MF, "uacam.def")}"', MF_DLL)
    cl("windows-camera-setup", ["/std:c++20", "/W3", "/WX"], [os.path.join(MF, "setup.cpp")],
       "/MANIFEST:EMBED /MANIFESTUAC:\"level='requireAdministrator' uiAccess='false'\"", MF_SETUP)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--install", action="store_true", help="install the Windows camera (administrator prompt)")
    ap.add_argument("--install-user", action="store_true", help="install the DirectShow camera for this user")
    ap.add_argument("--uninstall", action="store_true", help="remove both cameras")
    args = ap.parse_args()
    sys.path.insert(0, os.path.dirname(HERE))
    import camdevice
    if args.uninstall:
        if camdevice.mf_installed():
            camdevice.uninstall_mf()
        camdevice.uninstall()
        print("uAndroid Camera removed")
        sys.exit(0)
    build()
    if args.install:
        camdevice.install_mf()
        print("Windows camera installed")
    elif args.install_user:
        print("installed:", camdevice.install(DLL))
