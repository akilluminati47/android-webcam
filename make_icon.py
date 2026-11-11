"""Renders the uAndroid Webcam icons from icon.svg (the master) with headless Edge or Chrome:

    android-webcam.ico        16-256 px, colour (app window, taskbar, the .exe, phone app)
    android-webcam-tray.ico   16-48 px, all white (system tray)
    icon.png, docs/icon.png   256 px (README, project page)

Sizes up to 48 px are drawn for their own pixel grid: the camera body's edges land
on whole pixels, so small icons stay sharp instead of being a blurred shrink.

    python make_icon.py
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SVG = os.path.join(HERE, "icon.svg")
BIG_SIZES = (64, 128, 256)              # shrunk from one large render
SNAP_SIZES = (16, 24, 32, 48)           # each drawn on its own pixel grid
TRAY_SIZES = (16, 20, 24, 32, 40, 48)   # 100% to 300% display scaling
SUPER = 8                               # supersampling for the snapped sizes
RENDER = 2048
MARGIN = 0.04

# the drawing in icon.svg units: camera body box, and the top of the Android head
BODY_X0, BODY_X1, BODY_Y0, BODY_Y1 = 432, 1568, 355, 1118
HEAD_TOP = 15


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


def rasterize(jobs):
    """[(svg source, w, h), ...] -> RGBA images of exactly those sizes, transparent background.
    One headless browser run draws them all, stacked down one page."""
    tmp = tempfile.mkdtemp(prefix="awicon-")
    try:
        page = os.path.join(tmp, "render.html")
        png = os.path.join(tmp, "render.png")
        imgs, y = [], 0
        for i, (svg_text, w, h) in enumerate(jobs):
            svg = os.path.join(tmp, f"icon{i}.svg")
            with open(svg, "w", encoding="utf-8") as f:
                f.write(svg_text)
            url = "file:///" + quote(svg.replace("\\", "/"), safe="/:")
            imgs.append(f'<img src="{url}" style="left:0;top:{y}px;width:{w}px;height:{h}px">')
            y += h
        width = max(w for _, w, _ in jobs)
        with open(page, "w") as f:
            f.write("<!doctype html><style>html,body{margin:0;background:transparent}"
                    "img{position:absolute;display:block}</style>" + "".join(imgs))
        # no pipes: Edge helpers outlive the launcher and would hold them open forever
        subprocess.run([browser(), "--headless=new", "--disable-gpu", "--no-first-run",
                        f"--user-data-dir={os.path.join(tmp, 'profile')}", "--hide-scrollbars",
                        "--force-device-scale-factor=1", "--default-background-color=00000000",
                        f"--window-size={width},{y}", "--allow-file-access-from-files",
                        f"--screenshot={png}", "file:///" + page.replace("\\", "/")],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=180)
        # the launcher returns before its renderer has written the file: wait for it to settle
        size, deadline = -1, time.time() + 90
        while time.time() < deadline:
            now = os.path.getsize(png) if os.path.exists(png) else -1
            if now > 0 and now == size:
                break
            size = now
            time.sleep(0.5)
        else:
            sys.exit("make_icon: the browser did not write the render")
        sheet = Image.open(png).convert("RGBA")
        sheet.load()
        out, y = [], 0
        for _, w, h in jobs:
            out.append(sheet.crop((0, y, w, y + h)))
            y += h
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def with_view(svg_text, x, y, w, h, px):
    """Same drawing with another viewBox, stretched to px x px (aspect not kept)."""
    head = re.search(r"<svg[^>]*>", svg_text).group(0)
    new = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x:.4f} {y:.4f} {w:.4f} {h:.4f}" '
           f'width="{px}" height="{px}" preserveAspectRatio="none">')
    return svg_text.replace(head, new, 1)


def snapped(svg_text, n):
    """Job for an n x n icon whose camera body edges sit on whole pixels (drawn SUPER x larger,
    then reduced)."""
    left = max(0, round(n * 0.04))
    sx = (n - 2 * left) / (BODY_X1 - BODY_X0)               # px per unit, across
    body_h = max(1, round((BODY_Y1 - BODY_Y0) * sx))
    head_h = (BODY_Y0 - HEAD_TOP) * sx
    top = round((n - (head_h + body_h)) / 2 + head_h)       # body's top edge, whole pixel
    top = min(top, n - body_h)
    sy = body_h / (BODY_Y1 - BODY_Y0)                       # within a fraction of sx
    view = (BODY_X0 - left / sx, BODY_Y0 - top / sy, n / sx, n / sy)
    return with_view(svg_text, *view, n * SUPER), n * SUPER, n * SUPER


def squared(im):
    """The big render cropped to the drawing, with a margin, square."""
    im = im.crop(im.getchannel("A").getbbox())
    w, h = im.size
    side = int(max(w, h) / (1 - 2 * MARGIN))
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.alpha_composite(im, ((side - w) // 2, (side - h) // 2))
    return square


def save_ico(path, images):
    images = sorted(images, key=lambda im: im.width)
    images[-1].save(path, format="ICO", sizes=[im.size for im in images], append_images=images[:-1])


def main():
    colour = open(SVG, encoding="utf-8").read()
    white = re.sub(r'fill="#(?:3DDC84|44aaff)"', 'fill="#FFFFFF"', colour, flags=re.I)

    jobs = [(colour, RENDER, round(RENDER * 1170 / 1200))]
    jobs += [snapped(colour, n) for n in SNAP_SIZES] + [snapped(white, n) for n in TRAY_SIZES]
    out = rasterize(jobs)
    big = squared(out[0])
    small = [im.reduce(SUPER) for im in out[1:]]
    colour_small, tray = small[:len(SNAP_SIZES)], small[len(SNAP_SIZES):]
    images = colour_small + [big.resize((s, s), Image.LANCZOS) for s in BIG_SIZES]
    save_ico(os.path.join(HERE, "android-webcam.ico"), images)
    save_ico(os.path.join(HERE, "android-webcam-tray.ico"), tray)
    for path in (os.path.join(HERE, "icon.png"), os.path.join(HERE, "docs", "icon.png")):
        images[-1].save(path, optimize=True)
    print("saved android-webcam.ico, android-webcam-tray.ico, icon.png, docs/icon.png")


if __name__ == "__main__":
    main()
