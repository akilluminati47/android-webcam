package io.github.akilluminati47.androidwebcam;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.DataInputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Loopback-only TCP server for the PC. The PC reaches it through `adb forward`
 * (USB, or wireless debugging), so nothing is exposed on the network.
 *
 * Every message is: 1 byte type, 4 byte big-endian payload length, payload.
 *   phone -> PC   H hello (JSON: cameras and their modes)
 *                 F format (JSON: what is streaming now, rotation;
 *                   paused + error while the camera is not streaming)
 *                 V video  (8 byte pts in us, 1 byte flags [1 key, 2 config], H.264 Annex B)
 *                 S view   (JSON: zoom/pan/mirror/follow changed on the phone)
 *                 P profile action picked on the phone (JSON: do = load|save|save_as|rename|delete,
 *                   name, to)
 *   PC -> phone   C config (JSON: cam, w, h, fps)
 *                 S view   (JSON)
 *                 K key frame request: the queued video is dropped, the key frame goes out next
 *                 O options (JSON: light = keep the camera light bright while shaded)
 *                 P profiles (JSON: names, current)
 *                 Q quit / auto-close
 */
final class Link {
    static final int PORT = 27184;
    /** Queued messages before the PC counts as "behind"; then video skips to the next key frame. */
    private volatile int maxQueue = 12;         // video messages that may wait for the PC

    interface Listener {
        /** Messages every new PC connection gets first (hello, current format, codec config). */
        List<byte[]> greeting();
        void onClient(boolean connected);
        void onMessage(byte type, byte[] payload);
        void onBacklog();
    }

    private final Listener listener;
    private volatile boolean running;
    private volatile ServerSocket server;
    private volatile Peer peer;

    Link(Listener listener) {
        this.listener = listener;
    }

    boolean connected() {
        return peer != null;
    }

    void start() {
        running = true;
        Thread t = new Thread(this::acceptLoop, "link-accept");
        t.setDaemon(true);
        t.start();
    }

    void stop() {
        running = false;
        ServerSocket s = server;
        if (s != null) {
            try { s.close(); } catch (IOException ignored) { }
        }
        Peer p = peer;
        if (p != null) p.close();
    }

    /** The queue holds a fifth of a second of video at most: what waits longer is too old to show. */
    void setRate(int fps) {
        maxQueue = Math.max(6, fps / 5);
    }

    /** The PC asked for a key frame because the picture fell behind: what is queued is older than
     *  it wants. Dropped; the next video message out is the key frame, so it arrives live. */
    void resync() {
        Peer p = peer;
        if (p == null) return;
        p.q.removeIf(m -> m.video);
        p.waitKey = true;
    }

    void sendJson(char type, String json) {
        Peer p = peer;
        if (p != null) p.q.add(new Msg(frame((byte) type, json.getBytes(StandardCharsets.UTF_8)), false));
    }

    void sendVideo(byte[] data, long ptsUs, int flags) {
        Peer p = peer;
        if (p == null) return;
        boolean config = (flags & 2) != 0;
        if (!config) {
            if (p.q.size() > maxQueue) {
                // the PC can't keep up: drop what is queued and restart from a key frame,
                // so the picture stays live instead of lagging further behind
                p.q.removeIf(m -> m.video);
                p.waitKey = true;
                listener.onBacklog();
            }
            if (p.waitKey) {
                if ((flags & 1) == 0) return;
                p.waitKey = false;
            }
        }
        p.q.add(new Msg(video(data, ptsUs, flags), !config));
    }

    static byte[] frame(byte type, byte[] payload) {
        byte[] b = new byte[5 + payload.length];
        b[0] = type;
        putInt(b, 1, payload.length);
        System.arraycopy(payload, 0, b, 5, payload.length);
        return b;
    }

    static byte[] json(char type, String json) {
        return frame((byte) type, json.getBytes(StandardCharsets.UTF_8));
    }

    static byte[] video(byte[] data, long ptsUs, int flags) {
        byte[] b = new byte[5 + 9 + data.length];
        b[0] = 'V';
        putInt(b, 1, 9 + data.length);
        for (int i = 0; i < 8; i++) b[5 + i] = (byte) (ptsUs >>> (56 - 8 * i));
        b[13] = (byte) flags;
        System.arraycopy(data, 0, b, 14, data.length);
        return b;
    }

    private static void putInt(byte[] b, int at, int v) {
        b[at] = (byte) (v >>> 24);
        b[at + 1] = (byte) (v >>> 16);
        b[at + 2] = (byte) (v >>> 8);
        b[at + 3] = (byte) v;
    }

    private void acceptLoop() {
        while (running) {
            try {
                if (server == null) {
                    ServerSocket s = new ServerSocket();
                    s.setReuseAddress(true);
                    s.bind(new InetSocketAddress(InetAddress.getByName("127.0.0.1"), PORT));
                    server = s;
                }
                Socket s = server.accept();
                s.setTcpNoDelay(true);
                Peer p = new Peer(s);
                for (byte[] g : listener.greeting()) p.q.add(new Msg(g, false));
                Peer old = peer;
                peer = p;               // the newest PC connection wins
                if (old != null) old.close();
                p.start();
                listener.onClient(true);
            } catch (IOException e) {
                ServerSocket s = server;
                server = null;
                if (s != null) {
                    try { s.close(); } catch (IOException ignored) { }
                }
                if (!running) break;
                try { Thread.sleep(1000); } catch (InterruptedException ie) { break; }
            }
        }
    }

    private static final class Msg {
        final byte[] b;
        final boolean video;

        Msg(byte[] b, boolean video) {
            this.b = b;
            this.video = video;
        }
    }

    private final class Peer {
        final Socket s;
        final LinkedBlockingQueue<Msg> q = new LinkedBlockingQueue<>();
        final AtomicBoolean open = new AtomicBoolean(true);
        volatile boolean waitKey = true;    // every client starts on a key frame

        Peer(Socket s) {
            this.s = s;
        }

        void start() {
            Thread r = new Thread(this::readLoop, "link-read");
            r.setDaemon(true);
            r.start();
            Thread w = new Thread(this::writeLoop, "link-write");
            w.setDaemon(true);
            w.start();
        }

        void readLoop() {
            try {
                DataInputStream in = new DataInputStream(new BufferedInputStream(s.getInputStream()));
                while (open.get()) {
                    byte type = in.readByte();
                    int n = in.readInt();
                    if (n < 0 || n > (1 << 20)) break;
                    byte[] p = new byte[n];
                    in.readFully(p);
                    listener.onMessage(type, p);
                }
            } catch (IOException ignored) {
            } finally {
                close();
            }
        }

        void writeLoop() {
            try {
                OutputStream out = new BufferedOutputStream(s.getOutputStream(), 1 << 16);
                while (open.get()) {
                    Msg m = q.poll(250, TimeUnit.MILLISECONDS);
                    if (m == null) continue;
                    out.write(m.b);
                    if (q.isEmpty()) out.flush();
                }
            } catch (IOException | InterruptedException ignored) {
            } finally {
                close();
            }
        }

        void close() {
            if (!open.compareAndSet(true, false)) return;
            try { s.close(); } catch (IOException ignored) { }
            q.clear();
            if (peer == this) {
                peer = null;
                listener.onClient(false);
            }
        }
    }
}
