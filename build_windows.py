"""Builds the Windows download with PyInstaller:

    dist/Android-Webcam-windows.zip   the "Android Webcam" folder: Android Webcam.exe + its files
    dist/android-webcam.apk           the phone app (from prebuilt/)

    pip install pyinstaller
    python build_windows.py

No Python needed on the user's PC. adb is not shipped (Google's licence); the app
downloads Google's platform-tools on first run.
"""
import os
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "Android Webcam"
WORK = os.path.join(HERE, "build", "windows")
DIST = os.path.join(HERE, "dist")
ZIP = os.path.join(DIST, "Android-Webcam-windows.zip")


def main():
    shutil.rmtree(WORK, ignore_errors=True)
    os.makedirs(DIST, exist_ok=True)
    sep = os.pathsep

    def data(src, dest):
        return ["--add-data", f"{os.path.join(HERE, src)}{sep}{dest}"]

    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", NAME,
           "--icon", os.path.join(HERE, "android-webcam.ico"),
           "--distpath", os.path.join(WORK, "dist"), "--workpath", os.path.join(WORK, "work"),
           "--specpath", WORK,
           "--hidden-import", "pystray._win32", "--collect-submodules", "pyvirtualcam",
           "--exclude-module", "PIL._avif",
           *data("fonts", "fonts"), *data("android-webcam.ico", "."), *data("prebuilt", "prebuilt"),
           os.path.join(HERE, "android_webcam.py")]
    print("pyinstaller ...")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        print(r.stdout[-2000:], r.stderr[-4000:])
        sys.exit("build_windows: PyInstaller failed")
    folder = os.path.join(WORK, "dist", NAME)
    # OpenCV's own FFmpeg (~30 MB) is never loaded: video is decoded by PyAV, and OpenCV only
    # does image work and DirectShow webcams
    for f in os.listdir(os.path.join(folder, "_internal", "cv2")):
        if f.startswith("opencv_videoio_ffmpeg"):
            os.remove(os.path.join(folder, "_internal", "cv2", f))
    shutil.copy(os.path.join(HERE, "LICENSE"), folder)
    if os.path.exists(ZIP):
        os.remove(ZIP)
    with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for root, _, files in os.walk(folder):
            for f in files:
                full = os.path.join(root, f)
                z.write(full, os.path.join(NAME, os.path.relpath(full, folder)))
    shutil.copy(os.path.join(HERE, "prebuilt", "android-webcam.apk"), DIST)
    size = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(folder) for f in fs)
    print(f"built {ZIP} ({os.path.getsize(ZIP) // 2**20} MB zipped, {size // 2**20} MB unpacked)")


if __name__ == "__main__":
    main()
