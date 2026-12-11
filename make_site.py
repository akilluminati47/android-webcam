"""Writes the project page's generated files (docs/), so it also works opened straight from disk
(file://, where browsers block fetch() and web fonts loaded from files):

    docs/hero.js     the icon animation as a script: window.UAW_HERO = {Lottie JSON}. 60 fps segments:
                       0-70     slides up         (on load: the small icon by the title and the big camera)
                       80-140   snap: droid ducks, shutter, flash, droid back up (big camera, click)
                     The droid only moves straight up and down, so the bottom edge of its head never shows.
                     Its eyelids are shape groups with class "lid", held open by the page's CSS, which blinks
                     them on mouse over: a blink runs on top of any segment, never queued behind one.
    docs/fonts.css   the two fonts (fonts/*.ttf) inlined as data: URLs
    docs/og.png      the 1200 x 630 link-preview card, drawn by headless Edge/Chrome
    docs/og.gif      the same card, its big camera looping the hero animation (Discord plays it; needs ffmpeg)
    docs/apple-touch-icon.png, docs/favicon.ico

It also writes the app's VERSION (android_webcam.py) into the page's structured data and the demo's installer,
and Discord's Component Embed (buttons, bullets, the GIF) into docs/index.html.
docs/index.html plays the segments with docs/lottie.min.js (lottie-web, MIT).

And the apps' boot splash, the same camera animation with nothing around it:

    splash/NN.png    each different pose once, 480 x 468, see-through around the camera
    splash/order.txt frames a second, then the pose of every frame

    python make_site.py           everything
    python make_site.py splash    only the boot splash
"""
import base64
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from urllib.parse import quote

HERE = os.path.dirname(os.path.abspath(__file__))
FR = 60
BLUE = [0.2667, 0.6667, 1, 1]           # #44aaff
GREEN = [0.2392, 0.8627, 0.5176, 1]     # #3DDC84
WHITE = [1, 1, 1, 1]

LINEAR = (0.167, 0.167, 0.833, 0.833)
OUT = (0.16, 1, 0.3, 1)                 # fast start, long settle
IN = (0.5, 0, 0.85, 0.35)
INOUT = (0.45, 0, 0.55, 1)


# ---------------------------------------------------------------- SVG path -> cubic contours

def _arc(p0, rx, ry, phi, large, sweep, p1):
    """An SVG elliptical arc as cubic segments [(c1, c2, end)]."""
    if rx == 0 or ry == 0 or p0 == p1:
        return [(p0, p1, p1)]
    phi = math.radians(phi)
    cp, sp = math.cos(phi), math.sin(phi)
    dx, dy = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2
    x1, y1 = cp * dx + sp * dy, -sp * dx + cp * dy
    rx, ry = abs(rx), abs(ry)
    lam = x1 * x1 / (rx * rx) + y1 * y1 / (ry * ry)
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    co = math.sqrt(max(0.0, num / den)) * (-1 if large == sweep else 1)
    cx1, cy1 = co * rx * y1 / ry, -co * ry * x1 / rx
    cx = cp * cx1 - sp * cy1 + (p0[0] + p1[0]) / 2
    cy = sp * cx1 + cp * cy1 + (p0[1] + p1[1]) / 2

    def ang(ux, uy, vx, vy):
        return math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)

    t1 = ang(1, 0, (x1 - cx1) / rx, (y1 - cy1) / ry)
    dt = ang((x1 - cx1) / rx, (y1 - cy1) / ry, (-x1 - cx1) / rx, (-y1 - cy1) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    n = max(1, math.ceil(abs(dt) / (math.pi / 2) - 1e-9))
    d = dt / n
    k = 4 / 3 * math.tan(d / 4)

    def pt(a):
        x, y = rx * math.cos(a), ry * math.sin(a)
        return cp * x - sp * y + cx, sp * x + cp * y + cy

    def der(a):
        x, y = -rx * math.sin(a), ry * math.cos(a)
        return cp * x - sp * y, sp * x + cp * y

    out = []
    for i in range(n):
        a0, a1 = t1 + i * d, t1 + (i + 1) * d
        q0, q3, d0, d3 = pt(a0), pt(a1), der(a0), der(a1)
        end = p1 if i == n - 1 else q3
        out.append(((q0[0] + k * d0[0], q0[1] + k * d0[1]), (q3[0] - k * d3[0], q3[1] - k * d3[1]), end))
    return out


def contours(d):
    """Closed contours of an SVG path: each a list of cubics (p0, c1, c2, p3). M m L l H h V v C c A a Z z."""
    toks = re.findall(r"[MmLlHhVvCcAaZz]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?", d)
    out, segs = [], []
    cur = start = (0.0, 0.0)
    i, cmd = 0, None

    def num():
        nonlocal i
        i += 1
        return float(toks[i - 1])

    def close():
        nonlocal segs, cur
        if segs:
            if math.dist(cur, start) > 1e-6:
                segs.append((cur, cur, start, start))
            out.append(segs)
        segs, cur = [], start

    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]
            i += 1
            if cmd in "Zz":
                close()
                continue
        rel = cmd.islower()
        ox, oy = cur if rel else (0.0, 0.0)
        c = cmd.upper()
        if c == "M":
            close()
            cur = start = (ox + num(), oy + num())
            cmd = "l" if rel else "L"
        elif c in "LHV":
            x = ox + num() if c != "V" else cur[0]
            y = (oy + num() if c != "H" else cur[1])
            segs.append((cur, cur, (x, y), (x, y)))
            cur = (x, y)
        elif c == "C":
            c1, c2, p = (ox + num(), oy + num()), (ox + num(), oy + num()), (ox + num(), oy + num())
            segs.append((cur, c1, c2, p))
            cur = p
        elif c == "A":
            rx, ry, phi, large, sweep = num(), num(), num(), num(), num()
            p = (ox + num(), oy + num())
            for c1, c2, end in _arc(cur, rx, ry, phi, bool(large), bool(sweep), p):
                segs.append((cur, c1, c2, end))
                cur = end
        else:
            raise ValueError(f"path command {cmd} not handled")
    close()
    return out


# ---------------------------------------------------------------- Lottie pieces

def r2(v):
    return round(v, 2)


def val(k):
    return {"a": 0, "k": k}


def keys(*frames):
    """(frame, value, ease for the stretch that starts here) ... -> an animated property."""
    out = []
    for n, f in enumerate(frames):
        t, v = f[0], f[1]
        kf = {"t": t, "s": v if isinstance(v, list) else [v]}
        if n < len(frames) - 1:
            x1, y1, x2, y2 = f[2] if len(f) > 2 else LINEAR
            kf["o"], kf["i"] = {"x": x1, "y": y1}, {"x": x2, "y": y2}
        out.append(kf)
    return {"a": 1, "k": out}


def prop(v):
    return v if isinstance(v, dict) else val(v)


def tr(p=(0, 0), a=(0, 0), s=(100, 100), r=0, o=100):
    return {"ty": "tr", "p": prop(list(p) if not isinstance(p, dict) else p),
            "a": prop(list(a)), "s": prop(list(s) if not isinstance(s, dict) else s),
            "r": prop(r), "o": prop(o)}


def group(name, items, **transform):
    return {"ty": "gr", "nm": name, "it": items + [tr(**transform)]}


def fill(color, evenodd=False):
    return {"ty": "fl", "c": val(color), "o": val(100), "r": 2 if evenodd else 1}


def stroke(color, width):
    return {"ty": "st", "c": val(color), "o": val(100), "w": val(width), "lc": 1, "lj": 1, "ml": 4}


def rect(cx, cy, w, h, r=0):
    return {"ty": "rc", "d": 1, "s": val([w, h]), "p": val([cx, cy]), "r": val(r)}


def ellipse(cx, cy, w, h):
    return {"ty": "el", "d": 1, "s": val([w, h]), "p": val([cx, cy])}


def bezier(segs, tf):
    """A closed cubic contour as Lottie vertices with in/out tangents (relative to each vertex)."""
    v, i, o = [], [], []
    for k, (p0, c1, _, _) in enumerate(segs):
        prev_c2 = segs[k - 1][2]
        x, y = tf(p0)
        ox, oy = tf(c1)
        ix, iy = tf(prev_c2)
        v.append([r2(x), r2(y)])
        o.append([r2(ox - x), r2(oy - y)])
        i.append([r2(ix - x), r2(iy - y)])
    return {"i": i, "o": o, "v": v, "c": True}


def shape(segs, tf):
    return {"ty": "sh", "ks": val(bezier(segs, tf))}


def box_path(x0, y0, x1, y1, r=0):
    """A (rounded) rectangle as a mask path."""
    k = r * 0.5523
    if not r:
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        return {"i": [[0, 0]] * 4, "o": [[0, 0]] * 4, "v": [list(p) for p in pts], "c": True}
    v = [(x0 + r, y0), (x1 - r, y0), (x1, y0 + r), (x1, y1 - r), (x1 - r, y1), (x0 + r, y1), (x0, y1 - r), (x0, y0 + r)]
    i = [(-k, 0), (0, 0), (0, -k), (0, 0), (k, 0), (0, 0), (0, k), (0, 0)]
    o = [(0, 0), (k, 0), (0, 0), (0, k), (0, 0), (-k, 0), (0, 0), (0, -k)]
    return {"i": [list(map(r2, p)) for p in i], "o": [list(map(r2, p)) for p in o],
            "v": [list(map(r2, p)) for p in v], "c": True}


def circle_path(cx, cy, r):
    k = r2(r * 0.5523)
    return {"v": [[cx, cy - r], [cx + r, cy], [cx, cy + r], [cx - r, cy]],
            "i": [[-k, 0], [0, -k], [k, 0], [0, k]], "o": [[k, 0], [0, k], [-k, 0], [0, -k]], "c": True}


def mask(mode, path, name):
    return {"inv": False, "mode": mode, "pt": val(path), "o": val(100), "x": val(0), "nm": name}


def layer(ind, name, shapes, op, masks=None, opacity=100):
    out = {"ddd": 0, "ind": ind, "ty": 4, "nm": name, "sr": 1,
           "ks": {"o": prop(opacity), "r": val(0), "p": val([0, 0, 0]), "a": val([0, 0, 0]), "s": val([100, 100, 100])},
           "ao": 0, "shapes": shapes, "ip": 0, "op": op, "st": 0, "bm": 0}
    if masks:
        out["hasMask"] = True
        out["masksProperties"] = masks
    return out


def comp(name, w, h, op, layers):
    return {"v": "5.12.2", "fr": FR, "ip": 0, "op": op, "w": w, "h": h, "nm": name, "ddd": 0, "assets": [],
            "layers": layers}


def bbox(segs, tf):
    pts = [tf(p) for s in segs for p in s]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


# ---------------------------------------------------------------- the two animations

def eyelids(head, tf):
    """Green lids over the eye holes, drawn closed; the page's CSS keeps them open (class "lid")."""
    out = []
    for eye in head[1:]:
        x0, y0, x1, y1 = bbox(eye, tf)
        cx, cy = r2((x0 + x1) / 2), r2((y0 + y1) / 2)
        g = group("eyelid", [ellipse(cx, cy, r2((x1 - x0) * 1.3), r2((y1 - y0) * 1.3)), fill(GREEN)])
        g["cl"] = "lid"
        out.append(g)
    return out


def hero(head):
    """icon.svg (viewBox 400 -20 1200 1170) with everything moved to a 0,0 origin."""
    op = 150
    tf = lambda p: (25 * p[0] + 300, 25 * p[1] - 90)      # translate(700 -110) scale(25), then -400 +20
    rise = keys((0, [600, 735]), (8, [600, 735], OUT), (62, [600, 385]),
                (80, [600, 385], IN), (92, [600, 720]), (112, [600, 720], OUT), (138, [600, 385]))
    droid = group("droid", eyelids(head, tf) + [
        group("head", [shape(c, tf) for c in head] + [fill(GREEN, evenodd=True)]),
        group("neck", [rect(600, 425, 540, 90), fill(GREEN)]),
    ], a=(600, 385), p=rise)
    press = keys((0, [0, 0]), (88, [0, 0], INOUT), (94, [0, 16]), (104, [0, 16], INOUT), (110, [0, 0]))
    squeeze = keys((0, [100, 100]), (94, [100, 100], INOUT), (100, [92, 92], INOUT), (113, [100, 100]))
    flash = keys((0, 0), (96, 0), (99, 100, OUT), (114, 0))
    return comp("uAndroid Webcam hero", 1200, 1170, op, [
        layer(1, "flash", [group("flash", [rect(1020, 469.5, 124, 63, 31.5), fill(WHITE)])], op, opacity=flash),
        layer(2, "lens ring", [group("ring", [ellipse(600, 757, 400, 400), stroke(BLUE, 100)],
                                     a=(600, 757), p=(600, 757), s=squeeze)], op),
        layer(3, "body", [group("body", [rect(600, 756.5, 1136, 763, 96), fill(BLUE)])], op, masks=[
            mask("a", box_path(0, 0, 1200, 1170), "all"),
            mask("s", box_path(0, 576, 1200, 628), "stripe"),
            mask("s", circle_path(600, 757, 287), "gap around the lens"),
            mask("s", box_path(958, 438, 1082, 501, 31.5), "flash window"),
        ]),
        layer(4, "shutter button", [group("shutter", [rect(217, 360, 80, 50, 9), fill(BLUE)], p=press)], op),
        # the droid lives behind the camera: only what is above the body's top edge shows
        layer(5, "droid", [droid], op, masks=[mask("a", box_path(-200, -400, 1400, 385), "above the camera")]),
    ])


def main():
    svg = open(os.path.join(HERE, "icon.svg"), encoding="utf-8").read()
    d = re.search(r'<path[^>]*\sd="([^"]+)"', svg, re.S).group(1)
    head = contours(d)                      # outline, then the two eyes
    assert len(head) == 3, len(head)
    docs = os.path.join(HERE, "docs")
    nl = chr(10)
    with open(os.path.join(docs, "hero.js"), "w", encoding="utf-8", newline=nl) as f:
        f.write("/* made by make_site.py from icon.svg: the icon animation (Lottie) */" + nl)
        f.write("window.UAW_HERO = " + json.dumps(hero(head), separators=(",", ":")) + ";" + nl)
    with open(os.path.join(docs, "fonts.css"), "w", encoding="utf-8", newline=nl) as f:
        f.write("/* made by make_site.py: the fonts inlined, so they load from file:// too (OFL-1.1, see README) */" + nl)
        for family, name in (("Pixel", "pixel.ttf"), ("Case", "case.ttf")):
            with open(os.path.join(docs, name), "rb") as ttf:
                data = base64.b64encode(ttf.read()).decode()
            f.write(f'@font-face {{ font-family: "{family}"; src: url("data:font/ttf;base64,{data}") format("truetype"); '
                    f"font-display: swap; }}" + nl)
    share_images(docs)
    app_splash()
    sync_version(docs)
    discord_embed(docs)
    for name in ("hero.js", "fonts.css", "og.png", "og.gif", "apple-touch-icon.png", "favicon.ico"):
        print(f"saved docs/{name} ({os.path.getsize(os.path.join(docs, name))} bytes)")


# ---------------------------------------------------------------- link previews, icons, version

CARD_CSS = """
.card { position: absolute; left: 0; top: 0; width: 1200px; height: 630px; overflow: hidden;
        background: linear-gradient(180deg, #bfe3ff, #dcf0ff 62%, #eef8ff);
        font-family: "Segoe UI", system-ui, sans-serif; color: #1b3549; }
.arc { position: absolute; left: -12%; right: -12%; bottom: -1px; height: 120px; background: #fff;
       border-radius: 50% 50% 0 0 / 100% 100% 0 0; }
.pitch { position: absolute; left: 84px; top: 74px; width: 700px; }
.brand { display: flex; align-items: center; gap: 18px; font: 400 40px/1 "Pixel", monospace; color: #0b4a82;
         -webkit-font-smoothing: none; }
.brand img { width: 64px; height: 64px; }
.lead { margin: 52px 0 0; font-weight: 300; font-size: 86px; line-height: 1.02; letter-spacing: -0.02em;
        color: #0b4a82; }
.tag { margin: 30px 0 0; font-size: 30px; color: #52708a; }
.cam { position: absolute; left: 750px; top: 195px; width: 380px; height: 370.5px; }
.cam img { display: block; width: 100%; height: 100%; }
.lid path { transform-box: fill-box; transform-origin: center; transform: scaleY(var(--lid, 0)); }
"""


def card(cam):
    """The 1200 x 630 link-preview card; cam fills the big camera's box."""
    return ('<div class="card"><div class="arc"></div><div class="pitch">'
            '<div class="brand"><img src="../icon.svg" alt="">uANDROID WEBCAM</div>'
            '<p class="lead">Your Android phone, as a webcam.</p>'
            '<p class="tag">Free. Windows + Android, over USB.</p></div>' + cam + "</div>")


def page_style(w, h, extra=""):
    return f"<style>html, body {{ margin: 0; width: {w}px; height: {h}px; overflow: hidden; }}{CARD_CSS}{extra}</style>"


TOUCH = """<style>html, body { margin: 0; width: 180px; height: 180px; overflow: hidden;
background: linear-gradient(180deg, #bfe3ff, #eef8ff); } img { position: absolute; left: 22px; top: 18px;
width: 136px; }</style><img src="../icon.svg" alt="">"""


def shoot(body, w, h, transparent=False):
    """An HTML body (relative to docs/, with fonts.css) drawn by headless Edge or Chrome -> RGB image
    (RGBA on a see-through page when transparent)."""
    from PIL import Image
    from make_icon import browser
    tmp = tempfile.mkdtemp(prefix="uawsite-")
    try:
        docs = os.path.join(HERE, "docs").replace("\\", "/")
        page, png = os.path.join(tmp, "page.html"), os.path.join(tmp, "page.png")
        with open(page, "w", encoding="utf-8") as f:
            f.write(f'<!doctype html><meta charset="utf-8"><base href="file:///{quote(docs, safe="/:")}/">'
                    f'<link rel="stylesheet" href="fonts.css">' + body)
        # no pipes: Edge helpers outlive the launcher and would hold them open forever
        subprocess.run([browser(), "--headless=new", "--disable-gpu", "--no-first-run",
                        f"--user-data-dir={os.path.join(tmp, 'profile')}", "--hide-scrollbars",
                        "--force-device-scale-factor=1", f"--window-size={w},{h}", "--allow-file-access-from-files",
                        "--virtual-time-budget=5000", f"--screenshot={png}", "file:///" + page.replace("\\", "/")]
                       + (["--default-background-color=00000000"] if transparent else []),
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
        size, deadline = -1, time.time() + 120    # the renderer writes the file after the launcher returns
        while time.time() < deadline:
            now = os.path.getsize(png) if os.path.exists(png) else -1
            if now > 0 and now == size:
                break
            size = now
            time.sleep(0.5)
        else:
            raise SystemExit("make_site: the browser did not write the render")
        im = Image.open(png).convert("RGBA" if transparent else "RGB")
        im.load()
        return im.crop((0, 0, w, h))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---- the animated preview (Discord plays it): the card, its big camera running the hero animation

GIF_FPS = 25                    # 40 ms a frame, exact in GIF timing
CAM = (750, 195, 380, 371)      # the big camera's box in the card (.cam): the only part that moves


def easing(x1, y1, x2, y2):
    """A cubic-bezier timing curve (as in CSS and Lottie): progress 0..1 -> eased 0..1."""
    def bez(t, a, b):
        return 3 * a * t * (1 - t) ** 2 + 3 * b * t * t * (1 - t) + t ** 3

    def f(x):
        lo, hi = 0.0, 1.0
        for _ in range(40):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if bez(mid, x1, x2) < x else (lo, mid)
        return bez((lo + hi) / 2, y1, y2)
    return f


def loop_states():
    """The preview loop as (hero frame, eyelids 0 open .. 1 shut) for each GIF frame: a still, the click
    (shutter, the droid ducks, flash), the big slide up, two blinks, the still again. It starts and ends on
    the same still, so the loop has no seam, and its first frame is the whole logo."""
    step = 60 / GIF_FPS                                          # hero frames (60 fps) per GIF frame
    states = [(70, 0)] * 10                                      # still
    states += [(80 + i * step, 0) for i in range(14)]            # 80 -> 111: duck, shutter, flash
    # the big rise (frames 8 -> 62, eased OUT), joined where it passes the ducked height (735 -> 720 of 385)
    out = easing(*OUT)
    lo, hi = 0.0, 1.0
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if out(mid) < 15 / 350 else (lo, mid)
    start = 8 + 54 * lo
    n = round((70 - start) / step)
    states += [(start + (70 - start) * i / n, 0) for i in range(n)]
    blink = easing(0.42, 0, 0.58, 1)                             # the page's blink: 0.3 s, ease-in-out
    shut = [blink(min(t, 0.3 - t) / 0.15) for t in (0.04 * j for j in range(1, 8))]
    states += [(70, 0)] * 4 + [(70, s) for s in shut] + [(70, 0)] * 4 + [(70, s) for s in shut]
    states += [(70, 0)] * 15                                     # still, into the first frame
    return states


def preview_gif(docs):
    """docs/og.gif: every frame drawn from the vector animation at the card's full 1200 x 630."""
    from PIL import Image, ImageChops
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("make_site: the animated preview needs ffmpeg")
    states = loop_states()
    unique = sorted(set((round(f, 3), round(l, 3)) for f, l in states))
    x, y, w, h = CAM
    cols = 8
    rows = -(-len(unique) // cols)
    lottie = '<script src="lottie.min.js"></script><script src="hero.js"></script>'
    play = ("<script>var j = JSON.stringify(window.UAW_HERO);"
            "document.querySelectorAll('.cam[data-f]').forEach(function (b) {"
            "var a = lottie.loadAnimation({container: b, renderer: 'svg', loop: false, autoplay: false,"
            " animationData: JSON.parse(j)}); a.goToAndStop(parseFloat(b.dataset.f), true);"
            " b.style.setProperty('--lid', b.dataset.lid); });</script>")

    def cam(f, lid, at=""):
        return f'<div class="cam" data-f="{f}" data-lid="{lid}"{at}></div>'

    # the card without its big camera, drawn once: its sky (Chrome dithers gradients by screen position)
    # then stays the same in every frame, and only the camera's own pixels change
    still = shoot(page_style(1200, 630) + card(""), 1200, 630)
    poses = "".join(cam(f, lid, f' style="left:{(i % cols) * w}px;top:{(i // cols) * h}px"')
                    for i, (f, lid) in enumerate(unique))
    sheet = shoot(page_style(cols * w, rows * h) + lottie + poses + play, cols * w, rows * h, transparent=True)
    crops = {s: sheet.crop(((i % cols) * w, (i // cols) * h, (i % cols) * w + w, (i // cols) * h + h))
             for i, s in enumerate(unique)}

    def frame(s):
        im = still.convert("RGBA")
        im.alpha_composite(crops[s], (x, y))
        return im.convert("RGB")

    # the layered still matches the card drawn in one go (same camera, same place)
    whole = shoot(page_style(1200, 630) + lottie + card(cam(70, 0)) + play, 1200, 630)
    off = ImageChops.difference(frame((70, 0)), whole).convert("L").point(lambda v: 255 if v > 12 else 0)
    if off.histogram()[255] > 50:
        raise SystemExit(f"make_site: layered preview differs from the card ({off.histogram()[255]} px)")
    tmp = tempfile.mkdtemp(prefix="uawgif-")
    try:
        for i, (f, lid) in enumerate(states):
            frame((round(f, 3), round(lid, 3))).save(os.path.join(tmp, f"{i:04d}.png"))
        graph = ("split[a][b];[a]palettegen=max_colors=256:stats_mode=full[p];"
                 "[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle")
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-framerate", str(GIF_FPS),
                        "-i", os.path.join(tmp, "%04d.png"), "-filter_complex", graph, "-loop", "0",
                        "-gifflags", "+transdiff", os.path.join(docs, "og.gif")], check=True,
                       stdin=subprocess.DEVNULL)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"preview loop: {len(states)} frames, {len(states) / GIF_FPS:.2f} s, {len(unique)} drawn")


SPLASH = (480, 468)             # the boot splash's frame: the camera's own shape (380 x 370.5), a bit larger


def app_splash():
    """splash/: the preview loop's camera alone for the apps' boot splash (the Windows app plays it on a
    see-through window, the phone app over black). One PNG per different pose, 256 colours with their own
    see-through values (the art is flat, so that loses nothing and keeps the lot small), and order.txt:
    the frames a second, then which pose each frame shows. Played once: it ends on the second blink."""
    from PIL import Image
    states = [(round(f, 3), round(lid, 3)) for f, lid in loop_states()[:-10]]
    unique = sorted(set(states))
    w, h = SPLASH
    cols = 8
    rows = -(-len(unique) // cols)
    size = f".cam {{ position: absolute; width: {w}px; height: {h}px; }}"
    lottie = '<script src="lottie.min.js"></script><script src="hero.js"></script>'
    play = ("<script>var j = JSON.stringify(window.UAW_HERO);"
            "document.querySelectorAll('.cam[data-f]').forEach(function (b) {"
            "var a = lottie.loadAnimation({container: b, renderer: 'svg', loop: false, autoplay: false,"
            " animationData: JSON.parse(j)}); a.goToAndStop(parseFloat(b.dataset.f), true);"
            " b.style.setProperty('--lid', b.dataset.lid); });</script>")
    poses = "".join(f'<div class="cam" data-f="{f}" data-lid="{lid}" '
                    f'style="left:{(i % cols) * w}px;top:{(i // cols) * h}px"></div>'
                    for i, (f, lid) in enumerate(unique))
    sheet = shoot(page_style(cols * w, rows * h, size) + lottie + poses + play, cols * w, rows * h, transparent=True)
    out = os.path.join(HERE, "splash")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    total = 0
    for i in range(len(unique)):
        x, y = (i % cols) * w, (i // cols) * h
        pose = sheet.crop((x, y, x + w, y + h)).quantize(256, method=Image.Quantize.FASTOCTREE)
        path = os.path.join(out, f"{i:02d}.png")
        pose.save(path, optimize=True)
        total += os.path.getsize(path)
    with open(os.path.join(out, "order.txt"), "w", encoding="ascii", newline=chr(10)) as f:
        f.write(" ".join(str(n) for n in [GIF_FPS] + [unique.index(s) for s in states]) + chr(10))
    print(f"boot splash: {len(states)} frames, {len(states) / GIF_FPS:.2f} s, {len(unique)} poses, {total // 1024} KB")


def share_images(docs):
    from PIL import Image
    shoot(page_style(1200, 630) + card('<div class="cam"><img src="../icon.svg" alt=""></div>'),
          1200, 630).save(os.path.join(docs, "og.png"), optimize=True)
    preview_gif(docs)
    shoot(TOUCH, 180, 180).save(os.path.join(docs, "apple-touch-icon.png"), optimize=True)
    # the app's icon, its pixel-snapped small sizes only (make_icon.py)
    ico = Image.open(os.path.join(HERE, "android-webcam.ico"))
    frames = [ico.ico.getimage((n, n)).convert("RGBA") for n in (16, 32, 48)]
    frames[-1].save(os.path.join(docs, "favicon.ico"), format="ICO", sizes=[im.size for im in frames],
                    append_images=frames[:-1])


def app_version(name="VERSION"):
    with open(os.path.join(HERE, "android_webcam.py"), encoding="utf-8") as f:
        return re.search(rf'^{name} = "([\d.]+)"', f.read(), re.M).group(1)


def version_words(sep):
    """What the page and the Discord card say about the versions: one for everything, or the
    phone app's own when a release left it as it was. sep follows "Version X"."""
    version, phone = app_version(), app_version("PHONE_VERSION")
    if phone == version:
        return f"Version {version}{sep}the same in the Windows app, the phone app and the setup."
    return f"Version {version}{sep}the Windows app and the setup. Phone app {phone}."


# Discord's bullets are the page's "What it is" facts, word for word, minus these (the user's pick)
EMBED_SKIP = ("Follow", "Shade")


def page_facts(page):
    """The page's facts as "**Title.** Blurb." lines, in page order."""
    from html import unescape
    facts = re.search(r'<dl class="facts">(.*?)</dl>', page, re.S).group(1)
    return [f"**{unescape(t)}.** {unescape(d)}" for t, d in re.findall(r"<dt>(.*?)</dt><dd>(.*?)</dd>", facts)
            if unescape(t) not in EMBED_SKIP]


def discord_embed(docs):
    """Discord's Component Embed, inline in index.html: Discord reads it when the link is posted (the
    Open Graph tags stay the fallback). The address and the GIF come from the page's own og: tags."""
    path = os.path.join(docs, "index.html")
    with open(path, encoding="utf-8", newline="") as f:
        page = f.read()
    site = re.search(r'<meta property="og:url" content="([^"]+)">', page).group(1)
    gif = re.search(r'<meta property="og:image" content="([^"]+)">', page).group(1)
    alt = re.search(r'<meta property="og:image:alt" content="([^"]+)">', page).group(1)
    button = lambda label, url: {"type": 2, "style": 5, "label": label, "url": url}
    # plain markdown only: "# " headers and "- " bullets (Discord shows "-# " small text literally here);
    # the GIF is the one picture, the footer line sits right under the buttons
    payload = {"component": {"type": 17, "accent_color": 0x44AAFF, "components": [
        {"type": 10, "content": f"# [uAndroid Webcam]({site})"},
        {"type": 10, "content": "Your Android phone as a webcam on Windows, over USB. Tap-in."},
        {"type": 12, "items": [{"media": {"url": gif}, "description": alt.split(": ", 1)[-1]}]},
        {"type": 10, "content": "# What it is"},
        {"type": 10, "content": "\n".join("- " + line for line in page_facts(page))},
        {"type": 1, "components": [
            button("Download for Windows", site + "download/uAndroid-Webcam-Setup.exe"),
            button("Phone app", site + "download/android-webcam.apk"),
            button("Website", site),
            button("Source", "https://gitlab.com/akilluminati247/uandroid-webcam"),
            button("Links", "https://links.akilluminati47.pages.dev")]},
        {"type": 10, "content": version_words(": ")},
    ]}}
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    if len(text.encode("utf-8")) > 3000:
        raise SystemExit(f"make_site: the Discord embed is {len(text.encode())} bytes; Discord's limit is 3000")
    new, n = re.subn(r'(<script id="discord:component-embed" type="application/json">).*?(</script>)',
                     lambda m: m.group(1) + text + m.group(2), page, flags=re.S)
    if n != 1:
        raise SystemExit("make_site: the Discord embed's script tag is missing from docs/index.html")
    if new != page:
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(new)
    print(f"Discord embed: {len(text.encode('utf-8'))} bytes")


def sync_version(docs):
    """The page says the version of the app and the setup (and the phone app's, see version_words)."""
    version = app_version()
    for name, pattern, value in (("index.html", r'("softwareVersion": ")[\d.]+(")', version),
                                 ("index.html", r'(<p class="ver">)Version [^<]*(</p>)', version_words(": ")),
                                 ("demo.js", r"(This installs version )[\d.]+(\.)", version),
                                 ("demo.js", r"(uAndroid Webcam )[\d.]+( is installed)", version)):
        path = os.path.join(docs, name)
        with open(path, encoding="utf-8", newline="") as f:
            text = f.read()
        new, n = re.subn(pattern, lambda m: m.group(1) + value + m.group(2), text)
        if n != 1:
            raise SystemExit(f"make_site: version spot not found in docs/{name}: {pattern}")
        if new != text:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(new)


if __name__ == "__main__":
    import sys
    app_splash() if sys.argv[1:] == ["splash"] else main()
