<p align="center">
  <img src="icon.png" width="128" alt="Android Webcam icon">
</p>

<h1 align="center">Android Webcam</h1>

<p align="center">
  <b>Free software that keeps spare phones out of the heap.</b><br>
  Your Android phone, as a webcam on Windows, over USB.
</p>

<p align="center">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-7fff7f?style=flat-square">
  <img alt="Windows 10/11" src="https://img.shields.io/badge/PC-Windows%2010%20%2F%2011-7fffff?style=flat-square">
  <img alt="Android 10+" src="https://img.shields.io/badge/phone-Android%2010%2B-7fff7f?style=flat-square">
  <img alt="Up to 120 fps" src="https://img.shields.io/badge/up%20to-120%20fps-ff7f7f?style=flat-square">
</p>

<p align="center"><a href="https://akilluminati47.github.io/android-webcam/">akilluminati47.github.io/android-webcam</a></p>

---

- **Raw picture.** No filters, no effects.
- **Up to 120 fps.** No root.
- **True fps shown.** What arrives, not what was asked.
- **Pan, zoom, mirror.** From PC or phone. OBS gets that crop.
- **Shade.** Double-tap the phone: screen goes black, stream keeps going.
- **Private.** Cable only. No accounts, no telemetry.

## Get it

Needs Windows, Python 3.10+ and [adb](https://developer.android.com/tools/releases/platform-tools).

```
git clone https://github.com/akilluminati47/android-webcam
cd android-webcam
pip install opencv-python pillow pyvirtualcam av pystray
python android_webcam.py
```

Once:

1. Phone: turn on **USB debugging** (Settings > About phone > Software information, tap **Build number** 7 times, then Developer options). Plug in, tap **Allow**.
2. **MENU > INSTALL PHONE APP**
3. **MENU > INSTALL CAMERA** (no admin needed)

After that it starts the phone app and streams by itself.

## OBS

Add a **Video Capture Device**, pick **Android Webcam**. Discord, Zoom and browsers work the same way.

- The size and fps on the bottom line are what OBS gets. No black bars.
- Changed the size while OBS was open? OBS source > Properties > OK.
- OBS run as administrator will not see it.
- Not listed in Windows Settings > Cameras (that page skips DirectShow cameras).

## Speed

Galaxy S20+ front camera, measured:

| Resolution | FPS |
| --- | --- |
| 1920x1080, 1920x824, 1280x720 | 30, **60, 120** |
| everything else, up to 3648x2736 | 15, 24, 30 |

Other phones show their own modes. **60 and 120 need good light**; in a dim room use 30.

## Controls

**PC**

| Do | Get |
| --- | --- |
| Click / Space | start, stop |
| Wheel, Left / Right keys | zoom (Shift: bigger steps) |
| Drag when zoomed | pan |
| Double-click / R | reset view |
| Click the zoom number | slider, or type a value |
| Click the profile name | switch profile |
| Right-click a profile name | save, rename, delete |
| M | mirror |
| F / F11 | fullscreen |
| 1-9 | profiles |

**Phone**

| Do | Get |
| --- | --- |
| Double-tap | shade on / off |
| Pinch | zoom |
| Drag when zoomed | pan |
| Hold | reset view |
| Tap | controls |

MENU > SETTINGS: start with Windows, close to tray, start phone app on launch, phone light on while shaded.

## Build it yourself

Ready-made files are in [`prebuilt/`](prebuilt). To build your own:

```
python android/build.py --install
python camera/build.py --install
```

Phone app: Android SDK + JDK, no Gradle. Camera: Visual Studio Build Tools with C++. `python camera/build.py --uninstall` removes the camera.

## Credits

Code: MIT, see [LICENSE](LICENSE).

- [Fusion Pixel Font](https://github.com/akilluminati47/fusion-pixel-font) (fork of TakWolf's), OFL-1.1.
- [RIPPS2 Sleek Case](https://github.com/akilluminati47/RIPPS2-fonts), OFL-1.1.
- [softcam](https://github.com/tshino/softcam) by tshino, MIT: the base of `camera/src`.

Made by [akilluminati47](https://github.com/akilluminati47).
