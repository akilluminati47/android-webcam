"""Draws android-webcam.ico (the Android Webcam icon): two pixel-art cameras stacked diagonally, one behind the other.
Blue (the repo link's blue) at the back, green (the indicator light's green) in front.
Drawn on a 32px grid and scaled by whole pixels, so it stays crisp.

    python make_icon.py                  -> android-webcam.ico (16, 32, 48, 256)
    python make_icon.py --preview x.png  -> also a 256px preview
"""
import os
import sys

from PIL import Image, ImageDraw

SIZE = 32
OUTLINE = (10, 12, 18, 255)
WHITE = (245, 250, 255, 255)
BLUE = ((14, 62, 128, 255), (68, 170, 255, 255), (170, 215, 255, 255))      # #44aaff
GREEN = ((24, 92, 36, 255), (127, 255, 127, 255), (205, 255, 205, 255))     # #7fff7f


def camera(d, x0, y0, w, h, colours):
    dark, mid, light = colours
    # viewfinder bump first, so the body's outline closes over its foot
    d.rectangle([x0 + 3, y0 - 3, x0 + 8, y0], fill=dark, outline=OUTLINE)
    d.rectangle([x0, y0, x0 + w - 1, y0 + h - 1], fill=mid, outline=OUTLINE)
    d.line([(x0 + 1, y0 + 1), (x0 + w - 2, y0 + 1)], fill=light)          # top light
    d.line([(x0 + 1, y0 + h - 2), (x0 + w - 2, y0 + h - 2)], fill=dark)   # bottom shade
    d.rectangle([x0 + w - 4, y0 + 3, x0 + w - 3, y0 + 4], fill=light)     # status light
    cx, cy, r = x0 + w // 2 + 1, y0 + h // 2, 4
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=dark, outline=OUTLINE)
    d.ellipse([cx - r + 2, cy - r + 2, cx + r - 2, cy + r - 2], fill=light)
    d.point((cx - 1, cy - 1), fill=WHITE)


def draw():
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    camera(d, 12, 6, 18, 13, BLUE)      # behind, up and to the right
    camera(d, 2, 15, 18, 13, GREEN)     # in front, down and to the left
    return img


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    img = draw()
    big = img.resize((256, 256), Image.NEAREST)
    path = os.path.join(here, "android-webcam.ico")
    big.save(path, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
    print("saved", path)
    if "--preview" in sys.argv:
        out = sys.argv[sys.argv.index("--preview") + 1]
        bg = Image.new("RGBA", big.size, (40, 40, 40, 255))
        bg.alpha_composite(big)
        bg.save(out)
        print("preview", out)


if __name__ == "__main__":
    main()
