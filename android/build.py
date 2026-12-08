"""Build the uAndroid Webcam phone app without Gradle: aapt2 + javac + d8 + zipalign + apksigner.

Needs the Android SDK (any platform >= 29, build-tools) and a JDK 17+. Android
Studio's bundled JDK (jbr) is found automatically.

    python android/build.py             -> android/build/android-webcam.apk
    python android/build.py --install   -> also installs it on the USB phone (adb)
"""
import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(HERE, "build")
APK = os.path.join(OUT, "android-webcam.apk")
PACKAGE = "io.github.akilluminati47.androidwebcam"
MIN_SDK, TARGET_SDK = 29, 34
with open(os.path.join(ROOT, "android_webcam.py"), encoding="utf-8") as _f:     # the PC app's PHONE_VERSION
    VERSION_NAME = re.search(r'^PHONE_VERSION = "([\d.]+)"', _f.read(), re.M).group(1)
# Android's whole-number version, growing with it: 1.2.3 -> 10203
VERSION_CODE = sum(int(p) * 100 ** (2 - i) for i, p in enumerate((VERSION_NAME.split(".") + ["0", "0"])[:3]))
EXE = ".exe" if os.name == "nt" else ""
BAT = ".bat" if os.name == "nt" else ""


def die(msg):
    print("build: " + msg, file=sys.stderr)
    sys.exit(1)


def version_key(path):
    parts = os.path.basename(path).replace("android-", "").split(".")
    return [int(p) if p.isdigit() else 0 for p in parts]


def find_sdk():
    candidates = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT"),
                  os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk"),
                  os.path.expanduser("~/Android/Sdk"), os.path.expanduser("~/Library/Android/sdk")]
    for c in candidates:
        if c and os.path.isdir(os.path.join(c, "build-tools")):
            return c
    die("Android SDK not found (set ANDROID_HOME)")


def find_jdk():
    # a plain JDK unpacked next to the SDK (%LOCALAPPDATA%\Android\jdk\jdk-17...), newest first
    unpacked = sorted(glob.glob(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "jdk", "jdk-*")),
                      key=lambda p: [int(n) for n in re.findall(r"\d+", os.path.basename(p))], reverse=True)
    candidates = [os.environ.get("JAVA_HOME"), *unpacked,
                  r"C:\Program Files\Android\Android Studio\jbr",
                  "/Applications/Android Studio.app/Contents/jbr/Contents/Home",
                  os.path.expanduser("~/android-studio/jbr")]
    for c in candidates:
        if c and os.path.exists(os.path.join(c, "bin", "javac" + EXE)):
            return c
    javac = shutil.which("javac")
    if javac:
        return os.path.dirname(os.path.dirname(os.path.realpath(javac)))
    die("JDK not found (set JAVA_HOME, or install Android Studio)")


def run(cmd, env=None):
    print("  " + " ".join(os.path.basename(c) if i == 0 else c for i, c in enumerate(cmd)))
    r = subprocess.run(cmd, env=env)
    if r.returncode:
        die(f"{os.path.basename(cmd[0])} failed ({r.returncode})")


def make_icons(res):
    """Launcher icons from android-webcam.ico's 256 px image (make_icon.py renders it from icon.svg)."""
    from PIL import Image
    ico = Image.open(os.path.join(ROOT, "android-webcam.ico"))
    ico.size = (256, 256)
    big = ico.convert("RGBA")
    for folder, px in (("mipmap-mdpi", 48), ("mipmap-xhdpi", 96), ("mipmap-xxhdpi", 144), ("mipmap-xxxhdpi", 192)):
        os.makedirs(os.path.join(res, folder), exist_ok=True)
        big.resize((px, px), Image.LANCZOS).save(os.path.join(res, folder, "ic_launcher.png"))


def keystore(jdk):
    debug = os.path.expanduser("~/.android/debug.keystore")
    if os.path.exists(debug):
        return debug
    local = os.path.join(OUT, "debug.keystore")
    if not os.path.exists(local):
        run([os.path.join(jdk, "bin", "keytool" + EXE), "-genkeypair", "-keystore", local,
             "-storepass", "android", "-keypass", "android", "-alias", "androiddebugkey",
             "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
             "-dname", "CN=Android Debug,O=Android,C=US"])
    return local


def build():
    sdk, jdk = find_sdk(), find_jdk()
    platforms = [p for p in glob.glob(os.path.join(sdk, "platforms", "android-*"))
                 if os.path.exists(os.path.join(p, "android.jar"))]
    if not platforms:
        die("no SDK platform installed")
    android_jar = os.path.join(max(platforms, key=version_key), "android.jar")
    tools = max(glob.glob(os.path.join(sdk, "build-tools", "*")), key=version_key)
    env = dict(os.environ, JAVA_HOME=jdk, PATH=os.path.join(jdk, "bin") + os.pathsep + os.environ["PATH"])
    print(f"sdk {sdk}\n  platform {os.path.basename(os.path.dirname(android_jar))}, "
          f"build-tools {os.path.basename(tools)}, jdk {jdk}")

    shutil.rmtree(OUT, ignore_errors=True)
    res, assets, classes, dex = (os.path.join(OUT, d) for d in ("res", "assets", "classes", "dex"))
    for d in (res, assets, classes, dex):
        os.makedirs(d)
    make_icons(res)
    for name in ("RIPPS2Sleek-BoldCase.ttf", "fusion-pixel-8px-monospaced-latin.ttf"):
        shutil.copy(os.path.join(ROOT, "fonts", name), assets)
    shutil.copytree(os.path.join(ROOT, "splash"), os.path.join(assets, "splash"))    # the boot animation (make_site.py)

    res_zip = os.path.join(OUT, "res.zip")
    base = os.path.join(OUT, "base.apk")
    run([os.path.join(tools, "aapt2" + EXE), "compile", "--dir", res, "-o", res_zip])
    run([os.path.join(tools, "aapt2" + EXE), "link", "-o", base, "-I", android_jar,
         "--manifest", os.path.join(HERE, "AndroidManifest.xml"), "-R", res_zip, "-A", assets,
         "--min-sdk-version", str(MIN_SDK), "--target-sdk-version", str(TARGET_SDK),
         "--version-code", str(VERSION_CODE), "--version-name", VERSION_NAME, "--auto-add-overlay"])

    sources = glob.glob(os.path.join(HERE, "src", "**", "*.java"), recursive=True)
    # android.jar has no LambdaMetafactory; build-tools ships stubs for it (d8 desugars lambdas)
    boot = os.pathsep.join([android_jar, os.path.join(tools, "core-lambda-stubs.jar")])
    run([os.path.join(jdk, "bin", "javac" + EXE), "-source", "8", "-target", "8", "-Xlint:-options",
         "-encoding", "UTF-8", "-bootclasspath", boot, "-d", classes] + sources, env)
    class_files = glob.glob(os.path.join(classes, "**", "*.class"), recursive=True)
    run([os.path.join(tools, "d8" + BAT), "--release", "--min-api", str(MIN_SDK), "--lib", android_jar,
         "--output", dex] + class_files, env)

    unsigned = os.path.join(OUT, "unsigned.apk")
    shutil.copy(base, unsigned)
    with zipfile.ZipFile(unsigned, "a", zipfile.ZIP_DEFLATED) as z:
        z.write(os.path.join(dex, "classes.dex"), "classes.dex")
    aligned = os.path.join(OUT, "aligned.apk")
    run([os.path.join(tools, "zipalign" + EXE), "-f", "-p", "4", unsigned, aligned])
    run([os.path.join(tools, "apksigner" + BAT), "sign", "--ks", keystore(jdk), "--ks-pass", "pass:android",
         "--key-pass", "pass:android", "--ks-key-alias", "androiddebugkey", "--out", APK, aligned], env)
    for f in (unsigned, aligned, base, res_zip):
        os.remove(f)
    print(f"built {APK} ({os.path.getsize(APK) // 1024} KB)")
    return sdk


def install(sdk):
    adb = os.path.join(sdk, "platform-tools", "adb" + EXE)
    run([adb, "install", "-r", APK])
    # the camera permission, so the first launch goes straight to the picture
    run([adb, "shell", "pm", "grant", PACKAGE, "android.permission.CAMERA"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--install", action="store_true", help="adb install the APK after building")
    args = ap.parse_args()
    sdk = build()
    if args.install:
        install(sdk)
