<p align="center">
  <img src="icon.png" width="128" alt="Android Webcam icon: two pixel-art cameras">
</p>

<h1 align="center">Android Webcam</h1>

<p align="center">
  <b>Free software that keeps spare phones out of the heap.</b><br>
  Stream or videochat with the phone you already own. You can tell everybody.
</p>

<p align="center">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-7fff7f?style=flat-square">
  <img alt="Windows 10/11" src="https://img.shields.io/badge/PC-Windows%2010%20%2F%2011-7fffff?style=flat-square">
  <img alt="Android 10+" src="https://img.shields.io/badge/phone-Android%2010%2B-7fff7f?style=flat-square">
  <img alt="Up to 120 fps" src="https://img.shields.io/badge/up%20to-120%20fps-ff7f7f?style=flat-square">
  <img alt="No accounts, no telemetry" src="https://img.shields.io/badge/accounts%20%2F%20telemetry-none-e8e8e8?style=flat-square">
</p>

---

Android Webcam turns an Android phone into a real camera on your PC, over the USB cable. OBS, Discord, Zoom and browsers list it as **Android Webcam**.

It is deliberately plain. The feed fills the window, the true measured frame rate sits in the corner, and the controls are a thin overlay that fades away.

| | |
| --- | --- |
| **Raw picture** | Full color, straight from the phone's hardware encoder. No filters, no effects, no "enhancements". |
| **Really fast** | 60 and 120 fps on phones that offer a high-speed camera mode, with no root. |
| **Honest numbers** | The fps shown is what arrives, not what was asked for. |
| **Frame it once** | Pan, zoom and mirror from the PC or the phone; both stay in step, and OBS gets exactly that crop. |
| **Shade** | Double-tap the phone and its screen fades to black while the stream keeps running. |
| **Private by design** | The stream travels down the cable through adb. Nothing listens on the network. No accounts, no telemetry. |
| **Small** | One Python viewer, a 240 KB camera driver, an 860 KB phone app with no libraries. |

## Quick start

You need Windows, Python 3.10+ and adb ([Android platform-tools](https://developer.android.com/tools/releases/platform-tools); Android Studio includes it).

```
git clone https://github.com/akilluminati47/android-webcam
cd android-webcam
pip install opencv-python pillow pyvirtualcam av pystray
python android_webcam.py
```

Then, once:

1. **On the phone:** Settings > About phone > Software information, tap **Build number** 7 times, then turn on **Developer options > USB debugging**. Plug the phone in and tap **Allow**.
2. **MENU > INSTALL PHONE APP** puts the app on the phone.
3. **MENU > INSTALL CAMERA** adds the Android Webcam camera to Windows. It installs for your Windows user only, so it needs no administrator rights.

Both installs use the ready-made files in [`prebuilt/`](prebuilt), so nothing has to be compiled. You can build them yourself instead (see [Build it yourself](#build-it-yourself)).

From then on, opening Android Webcam opens the app on the phone and starts streaming. If the cable comes out or the phone app closes, it keeps retrying until the phone is back. Turn that off in MENU > SETTINGS ("Start phone app on launch").

## In OBS

Add a **Video Capture Device** and pick **Android Webcam**.

OBS gets exactly the canvas you picked: the resolution and frame rate on the bottom line, panned and zoomed the way you framed it, never with black bars. A phone held upright gives a tall picture; the canvas keeps its shape and you drag it up or down to frame yourself.

- While Android Webcam is stopped, the camera shows black. While it is closed, the camera shows the last picture, darkened.
- OBS can open the camera before or after Android Webcam starts; the camera remembers the last canvas.
- If you change the resolution while OBS has the camera open, OBS keeps its old size and gets the new picture scaled to fill it. Right-click the source in OBS > Properties > OK to take the new size.
- An OBS run as administrator will not see the camera, because it is installed per user.
- Without the camera installed, Android Webcam falls back to OBS's own "OBS Virtual Camera".

Windows Settings > Bluetooth & devices > Cameras does not list it. That page only shows Media Foundation cameras, and this is a DirectShow camera (OBS Virtual Camera is not listed there either).

## How fast?

Measured on a Galaxy S20+ front camera over USB:

| Resolution | FPS |
| --- | --- |
| 1920x1080, 1920x824, 1280x720 | 30, **60, 120** |
| everything else, up to 3648x2736 | 15, 24, 30 |

No root and no patches. Above 30 fps the app uses Android's high-speed camera mode, which every app may use. Samsung keeps 4K60 and 240 fps for its own camera app. The phone app lists exactly what your phone offers, so other phones show their own numbers.

**60 and 120 need light.** In high-speed mode each frame is exposed for at most 1/120 s and the phone caps the ISO, so a dim room comes out dark and grainy. The phone says "too dark for 120 fps" when that happens. A lamp on your face fixes it. Otherwise use 30 fps, where the camera can expose four times longer and uses its best noise reduction.

## Using it

### On the PC

Click the window or press **Space** to start and stop. Move the mouse to bring the overlay back.

**Drag** to pan, **mouse wheel** to zoom (1x-4x), **double-click** to reset. A small map shows which part of the frame is in view.

Bottom line, left to right:

- **START / STOP**
- **PHONE FRONT 1** / **CAM n** - the source: the phone app (each phone camera is listed) or a Windows camera 0-9.
- **aspect** (16:9, 4:3, ...) - pick a shape; the resolution list then only shows that shape.
- **resolution**, **FPS** - with the phone these are its real modes, and it switches in place.
- **zoom** - click to reset the view.
- **profile name** - click to switch profile; right-click to save into it, save as new, rename or delete.
- **MIRROR** - flip left/right.
- **MENU** - save a profile, install the phone app or the camera, settings, about.

Settings: start with Windows, close to the system tray, start the phone app on launch, and **Phone light on while shaded** (below).

| Key | Does |
| --- | --- |
| Space | start / stop |
| M | mirror |
| R | reset pan/zoom |
| F / F11 | fullscreen |
| 1-9 | switch profile (alphabetical order) |
| Esc | close menu / leave fullscreen |

The last profile you used loads on startup. `profiles.json`, `capabilities.json` and `settings.json` are created next to `android_webcam.py`.

### On the phone

The phone shows exactly the crop OBS gets.

- **Double-tap** - shade. The screen fades to black over 1.5 seconds, shows "Shade Activated . ." for a moment, then goes fully black. The stream keeps running. Double-tap again to see the camera.
- **Hold** - reset to the whole picture. **Pinch** - zoom. **Drag** - pan. These move the PC view too, and the PC's moves show on the phone.
- **Tap** - show the controls: camera, aspect, resolution, FPS, zoom, **AUTO SHADE** (shades after 4.2 s without a touch) and **MIRROR**. The top line shows the connection, the sensor mode and the fps the phone encodes.

**The camera light.** The green dot is Android's own, shown whenever any app uses the camera; apps cannot move or recolour it. The PC setting "Phone light on while shaded" (on by default) keeps the screen at its normal brightness while shaded, so the dot stays bright. Turned off, the shade also turns the panel down, which dims the dot too.

The stream runs while the app is on screen (shaded is fine). Android's wireless debugging works the same way if you would rather not use the cable.

## Build it yourself

**Phone app.** No Gradle, just the Android SDK and a JDK (Android Studio's bundled one is found automatically):

```
python android/build.py --install
```

It is plain Java with no libraries: Camera2 straight into the hardware H.264 encoder, sent over a loopback socket.

**Camera.** Needs Visual Studio Build Tools with C++:

```
python camera/build.py --install
```

`python camera/build.py --uninstall` removes the camera.

## What is in here

| Path | What |
| --- | --- |
| `android_webcam.py` | The Windows viewer, and the sender for the camera other apps see. |
| `phonelink.py` | PC side of the phone link: adb, socket, H.264 decode. |
| `camdevice.py` | Installs the camera for your user and sends frames to it. |
| `camera/` | The Android Webcam camera, a DirectShow driver. |
| `android/` | The phone app. |
| `prebuilt/` | Ready-made phone app (`.apk`) and camera (`.dll`). |

Some internal names (the phone package, a few file and registry names) still read `camcam`, the project's working title.

## License and credits

Code: MIT, see [LICENSE](LICENSE).

- **Fusion Pixel Font** (headers) - `fonts/fusion-pixel-8px-monospaced-latin.ttf`, from the [akilluminati47/fusion-pixel-font](https://github.com/akilluminati47/fusion-pixel-font) fork of TakWolf's font. OFL-1.1, see `fonts/LICENSE-FusionPixel-OFL.txt`.
- **RIPPS2 Sleek Case** (detail text) - `fonts/RIPPS2Sleek-BoldCase.ttf`, from [akilluminati47/RIPPS2-fonts](https://github.com/akilluminati47/RIPPS2-fonts). OFL-1.1, see `fonts/LICENSE-RIPPS2-OFL.txt`.
- **softcam** by tshino - the base of `camera/src`. MIT, see `camera/LICENSE-softcam`. Changed here: own name and class ID, a default format so it works before the viewer starts, per-user registration, real-time frame timestamps, scaling when sizes differ. Its `baseclasses` are Microsoft's DirectShow sample base classes, MIT.

Made by [akilluminati47](https://github.com/akilluminati47).
