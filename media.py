"""media.py - pictures for uAndroid Webcam, done by FFmpeg (PyAV) and Pillow.

Every source hands out av.VideoFrame pictures in its own pixel format: the phone link
(H.264 decoded to yuv420p) and webcams (DirectShow, often MJPEG). A Renderer turns one
into what a consumer needs - the preview, a camera output - in one FFmpeg filter graph:
turn upright, mirror, crop the canvas window, scale, convert. That runs in C with SIMD
(about 1 ms for 1080p), so there is no OpenCV or numpy in the app.

Webcams are listed by name through FFmpeg's DirectShow device list; uAndroid Camera
itself is left out (picking it would feed the app its own picture).
"""
import fractions
import gc
import re
import threading
import time

import av
import av.filter
import av.logging
from PIL import Image, ImageDraw, ImageFont

TIME_BASE = fractions.Fraction(1, 1000)
OWN_CAMERA = "uAndroid Camera"


# ---------------------------------------------------------------- views and rendering

def window(src_w, src_h, canvas_w, canvas_h, zoom):
    """Size of the canvas window inside an upright src_w x src_h picture: the canvas' shape,
    as large as fits at 1x (a phone held upright gives a landscape window to pan), / zoom."""
    a = canvas_w / canvas_h
    bw, bh = (src_h * a, src_h) if src_w / src_h > a else (src_w, src_w / a)
    return bw / zoom, bh / zoom


def crop_box(src_w, src_h, canvas_w, canvas_h, zoom, pan_x, pan_y, aspect=None, keep=0.5):
    """The canvas window (x, y, w, h) in the upright source, moved by the pan (source pixels).
    aspect: crop it further to that shape, for an app that asked for another shape (a 4:3
    canvas read at 16:9). The sides come off evenly; top and bottom as kept() says."""
    fw, fh = window(src_w, src_h, canvas_w, canvas_h, zoom)
    cw, ch = max(2, min(src_w, round(fw))), max(2, min(src_h, round(fh)))
    x = max(0, min(src_w - cw, src_w / 2 - pan_x - cw / 2))
    y = max(0, min(src_h - ch, src_h / 2 - pan_y - ch / 2))
    if aspect:
        if cw / ch > aspect:
            nw = max(2, round(ch * aspect))
            x, cw = x + (cw - nw) / 2, nw
        else:
            nh = max(2, round(cw / aspect))
            y, ch = y + (ch - nh) * keep, nh
    return int(x) & ~1, int(y) & ~1, cw & ~1, ch & ~1


def kept(canvas_w, canvas_h, aspect, keep=0.5):
    """The part of the canvas an app of another shape gets, as fractions (x0, y0, x1, y1).
    keep places a shorter crop: 1 keeps the bottom (the lower crop), 0.5 the middle, 0 the top."""
    a = canvas_w / canvas_h
    if a > aspect:
        k = aspect / a
        return (1 - k) / 2, 0.0, (1 + k) / 2, 1.0
    k = a / aspect
    return 0.0, (1 - k) * keep, 1.0, (1 - k) * keep + k


def upright(w, h, rot):
    return (h, w) if rot % 180 == 90 else (w, h)


_stale, _collected = False, 0.0


def _free_replaced():
    """A replaced filter graph is a reference cycle (graph <-> filters), so it keeps its ~30
    threads and last pictures until Python's cycle collector runs - rarely, in this app:
    dragging the view once grew it to 15 GB. So collect right after a rebuild, at most 4 times
    a second (about 10 ms each, mostly ending those threads)."""
    global _stale, _collected
    if _stale and time.monotonic() - _collected >= 0.25:
        _stale = False
        gc.collect()
        _collected = time.monotonic()


class Renderer:
    """Source picture -> size and pixel format, through a filter graph that is rebuilt only
    when the source, turn, mirror or output size changes. A new crop (dragging, zooming,
    FOLLOW moving the view on every frame) is a command to the running graph: a move costs
    nothing, a new crop size re-sets the scaler (~2 ms). One per consumer thread."""

    def __init__(self, pix_fmt):
        self.pix_fmt = pix_fmt
        self._key = None
        self._graph = None
        self._crop = None
        self._box = None

    def render(self, frame, rot, mirror, box, size):
        """box: crop (x, y, w, h) in the upright, mirrored source. Returns an av.VideoFrame."""
        key = (frame.width, frame.height, frame.format.name, rot, mirror, size)
        global _stale
        if key != self._key:
            self._key = self._graph = self._crop = None
            self._graph, self._crop = self._build(frame, rot, mirror, box, size)
            self._box = box
            self._key = key
            _stale = True
        elif box != self._box:
            x, y, w, h = box
            if (w, h) != self._box[2:]:
                self._crop.process_command("w", str(w))
                self._crop.process_command("h", str(h))
            self._crop.process_command("x", str(x))
            self._crop.process_command("y", str(y))
            self._box = box
        _free_replaced()
        self._graph.push(frame)
        return self._graph.pull()

    def _build(self, frame, rot, mirror, box, size):
        g = av.filter.Graph()
        node = g.add_buffer(width=frame.width, height=frame.height, format=frame.format.name,
                            time_base=TIME_BASE)
        chain = []
        if rot == 90:
            chain.append(("transpose", "clock"))
        elif rot == 180:
            chain += [("hflip", ""), ("vflip", "")]
        elif rot == 270:
            chain.append(("transpose", "cclock"))
        if mirror:
            chain.append(("hflip", ""))
        x, y, w, h = box
        chain.append(("crop", f"w={w}:h={h}:x={x}:y={y}"))      # always there: later crops are commands
        # NV12 leaves here as BT.601, video range, whatever the source says about itself: the same
        # colours every app got from 1.2 (which made its NV12 from BGRA that way)
        colour = ":out_color_matrix=bt601:out_range=tv" if self.pix_fmt == "nv12" else ""
        # 4 threads: as quick as FFmpeg's own pick (one per CPU thread), but a new crop size
        # re-sets the scaler in ~2 ms instead of ~7
        chain.append(("scale", f"{size[0]}:{size[1]}:flags=bilinear:threads=4{colour}"))
        chain.append(("format", self.pix_fmt))
        crop = None
        for name, arg in chain:
            nxt = g.add(name, arg) if arg else g.add(name)
            if name == "crop":
                crop = nxt
            node.link_to(nxt)
            node = nxt
        sink = g.add("buffersink")
        node.link_to(sink)
        g.configure()
        return g, crop


ROW_BYTES = {"bgra": 4, "bgr24": 3, "nv12": 1, "gray": 1}   # bytes per pixel in a row of each plane


def planes(frame):
    """The picture's planes with no row padding (what the camera outputs take): one for BGRA
    and BGR, two for NV12 (Y, then UV at half height). No copy unless FFmpeg padded the rows."""
    out = []
    for i, plane in enumerate(frame.planes):
        row = frame.width * ROW_BYTES[frame.format.name]
        rows = frame.height if i == 0 else frame.height // 2
        mv, ls = memoryview(plane), plane.line_size
        out.append(mv[:row * rows] if ls == row else b"".join(mv[y * ls:y * ls + row] for y in range(rows)))
    return out


def still(img, pix_fmt):
    """A Pillow RGB image (the splash, black) as planes for a camera output. Made once per
    picture and kept by the caller, so the slow way to NV12 does not matter."""
    if pix_fmt == "nv12":
        return [bytes(p) for p in planes(av.VideoFrame.from_image(img).reformat(format="nv12"))]
    return [img.tobytes("raw", "BGRX" if pix_fmt == "bgra" else "BGR")]


def to_image(frame):
    """An rgb24 av.VideoFrame as a Pillow image (a copy)."""
    plane = frame.planes[0]
    return Image.frombuffer("RGB", (frame.width, frame.height), memoryview(plane), "raw", "RGB",
                            plane.line_size, 1)


# ---------------------------------------------------------------- splash

class Splash:
    """The picture shown instead of a frozen one while a source reconnects: the name and
    why, in the pixel font, on black. Cached per size and text."""

    def __init__(self, font_path):
        self.font_path = font_path
        self._cache = {}

    def image(self, size, line):
        key = (size, line)
        img = self._cache.get(key)
        if img is None:
            if len(self._cache) > 8:
                self._cache.clear()
            img = self._cache[key] = self._draw(size, line)
        return img

    def _font(self, px):
        try:
            return ImageFont.truetype(self.font_path, px)
        except Exception:
            return ImageFont.load_default()

    def _draw(self, size, line):
        w, h = size
        img = Image.new("RGB", (w, h), (0, 0, 0))
        d = ImageDraw.Draw(img)
        title = "uANDROID WEBCAM"
        # whole multiples of the font's 8 px grid stay crisp
        big = max(8, int(w * 0.5 / max(1, len(title)) / 8) * 8)
        small = max(8, big // 16 * 8 if big >= 32 else 8)
        f1, f2 = self._font(big), self._font(small)
        tw = d.textlength(title, font=f1)
        d.text(((w - tw) / 2, h / 2 - big), title, font=f1, fill=(232, 232, 232))
        lw = d.textlength(line, font=f2)
        d.text(((w - lw) / 2, h / 2 + small), line, font=f2, fill=(138, 138, 138))
        return img


# ---------------------------------------------------------------- webcams (DirectShow)

def _dshow_log(target, options):
    """FFmpeg prints DirectShow device and mode lists to its log; collect that text."""
    level = av.logging.get_level()
    av.logging.set_level(av.logging.INFO)
    try:
        with av.logging.Capture(True) as logs:
            try:
                av.open(target, format="dshow", options=options).close()
            except Exception:
                pass
    finally:
        av.logging.set_level(level)
    return "".join(str(m[2]) for m in logs)


def list_webcams():
    """[(name, open_id)] of the video devices, uAndroid Camera itself left out. open_id is
    DirectShow's unique device path, so two cameras with one name both work."""
    text = _dshow_log("dummy", {"list_devices": "true"})
    found = re.findall(r'"([^"]+)" \(video\)\s*Alternative name "([^"]+)"', text)
    return [(name, alt) for name, alt in found if not name.startswith(OWN_CAMERA)]


def webcam_modes(open_id):
    """[(w, h, max fps)] the camera offers, largest first."""
    text = _dshow_log(f"video={open_id}", {"list_options": "true"})
    modes = {}
    for w, h, fps in re.findall(r"max s=(\d+)x(\d+) fps=([\d.]+)", text):
        key = (int(w), int(h))
        modes[key] = max(modes.get(key, 0), int(round(float(fps))))
    return sorted(((w, h, f) for (w, h), f in modes.items()), key=lambda m: -m[0] * m[1])


class Webcam:
    """A DirectShow camera, read on its own thread; read() hands out the newest picture, so a
    slow consumer skips pictures instead of falling behind. Same read()/close() as PhoneLink."""

    def __init__(self, open_id, w, h, fps):
        self.error = None
        self.alive = True
        self._frame = None
        self._seq = self._read = 0
        self._cond = threading.Condition()
        self._fps, self._count, self._t0 = 0.0, 0, time.time()
        attempts = [{"video_size": f"{w}x{h}", "framerate": str(fps)}, {"video_size": f"{w}x{h}"}, {}]
        last = None
        for opts in attempts:
            try:
                self._box = av.open(f"video={open_id}", format="dshow",
                                    options=dict(opts, rtbufsize="64M"))
                break
            except av.error.FFmpegError as e:
                last = e
        else:
            raise OSError(f"camera did not open ({last})")
        self._thread = threading.Thread(target=self._reader, daemon=True)
        self._thread.start()

    @property
    def fps(self):
        return self._fps

    def _reader(self):
        try:
            stream = self._box.streams.video[0]
            for packet in self._box.demux(stream):
                if not self.alive:
                    break
                for frame in packet.decode():
                    with self._cond:
                        self._frame = frame
                        self._seq += 1
                        self._cond.notify_all()
                    self._count += 1
                now = time.time()
                if now - self._t0 >= 1.0:
                    self._fps, self._count, self._t0 = self._count / (now - self._t0), 0, now
        except Exception as e:
            if self.alive:
                self.error = str(e) or type(e).__name__
        finally:
            self.alive = False
            with self._cond:
                self._cond.notify_all()
            try:
                self._box.close()
            except Exception:
                pass

    def read(self, timeout=0.5):
        """(True, newest av.VideoFrame, rotation) or (False, None, 0) when none came in time."""
        with self._cond:
            if self._seq == self._read and self.alive:
                self._cond.wait(timeout)
            if self._seq == self._read or self._frame is None:
                return False, None, 0
            self._read = self._seq
            return True, self._frame, 0

    def close(self):
        self.alive = False
        self._thread.join(timeout=2.0)

    release = close
