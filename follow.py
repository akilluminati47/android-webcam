"""follow.py - FOLLOW for uAndroid Webcam: the view keeps the people in frame (like Center Stage).

Faces come from Windows' own face detector (Windows.Media.FaceAnalysis, called through ctypes,
so no packages), run a few times a second on a small grey copy of the picture. That works the
same for the phone at any frame rate and for webcams. Follow turns the faces into a target
window and eases the pan and zoom toward it on every frame.
"""
import ctypes
import math
import threading
import time
import uuid
from ctypes import POINTER, WINFUNCTYPE, byref, c_double, c_int32, c_ubyte, c_uint16, c_uint32, c_void_p

HRESULT = ctypes.HRESULT


# ---------------------------------------------------------------- WinRT through ctypes

class GUID(ctypes.Structure):
    _fields_ = [("a", c_uint32), ("b", c_uint16), ("c", c_uint16), ("d", c_ubyte * 8)]

    def __init__(self, text):
        super().__init__()
        ctypes.memmove(byref(self), uuid.UUID(text).bytes_le, 16)


class BitmapBounds(ctypes.Structure):
    _fields_ = [("x", c_uint32), ("y", c_uint32), ("w", c_uint32), ("h", c_uint32)]


class BitmapSize(ctypes.Structure):
    _fields_ = [("w", c_uint32), ("h", c_uint32)]


class PlaneDescription(ctypes.Structure):
    _fields_ = [("start", c_int32), ("w", c_int32), ("h", c_int32), ("stride", c_int32)]


IID_IFaceDetectorStatics = GUID("BC042D67-9047-33F6-881B-6746C1B218B8")
IID_ISoftwareBitmapFactory = GUID("C99FEB69-2D62-4D47-A6B3-4FDB6A07FDF8")
IID_IMemoryBuffer = GUID("FBC4DD2A-245B-11E4-AF98-689423260CF8")
IID_IMemoryBufferByteAccess = GUID("5b0d3235-4dba-4d44-865e-8f1d0e4fd04d")
IID_IClosable = GUID("30D5A829-7FA4-4026-83BB-D75BAE4EA99E")
IID_IAsyncInfo = GUID("00000036-0000-0000-C000-000000000046")
GRAY8 = 62                  # BitmapPixelFormat.Gray8
WRITE = 2                   # BitmapBufferAccessMode.Write
STARTED, COMPLETED = 0, 1   # AsyncStatus


def _call(obj, slot, *args, types=()):
    """Method `slot` of a COM / WinRT interface pointer (0-2 IUnknown, 3-5 IInspectable)."""
    vtbl = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
    return WINFUNCTYPE(HRESULT, c_void_p, *types)(vtbl[slot])(obj, *args)


def _out(obj, slot, *args, types=(), kind=c_void_p):
    """Call a method whose last parameter is its result; returns the result."""
    v = kind()
    _call(obj, slot, *args, byref(v), types=types + (POINTER(kind),))
    return v.value if kind in (c_void_p, c_int32, c_uint32, c_ubyte, c_double) else v


def _release(obj):
    if obj:
        _call(obj, 2)


def _qi(obj, iid):
    p = c_void_p()
    _call(obj, 0, byref(iid), byref(p), types=(POINTER(GUID), POINTER(c_void_p)))
    return p.value


def _close(obj):
    """IClosable.Close, then let go."""
    if not obj:
        return
    c = _qi(obj, IID_IClosable)
    try:
        _call(c, 6)
    finally:
        _release(c)
        _release(obj)


def _factory(name, iid):
    combase = ctypes.windll.combase
    h = c_void_p()
    combase.WindowsCreateString(ctypes.c_wchar_p(name), len(name), byref(h))
    try:
        f = c_void_p()
        hr = combase.RoGetActivationFactory(h, byref(iid), byref(f))
        if hr < 0:
            raise OSError(hr & 0xFFFFFFFF, f"no {name}")
        return f.value
    finally:
        combase.WindowsDeleteString(h)


def _wait(op, timeout=2.0):
    """Waits for an IAsyncOperation<T> and returns T (an interface pointer)."""
    info = _qi(op, IID_IAsyncInfo)
    try:
        end = time.monotonic() + timeout
        while True:
            status = _out(info, 7, kind=c_int32)
            if status != STARTED:
                break
            if time.monotonic() > end:
                _call(info, 9)          # Cancel
                raise TimeoutError("face detector timed out")
            time.sleep(0.001)
        if status != COMPLETED:
            raise OSError(_out(info, 8, kind=c_int32) & 0xFFFFFFFF, "face detector failed")
        return _out(op, 8)              # GetResults
    finally:
        _call(info, 10)                 # Close
        _release(info)
        _release(op)


class FaceFinder:
    """Windows' face detector on grey pictures. One thread only (it joins the thread to the
    Windows Runtime); unavailable on Windows editions without it (`ok` stays False)."""

    def __init__(self, min_face=24):
        self.ok = False
        self._det = self._bmp = self._bmp_factory = None
        self._size = None
        ctypes.windll.combase.RoInitialize(1)       # multithreaded; S_FALSE if it already was
        statics = _factory("Windows.Media.FaceAnalysis.FaceDetector", IID_IFaceDetectorStatics)
        try:
            if not _out(statics, 9, kind=c_ubyte):  # IsSupported
                return
            self._det = _wait(_out(statics, 6))     # CreateAsync
        finally:
            _release(statics)
        _call(self._det, 9, BitmapSize(min_face, min_face), types=(BitmapSize,))    # MinDetectableFaceSize
        self._bmp_factory = _factory("Windows.Graphics.Imaging.SoftwareBitmap", IID_ISoftwareBitmapFactory)
        self.ok = True

    def find(self, gray, w, h):
        """gray: w*h bytes, one per pixel. Returns the faces as (x, y, w, h) in its pixels."""
        if (w, h) != self._size:
            _close(self._bmp)
            self._bmp = _out(self._bmp_factory, 6, GRAY8, w, h, types=(c_int32, c_int32, c_int32))
            self._size = (w, h)
        self._fill(gray, w, h)
        faces = _wait(_out(self._det, 6, self._bmp, types=(c_void_p,)))      # DetectFacesAsync
        try:
            out = []
            for i in range(_out(faces, 7, kind=c_uint32)):                  # IVector.Size
                face = _out(faces, 6, i, types=(c_uint32,))                  # IVector.GetAt
                try:
                    b = _out(face, 6, kind=BitmapBounds)                     # FaceBox
                    out.append((b.x, b.y, b.w, b.h))
                finally:
                    _release(face)
            return out
        finally:
            _release(faces)

    def _fill(self, gray, w, h):
        buf = _out(self._bmp, 15, WRITE, types=(c_int32,))                  # LockBuffer
        ref = mem = access = None
        try:
            plane = _out(buf, 7, 0, types=(c_int32,), kind=PlaneDescription)
            mem = _qi(buf, IID_IMemoryBuffer)
            ref = _out(mem, 6)                                              # CreateReference
            access = _qi(ref, IID_IMemoryBufferByteAccess)
            data, cap = POINTER(c_ubyte)(), c_uint32()
            _call(access, 3, byref(data), byref(cap), types=(POINTER(POINTER(c_ubyte)), POINTER(c_uint32)))
            base = ctypes.addressof(data.contents) + plane.start
            if plane.stride == w:
                ctypes.memmove(base, gray, w * h)
            else:
                src = memoryview(gray)
                for y in range(h):
                    ctypes.memmove(base + y * plane.stride, bytes(src[y * w:(y + 1) * w]), w)
        finally:
            _release(access)
            _close(ref)
            _release(mem)
            _close(buf)

    def close(self):
        _close(self._bmp)
        _release(self._bmp_factory)
        _release(self._det)
        self._bmp = self._bmp_factory = self._det = None
        self.ok = False


# ---------------------------------------------------------------- following

DETECT_EVERY = 0.15     # s between face checks (about 7 a second, ~10 ms each)
DETECT_SIDE = 640       # the grey copy's long side; faces down to MIN_FACE px of it are found
MIN_FACE = 20
MAX_ZOOM = 2.5          # no closer than this, so the picture stays sharp
FACE_TO_FRAME = 3.4     # one person: the window is this many face heights tall (head and shoulders)
EYE_LINE = 0.36         # the faces sit this far down the window
KEEP = 3.0              # s a face stays in the framing after it was last seen (a turned head)
MOVE_X, MOVE_Y, MOVE_Z = 0.07, 0.06, 1.12   # a new framing only once it is this far from the old one
PAN_TIME, ZOOM_TIME, WIDE_TIME = 0.5, 0.8, 1.2      # how long the moves take, roughly
_ONE_RUN = threading.Lock()     # one face-check thread at a time (a quick off-on waits for the last)


def _damp(cur, target, vel, smooth, dt):
    """Critically damped easing (eases in and out, never overshoots). Returns value, velocity."""
    omega = 2.0 / smooth
    x = omega * dt
    k = 1.0 / (1.0 + x + 0.48 * x * x + 0.235 * x * x * x)
    change = cur - target
    temp = (vel + omega * change) * dt
    return target + (change + temp) * k, (vel - omega * temp) * k


def _window(sw, sh, cw, ch, zoom):
    a = cw / ch
    bw, bh = (sh * a, sh) if sw / sh > a else (sw, sw / a)
    return bw / zoom, bh / zoom


class _Track:
    __slots__ = ("box", "hits", "seen")

    def __init__(self, box, now):
        self.box, self.hits, self.seen = box, 1, now


class Follow:
    """Keeps the people in frame. All in fractions of the upright, unmirrored source picture.

    grab() -> (av.VideoFrame, rot) or None: the newest source picture (any thread).
    canvas: (w, h) of what the cameras get; set by the app.
    view() -> (zoom, cx, cy): where the window is right now; any thread, called every frame.
    """

    def __init__(self, grab, render_gray):
        self._grab = grab
        self._render_gray = render_gray     # (frame, rot, w, h) -> w*h grey bytes, upright
        self.canvas = (1920, 1080)
        self.src = (1920, 1080)
        self.error = None
        self.faces = 0                      # people in the framing now
        self._lock = threading.Lock()
        self._run_id = 0                    # the face-check thread that should be running (0: none)
        self._tracks = []
        self._target = (1.0, 0.5, 0.5)
        self._state = [0.0, 0.5, 0.5]       # log zoom, cx, cy
        self._vel = [0.0, 0.0, 0.0]
        self._t = None
        self._wide = False
        self._since = 0.0                   # when the face checks began

    def start(self, zoom, cx, cy):
        """Begin from the view as it is (so nothing jumps)."""
        with self._lock:
            self._state = [math.log(max(1.0, zoom)), cx, cy]
            self._vel = [0.0, 0.0, 0.0]
            self._target = (max(1.0, zoom), cx, cy)
            self._wide = False
            self._t = None
        self.error = None
        self.faces = 0
        self._run_id += 1
        threading.Thread(target=self._run, args=(self._run_id,), daemon=True, name="follow").start()

    def stop(self):
        """Returns at once; the face checks end within one round."""
        self._run_id += 1

    def view(self, now=None):
        now = time.monotonic() if now is None else now
        with self._lock:
            if self._t is not None:
                dt = min(0.25, max(0.0, now - self._t))
                tz, tx, ty = self._target
                zt = WIDE_TIME if self._wide else ZOOM_TIME
                pt = WIDE_TIME if self._wide else PAN_TIME
                s, v = self._state, self._vel
                for i, (target, smooth) in enumerate(((math.log(tz), zt), (tx, pt), (ty, pt))):
                    s[i], v[i] = _damp(s[i], target, v[i], smooth, dt)
                    if abs(s[i] - target) < 0.001 and abs(v[i]) < 0.01:
                        s[i], v[i] = target, 0.0    # at rest (no creeping a pixel now and then)
            self._t = now
            lz, cx, cy = self._state
        return math.exp(lz), cx, cy

    # -------------------------------------------------- the face checks (own thread)

    def _run(self, run_id):
        """One thread at a time does the face checks: a newer start or a stop ends this one
        (it joins the Windows Runtime and owns the face detector and the grey renderer)."""
        with _ONE_RUN:
            if run_id != self._run_id:
                return
            try:
                ctypes.windll.kernel32.SetThreadPriority(ctypes.windll.kernel32.GetCurrentThread(), -1)
            except Exception:
                pass
            finder = None
            try:
                finder = FaceFinder(MIN_FACE)
                if not finder.ok:
                    self.error = "this Windows has no face detection"
                    return
                self._tracks = []
                self._since = time.monotonic()
                while run_id == self._run_id:
                    t0 = time.monotonic()
                    src = self._grab()
                    if src is not None:
                        frame, rot = src
                        sw, sh = (frame.height, frame.width) if rot % 180 == 90 else (frame.width, frame.height)
                        k = DETECT_SIDE / max(sw, sh)
                        gw, gh = max(2, round(sw * k)) & ~1, max(2, round(sh * k)) & ~1
                        found = finder.find(self._render_gray(frame, rot, gw, gh), gw, gh)
                        if run_id != self._run_id:
                            break
                        self.src = (sw, sh)
                        self._update([(x / gw, y / gh, w / gw, h / gh) for x, y, w, h in found], time.monotonic())
                    time.sleep(max(0.01, DETECT_EVERY - (time.monotonic() - t0)))
            except Exception as e:
                if run_id == self._run_id:
                    self.error = f"face detection failed: {e}"
            finally:
                if finder is not None:
                    finder.close()
                try:
                    ctypes.windll.combase.RoUninitialize()
                except Exception:
                    pass

    def _update(self, faces, now):
        """Match the faces to the people already followed, then set the framing they need."""
        tracks = self._tracks
        for box in faces:
            bx, by = box[0] + box[2] / 2, box[1] + box[3] / 2
            best, dist = None, None
            for t in tracks:
                tx, ty = t.box[0] + t.box[2] / 2, t.box[1] + t.box[3] / 2
                d = math.hypot(bx - tx, by - ty)
                if d < max(t.box[2], box[2]) * 1.5 and (dist is None or d < dist):
                    best, dist = t, d
            if best is None:
                tracks.append(_Track(box, now))
            elif best.seen != now:
                best.box = tuple(a * 0.5 + b * 0.5 for a, b in zip(best.box, box))     # steadier boxes
                best.hits += 1
                best.seen = now
        # a face counts once seen twice (a one-off is likely a pattern on the wall)
        self._tracks = [t for t in tracks if now - t.seen < KEEP and (t.hits >= 2 or now - t.seen < 0.5)]
        people = [t.box for t in self._tracks if t.hits >= 2]
        self.faces = len(people)
        if not people and now - self._since < KEEP:
            return          # just switched on: the view waits for faces before it goes wide
        target = self._framing(people)
        with self._lock:
            self._wide = not people
            z0, x0, y0 = self._target
            wz = _window(*self.src, *self.canvas, target[0])
            if (abs(target[1] - x0) * self.src[0] > MOVE_X * wz[0] or abs(target[2] - y0) * self.src[1] > MOVE_Y * wz[1]
                    or max(target[0], z0) / min(target[0], z0) > MOVE_Z or (not people and target != self._target)):
                self._target = target
            else:   # small moves keep the zoom, but the pan limits of a new zoom still apply
                self._target = (z0,) + self._clamp(z0, x0, y0)

    def _framing(self, people):
        """(zoom, cx, cy) that shows these faces (fractions of the source), or the whole picture."""
        if not people:
            return (1.0, 0.5, 0.5)
        sw, sh = self.src
        cw, ch = self.canvas
        x0 = min(b[0] for b in people) * sw
        y0 = min(b[1] for b in people) * sh
        x1 = max(b[0] + b[2] for b in people) * sw
        y1 = max(b[1] + b[3] for b in people) * sh
        fw = max(b[2] for b in people) * sw
        fh = max(b[3] for b in people) * sh
        need_h = max(FACE_TO_FRAME * fh, (y1 - y0) + 2.4 * fh)
        need_w = (x1 - x0) + 2.6 * fw
        w1, h1 = _window(sw, sh, cw, ch, 1.0)
        zoom = max(1.0, min(MAX_ZOOM, w1 / need_w, h1 / need_h))
        wh = h1 / zoom
        cx = (x0 + x1) / 2 / sw
        cy = ((y0 + y1) / 2 + (0.5 - EYE_LINE) * wh) / sh
        return (zoom,) + self._clamp(zoom, cx, cy)

    def _clamp(self, zoom, cx, cy):
        sw, sh = self.src
        ww, wh = _window(sw, sh, *self.canvas, zoom)
        mx, my = min(0.5, ww / 2 / sw), min(0.5, wh / 2 / sh)
        return max(mx, min(1 - mx, cx)), max(my, min(1 - my, cy))
