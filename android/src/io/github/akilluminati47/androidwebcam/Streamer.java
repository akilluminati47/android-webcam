package io.github.akilluminati47.androidwebcam;

import android.content.Context;
import android.graphics.SurfaceTexture;
import android.hardware.camera2.CameraAccessException;
import android.hardware.camera2.CameraCaptureSession;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraConstrainedHighSpeedCaptureSession;
import android.hardware.camera2.CameraDevice;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CameraMetadata;
import android.hardware.camera2.CaptureRequest;
import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.TotalCaptureResult;
import android.hardware.camera2.params.OutputConfiguration;
import android.hardware.camera2.params.SessionConfiguration;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaCodecList;
import android.media.MediaFormat;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.SystemClock;
import android.util.Range;
import android.util.Size;
import android.view.Surface;

import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeSet;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executor;
import java.util.concurrent.TimeUnit;

/**
 * Camera2 -> hardware H.264. The camera writes straight into the encoder's input
 * surface and into the on-screen preview; no frame is copied on the way.
 *
 * Above 30 fps uses the constrained high-speed session, which Android exposes to
 * every app (no root): on the S20+ front camera that is 1920x1080, 1920x824 and
 * 1280x720 at 120. 60 is the 120 stream with every other frame dropped by the
 * encoder (KEY_MAX_FPS_TO_ENCODER).
 */
final class Streamer {
    static final String MIME = MediaFormat.MIMETYPE_VIDEO_AVC;

    /** One output size and the frame rates the phone can really deliver at it. */
    static final class Mode {
        final int w, h;
        final TreeSet<Integer> normal = new TreeSet<>();   // fixed rates in a regular session
        final TreeSet<Integer> fast = new TreeSet<>();     // fixed rates in a high-speed session
        final TreeSet<Integer> rates = new TreeSet<>();    // what is offered (encoder-checked)

        Mode(int w, int h) {
            this.w = w;
            this.h = h;
        }

        int max() {
            return rates.isEmpty() ? 0 : rates.last();
        }
    }

    static final class Cam {
        final String id;
        final boolean front;
        final int sensor;
        final boolean afVideo;
        boolean nrHq;
        final List<Mode> modes = new ArrayList<>();    // largest first

        Cam(String id, boolean front, int sensor, boolean afVideo) {
            this.id = id;
            this.front = front;
            this.sensor = sensor;
            this.afVideo = afVideo;
        }

        Mode mode(int w, int h) {
            for (Mode m : modes) if (m.w == w && m.h == h) return m;
            return null;
        }
    }

    /** What is actually streaming. */
    static final class Format {
        String cam;
        boolean front, highSpeed, previewMirrored;
        int sensor, w, h, fps, camFps, bitrate;
    }

    interface Callback {
        void onFormat(Format f);
        void onPacket(byte[] data, long ptsUs, int flags);
        void onFps(float fps);
        void onError(String msg);
        void onLight(int iso, long exposureNs, int aeState);
    }

    final List<Cam> cams = new ArrayList<>();
    private final CameraManager mgr;
    private final Callback cb;
    private final HandlerThread camThread = new HandlerThread("cam");
    private final HandlerThread encThread = new HandlerThread("enc");
    private final Handler cam, enc;
    private final MediaCodecInfo encoder;

    /** What should stream: a camera, size, rate and the preview texture. */
    private static final class Want {
        final String camId;
        final int w, h, fps;
        final SurfaceTexture st;

        Want(String camId, int w, int h, int fps, SurfaceTexture st) {
            this.camId = camId;
            this.w = w;
            this.h = h;
            this.fps = fps;
            this.st = st;
        }

        boolean same(Want o) {
            return o != null && camId.equals(o.camId) && w == o.w && h == o.h && fps == o.fps && st == o.st;
        }
    }

    // Owned by the camera thread. One rule keeps the camera from fighting itself: nothing opens
    // while an open or a close is still in flight (two opens of a 51-cost camera exceed the
    // phone's budget of 100, which shows up as "camera error 2" or an eviction).
    private Want want;              // what should run (null: camera off)
    private Want streaming;         // what the open session streams
    private Want configuring;       // the session being set up
    private boolean opening, closing;
    private CameraDevice closingDevice;
    private int sessionGen;
    private int retryMs;            // wait before the next try after a failure
    private CountDownLatch stopped; // stop() waits on this until the camera is fully closed
    private CameraDevice device;
    private CameraCaptureSession session;
    private Surface encSurface, previewSurface;
    private volatile MediaCodec codec;
    private boolean nrHq;

    // encoder thread
    private int frames;
    private long t0;

    Streamer(Context ctx, Callback cb) {
        this.cb = cb;
        mgr = (CameraManager) ctx.getSystemService(Context.CAMERA_SERVICE);
        camThread.start();
        encThread.start();
        cam = new Handler(camThread.getLooper());
        enc = new Handler(encThread.getLooper());
        encoder = pickEncoder();
        try {
            probe();
        } catch (Exception ignored) {
            // no cameras listed; the UI says so
        }
        // another app letting go of the camera: take it back at once instead of at the next retry
        mgr.registerAvailabilityCallback(available, cam);
    }

    private final CameraManager.AvailabilityCallback available = new CameraManager.AvailabilityCallback() {
        @Override
        public void onCameraAvailable(String id) {
            Want w = want;
            Cam c = w == null ? null : find(w.camId);
            if (c != null && c.id.equals(id) && device == null && !opening && !closing) kick();
        }
    };

    String encoderName() {
        return encoder == null ? "none" : encoder.getName();
    }

    Cam find(String id) {
        for (Cam c : cams) if (c.id.equals(id)) return c;
        for (Cam c : cams) if (c.front) return c;
        return cams.isEmpty() ? null : cams.get(0);
    }

    /** Stream this (a no-op when it already does). Safe to call any number of times. */
    void start(String camId, int w, int h, int fps, SurfaceTexture st) {
        cam.post(() -> {
            Want next = new Want(camId == null ? "" : camId, w, h, fps, st);
            if (next.same(want)) return;
            want = next;
            retryMs = 0;
            kick();
        });
    }

    /** Stop and wait until the camera and encoder are released. */
    void stop() {
        CountDownLatch done = new CountDownLatch(1);
        cam.post(() -> {
            want = null;
            stopped = done;
            kick();
        });
        try {
            done.await(2, TimeUnit.SECONDS);
        } catch (InterruptedException ignored) {
        }
    }

    void release() {
        stop();
        mgr.unregisterAvailabilityCallback(available);
        camThread.quitSafely();
        encThread.quitSafely();
    }

    void requestKeyFrame() {
        MediaCodec c = codec;
        if (c == null) return;
        try {
            Bundle p = new Bundle();
            p.putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0);
            c.setParameters(p);
        } catch (IllegalStateException ignored) {
        }
    }

    // ---------------------------------------------------------------- probing

    private static boolean has(int[] a, int v) {
        if (a != null) for (int x : a) if (x == v) return true;
        return false;
    }

    private static long key(int w, int h) {
        return ((long) w << 32) | h;
    }

    private void probe() throws CameraAccessException {
        MediaCodecInfo.VideoCapabilities vc = encoder == null ? null
                : encoder.getCapabilitiesForType(MIME).getVideoCapabilities();
        for (String id : mgr.getCameraIdList()) {
            CameraCharacteristics cc = mgr.getCameraCharacteristics(id);
            int[] caps = cc.get(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES);
            if (!has(caps, CameraMetadata.REQUEST_AVAILABLE_CAPABILITIES_BACKWARD_COMPATIBLE)) continue;
            StreamConfigurationMap map = cc.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
            Range<Integer>[] ae = cc.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES);
            if (map == null || ae == null) continue;
            Integer facing = cc.get(CameraCharacteristics.LENS_FACING);
            Integer sensor = cc.get(CameraCharacteristics.SENSOR_ORIENTATION);
            int[] af = cc.get(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES);
            Cam c = new Cam(id, facing != null && facing == CameraMetadata.LENS_FACING_FRONT,
                    sensor == null ? 0 : sensor, has(af, CameraMetadata.CONTROL_AF_MODE_CONTINUOUS_VIDEO));
            c.nrHq = has(cc.get(CameraCharacteristics.NOISE_REDUCTION_AVAILABLE_NOISE_REDUCTION_MODES),
                    CameraMetadata.NOISE_REDUCTION_MODE_HIGH_QUALITY);

            Map<Long, Mode> byKey = new HashMap<>();
            Size[] out = map.getOutputSizes(MediaCodec.class);
            if (out != null) {
                for (Size s : out) {
                    long d = map.getOutputMinFrameDuration(MediaCodec.class, s);
                    int max = d > 0 ? Math.round(1e9f / d) : 30;
                    Mode m = new Mode(s.getWidth(), s.getHeight());
                    for (Range<Integer> r : ae) {
                        if (r.getLower().equals(r.getUpper()) && r.getUpper() <= max) m.normal.add(r.getUpper());
                    }
                    byKey.put(key(m.w, m.h), m);
                }
            }
            if (has(caps, CameraMetadata.REQUEST_AVAILABLE_CAPABILITIES_CONSTRAINED_HIGH_SPEED_VIDEO)) {
                for (Size s : map.getHighSpeedVideoSizes()) {
                    Mode m = byKey.get(key(s.getWidth(), s.getHeight()));
                    if (m == null) {
                        m = new Mode(s.getWidth(), s.getHeight());
                        byKey.put(key(m.w, m.h), m);
                    }
                    for (Range<Integer> r : map.getHighSpeedVideoFpsRangesFor(s)) {
                        if (r.getLower().equals(r.getUpper())) m.fast.add(r.getUpper());
                    }
                }
            }
            for (Mode m : byKey.values()) {
                for (int f : m.normal) if (encodes(vc, m, f)) m.rates.add(f);
                for (int f : m.fast) {
                    if (encodes(vc, m, f)) m.rates.add(f);
                    if (f / 2 > 30 && f % 2 == 0 && encodes(vc, m, f / 2)) m.rates.add(f / 2);
                }
                if (!m.rates.isEmpty()) c.modes.add(m);
            }
            Collections.sort(c.modes, (a, b) -> a.w * a.h != b.w * b.h ? b.w * b.h - a.w * a.h : b.w - a.w);
            if (!c.modes.isEmpty()) cams.add(c);
        }
    }

    private static boolean encodes(MediaCodecInfo.VideoCapabilities vc, Mode m, int fps) {
        return vc == null || vc.areSizeAndRateSupported(m.w, m.h, fps);
    }

    private static MediaCodecInfo pickEncoder() {
        MediaCodecInfo best = null;
        for (MediaCodecInfo i : new MediaCodecList(MediaCodecList.REGULAR_CODECS).getCodecInfos()) {
            if (!i.isEncoder()) continue;
            boolean avc = false;
            for (String t : i.getSupportedTypes()) if (t.equalsIgnoreCase(MIME)) avc = true;
            if (!avc) continue;
            if (best == null || (i.isHardwareAccelerated() && !best.isHardwareAccelerated())) best = i;
        }
        return best;
    }

    static int bitrate(int w, int h, int fps) {
        // generous: sensor noise in dim rooms is expensive to encode, and USB has room.
        // 1080p30 ~ 12, 1080p60 ~ 25, 1080p120 and 4K-ish 30 ~ 50 Mbit/s
        double bps = (double) w * h * fps * 0.2;
        return (int) Math.max(6e6, Math.min(50e6, bps));
    }

    /** H.264 High profile at the encoder's best level, when it has one (better picture per bit). */
    private void highProfile(MediaFormat f) {
        if (encoder == null) return;
        int best = 0;
        for (MediaCodecInfo.CodecProfileLevel pl : encoder.getCapabilitiesForType(MIME).profileLevels) {
            if (pl.profile == MediaCodecInfo.CodecProfileLevel.AVCProfileHigh) best = Math.max(best, pl.level);
        }
        if (best == 0) return;
        f.setInteger(MediaFormat.KEY_PROFILE, MediaCodecInfo.CodecProfileLevel.AVCProfileHigh);
        f.setInteger(MediaFormat.KEY_LEVEL, best);
    }

    private static Mode nearest(Cam c, int w, int h) {
        Mode best = null;
        long bestD = Long.MAX_VALUE;
        for (Mode m : c.modes) {
            long d = Math.abs((long) m.w * m.h - (long) w * h);
            if (d < bestD) {
                bestD = d;
                best = m;
            }
        }
        return best;
    }

    private static int pickRate(Mode m, int fps) {
        if (m.rates.contains(fps)) return fps;
        Integer below = m.rates.floor(fps);
        return below != null ? below : m.rates.first();
    }

    // ---------------------------------------------------------------- running

    /**
     * Moves the camera one step towards `want`. Every callback that finishes an open or a close
     * calls it again, so the camera walks to whatever was asked last, one safe step at a time.
     * Camera thread only.
     */
    private void kick() {
        cam.removeCallbacks(retryRun);
        if (opening || closing) return;
        Want w = want;
        if (device != null) {
            Cam c = w == null ? null : find(w.camId);
            if (c == null || !c.id.equals(device.getId())) {
                closeDevice();
            } else if (!w.same(streaming) && !w.same(configuring)) {
                startSession(w, c);     // same camera, new size or rate: no reopen needed
            }
            return;
        }
        if (w == null) {
            if (stopped != null) {
                stopped.countDown();
                stopped = null;
            }
            return;
        }
        openDevice(w);
    }

    private final Runnable retryRun = this::kick;

    /** Not streaming, for a reason that may pass (another app has the camera): try again soon. */
    private void retryLater(String why) {
        retryMs = retryMs == 0 ? 500 : Math.min(retryMs * 2, 3000);
        cb.onError(why + " - retrying");
        cam.removeCallbacks(retryRun);
        cam.postDelayed(retryRun, retryMs);
    }

    private static String reason(int error) {
        switch (error) {
            case CameraDevice.StateCallback.ERROR_CAMERA_IN_USE: return "camera in use by another app";
            case CameraDevice.StateCallback.ERROR_MAX_CAMERAS_IN_USE: return "another app holds a camera";
            case CameraDevice.StateCallback.ERROR_CAMERA_DISABLED: return "camera turned off by the phone";
            case CameraDevice.StateCallback.ERROR_CAMERA_DEVICE: return "camera stopped";
            default: return "camera service restarted";
        }
    }

    private void openDevice(Want w) {
        Cam c = find(w.camId);
        if (c == null) {
            cb.onError("no usable camera");
            return;
        }
        opening = true;
        try {
            mgr.openCamera(c.id, new CameraDevice.StateCallback() {
                @Override
                public void onOpened(CameraDevice d) {
                    opening = false;
                    device = d;
                    kick();
                }

                @Override
                public void onDisconnected(CameraDevice d) {
                    lost(d, "camera taken by another app");
                }

                @Override
                public void onError(CameraDevice d, int error) {
                    lost(d, reason(error));
                }

                @Override
                public void onClosed(CameraDevice d) {
                    closed(d);
                }
            }, cam);
        } catch (CameraAccessException e) {
            opening = false;
            retryLater(e.getReason() == CameraAccessException.CAMERA_DISABLED ? "camera turned off by the phone"
                    : "camera busy");
        } catch (SecurityException | IllegalArgumentException e) {
            opening = false;
            retryLater("camera: " + e.getMessage());
        }
    }

    /** The camera failed or was taken: let it go fully, then try again. */
    private void lost(CameraDevice d, String why) {
        opening = false;
        if (device == d) {
            endSession();
            device = null;
        }
        closing = true;
        closingDevice = d;
        d.close();
        cam.postDelayed(closeTimeout, 1500);
        retryLater(why);
    }

    private void closeDevice() {
        CameraDevice d = device;
        endSession();
        device = null;
        closing = true;
        closingDevice = d;
        d.close();
        cam.postDelayed(closeTimeout, 1500);
    }

    private void closed(CameraDevice d) {
        if (d != closingDevice) return;
        cam.removeCallbacks(closeTimeout);
        closing = false;
        closingDevice = null;
        if (!cam.hasCallbacks(retryRun)) kick();     // after a failure the retry timer kicks
    }

    /** A close that never reports back (seen on some camera services) must not block forever. */
    private final Runnable closeTimeout = () -> {
        if (closingDevice != null) closed(closingDevice);
    };

    private void startSession(Want w, Cam c) {
        endSession();
        final int gen = ++sessionGen;
        configuring = w;
        Mode m = c.mode(w.w, w.h);
        if (m == null) m = nearest(c, w.w, w.h);
        final Format f = new Format();
        f.cam = c.id;
        f.front = c.front;
        f.sensor = c.sensor;
        f.w = m.w;
        f.h = m.h;
        f.fps = pickRate(m, w.fps);
        if (m.normal.contains(f.fps)) {
            f.highSpeed = false;
            f.camFps = f.fps;
        } else {
            f.highSpeed = true;
            f.camFps = m.fast.contains(f.fps) ? f.fps : f.fps * 2;
        }
        f.bitrate = bitrate(f.w, f.h, f.fps);
        try {
            codec = makeEncoder(f);
        } catch (Exception e) {
            endSession();
            retryLater("encoder refused " + f.w + "x" + f.h + " " + f.fps);
            return;
        }
        Size ps = f.highSpeed ? new Size(f.w, f.h) : previewSize(c.id, f.w, f.h);
        w.st.setDefaultBufferSize(ps.getWidth(), ps.getHeight());
        previewSurface = new Surface(w.st);
        nrHq = c.nrHq;
        configure(gen, w, f, c.afVideo);
    }

    private MediaCodec makeEncoder(Format f) throws Exception {
        MediaFormat mf = MediaFormat.createVideoFormat(MIME, f.w, f.h);
        mf.setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface);
        mf.setInteger(MediaFormat.KEY_BIT_RATE, f.bitrate);
        mf.setInteger(MediaFormat.KEY_FRAME_RATE, f.fps);
        mf.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 2);
        mf.setInteger(MediaFormat.KEY_PREPEND_HEADER_TO_SYNC_FRAMES, 1);
        mf.setInteger(MediaFormat.KEY_MAX_B_FRAMES, 0);
        if (f.camFps > f.fps) mf.setFloat(MediaFormat.KEY_MAX_FPS_TO_ENCODER, f.fps);
        // realtime hints; some encoders reject one of them, so there is a plain retry
        MediaFormat tuned = new MediaFormat(mf);
        tuned.setInteger(MediaFormat.KEY_PRIORITY, 0);
        tuned.setInteger(MediaFormat.KEY_OPERATING_RATE, f.camFps);
        highProfile(tuned);
        if (Build.VERSION.SDK_INT >= 30) tuned.setInteger(MediaFormat.KEY_LATENCY, 1);

        MediaCodec c = encoder != null ? MediaCodec.createByCodecName(encoder.getName())
                : MediaCodec.createEncoderByType(MIME);
        try {
            c.setCallback(encoderCallback(), enc);
            c.configure(tuned, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
        } catch (Exception e) {
            c.reset();
            c.setCallback(encoderCallback(), enc);
            c.configure(mf, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
        }
        encSurface = c.createInputSurface();
        c.start();
        return c;
    }

    private MediaCodec.Callback encoderCallback() {
        return new MediaCodec.Callback() {
            @Override
            public void onInputBufferAvailable(MediaCodec c, int index) {
            }

            @Override
            public void onOutputBufferAvailable(MediaCodec c, int index, MediaCodec.BufferInfo info) {
                drain(c, index, info);
            }

            @Override
            public void onError(MediaCodec c, MediaCodec.CodecException e) {
                // a fresh session gets a fresh encoder; the camera stays open
                cam.post(() -> {
                    if (c != codec) return;
                    endSession();
                    retryLater("encoder stopped");
                });
            }

            @Override
            public void onOutputFormatChanged(MediaCodec c, MediaFormat format) {
            }
        };
    }

    private void drain(MediaCodec c, int index, MediaCodec.BufferInfo info) {
        try {
            if (c == codec && info.size > 0) {
                ByteBuffer b = c.getOutputBuffer(index);
                if (b != null) {
                    byte[] data = new byte[info.size];
                    b.position(info.offset);
                    b.get(data, 0, info.size);
                    int flags = 0;
                    if ((info.flags & MediaCodec.BUFFER_FLAG_KEY_FRAME) != 0) flags |= 1;
                    if ((info.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0) flags |= 2;
                    cb.onPacket(data, info.presentationTimeUs, flags);
                    if ((flags & 2) == 0) frames++;
                }
            }
            c.releaseOutputBuffer(index, false);
        } catch (IllegalStateException ignored) {
            // codec stopped underneath us during a restart
        }
        long now = SystemClock.elapsedRealtime();
        if (t0 == 0) t0 = now;
        if (now - t0 >= 1000) {
            cb.onFps(frames * 1000f / (now - t0));
            frames = 0;
            t0 = now;
        }
    }

    private Size previewSize(String id, int w, int h) {
        // regular sessions: a preview no bigger than 1080p with the stream's aspect ratio
        // (two full-size streams are not a guaranteed camera combination)
        try {
            StreamConfigurationMap map = mgr.getCameraCharacteristics(id)
                    .get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
            float aspect = (float) w / h;
            Size best = null;
            for (Size s : map.getOutputSizes(SurfaceTexture.class)) {
                if (Math.abs((float) s.getWidth() / s.getHeight() - aspect) > 0.02f) continue;
                if ((long) s.getWidth() * s.getHeight() > 1920L * 1080) continue;
                if (best == null || s.getWidth() * s.getHeight() > best.getWidth() * best.getHeight()) best = s;
            }
            if (best != null) return best;
        } catch (Exception ignored) {
        }
        return new Size(w, h);
    }

    private void configure(final int gen, final Want w, final Format f, final boolean af) {
        try {
            OutputConfiguration pre = new OutputConfiguration(previewSurface);
            f.previewMirrored = f.front;
            if (Build.VERSION.SDK_INT >= 33) {
                // unmirrored preview, so the phone shows exactly what the PC gets;
                // mirroring is a separate shared toggle
                pre.setMirrorMode(OutputConfiguration.MIRROR_MODE_NONE);
                f.previewMirrored = false;
            }
            List<OutputConfiguration> outs = Arrays.asList(pre, new OutputConfiguration(encSurface));
            Executor ex = cam::post;
            int type = f.highSpeed ? SessionConfiguration.SESSION_HIGH_SPEED : SessionConfiguration.SESSION_REGULAR;
            device.createCaptureSession(new SessionConfiguration(type, outs, ex, new CameraCaptureSession.StateCallback() {
                @Override
                public void onConfigured(CameraCaptureSession s) {
                    if (gen != sessionGen) {
                        s.close();
                        return;
                    }
                    session = s;
                    configuring = null;
                    try {
                        repeat(s, f, af);
                        streaming = w;
                        retryMs = 0;
                        cb.onFormat(f);
                    } catch (Exception e) {
                        fail(gen, w, f, "camera request failed");
                    }
                }

                @Override
                public void onConfigureFailed(CameraCaptureSession s) {
                    fail(gen, w, f, "camera refused " + f.w + "x" + f.h + " at " + f.camFps);
                }
            }));
        } catch (Exception e) {
            fail(gen, w, f, "camera session failed");
        }
    }

    private void repeat(CameraCaptureSession s, Format f, boolean af) throws CameraAccessException {
        CaptureRequest.Builder b = device.createCaptureRequest(CameraDevice.TEMPLATE_RECORD);
        b.addTarget(previewSurface);
        b.addTarget(encSurface);
        b.set(CaptureRequest.CONTROL_MODE, CameraMetadata.CONTROL_MODE_AUTO);
        b.set(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, new Range<>(f.camFps, f.camFps));
        b.set(CaptureRequest.CONTROL_VIDEO_STABILIZATION_MODE, CameraMetadata.CONTROL_VIDEO_STABILIZATION_MODE_OFF);
        if (f.highSpeed) {
            List<CaptureRequest> burst =
                    ((CameraConstrainedHighSpeedCaptureSession) s).createHighSpeedRequestList(b.build());
            s.setRepeatingBurst(burst, meter, cam);
        } else {
            if (af) b.set(CaptureRequest.CONTROL_AF_MODE, CameraMetadata.CONTROL_AF_MODE_CONTINUOUS_VIDEO);
            // the camera's best noise reduction; high-speed sessions don't allow choosing it
            if (nrHq) b.set(CaptureRequest.NOISE_REDUCTION_MODE, CameraMetadata.NOISE_REDUCTION_MODE_HIGH_QUALITY);
            s.setRepeatingRequest(b.build(), meter, cam);
        }
    }

    private long lastMeter;

    /** Once a second: the exposure and ISO auto-exposure settled on (a light meter for the UI). */
    private final CameraCaptureSession.CaptureCallback meter = new CameraCaptureSession.CaptureCallback() {
        @Override
        public void onCaptureCompleted(CameraCaptureSession s, CaptureRequest r, TotalCaptureResult res) {
            long now = SystemClock.elapsedRealtime();
            if (now - lastMeter < 1000) return;
            lastMeter = now;
            Long exp = res.get(CaptureResult.SENSOR_EXPOSURE_TIME);
            Integer iso = res.get(CaptureResult.SENSOR_SENSITIVITY);
            Integer ae = res.get(CaptureResult.CONTROL_AE_STATE);
            if (exp != null && iso != null) cb.onLight(iso, exp, ae != null ? ae : -1);
        }
    };

    /** A high-speed mode the camera refuses falls back to 30 fps at the same size; anything
     * else is tried again shortly. */
    private void fail(int gen, Want w, Format f, String msg) {
        if (gen != sessionGen) return;
        endSession();
        if (f.highSpeed && w.same(want)) {
            want = new Want(w.camId, w.w, w.h, 30, w.st);
            cb.onError(msg + " - trying 30 fps");
            kick();
            return;
        }
        retryLater(msg);
    }

    /** Session, encoder and surfaces go; the camera device stays open. */
    private void endSession() {
        sessionGen++;
        streaming = null;
        configuring = null;
        if (session != null) {
            try {
                session.stopRepeating();
            } catch (Exception ignored) {
            }
            session.close();
            session = null;
        }
        MediaCodec c = codec;
        codec = null;
        if (c != null) {
            try {
                c.stop();
            } catch (Exception ignored) {
            }
            c.release();
        }
        if (encSurface != null) {
            encSurface.release();
            encSurface = null;
        }
        if (previewSurface != null) {
            previewSurface.release();
            previewSurface = null;
        }
        frames = 0;
        t0 = 0;
    }
}
