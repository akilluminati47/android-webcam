<p align="center">
  <img src="icon.png" width="128" alt="uAndroid Webcam icon">
</p>

<h1 align="center">uAndroid Webcam</h1>

<p align="center">
  <b>Free software that keeps spare phones out of the heap.</b><br>
  Your Android phone, as a webcam on Windows, over USB.
</p>

<p align="center">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-7fff7f?style=flat-square">
  <img alt="Windows 10/11" src="https://img.shields.io/badge/PC-Windows%2010%20%2F%2011-7fffff?style=flat-square">
  <img alt="Android 10+" src="https://img.shields.io/badge/phone-Android%2010%2B-7fff7f?style=flat-square">
  <img alt="True fps, up to 120" src="https://img.shields.io/badge/true%20fps-up%20to%20120-ff7f7f?style=flat-square">
</p>

<p align="center">
  <a href="https://uandroid-webcam.pages.dev/download/uAndroid-Webcam-Setup.exe"><b>Download for Windows</b></a> &nbsp;·&nbsp;
  <a href="https://uandroid-webcam.pages.dev/download/android-webcam.apk">Phone app</a> &nbsp;·&nbsp;
  <a href="https://uandroid-webcam.pages.dev/">Website</a> &nbsp;·&nbsp;
  <a href="https://gitlab.com/akilluminati247/uandroid-webcam">Source</a>
</p>

---

- **Phone as webcam.** Android to Windows. One USB cable.
- **True fps.** Tap-in. Up to 120 in good light.
- **Raw picture.** No filters. No effects. All views.
- **One install.** PC app, phone app, camera. One go.
- **A real camera.** A Windows driver. Like any webcam.
- **Every app.** Discord, OBS, Zoom... all at once.
- **Every mode.** Every size and fps your phone has.
- **Any lens.** Front or back. Any lens it shares.
- **Profiles.** Saved setups. Pick on PC or phone.
- **Pan, zoom, mirror.** PC or phone. Apps get that crop.
- **Follow.** Tap FOLLOW. It keeps you in frame.
- **Shade.** Auto, or double-tap on the phone.
- **Tray.** Starts with Windows. Waits in the tray. MENU > SETTINGS.
- **Second life.** Old phone, new webcam. Keeps one more out of the heap.
- **Private.** No accounts. No telemetry. Free. For everyone. Forever.

## Get it

1. **[Download for Windows](https://uandroid-webcam.pages.dev/download/uAndroid-Webcam-Setup.exe)** and run it. Tick the shortcuts you want, Finish.
   Windows may warn ("protected your PC"): **More info > Run anyway**. The app isn't code-signed.
2. Phone: turn on **USB debugging** (Settings > About phone > Software information, tap **Build number** 7 times, then Developer options). Plug in, tap **Allow**.
3. **MENU > INSTALL PHONE APP**, then **MENU > INSTALL CAMERA** (one Windows prompt).

The first run downloads adb from Google (7 MB). After that it starts the phone app and streams by itself.

Updating: run the new setup; it closes the app and keeps your profiles. If the top line (or a tray notification) then says "update", click what it names under MENU once. Uninstall from Windows Settings > Apps.

Windows 10/11, 64-bit. Phone: Android 10 or newer.

## Use it

Pick **uAndroid Camera** (u for unofficial) in any app. OBS: add a **Video Capture Device**.

- The size and fps on the bottom line are offered first, then 1920x1080, 1280x720 and 640x480. No black bars.
- An app that asks for another shape gets a crop: a 4:3 picture read at 16:9 keeps its lower part (MENU > SETTINGS > Lower crop for 16:9 apps; untick for the middle). With the overlay showing, the window dims what that app doesn't get.
- Several apps at once: yes. Windows shares one stream; the first app picks the size.
- Changed the size? Reopen the camera in the app (OBS: Properties > OK).
- Had an older version? Re-add the camera in OBS.
- Windows 10, or the prompt declined: OBS only.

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
| Click | start, stop |
| Wheel, Left / Right keys | zoom (Shift: bigger steps) |
| Drag when zoomed | pan |
| Double-click | reset view |
| Click the zoom number | slider, or type a value |
| Click the profile name | switch profile |
| Right-click a profile name | save, rename, delete |
| MIRROR (bottom line) | mirror |
| FOLLOW (bottom line) | keep people in frame (pan or zoom ends it) |
| Wheel over MENU, or drag its pill | scroll the menu (when the window is too short for it) |
| F / F11 | fullscreen |
| 1-9 | profiles |
| Esc | close a menu |

**Phone**

| Do | Get |
| --- | --- |
| Double-tap | shade on / off |
| Pinch | zoom |
| Drag when zoomed | pan |
| Hold | reset view |
| Tap FOLLOW | keep people in frame (with the PC) |
| Tap | controls |
| Tap the profile name | switch profile |
| Hold a profile name | save, rename, delete |

MENU > SETTINGS: start with Windows, start in tray, close to tray, resize window to aspect ratio (no black bars at all), phone app auto-close, phone app auto-start, phone light on while shaded, lower crop for 16:9 apps.
The window always keeps the picture's shape, with black bars above and below for the overlay text (never at the sides).

## Run from source

Python 3.10+:

```
git clone https://gitlab.com/akilluminati247/uandroid-webcam
cd uandroid-webcam
pip install pillow av pystray
python android_webcam.py
```

## Build it yourself

Ready-made files are in [`prebuilt/`](prebuilt). To build your own:

```
python android/build.py --install
python camera/build.py --install
python build_windows.py
```

Phone app: Android SDK + JDK, no Gradle. Camera and installer: Visual Studio Build Tools with C++, Windows 11 SDK. Windows download: PyInstaller (`dist/uAndroid-Webcam-Setup.exe`). `python camera/build.py --uninstall` removes the camera. `python make_icon.py` renders the icons from `icon.svg`; `python make_site.py splash` the boot animation's frames (`splash/`).

## Credits

Code: MIT, see [LICENSE](LICENSE).

- [Fusion Pixel Font](https://gitlab.com/akilluminati247/fusion-pixel-font) (fork of TakWolf's), OFL-1.1.
- [RIPPS2 Sleek Case](https://gitlab.com/akilluminati247/RIPPS2-fonts), OFL-1.1.
- [VCamSample](https://github.com/smourier/VCamSample) by Simon Mourier, MIT: the base of `camera/mf`.
- [softcam](https://github.com/tshino/softcam) by tshino, MIT: the base of `camera/src`.
- [lottie-web](https://github.com/airbnb/lottie-web) 5.12.2, MIT: plays the project page's icon animation (`docs/lottie.min.js`).
- The Android robot is reproduced or modified from work created and shared by Google and used according to terms described in the [Creative Commons 3.0 Attribution License](https://creativecommons.org/licenses/by/3.0/).

Android is a trademark of Google LLC. Not made by or affiliated with Google.

Made by [AK & Co.](https://links.akilluminati47.pages.dev).
