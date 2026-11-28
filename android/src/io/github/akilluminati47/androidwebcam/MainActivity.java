package io.github.akilluminati47.androidwebcam;

import android.Manifest;
import android.animation.Animator;
import android.animation.AnimatorListenerAdapter;
import android.animation.ValueAnimator;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.SurfaceTexture;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.hardware.display.DisplayManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.provider.Settings;
import android.text.InputType;
import android.text.SpannableString;
import android.text.Spanned;
import android.text.style.TypefaceSpan;
import android.util.TypedValue;
import android.view.Display;
import android.view.DisplayCutout;
import android.view.GestureDetector;
import android.view.HapticFeedbackConstants;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.ScaleGestureDetector;
import android.view.TextureView;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.view.animation.AccelerateDecelerateInterpolator;
import android.view.inputmethod.EditorInfo;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.PopupMenu;
import android.widget.PopupWindow;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Random;
import java.util.Scanner;
import java.util.function.Consumer;
import java.util.function.IntConsumer;

/**
 * The whole phone app: a full-screen camera view with a thin overlay.
 *   double-tap   shade the screen, fading to black (stream keeps running) / back again
 *   hold         reset the view
 *   pinch, drag  zoom and pan (shared with the PC, so OBS gets the same crop)
 *   tap          show the controls
 * The camera light is Android's own privacy dot. The PC's "Phone light on while shaded"
 * setting keeps it bright while shaded (the shade then leaves the panel brightness alone);
 * off, the shade dims it too.
 */
public final class MainActivity extends Activity implements Streamer.Callback, Link.Listener,
        TextureView.SurfaceTextureListener, DisplayManager.DisplayListener {

    static final int BG = 0xFF000000, INK = 0xFFE8E8E8, DIM = 0xFF8A8A8A, OFF = 0xFF505050,
            GREEN = 0xFF7FFF7F, RED = 0xFFFF7F7F, SPLASH_INK = 0xFFB4B4B4, STRIP = 0x99000000;
    static final String SPLASH = "Shade Activated . .";
    static final long HUD_MS = 3500, SPLASH_HOLD_MS = 2000, SPLASH_OUT_MS = 1500,
            SHADE_FADE_MS = 1500, UNSHADE_MS = 400,
            AUTO_SHADE_MS = 4200;
    static final float EDGE_DP = 30;    // keeps text off curved screen edges
    static final String[] ASPECT_NAMES = {"1:1", "5:4", "4:3", "3:2", "16:10", "16:9", "2:1", "20:9", "21:9", "2.39:1"};
    static final double[] ASPECT_VALUES = {1, 1.25, 4 / 3.0, 1.5, 1.6, 16 / 9.0, 2, 20 / 9.0, 7 / 3.0, 2.39};
    static final float MAX_ZOOM = 4f;

    private final Handler ui = new Handler(Looper.getMainLooper());
    private SharedPreferences prefs;
    private Typeface font, pixel;      // RIPPS2 Sleek for text, Fusion Pixel for headers
    private Streamer streamer;
    private Link link;

    private TextureView tex;
    private Veil veil;
    private View shade;
    private TextView shadeText, status, fpsText;
    private LinearLayout top, foot;
    private TextView chipCam, chipAspect, chipRes, chipFps, chipZoom, chipFollow, chipMirror, chipAuto, chipProfile;
    // the PC's profiles: the chip opens them; tap loads, hold advances to save/rename/delete
    private final List<String> profiles = new ArrayList<>();
    private String profile = "";
    private PopupWindow profileMenu;
    private ValueAnimator splashFade;
    private ValueAnimator shadeFade;
    private boolean autoShade, lightOn, autoClose;
    private final Runnable autoCloseTask = () -> { if (autoClose && !isFinishing()) finish(); };

    // what the user (or the PC) asked for
    private String camId;
    private int wantW, wantH, wantFps;
    // what is running
    private volatile Streamer.Format fmt;
    private volatile byte[] csd;
    private volatile int rot;           // clockwise turn that makes the stream upright
    private volatile int displayDeg;
    // the view, shared with the PC (pan is a fraction of the output frame)
    private volatile float zoom = 1f, panX, panY;
    private volatile boolean mirror;
    // FOLLOW: the PC finds the faces and moves the view (zoom/pan arrive in S); with the PC only
    private volatile boolean follow;
    private boolean shaded, resumed, permitted, hot;
    private volatile boolean pc;
    private float encFps;
    private int lightIso;
    private long lightExp;
    private int lightAe = -1;
    private String error;
    private long lastViewSent;

    // ================================================================ lifecycle

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        Window w = getWindow();
        w.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        WindowManager.LayoutParams lp = w.getAttributes();
        lp.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
        w.setAttributes(lp);

        prefs = getSharedPreferences("androidwebcam", MODE_PRIVATE);
        camId = prefs.getString("cam", "");
        wantW = prefs.getInt("w", 1920);
        wantH = prefs.getInt("h", 1080);
        wantFps = prefs.getInt("fps", 60);
        zoom = prefs.getFloat("zoom", 1f);
        panX = prefs.getFloat("px", 0f);
        panY = prefs.getFloat("py", 0f);
        mirror = prefs.getBoolean("mirror", false);
        autoShade = prefs.getBoolean("auto_shade", false);
        lightOn = prefs.getBoolean("light", true);
        autoClose = prefs.getBoolean("autoclose", false);
        try {
            font = Typeface.createFromAsset(getAssets(), "RIPPS2Sleek-BoldCase.ttf");
        } catch (Exception e) {
            font = Typeface.MONOSPACE;
        }
        try {
            pixel = Typeface.createFromAsset(getAssets(), "fusion-pixel-8px-monospaced-latin.ttf");
        } catch (Exception e) {
            pixel = font;
        }

        streamer = new Streamer(this, this);
        Streamer.Cam c = streamer.find(camId);
        if (c != null) camId = c.id;
        buildUi();

        link = new Link(this);
        link.start();
        ((DisplayManager) getSystemService(DISPLAY_SERVICE)).registerDisplayListener(this, ui);
        PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
        pm.addThermalStatusListener(getMainExecutor(), s -> {
            hot = s >= PowerManager.THERMAL_STATUS_MODERATE;
            paint();
        });
        displayDeg = displayDegrees();
        paint();
    }

    @Override
    protected void onResume() {
        super.onResume();
        resumed = true;
        immersive();
        permitted = checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED;
        if (!permitted) requestPermissions(new String[]{Manifest.permission.CAMERA}, 1);
        displayDeg = displayDegrees();
        restart();
        wake();
        touched();
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] results) {
        permitted = results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED;
        restart();
        paint();
    }

    @Override
    protected void onPause() {
        resumed = false;
        streamer.stop();
        fmt = null;
        encFps = 0;
        link.sendJson('F', formatJson());     // tells the PC the camera paused
        paint();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        ((DisplayManager) getSystemService(DISPLAY_SERVICE)).unregisterDisplayListener(this);
        link.stop();
        streamer.release();
        super.onDestroy();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) immersive();
    }

    @Override
    public void onConfigurationChanged(Configuration c) {
        super.onConfigurationChanged(c);
        ui.post(this::rotationChanged);
    }

    @Override
    public void onDisplayAdded(int id) {
    }

    @Override
    public void onDisplayRemoved(int id) {
    }

    @Override
    public void onDisplayChanged(int id) {
        rotationChanged();      // also catches 180 degree turns, which are no config change
    }

    private void immersive() {
        Window w = getWindow();
        if (Build.VERSION.SDK_INT >= 30) {
            w.setDecorFitsSystemWindows(false);
            WindowInsetsController c = w.getInsetsController();
            if (c != null) {
                c.hide(WindowInsets.Type.systemBars());
                c.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            }
        } else {
            w.getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                    | View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_LAYOUT_STABLE | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN);
        }
    }

    // ================================================================ streaming

    private void setConfig(String cam, int w, int h, int fps) {
        camId = cam;
        wantW = w;
        wantH = h;
        wantFps = fps;
        prefs.edit().putString("cam", cam).putInt("w", w).putInt("h", h).putInt("fps", fps).apply();
        restart();
    }

    private void restart() {
        if (!resumed || !permitted || tex == null || !tex.isAvailable()) return;
        error = null;
        encFps = 0;
        lightAe = -1;
        streamer.start(camId, wantW, wantH, wantFps, tex.getSurfaceTexture());
        paint();
    }

    @Override
    public void onSurfaceTextureAvailable(SurfaceTexture st, int w, int h) {
        restart();
    }

    @Override
    public void onSurfaceTextureSizeChanged(SurfaceTexture st, int w, int h) {
        applyTransform();
    }

    @Override
    public boolean onSurfaceTextureDestroyed(SurfaceTexture st) {
        streamer.stop();
        fmt = null;
        return true;
    }

    @Override
    public void onSurfaceTextureUpdated(SurfaceTexture st) {
    }

    // Streamer.Callback (camera / encoder threads)

    @Override
    public void onFormat(Streamer.Format f) {
        fmt = f;
        rot = rotationFor(f, displayDeg);
        link.setRate(f.fps);
        link.sendJson('F', formatJson());     // before the first frame of the new format
        ui.post(() -> {
            error = null;
            clampView();
            applyTransform();
            paint();
        });
    }

    @Override
    public void onPacket(byte[] data, long ptsUs, int flags) {
        if ((flags & 2) != 0) csd = data;
        link.sendVideo(data, ptsUs, flags);
    }

    @Override
    public void onFps(float fps) {
        ui.post(() -> {
            encFps = fps;
            paint();
        });
    }

    @Override
    public void onError(String msg) {
        fmt = null;
        ui.post(() -> {
            error = msg;
            link.sendJson('F', formatJson());     // the PC shows why, instead of a frozen picture
            paint();
            wake();
        });
    }

    @Override
    public void onLight(int iso, long exposureNs, int aeState) {
        ui.post(() -> {
            lightIso = iso;
            lightExp = exposureNs;
            lightAe = aeState;
            paint();
        });
    }

    // Link.Listener (network threads)

    @Override
    public List<byte[]> greeting() {
        List<byte[]> g = new ArrayList<>();
        g.add(Link.json('H', hello()));
        g.add(Link.json('F', formatJson()));
        byte[] c = csd;
        if (c != null && fmt != null) g.add(Link.video(c, 0, 2));
        return g;
    }

    @Override
    public void onClient(boolean connected) {
        pc = connected;
        if (connected) {
            ui.removeCallbacks(autoCloseTask);
            streamer.requestKeyFrame();
        } else if (autoClose) {
            // the PC side went away (quit, killed, end task): give it a few
            // seconds in case it is only a transient drop, then close the app
            ui.removeCallbacks(autoCloseTask);
            ui.postDelayed(autoCloseTask, 8000);
        }
        ui.post(this::paint);
    }

    @Override
    public void onMessage(byte type, byte[] payload) {
        ui.post(() -> handle(type, payload));
    }

    @Override
    public void onBacklog() {
        streamer.requestKeyFrame();
    }

    private void handle(byte type, byte[] payload) {
        try {
            String s = new String(payload, StandardCharsets.UTF_8);
            if (type == 'C') {
                JSONObject o = new JSONObject(s);
                String cam = o.optString("cam", camId);
                int w = o.optInt("w", wantW), h = o.optInt("h", wantH), fps = o.optInt("fps", wantFps);
                Streamer.Format f = fmt;
                boolean same = cam.equals(camId) && w == wantW && h == wantH && fps == wantFps;
                if (same && f != null) {
                    link.sendJson('F', formatJson());
                } else {
                    setConfig(cam, w, h, fps);
                }
            } else if (type == 'S') {
                JSONObject o = new JSONObject(s);
                zoom = (float) o.optDouble("z", 1);
                panX = (float) o.optDouble("px", 0);
                panY = (float) o.optDouble("py", 0);
                mirror = o.optBoolean("m", false);
                follow = o.optBoolean("f", false);
                clampView();
                applyTransform();
                paint();
                saveViewSoon();
            } else if (type == 'P') {
                // the PC's profile names and the current one
                JSONObject o = new JSONObject(s);
                JSONArray names = o.optJSONArray("names");
                profiles.clear();
                if (names != null) for (int i = 0; i < names.length(); i++) profiles.add(names.getString(i));
                profile = o.optString("current", "");
                paint();
            } else if (type == 'K') {
                link.resync();
                streamer.requestKeyFrame();
            } else if (type == 'O') {
                // options set on the PC: the camera light while shaded, and whether
                // the phone app quits itself when the PC side goes away
                JSONObject o = new JSONObject(s);
                lightOn = o.optBoolean("light", lightOn);
                prefs.edit().putBoolean("light", lightOn).apply();
                if (o.has("autoclose")) {
                    autoClose = o.optBoolean("autoclose", autoClose);
                    prefs.edit().putBoolean("autoclose", autoClose).apply();
                }
                if (shaded && shade.getAlpha() >= 1f) lowBrightness(!lightOn);
            } else if (type == 'Q') {
                finish();
            }
        } catch (JSONException ignored) {
        }
    }

    private String hello() {
        JSONObject o = new JSONObject();
        try {
            o.put("app", "androidwebcam");
            o.put("proto", 1);
            o.put("model", Build.MODEL);
            // the name in Settings > About phone ("Galaxy S20+ 5G"), else maker and model
            String name = Settings.Global.getString(getContentResolver(), Settings.Global.DEVICE_NAME);
            o.put("name", name != null && !name.isEmpty() ? name : Build.MANUFACTURER + " " + Build.MODEL);
            o.put("android", Build.VERSION.RELEASE);
            o.put("encoder", streamer.encoderName());
            try {       // the PC app says so when this app is older than it is
                o.put("version", getPackageManager().getPackageInfo(getPackageName(), 0).versionName);
            } catch (Exception ignored) {
            }
            JSONArray cams = new JSONArray();
            for (Streamer.Cam c : streamer.cams) {
                JSONObject j = new JSONObject();
                j.put("id", c.id);
                j.put("facing", c.front ? "front" : "back");
                j.put("label", camLabel(c));
                JSONArray modes = new JSONArray();
                for (Streamer.Mode m : c.modes) {
                    JSONObject mj = new JSONObject();
                    mj.put("w", m.w);
                    mj.put("h", m.h);
                    JSONArray rates = new JSONArray();
                    for (int r : m.rates) rates.put(r);
                    mj.put("fps", rates);
                    modes.put(mj);
                }
                j.put("modes", modes);
                cams.put(j);
            }
            o.put("cams", cams);
        } catch (JSONException ignored) {
        }
        return o.toString();
    }

    private String formatJson() {
        Streamer.Format f = fmt;
        JSONObject o = new JSONObject();
        try {
            if (f == null) {
                o.put("paused", true);
                if (error != null) o.put("error", error);
            } else {
                o.put("cam", f.cam);
                o.put("facing", f.front ? "front" : "back");
                o.put("w", f.w);
                o.put("h", f.h);
                o.put("fps", f.fps);
                o.put("sensor_fps", f.camFps);
                o.put("high_speed", f.highSpeed);
                o.put("rot", rot);
                o.put("bitrate", f.bitrate);
            }
        } catch (JSONException ignored) {
        }
        return o.toString();
    }

    private String viewJson() {
        JSONObject o = new JSONObject();
        try {
            o.put("z", zoom);
            o.put("px", panX);
            o.put("py", panY);
            o.put("m", mirror);
            o.put("f", follow);
        } catch (JSONException ignored) {
        }
        return o.toString();
    }

    // ================================================================ orientation

    private int displayDegrees() {
        Display d = Build.VERSION.SDK_INT >= 30 ? getDisplay() : getWindowManager().getDefaultDisplay();
        return d == null ? 0 : d.getRotation() * 90;
    }

    /** Clockwise turn of the raw camera image that makes it upright for the current screen rotation. */
    private static int rotationFor(Streamer.Format f, int deg) {
        return f.front ? (f.sensor + deg) % 360 : (f.sensor - deg + 360) % 360;
    }

    private void rotationChanged() {
        int d = displayDegrees();
        Streamer.Format f = fmt;
        if (d == displayDeg && (f == null || rot == rotationFor(f, d))) {
            applyTransform();
            return;
        }
        displayDeg = d;
        if (f != null) {
            rot = rotationFor(f, d);
            link.sendJson('F', formatJson());
        }
        applyTransform();
    }

    /**
     * The canvas window, as the PC crops it: the canvas is the stream's own shape (what the
     * PC sends on); at 1x it is as large as fits in the upright picture, smaller when zoomed.
     * Held upright, the picture is taller than the canvas, so the window pans up and down.
     * Returns {source w, source h, window w, window h, screen px per source px, canvas fit}.
     */
    private float[] geometry() {
        Streamer.Format f = fmt;
        int vw = tex.getWidth(), vh = tex.getHeight();
        if (f == null || vw == 0 || vh == 0) return null;
        float sw = rot % 180 == 90 ? f.h : f.w, sh = rot % 180 == 90 ? f.w : f.h;
        float a = (float) f.w / f.h;
        boolean wide = sw / sh > a;
        float ww = (wide ? sh * a : sw) / zoom, wh = (wide ? sh : sw / a) / zoom;
        float fit = Math.min(vw / (float) f.w, vh / (float) f.h);
        return new float[]{sw, sh, ww, wh, fit * f.w / ww, fit};
    }

    /**
     * The TextureView draws the camera image upright for the phone's natural orientation,
     * stretched over the view. Undo the stretch, turn it to the current screen rotation,
     * mirror if asked, then fit, zoom and pan exactly like the PC crops the stream.
     */
    private void applyTransform() {
        Streamer.Format f = fmt;
        float[] g = geometry();
        if (f == null || g == null) return;
        float vw = tex.getWidth(), vh = tex.getHeight();
        boolean sideways = f.sensor % 180 == 90;
        float nw = sideways ? f.h : f.w, nh = sideways ? f.w : f.h;
        float sw = g[0], sh = g[1], s = g[4], fit = g[5];
        Matrix m = new Matrix();
        m.setScale(nw / vw, nh / vh);
        m.postTranslate(-nw / 2f, -nh / 2f);
        // an unmirrored front image turns the other way from a mirrored one
        m.postRotate(f.front && !f.previewMirrored ? displayDeg : -displayDeg);
        if (mirror != f.previewMirrored) m.postScale(-1f, 1f);
        m.postScale(s, s);
        m.postTranslate(vw / 2f + panX * sw * s, vh / 2f + panY * sh * s);
        tex.setTransform(m);
        // dim what is outside the canvas (zoomed in, or a phone held upright)
        float hw = f.w * fit / 2f, hh = f.h * fit / 2f;
        boolean outside = g[2] < sw - 1 || g[3] < sh - 1;
        veil.set(outside, vw / 2f - hw, vh / 2f - hh, vw / 2f + hw, vh / 2f + hh);
    }

    // ================================================================ view (zoom / pan / mirror)

    // a pinch, drag or hold is a hand on the view: it ends FOLLOW (the PC sees "f": false)
    private void zoomBy(float k, float fx, float fy) {
        float[] g = geometry();
        if (g == null) return;
        follow = false;
        float s = g[4];
        float z = Math.max(1f, Math.min(MAX_ZOOM, zoom * k));
        float s2 = s * z / zoom;
        // keep the point under the fingers where it is
        float dx = fx - tex.getWidth() / 2f, dy = fy - tex.getHeight() / 2f;
        panX += dx * (1f / s2 - 1f / s) / g[0];
        panY += dy * (1f / s2 - 1f / s) / g[1];
        zoom = z;
        viewChanged();
    }

    private void panBy(float dx, float dy) {
        float[] g = geometry();
        if (g == null) return;
        follow = false;
        float s = g[4];
        panX += dx / (s * g[0]);
        panY += dy / (s * g[1]);
        viewChanged();
    }

    private void resetView() {
        follow = false;
        zoom = 1f;
        panX = panY = 0f;
        viewChanged();
    }

    private void clampView() {
        zoom = Math.max(1f, Math.min(MAX_ZOOM, zoom));
        float[] g = geometry();
        float limX = g == null ? (1f - 1f / zoom) / 2f : (g[0] - g[2]) / (2f * g[0]);
        float limY = g == null ? (1f - 1f / zoom) / 2f : (g[1] - g[3]) / (2f * g[1]);
        panX = Math.max(-limX, Math.min(limX, panX));
        panY = Math.max(-limY, Math.min(limY, panY));
    }

    private final Runnable sendView = () -> {
        lastViewSent = SystemClock.uptimeMillis();
        link.sendJson('S', viewJson());
    };

    private final Runnable saveView = () -> prefs.edit().putFloat("zoom", zoom).putFloat("px", panX)
            .putFloat("py", panY).putBoolean("mirror", mirror).apply();

    private void saveViewSoon() {
        ui.removeCallbacks(saveView);
        ui.postDelayed(saveView, 500);
    }

    /** A change made on the phone: redraw, tell the PC (at most ~30 times a second), save. */
    private void viewChanged() {
        clampView();
        applyTransform();
        paint();
        ui.removeCallbacks(sendView);
        long wait = 33 - (SystemClock.uptimeMillis() - lastViewSent);
        if (wait <= 0) sendView.run();
        else ui.postDelayed(sendView, wait);
        saveViewSoon();
    }

    // ================================================================ overlay

    private int dp(float v) {
        return Math.round(TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics()));
    }

    private TextView text(String s, int color, float sp) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextColor(color);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        t.setTypeface(font);
        t.setSingleLine(true);
        t.setIncludeFontPadding(false);
        return t;
    }

    private TextView chip(View.OnClickListener l) {
        TextView t = text("", DIM, 15);
        t.setPadding(dp(10), dp(14), dp(10), dp(14));
        t.setOnClickListener(v -> {
            l.onClick(v);
            wake();
            touched();
        });
        return t;
    }

    private static FrameLayout.LayoutParams fill() {
        return new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT);
    }

    private void buildUi() {
        Stage stage = new Stage(this);
        stage.setBackgroundColor(BG);

        tex = new TextureView(this);
        tex.setSurfaceTextureListener(this);
        stage.addView(tex, fill());
        veil = new Veil(this);
        stage.addView(veil, fill());

        top = new LinearLayout(this);
        top.setOrientation(LinearLayout.HORIZONTAL);
        top.setGravity(Gravity.CENTER_VERTICAL);
        top.setBackgroundColor(STRIP);
        TextView title = text("uANDROID WEBCAM", INK, 17);
        title.setTypeface(pixel);
        top.addView(title);
        status = text("", DIM, 13);
        LinearLayout.LayoutParams grow = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        grow.leftMargin = dp(12);
        top.addView(status, grow);
        fpsText = text("", GREEN, 17);
        fpsText.setTypeface(pixel);
        top.addView(fpsText);
        stage.addView(top, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.TOP));

        foot = new LinearLayout(this);
        foot.setOrientation(LinearLayout.VERTICAL);
        foot.setBackgroundColor(STRIP);
        TextView hint = text("double-tap: shade    hold: reset    pinch: zoom    drag: pan", OFF, 11);
        hint.setPadding(dp(10), dp(8), dp(10), 0);
        foot.addView(hint);
        LinearLayout chips = new LinearLayout(this);
        chips.setOrientation(LinearLayout.HORIZONTAL);
        chipCam = chip(v -> pickCam());
        chipAspect = chip(v -> pickAspect());
        chipRes = chip(v -> pickRes());
        chipFps = chip(v -> pickFps());
        chipZoom = text("", OFF, 15);            // shows the zoom; hold anywhere to reset
        chipZoom.setPadding(dp(10), dp(14), dp(10), dp(14));
        chipMirror = chip(v -> {
            mirror = !mirror;
            viewChanged();
        });
        chipFollow = chip(v -> {
            follow = !follow;
            viewChanged();
        });
        chipAuto = chip(v -> {
            autoShade = !autoShade;
            prefs.edit().putBoolean("auto_shade", autoShade).apply();
            paint();
        });
        chipProfile = chip(v -> showProfiles(null));
        chipMirror.setText("MIRROR");
        chipFollow.setText("FOLLOW");
        chipAuto.setText("AUTO SHADE");
        chips.addView(chipCam);
        chips.addView(chipAspect);
        chips.addView(chipRes);
        chips.addView(chipFps);
        chips.addView(chipZoom);
        chips.addView(new View(this), new LinearLayout.LayoutParams(0, 1, 1f));
        chips.addView(chipProfile);
        chips.addView(chipAuto);
        chips.addView(chipFollow);
        chips.addView(chipMirror);
        foot.addView(chips);
        stage.addView(foot, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM));

        shade = new View(this);
        shade.setBackgroundColor(BG);
        shade.setVisibility(View.GONE);
        stage.addView(shade, fill());
        shadeText = text(SPLASH, SPLASH_INK, 14);
        shadeText.setSingleLine(true);
        shadeText.setTypeface(pixel);
        shadeText.setGravity(Gravity.CENTER);
        shadeText.setVisibility(View.GONE);
        stage.addView(shadeText, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.CENTER));
        // the boot animation, over everything; the controls then show for their usual time
        stage.addView(new Boot(this, () -> {
            wake();
            touched();
        }), fill());

        // keep the text clear of the punch-hole camera
        stage.setOnApplyWindowInsetsListener((v, ins) -> {
            int l = 0, t = 0, r = 0, b = 0;
            DisplayCutout dc = ins.getDisplayCutout();
            if (dc != null) {
                l = dc.getSafeInsetLeft();
                t = dc.getSafeInsetTop();
                r = dc.getSafeInsetRight();
                b = dc.getSafeInsetBottom();
            }
            // inwards on every side: the S20+ screen curves away at its long edges
            int edge = dp(EDGE_DP);
            top.setPadding(edge + l, dp(16) + t, edge + r, dp(12));
            foot.setPadding(edge - dp(10) + l, 0, edge - dp(10) + r, dp(12) + b);
            return ins;
        });
        setContentView(stage);
    }

    private String camLabel(Streamer.Cam c) {
        int same = 0;
        for (Streamer.Cam o : streamer.cams) if (o.front == c.front) same++;
        String name = c.front ? "FRONT" : "BACK";
        return same > 1 ? name + " " + c.id : name;
    }

    private void paint() {
        if (status == null) return;
        Streamer.Format f = fmt;
        Streamer.Cam c = streamer.find(camId);
        chipCam.setText(c == null ? "NO CAMERA" : camLabel(c));
        chipAspect.setText(f != null ? aspectOf(f.w, f.h) : aspectOf(wantW, wantH));
        chipRes.setText(f != null ? f.w + "x" + f.h : wantW + "x" + wantH);
        chipFps.setText((f != null ? f.fps : wantFps) + " FPS");
        chipZoom.setText(String.format(Locale.US, "%.2fx", zoom));
        chipZoom.setTextColor(zoom > 1.001f ? DIM : OFF);
        chipMirror.setTextColor(mirror ? INK : OFF);
        chipFollow.setTextColor(follow ? INK : OFF);
        chipFollow.setVisibility(pc ? View.VISIBLE : View.GONE);     // the PC does the following
        chipAuto.setTextColor(autoShade ? INK : OFF);
        boolean showProfile = pc && !profiles.isEmpty();
        chipProfile.setVisibility(showProfile ? View.VISIBLE : View.GONE);
        chipProfile.setText(profile.isEmpty() ? "PROFILE" : profile);
        if (!showProfile && profileMenu != null) profileMenu.dismiss();

        String s;
        int col;
        if (error != null) {
            s = error;
            col = RED;
        } else if (!permitted) {
            s = "camera permission needed";
            col = RED;
        } else if (f == null) {
            s = "starting camera";
            col = DIM;
        } else {
            s = pc ? "pc connected" : "waiting for pc (usb)";
            col = pc ? GREEN : DIM;
            if (f.highSpeed) s += "   sensor " + f.camFps + " fps";
            if (tooDark(f)) {
                s += "   too dark for " + f.camFps + " fps - add light or use 30";
                col = RED;
            }
        }
        if (hot) {
            s = "phone is hot - lower fps or resolution   " + s;
            col = RED;
        }
        status.setText(s);
        status.setTextColor(col);
        fpsText.setText(f == null ? "" : String.format(Locale.US, "%.1f FPS", encFps));

    }

    /**
     * Auto exposure at its longest exposure for the frame rate and still searching:
     * the picture is darker than it should be. At 120 fps that is 1/120 s, and the
     * camera caps ISO in high-speed mode, so only more light (or a lower rate) helps.
     */
    private boolean tooDark(Streamer.Format f) {
        boolean searching = lightAe == 1 || lightAe == 4;    // SEARCHING, FLASH_REQUIRED
        return f.highSpeed && searching && lightExp >= 0.9e9 / f.camFps;
    }

    // ---------------------------------------------------------------- auto shade

    private final Runnable autoShadeRun = () -> {
        if (autoShade && !shaded) toggleShade();
    };

    /** Any touch restarts the auto-shade countdown (4.2 s). */
    private void touched() {
        ui.removeCallbacks(autoShadeRun);
        if (autoShade && !shaded) ui.postDelayed(autoShadeRun, AUTO_SHADE_MS);
    }

    private final Runnable hideHud = () -> hud(false);

    private void wake() {
        if (shaded) return;
        hud(true);
        ui.removeCallbacks(hideHud);
        ui.postDelayed(hideHud, HUD_MS);
    }

    private void hud(boolean on) {
        for (View v : new View[]{top, foot}) {
            v.animate().cancel();
            if (on) {
                v.setVisibility(View.VISIBLE);
                v.animate().alpha(1f).setDuration(150);
            } else {
                v.animate().alpha(0f).setDuration(300).withEndAction(() -> v.setVisibility(View.GONE));
            }
        }
    }

    /** The splash as large as the screen allows: most of its width, on whole 8 px steps of
     * the pixel font so it stays crisp, and never wider than the screen held upright. */
    private void sizeSplash() {
        View root = (View) shadeText.getParent();
        int w = root.getWidth(), h = root.getHeight();
        if (w == 0 || h == 0) return;
        Paint p = new Paint();
        p.setTypeface(pixel);
        p.setTextSize(80);
        float at80 = p.measureText(SPLASH);
        float target = Math.min(w, h * 1.6f) * 0.8f;
        float px = (float) Math.floor(80 * target / at80 / 8f) * 8f;
        shadeText.setTextSize(TypedValue.COMPLEX_UNIT_PX, Math.max(16f, px));
    }

    /** After the shade is black, the splash holds a moment and fades out to pure black,
     * so no text sits on the OLED for hours. */
    private final Runnable splashOut = () -> {
        ValueAnimator a = ValueAnimator.ofFloat(shadeText.getAlpha(), 0f);
        a.setDuration(SPLASH_OUT_MS);
        a.setInterpolator(new AccelerateDecelerateInterpolator());
        a.addUpdateListener(v -> shadeText.setAlpha((float) v.getAnimatedValue()));
        splashFade = a;
        a.start();
    };

    /**
     * Fade to black over 1.5 s; coming back is quick. With LIGHT off the panel is then turned
     * down too (which also dims Android's camera dot); that only happens while the picture is
     * black, so the step is never seen. With LIGHT on the dot stays at full brightness.
     */
    private void toggleShade() {
        shaded = !shaded;
        if (shadeFade != null) shadeFade.cancel();
        ui.removeCallbacks(splashOut);
        if (splashFade != null) splashFade.cancel();
        float from = shade.getVisibility() == View.VISIBLE ? shade.getAlpha() : 0f;
        final float textFrom = shadeText.getVisibility() == View.VISIBLE ? shadeText.getAlpha() : 0f;
        shade.setVisibility(View.VISIBLE);
        shadeText.setVisibility(View.VISIBLE);
        if (shaded) {
            ui.removeCallbacks(hideHud);
            ui.removeCallbacks(autoShadeRun);
            hud(false);
            sizeSplash();
        } else {
            lowBrightness(false);
            touched();
        }
        final boolean toBlack = shaded;
        ValueAnimator a = ValueAnimator.ofFloat(from, toBlack ? 1f : 0f);
        a.setDuration(toBlack ? SHADE_FADE_MS : UNSHADE_MS);
        a.setInterpolator(new AccelerateDecelerateInterpolator());
        a.addUpdateListener(v -> {
            float t = (float) v.getAnimatedValue();
            shade.setAlpha(t);
            // the splash fades in with the shade, and out with it (never brighter than it was)
            shadeText.setAlpha(toBlack ? t : Math.min(textFrom, t));
        });
        a.addListener(new AnimatorListenerAdapter() {
            private boolean cancelled;

            @Override
            public void onAnimationCancel(Animator anim) {
                cancelled = true;
            }

            @Override
            public void onAnimationEnd(Animator anim) {
                if (cancelled) return;
                if (toBlack) {
                    if (!lightOn) lowBrightness(true);
                    ui.postDelayed(splashOut, SPLASH_HOLD_MS);
                } else {
                    shade.setVisibility(View.GONE);
                    shadeText.setVisibility(View.GONE);
                    wake();
                }
            }
        });
        shadeFade = a;
        a.start();
        paint();
    }

    private void lowBrightness(boolean low) {
        WindowManager.LayoutParams lp = getWindow().getAttributes();
        lp.screenBrightness = low ? 0.01f : WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE;
        getWindow().setAttributes(lp);
    }

    // ================================================================ profiles (kept on the PC)

    private void sendProfile(String what, String name, String to) {
        JSONObject o = new JSONObject();
        try {
            o.put("do", what);
            o.put("name", name);
            if (to != null) o.put("to", to);
        } catch (JSONException ignored) {
        }
        link.sendJson('P', o.toString());
    }

    private TextView menuRow(String label, int color, View.OnClickListener tap) {
        TextView t = text(label, color, 15);
        t.setPadding(dp(16), dp(12), dp(24), dp(12));
        if (tap != null) {
            TypedValue tv = new TypedValue();
            getTheme().resolveAttribute(android.R.attr.selectableItemBackground, tv, true);
            t.setBackgroundResource(tv.resourceId);
            t.setOnClickListener(tap);
        }
        return t;
    }

    /** The profile list (forName == null), or what can be done with one profile: holding a
     * name in the list moves on to that page, the phone's version of the PC's right-click. */
    private void showProfiles(String forName) {
        if (profileMenu != null) profileMenu.dismiss();
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(0, dp(6), 0, dp(6));
        ScrollView scroll = new ScrollView(this);
        scroll.addView(box);
        PopupWindow pop = new PopupWindow(scroll, ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT, true);
        if (forName == null) {
            for (String name : profiles) {
                TextView row = menuRow((name.equals(profile) ? "> " : "   ") + name, INK, v -> {
                    sendProfile("load", name, null);
                    pop.dismiss();
                });
                row.setOnLongClickListener(v -> {
                    v.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS);
                    showProfiles(name);
                    return true;
                });
                box.addView(row);
            }
            box.addView(menuRow("hold a name: save, rename, delete", OFF, null));
        } else {
            box.addView(menuRow(forName, DIM, null));
            box.addView(menuRow("   save into '" + forName + "'", INK, v -> {
                sendProfile("save", forName, null);
                pop.dismiss();
            }));
            box.addView(menuRow("   save as new...", INK, v -> {
                pop.dismiss();
                askName("save as", "", n -> sendProfile("save_as", n, null));
            }));
            box.addView(menuRow("   rename...", INK, v -> {
                pop.dismiss();
                askName("rename to", forName, n -> sendProfile("rename", forName, n));
            }));
            if (profiles.size() > 1) {
                box.addView(menuRow("   delete '" + forName + "'", RED, v -> {
                    sendProfile("delete", forName, null);
                    pop.dismiss();
                }));
            }
            box.addView(menuRow("<  back", DIM, v -> showProfiles(null)));
        }
        pop.setBackgroundDrawable(new ColorDrawable(0xFF141414));
        pop.setElevation(dp(8));
        pop.setOutsideTouchable(true);
        pop.setOnDismissListener(() -> {
            if (profileMenu == pop) profileMenu = null;
            wake();
            touched();
        });
        profileMenu = pop;
        ui.removeCallbacks(hideHud);
        ui.removeCallbacks(autoShadeRun);
        // above the chip (it sits at the bottom edge), scrolling when the list is taller
        int any = View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED);
        box.measure(any, any);
        int[] at = new int[2];
        chipProfile.getLocationInWindow(at);
        View root = (View) chipProfile.getRootView();
        int w = box.getMeasuredWidth(), h = Math.min(box.getMeasuredHeight(), at[1] - dp(16));
        pop.setWidth(w);
        pop.setHeight(h);
        int x = Math.max(dp(8), Math.min(at[0], root.getWidth() - w - dp(8)));
        pop.showAtLocation(chipProfile, Gravity.NO_GRAVITY, x, at[1] - h - dp(4));
    }

    private void askName(String title, String initial, Consumer<String> done) {
        EditText field = new EditText(this);
        field.setSingleLine(true);
        field.setInputType(InputType.TYPE_CLASS_TEXT);
        field.setImeOptions(EditorInfo.IME_ACTION_DONE);
        field.setTypeface(font);
        field.setText(initial);
        field.selectAll();
        AlertDialog d = new AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
                .setTitle(title)
                .setView(field)
                .setPositiveButton("OK", (dlg, which) -> {
                    String n = field.getText().toString().trim();
                    if (!n.isEmpty()) done.accept(n);
                })
                .setNegativeButton("CANCEL", null)
                .create();
        field.setOnEditorActionListener((v, action, ev) -> {
            if (action != EditorInfo.IME_ACTION_DONE) return false;
            d.getButton(AlertDialog.BUTTON_POSITIVE).performClick();
            return true;
        });
        d.setOnDismissListener(dlg -> {
            immersive();
            wake();
            touched();
        });
        d.getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_VISIBLE);
        ui.removeCallbacks(hideHud);
        ui.removeCallbacks(autoShadeRun);
        d.show();
        field.requestFocus();
    }

    // ================================================================ pickers

    private void pick(View anchor, List<String> labels, int current, IntConsumer onPick) {
        PopupMenu pm = new PopupMenu(this, anchor);
        for (int i = 0; i < labels.size(); i++) {
            String s = (i == current ? "> " : "   ") + labels.get(i);
            SpannableString sp = new SpannableString(s);
            sp.setSpan(new TypefaceSpan(font), 0, s.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
            pm.getMenu().add(0, i, i, sp);
        }
        pm.setOnMenuItemClickListener(item -> {
            onPick.accept(item.getItemId());
            return true;
        });
        pm.setOnDismissListener(m -> {
            wake();
            touched();
        });
        pm.show();
        ui.removeCallbacks(hideHud);
        ui.removeCallbacks(autoShadeRun);
    }

    private void pickCam() {
        List<Streamer.Cam> cams = streamer.cams;
        List<String> labels = new ArrayList<>();
        int cur = -1;
        for (int i = 0; i < cams.size(); i++) {
            Streamer.Cam c = cams.get(i);
            Streamer.Mode big = c.modes.get(0);
            labels.add(camLabel(c) + "   up to " + big.w + "x" + big.h);
            if (c.id.equals(camId)) cur = i;
        }
        pick(chipCam, labels, cur, i -> setConfig(cams.get(i).id, wantW, wantH, wantFps));
    }

    static String aspectOf(int w, int h) {
        double r = (double) w / h;
        int best = 0;
        for (int i = 1; i < ASPECT_VALUES.length; i++) {
            if (Math.abs(ASPECT_VALUES[i] - r) < Math.abs(ASPECT_VALUES[best] - r)) best = i;
        }
        if (Math.abs(ASPECT_VALUES[best] - r) / ASPECT_VALUES[best] < 0.02) return ASPECT_NAMES[best];
        int a = w, b = h;
        while (b != 0) {
            int t = a % b;
            a = b;
            b = t;
        }
        return (w / a) + ":" + (h / a);
    }

    private String currentAspect() {
        Streamer.Format f = fmt;
        return f != null ? aspectOf(f.w, f.h) : aspectOf(wantW, wantH);
    }

    private void pickAspect() {
        Streamer.Cam c = streamer.find(camId);
        if (c == null) return;
        List<String> aspects = new ArrayList<>();
        List<Double> values = new ArrayList<>();
        for (Streamer.Mode m : c.modes) {
            String a = aspectOf(m.w, m.h);
            if (!aspects.contains(a)) {
                aspects.add(a);
                values.add((double) m.w / m.h);
            }
        }
        // narrow to wide
        List<Integer> order = new ArrayList<>();
        for (int i = 0; i < aspects.size(); i++) order.add(i);
        order.sort((x, y) -> Double.compare(values.get(x), values.get(y)));
        List<String> sorted = new ArrayList<>();
        for (int i : order) sorted.add(aspects.get(i));
        int cur = sorted.indexOf(currentAspect());
        pick(chipAspect, sorted, cur, i -> setAspect(c, sorted.get(i)));
    }

    /** The size in this aspect nearest the current height, preferring ones that keep the fps. */
    private void setAspect(Streamer.Cam c, String aspect) {
        Streamer.Format f = fmt;
        int h = f != null ? f.h : wantH, fps = f != null ? f.fps : wantFps;
        Streamer.Mode best = null;
        for (Streamer.Mode m : c.modes) {
            if (!aspectOf(m.w, m.h).equals(aspect)) continue;
            if (best == null) {
                best = m;
                continue;
            }
            boolean keeps = m.max() >= fps, bestKeeps = best.max() >= fps;
            if (keeps != bestKeeps) {
                if (keeps) best = m;
            } else if (Math.abs(m.h - h) < Math.abs(best.h - h)
                    || (Math.abs(m.h - h) == Math.abs(best.h - h) && m.h > best.h)) {
                best = m;
            }
        }
        if (best != null) setConfig(c.id, best.w, best.h, fps);
    }

    private void pickRes() {
        Streamer.Cam c = streamer.find(camId);
        if (c == null) return;
        Streamer.Format f = fmt;
        String aspect = currentAspect();
        List<Streamer.Mode> modes = new ArrayList<>();
        for (Streamer.Mode m : c.modes) if (aspectOf(m.w, m.h).equals(aspect)) modes.add(m);
        if (modes.isEmpty()) modes.addAll(c.modes);
        List<String> labels = new ArrayList<>();
        int cur = -1;
        for (int i = 0; i < modes.size(); i++) {
            Streamer.Mode m = modes.get(i);
            labels.add(m.w + "x" + m.h + "   " + m.max() + " fps max");
            if (f != null ? (m.w == f.w && m.h == f.h) : (m.w == wantW && m.h == wantH)) cur = i;
        }
        pick(chipRes, labels, cur, i -> {
            Streamer.Mode m = modes.get(i);
            setConfig(c.id, m.w, m.h, wantFps);
        });
    }

    private void pickFps() {
        Streamer.Cam c = streamer.find(camId);
        Streamer.Format f = fmt;
        if (c == null) return;
        Streamer.Mode m = f != null ? c.mode(f.w, f.h) : c.mode(wantW, wantH);
        if (m == null) return;
        List<Integer> rates = new ArrayList<>(m.rates);
        List<String> labels = new ArrayList<>();
        int cur = -1;
        for (int i = 0; i < rates.size(); i++) {
            int r = rates.get(i);
            labels.add(r + " FPS" + (m.normal.contains(r) ? "" : "   high-speed sensor"));
            if (f != null && r == f.fps) cur = i;
        }
        pick(chipFps, labels, cur, i -> setConfig(c.id, m.w, m.h, rates.get(i)));
    }

    // ================================================================ views

    /** Root view: owns the gestures. Chips are clickable children and take their own taps. */
    private final class Stage extends FrameLayout {
        private final ScaleGestureDetector scale;
        private final GestureDetector gestures;

        Stage(Context c) {
            super(c);
            scale = new ScaleGestureDetector(c, new ScaleGestureDetector.SimpleOnScaleGestureListener() {
                @Override
                public boolean onScale(ScaleGestureDetector d) {
                    if (shaded) return false;
                    zoomBy(d.getScaleFactor(), d.getFocusX(), d.getFocusY());
                    wake();
                    return true;
                }
            });
            scale.setQuickScaleEnabled(false);      // double-tap is the shade, never a zoom
            gestures = new GestureDetector(c, new GestureDetector.SimpleOnGestureListener() {
                @Override
                public boolean onDown(MotionEvent e) {
                    return true;
                }

                @Override
                public boolean onSingleTapConfirmed(MotionEvent e) {
                    wake();         // controls; a single tap never changes anything
                    return true;
                }

                @Override
                public boolean onDoubleTap(MotionEvent e) {
                    toggleShade();
                    return true;
                }

                @Override
                public boolean onScroll(MotionEvent e1, MotionEvent e2, float dx, float dy) {
                    if (shaded || scale.isInProgress() || e2.getPointerCount() > 1) return false;
                    panBy(-dx, -dy);
                    wake();
                    return true;
                }

                @Override
                public void onLongPress(MotionEvent e) {
                    if (shaded) return;
                    resetView();
                    performHapticFeedback(HapticFeedbackConstants.LONG_PRESS);
                    wake();
                }
            });
        }

        @Override
        public boolean onTouchEvent(MotionEvent e) {
            scale.onTouchEvent(e);
            gestures.onTouchEvent(e);
            touched();
            return true;
        }
    }

    /** Dims what is outside the streamed crop while zoomed in. */
    /** The boot animation: the project page's camera, played once over black when the app opens,
     *  then faded away. The frames are assets/splash/NN.png, rendered from the animation's source
     *  by make_site.py; order.txt gives the frames a second, then the pose each frame shows.
     *  The camera starts underneath meanwhile, so the PC is not kept waiting. */
    private static final class Boot extends View {
        private final Paint paint = new Paint(Paint.FILTER_BITMAP_FLAG);
        private final RectF box = new RectF();
        private final BitmapFactory.Options reuse = new BitmapFactory.Options();
        private final Runnable done;
        private int[] order = new int[0];
        private int fps = 25, shown = -1;
        private Bitmap frame;
        private long start;
        private boolean leaving;

        Boot(Context c, Runnable done) {
            super(c);
            this.done = done;
            setBackgroundColor(BG);
            reuse.inMutable = true;
            try (Scanner s = new Scanner(c.getAssets().open("splash/order.txt"))) {
                fps = Math.max(1, s.nextInt());
                List<Integer> poses = new ArrayList<>();
                while (s.hasNextInt()) poses.add(s.nextInt());
                order = new int[poses.size()];
                for (int i = 0; i < order.length; i++) order[i] = poses.get(i);
            } catch (Exception e) {
                order = new int[0];
            }
        }

        private Bitmap load(int pose, Bitmap into) {
            reuse.inBitmap = into;              // the same memory for every frame
            try (InputStream in = getContext().getAssets().open(String.format(Locale.US, "splash/%02d.png", pose))) {
                return BitmapFactory.decodeStream(in, null, reuse);
            } catch (IOException | IllegalArgumentException e) {
                return null;
            }
        }

        @Override
        protected void onDraw(Canvas canvas) {
            long now = SystemClock.uptimeMillis();
            if (start == 0) start = now;
            int i = (int) ((now - start) * fps / 1000);
            if (i >= order.length) {
                i = order.length - 1;
                leave();
            }
            if (i >= 0 && order[i] != shown) {
                Bitmap b = load(order[i], frame);
                if (b == null && frame != null) b = load(order[i], null);
                if (b != null) frame = b;
                shown = order[i];
            }
            if (frame != null) {
                // half the screen's shorter side, in the middle
                float h = Math.min(getWidth(), getHeight()) * 0.5f, w = h * frame.getWidth() / frame.getHeight();
                box.set((getWidth() - w) / 2f, (getHeight() - h) / 2f, (getWidth() + w) / 2f, (getHeight() + h) / 2f);
                canvas.drawBitmap(frame, null, box, paint);
            }
            if (!leaving) postInvalidateOnAnimation();
        }

        private void leave() {
            if (leaving) return;
            leaving = true;
            animate().alpha(0f).setDuration(300).withEndAction(() -> {
                setVisibility(GONE);
                frame = null;
                done.run();
            });
        }
    }

    private static final class Veil extends View {
        private final RectF win = new RectF();
        private final Paint paint = new Paint();
        private boolean on;

        Veil(Context c) {
            super(c);
            paint.setColor(0xB0000000);
        }

        void set(boolean on, float l, float t, float r, float b) {
            this.on = on;
            win.set(l, t, r, b);
            invalidate();
        }

        @Override
        protected void onDraw(Canvas c) {
            if (!on) return;
            float w = getWidth(), h = getHeight();
            c.drawRect(0, 0, w, win.top, paint);
            c.drawRect(0, win.bottom, w, h, paint);
            c.drawRect(0, win.top, win.left, win.bottom, paint);
            c.drawRect(win.right, win.top, w, win.bottom, paint);
        }
    }
}
