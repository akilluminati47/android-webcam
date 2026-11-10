"""Renders the Android Webcam icon from icon.svg (the master) with headless Edge or Chrome:

    android-webcam.ico   16-256 px (PC app, taskbar, tray; the phone build makes its icons from it)
    icon.png             256 px (README)
    docs/icon.png        256 px (project page)

    python make_icon.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SVG = os.path.join(HERE, "icon.svg")
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
RENDER = 2048           # px across; everything is scaled down from this
MARGIN = 0.04           # empty border, as a fraction of the side


def browser():
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe"):
        if os.path.exists(p):
            return p
    for name in ("msedge", "chrome", "chromium", "google-chrome"):
        if shutil.which(name):
            return shutil.which(name)
    sys.exit("make_icon: needs Edge or Chrome to render icon.svg")


def render():
    """icon.svg -> square RGBA image, cropped to the drawing with a small margin."""
    tmp = tempfile.mkdtemp(prefix="awicon-")
    try:
        page = os.path.join(tmp, "render.html")
        png = os.path.join(tmp, "render.png")
        url = "file:///" + quote(SVG.replace("\\", "/"), safe="/:")
        with open(page, "w") as f:
            f.write("<!doctype html><style>html,body{margin:0;background:transparent}"
                    f"img{{display:block;width:{RENDER}px;height:{RENDER}px;object-fit:contain}}</style>"
                    f'<img src="{url}">')
        subprocess.run([browser(), "--headless=new", "--disable-gpu", "--no-first-run",
                        f"--user-data-dir={os.path.join(tmp, 'profile')}", "--hide-scrollbars",
                        "--force-device-scale-factor=1", "--default-background-color=00000000",
                        f"--window-size={RENDER},{RENDER}", "--allow-file-access-from-files",
                        f"--screenshot={png}", "file:///" + page.replace("\\", "/")],
                       capture_output=True, timeout=120)
        # the launcher returns before its renderer has written the file: wait for it to settle
        size, deadline = -1, time.time() + 60
        while time.time() < deadline:
            now = os.path.getsize(png) if os.path.exists(png) else -1
            if now > 0 and now == size:
                break
            size = now
            time.sleep(0.5)
        else:
            sys.exit("make_icon: the browser did not write the render")
        im = Image.open(png).convert("RGBA")
        im.load()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    im = im.crop(im.getchannel("A").getbbox())
    w, h = im.size
    side = int(max(w, h) / (1 - 2 * MARGIN))
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.alpha_composite(im, ((side - w) // 2, (side - h) // 2))
    return square


def main():
    big = render()
    sizes = [big.resize((s, s), Image.LANCZOS) for s in ICO_SIZES]
    ico = os.path.join(HERE, "android-webcam.ico")
    sizes[-1].save(ico, format="ICO", sizes=[(s, s) for s in ICO_SIZES], append_images=sizes[:-1])
    for path in (os.path.join(HERE, "icon.png"), os.path.join(HERE, "docs", "icon.png")):
        sizes[-1].save(path, optimize=True)
    print("saved", ico, "icon.png", "docs/icon.png")


if __name__ == "__main__":
    main()
