/* "Watch it install": a scripted Windows 11 desktop that walks through the set-up steps.
   Seek-safe: any moment is the start state plus every event up to it, so the chapter buttons,
   the steps list and the loop all jump exactly. Drawn at 1280 x 800 and scaled; in a narrow box
   it zooms to the part that matters. Nothing loads until the demo is opened. */
(function () {
  "use strict";
  var details = document.getElementById("demo");
  if (!details || !window.requestAnimationFrame || !window.ResizeObserver) return;
  details.classList.add("demo-on");

  var calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  var W = 1280, H = 800, END = 50000;        // at the end the demo folds itself away; opening it plays it again
  var STEPS = [
    { at: 0, still: 2790, text: "Download. Run it. Finish." },
    { at: 12500, still: 14650, text: "Phone: turn on USB debugging. Plug in. Tap Allow." },
    { at: 16900, still: 22700, text: "MENU > INSTALL PHONE APP" },
    { at: 29900, still: 31990, text: "MENU > INSTALL CAMERA (one Windows prompt)" },
    { at: 36600, still: 39670, text: "In any app, pick uAndroid Camera." }
  ];
  // where to look when the box is too small for the whole screen: x, y, w, h
  var F = {
    all: [0, 0, W, H], desk: [0, 0, 620, 400], setup: [276, 100, 588, 500], app: [100, 60, 826, 600],
    phone: [640, 260, 640, 400], near: [100, 130, 1080, 540], both: [100, 60, 1180, 600], end: [180, 70, 1090, 560], drawer: [560, 64, 720, 590],
    uac: [380, 240, 520, 330], meet: [190, 82, 720, 520]
  };

  var box = document.getElementById("screen-box"), steps = document.getElementById("steps");
  var playBtn = document.getElementById("demo-play"), chaptersEl = document.getElementById("demo-chapters");
  var cap = document.getElementById("demo-cap"), summaryLen = details.querySelector("summary .len");
  var stage, cursor, items = steps ? steps.children : [], bars = [];
  var built = false, playing = !calm, inView = false, raf = 0, lastNow = 0;
  var T = 0, next = 0, chapter = -1, focus = F.all, zoomed = false;
  var E = [], M = [], targets = [];

  // ------------------------------------------------------------------ drawing

  var ICON = '<img src="icon.png" alt="">';
  var CTL = '<span class="ctl"><i><svg viewBox="0 0 10 10"><path d="M0 5h10" stroke="#1a1a1a"/></svg></i>' +
    '<i><svg viewBox="0 0 10 10"><path d="M.5 .5h9v9h-9z" stroke="#1a1a1a" fill="none"/></svg></i>' +
    '<i><svg viewBox="0 0 10 10"><path d="M0 0l10 10M10 0L0 10" stroke="#1a1a1a"/></svg></i></span>';
  function bar(icon, title) { return '<div class="bar">' + icon + "<span>" + title + "</span>" + CTL + "</div>"; }
  var VIDEO = '<svg viewBox="0 0 24 24" class="glyph"><rect x="2" y="6" width="14" height="12" rx="3" fill="#5b8def"/>' +
    '<path d="M16 10.5l6-3.5v10l-6-3.5z" fill="#5b8def"/></svg>';
  // the app each room's person streams or calls with: a meeting app, or lightly themed Discord, Skype and
  // OBS Studio (their colours and names only; plain icons, not their logos)
  var APPS = {
    suit: { app: "meet", title: "Meeting", icon: VIDEO, end: "Leave", label: "Camera", tile: "You" },
    gamer: { app: "discord", title: "Discord", end: "Disconnect", label: "Camera", tile: "You",
      icon: '<svg viewBox="0 0 24 24" class="glyph"><rect x="1.5" y="1.5" width="21" height="21" rx="6" fill="#5865f2"/>' +
        '<path d="M7 8.5h10a1.5 1.5 0 0 1 1.5 1.5v4.5A1.5 1.5 0 0 1 17 16h-5.5L8 18.5V16H7a1.5 1.5 0 0 1-1.5-1.5V10A1.5 1.5 0 0 1 7 8.5z" fill="#fff"/></svg>' },
    artsy: { app: "skype", title: "Skype", end: "End call", label: "Camera", tile: "You",
      icon: '<svg viewBox="0 0 24 24" class="glyph"><circle cx="12" cy="12" r="10.5" fill="#00aff0"/>' +
        '<rect x="6" y="8.5" width="8.5" height="7" rx="2" fill="#fff"/><path d="M14.5 11l3.5-2v6l-3.5-2z" fill="#fff"/></svg>' },
    musician: { app: "obs", title: "OBS Studio", end: "Start Streaming", label: "Device", tile: "Video Capture Device",
      icon: '<svg viewBox="0 0 24 24" class="glyph"><circle cx="12" cy="12" r="10.5" fill="#302e31"/>' +
        '<circle cx="12" cy="12" r="7" fill="none" stroke="#e8e8e8" stroke-width="1.6"/><circle cx="12" cy="12" r="3.6" fill="#e5484d"/></svg>' }
  };
  function themeApp() {                       // follows the person: set when the stage is built and each new person
    var a = APPS[who && who.style] || APPS.suit;
    $("d-meet").dataset.app = a.app;
    $("d-mico").innerHTML = a.icon;
    $("d-tb-meet").innerHTML = a.icon;
    text("d-mtitle", a.title);
    text("d-mend", a.end);
    text("d-mlabel", a.label);
    text("d-mtile", a.tile);
  }

  // the person on the camera (feeds.js): a shuffled deck of all of them, a new one each play,
  // none twice until every one has been on
  var FEED = window.uawFeed, deck = null, who = null;
  if (FEED) {
    deck = FEED.deck();
    who = deck.next();
  }
  function feed(k) { return who ? FEED.svg(who, k) : ""; }
  function nextPerson() {                     // the same person in the app, the meeting and on the phone
    if (!deck || !stage) return;
    who = deck.next();
    var keys = ["a", "m", "p"], old = stage.querySelectorAll("svg.feed");
    for (var i = 0; i < old.length && i < keys.length; i++) old[i].outerHTML = feed(keys[i]);
    themeApp();
  }

  var WALL = '<svg class="wall" viewBox="0 0 1280 800" preserveAspectRatio="none" aria-hidden="true">' +
    '<defs><linearGradient id="dw-sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#7cc4ff"/>' +
    '<stop offset=".58" stop-color="#cdeaff"/><stop offset="1" stop-color="#eef9ff"/></linearGradient></defs>' +
    '<rect width="1280" height="800" fill="url(#dw-sky)"/>' +
    '<circle cx="1040" cy="150" r="96" fill="#fff" opacity=".35"/><circle cx="1040" cy="150" r="56" fill="#fff" opacity=".75"/>' +
    '<g fill="#fff" fill-opacity=".16" stroke="#fff" stroke-opacity=".55" stroke-width="2">' +
    '<circle cx="380" cy="120" r="34"/><circle cx="452" cy="210" r="18"/><circle cx="860" cy="300" r="26"/><circle cx="1180" cy="380" r="40"/></g>' +
    '<path d="M0 600C240 520 480 540 700 590C900 636 1080 600 1280 560V800H0Z" fill="#a7ebc5"/>' +
    '<path d="M0 690C260 630 520 650 760 700C980 746 1120 720 1280 690V800H0Z" fill="#3ddc84"/></svg>';

  var SETUP_GUIDE = "1. Phone: Settings > About phone > tap Build number 7 times. Then Developer options > " +
    "USB debugging on. Plug it in, tap Allow.\n\n2. uAndroid Webcam: MENU > INSTALL PHONE APP puts the phone app " +
    "(.apk) on the phone over USB.\n\n3. MENU > INSTALL CAMERA (one Windows prompt).\n\n4. Pick uAndroid Camera in " +
    "Discord, OBS or any app.\n\nListed in Windows Settings > Apps like any app; uninstall there. To update, run a " +
    "newer setup: it updates in place, profiles stay.";

  function html() {
    return WALL +
      // desktop icons
      '<div class="dicon" style="top:14px"><svg viewBox="0 0 48 48"><path d="M12 14h24l-2.5 28h-19z" fill="#e8f4ff" ' +
      'fill-opacity=".85" stroke="#fff"/><path d="M9 11h30v4H9z" fill="#fff"/><path d="M19 20v17M24 20v17M29 20v17" ' +
      'stroke="#7fb3dd" stroke-width="2"/></svg>Recycle Bin</div>' +
      '<div class="dicon later" id="d-file" style="top:112px">' + ICON + "uAndroid-Webcam-Setup</div>" +
      '<div class="dicon later" id="d-short" style="top:210px">' + ICON +
      '<svg class="arrow" viewBox="0 0 16 16"><rect width="16" height="16" rx="2" fill="#fff"/><path d="M5 11l6-6M6 5h5v5" ' +
      'stroke="#0067c0" stroke-width="2" fill="none"/></svg>uAndroid Webcam</div>' +

      // the installer
      '<div class="win inst" id="d-setup" data-page="welcome">' + bar(ICON, "uAndroid Webcam Setup") + '<div class="body">' +
        '<div class="pg pg-welcome"><img class="ic" src="icon.png" alt=""><h3>Install uAndroid Webcam</h3>' +
          '<p class="txt state">Not installed yet. This installs version 1.4.1.</p>' +
          '<p class="txt guide">' + SETUP_GUIDE + "</p>" +
          '<span class="btn96 def" id="d-install" style="left:320px">Install</span>' +
          '<span class="btn96" style="left:424px">Cancel</span></div>' +
        '<div class="pg pg-working"><img class="ic" src="icon.png" alt=""><h3>Install uAndroid Webcam</h3>' +
          '<p class="txt" style="top:74px">Installing uAndroid Webcam.</p>' +
          '<div class="pbar"><i id="d-bar"></i></div><div class="pstat" id="d-status"></div></div>' +
        '<div class="pg pg-finished"><svg class="ic tick" viewBox="0 0 48 48"><circle class="anim" cx="24" cy="24" r="22.5" ' +
          'stroke="#2ea043" stroke-width="3.5" fill="none" transform="rotate(-90 24 24)"/><path class="anim" d="M14 25l7 7 13-14" ' +
          'stroke="#2ea043" stroke-width="3.5" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>' +
          "<h3>uAndroid Webcam 1.4.1 is installed</h3>" +
          '<p class="txt" style="top:74px">Next: MENU > INSTALL PHONE APP, then MENU > INSTALL CAMERA.\n\nPick what to add, then Finish.</p>' +
          '<span class="chk" style="top:146px"><b></b>Desktop shortcut</span>' +
          '<span class="chk" style="top:174px"><b></b>Start menu entry</span>' +
          '<span class="chk" style="top:202px"><b></b>Open uAndroid Webcam now</span>' +
          '<span class="btn96 def" id="d-finish" style="left:424px">Finish</span></div>' +
      "</div></div>" +

      // the app as it draws itself: the picture between black bars that carry the overlay
      '<div class="win app" id="d-app" data-mode="idle">' + bar(ICON, "uAndroid Webcam") + '<div class="canvas">' +
        '<div class="pic">' + feed("a") + "</div>" +
        '<div class="idle"><b>uANDROID WEBCAM</b><span id="d-idle-sub"></span>' +
          "<small>free software that keeps spare phones out of the heap</small></div>" +
        '<div class="hud-top"><b>uANDROID WEBCAM</b><span id="d-hud"></span><em id="d-fps"></em></div>' +
        '<div class="chips"><span class="go" id="d-run">START</span><span>PHONE</span><span>16:9</span><span>1920x1080</span>' +
          '<span>30 FPS</span><span class="off" id="d-pzoom">1.00x</span><span class="sp"></span><span>DEFAULT</span>' +
          '<span class="off">MIRROR</span><span id="d-menu">MENU</span></div>' +
        '<div class="drawer" id="d-drawer">' +
          '<h4>PROFILE</h4><div class="row"><span class="dent">Default</span><span class="dbtn">SAVE</span></div>' +
          "<p>Saves camera, resolution, fps, pan/zoom and mirror under this name.</p>" +
          '<h4>CAMERA</h4><div class="row"><span class="dbtn" id="d-install-cam">INSTALL CAMERA</span></div>' +
          '<h4>PHONE</h4><div class="row"><span class="dbtn" id="d-install-phone">INSTALL PHONE APP</span></div>' +
          "<p>Streams over the USB cable (USB debugging on). Pick PHONE under CAM.</p>" +
          '<div class="dlink">+&nbsp;&nbsp;What\'s connected?</div>' +
          "<h4>SETTINGS</h4>" +
          // the real settings and their first-run values (android_webcam.py)
          [["Start with Windows", 0], ["Start in system tray", 0], ["Close to system tray", 0],
           ["Resize window to aspect ratio", 0],
           ["Phone app auto-close", 0], ["Phone app auto-start", 1], ["Phone light on while shaded", 1]]
            .map(function (c) { return '<div class="dchk"><i' + (c[1] ? ' class="y"' : "") + "></i>" + c[0] + "</div>"; }).join("") +
        "</div>" +
      "</div></div>" +

      // the boot splash: the camera animation alone on the desktop, then the app opens where it played
      '<div class="boot" id="d-boot"></div>' +

      // any app that uses a camera
      '<div class="win meet" id="d-meet" data-cam="off" data-app="meet">' +
        '<div class="bar"><span class="mico" id="d-mico">' + VIDEO + '</span><span id="d-mtitle">Meeting</span>' + CTL + "</div>" +
        '<div class="tile"><div class="avatar">Y</div>' + feed("m") + '<span class="who" id="d-mtile">You</span></div>' +
        '<div class="mrow"><div class="mbtn"><svg viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3" fill="#e6ebf2"/>' +
          '<path d="M6 11a6 6 0 0 0 12 0M12 17v4" stroke="#e6ebf2" stroke-width="2" fill="none" stroke-linecap="round"/></svg></div>' +
          '<div class="mbtn"><svg viewBox="0 0 24 24"><rect x="2" y="6" width="14" height="12" rx="3" fill="#e6ebf2"/>' +
          '<path d="M16 10.5l6-3.5v10l-6-3.5z" fill="#e6ebf2"/></svg></div>' +
          '<div class="msel" id="d-msel"><span><small id="d-mlabel">Camera</small><span id="d-cam-name">Integrated camera</span></span>' +
            '<svg viewBox="0 0 12 12" width="12" height="12"><path d="M2 4.5l4 4 4-4" stroke="#e6ebf2" stroke-width="1.6" fill="none"/></svg>' +
            '<div class="mlist" id="d-mlist"><div id="d-opt-int">Integrated camera</div><div id="d-opt-ua">uAndroid Camera</div></div></div>' +
          '<div class="leave" id="d-mend">Leave</div></div>' +
      "</div>" +

      // taskbar
      '<div class="taskbar"><div class="tb-mid">' +
        '<div><svg viewBox="0 0 24 24">' + [3, 10, 17].map(function (y) {
          return [3, 10, 17].map(function (x) { return '<rect x="' + x + '" y="' + y + '" width="4.5" height="4.5" rx="1.2" fill="#0a74d8"/>'; }).join("");
        }).join("") + "</svg></div>" +
        '<div class="search"><svg viewBox="0 0 16 16"><circle cx="7" cy="7" r="4.5" stroke="#444" stroke-width="1.6" fill="none"/>' +
          '<path d="M10.5 10.5L14 14" stroke="#444" stroke-width="1.6" stroke-linecap="round"/></svg>Search</div>' +
        '<div><svg viewBox="0 0 24 24"><path d="M2.5 6.5a2 2 0 0 1 2-2h5l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-15a2 2 0 0 1-2-2z" fill="#ffc83d"/>' +
          '<path d="M2.5 9.5h19v8a2 2 0 0 1-2 2h-15a2 2 0 0 1-2-2z" fill="#ffd96a"/></svg></div>' +
        '<div><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9.5" fill="#1f9be0"/><path d="M4 9.5c4 3 12 3 16 0M12 2.5c-4 5-4 14 0 19M12 2.5c4 5 4 14 0 19" ' +
          'stroke="#bfe8ff" stroke-width="1.4" fill="none"/></svg></div>' +
        '<div class="app-ic" id="d-tb-setup">' + ICON + "</div>" +
        '<div class="app-ic" id="d-tb-app">' + ICON + "</div>" +
        '<div class="app-ic" id="d-tb-meet">' + VIDEO + "</div>" +
      '</div><div class="tb-right">' +
        '<svg viewBox="0 0 16 16"><path d="M4 10l4-4 4 4" stroke="#1a1a1a" stroke-width="1.3" fill="none"/></svg>' +
        '<svg viewBox="0 0 16 16"><path d="M1.5 6.2a9.5 9.5 0 0 1 13 0M3.8 8.6a6.2 6.2 0 0 1 8.4 0M6.1 11a3 3 0 0 1 3.8 0" stroke="#1a1a1a" stroke-width="1.3" fill="none" stroke-linecap="round"/><circle cx="8" cy="13.2" r="1" fill="#1a1a1a"/></svg>' +
        '<svg viewBox="0 0 16 16"><path d="M2 6h3l4-3v10l-4-3H2z" fill="#1a1a1a"/><path d="M11 5.5a3.5 3.5 0 0 1 0 5" stroke="#1a1a1a" stroke-width="1.3" fill="none" stroke-linecap="round"/></svg>' +
        '<div class="clock">10:24 AM<br>11/11/2026</div></div></div>' +

      // the one Windows prompt: the screen dims, the prompt rises over it
      '<div class="dim" id="d-dim"><div class="uac">' +
        '<header><svg viewBox="0 0 16 16"><path d="M8 1L2 3.4V8c0 3.4 2.6 6.1 6 7 3.4-.9 6-3.6 6-7V3.4Z" fill="#0b6fd1"/>' +
          '<path d="M8 1V15.9C11.4 15 14 12.4 14 8H8Z" fill="#f2c14e"/><path d="M2 8H8V1L2 3.4Z" fill="#f2c14e"/></svg>User Account Control</header>' +
        "<h5>Do you want to allow this app to make changes to your device?</h5>" +
        '<div class="who"><img src="icon.png" alt=""><b>uAndroid Camera setup</b></div>' +
        '<p class="meta">Publisher: Unknown<br>File origin: Hard drive on this computer</p>' +
        '<p class="more">Show more details</p>' +
        '<footer><span class="yes" id="d-yes">Yes</span><span>No</span></footer></div></div>' +

      // a soft dim behind the phone while it is held up close
      '<div class="near" id="d-near"></div>' +
      // the phone, plugged in: on its side, its screen at a third of a pixel per dp (it reads up close)
      '<div class="phone" id="d-phone" data-screen="settings">' +
        '<svg class="cable" viewBox="0 0 120 20"><rect x="0" y="5" width="16" height="10" rx="3" fill="#9aa7b4"/>' +
          '<rect x="14" y="3" width="22" height="14" rx="4" fill="#3a4654"/><path d="M36 10H120" stroke="#3a4654" stroke-width="6"/></svg>' +
        '<div class="pscreen">' +
          '<div class="ps ps-settings"><h6>Developer options</h6><div class="row"><div>USB debugging' +
            '<small>Debug mode when USB is connected</small></div><i class="toggle" id="d-toggle"></i></div></div>' +
          '<div class="ps ps-allow"><div class="card"><b>Allow USB debugging?</b>The computer\'s RSA key fingerprint is: 3A:9F:C2:41:7B:...' +
            '<div class="cb"><i></i>Always allow from this computer</div>' +
            '<div class="acts"><span>Cancel</span><span id="d-allow">Allow</span></div></div></div>' +
          // the phone app as it draws itself (MainActivity.java): a strip at the top, hint and chips at the bottom
          '<div class="ps ps-app" id="d-papp">' + feed("p") +
            '<div class="pa-top"><b>uANDROID WEBCAM</b><span>pc connected</span><em>30.0 FPS</em></div>' +
            '<div class="pa-foot"><div class="hint">double-tap: shade    hold: reset    pinch: zoom    drag: pan</div>' +
              '<div class="pchips"><span>FRONT</span><span>16:9</span><span>1920x1080</span><span>30 FPS</span>' +
              '<span class="off" id="d-zoom">1.00x</span><i></i><span>DEFAULT</span><span class="off" id="d-auto">AUTO SHADE</span>' +
              '<span class="off">MIRROR</span></div></div>' +
            // the shade: black over everything, its splash fading in with it and out after (MainActivity)
            '<div class="pshade" id="d-pshade"></div><b class="psplash" id="d-psplash">Shade Activated . .</b>' +
          "</div>" +
          // the phone app's boot splash: the same animation over black
          '<div class="pboot" id="d-pboot"><div id="d-pboot-cam"></div></div>' +
          // Android's own camera-in-use dot (the shade covers it, as it does on a real phone)
          '<i class="pdot" id="d-pdot"></i>' +
          // fingertips, like Android's "show taps": a pinch, a drag, a hold
          '<div class="gest"><s id="d-pline"></s><i id="d-f1"></i><i id="d-f2"></i><b id="d-ring"></b></div>' +
        "</div></div>" +

      '<svg class="cursor" id="d-cursor" viewBox="0 0 22 30" aria-hidden="true"><path d="M1.5 1.5V23L6.9 17.9L10.6 26.3L14.2 24.7L10.6 16.5H18.2Z" ' +
        'fill="#fff" stroke="#111" stroke-width="1.3" stroke-linejoin="round"/></svg>';
  }

  // ------------------------------------------------------------------ the script

  var els = {};                               // the stage's named parts, looked up once
  function $(id) { return els[id] || (els[id] = document.getElementById(id)); }
  function on(id, yes) { $(id).classList.toggle("on", !!yes); }
  function text(id, s) { var e = $(id); if (e.textContent !== s) e.textContent = s; }
  function at(t, fn) { E.push([t, fn]); }
  function move(t0, t1, target) { M.push([t0, t1, target]); }
  function look(rect) { return function () { focus = rect; layout(); }; }
  function click(t) { at(t, function (instant) { if (!instant) ripple(cursorAt(t), ""); }); }
  function tap(t, id) { at(t, function (instant) { if (!instant) ripple(center($(id)), " touch"); }); }

  function reset() {
    $("d-file").classList.remove("on", "sel");
    on("d-short", false);
    on("d-setup", false);
    $("d-setup").dataset.page = "welcome";
    $("d-install").classList.remove("pressed");
    $("d-finish").classList.remove("pressed");
    text("d-status", "");
    on("d-app", false);
    $("d-app").dataset.mode = "idle";
    text("d-run", "START");
    text("d-idle-sub", "plug in the phone (USB debugging on)");
    text("d-hud", "no camera yet - MENU > INSTALL CAMERA");
    $("d-drawer").classList.remove("open");
    $("d-menu").classList.remove("lit");
    $("d-install-phone").classList.remove("hot");
    $("d-install-cam").classList.remove("hot");
    $("d-yes").classList.remove("hover", "pressed");
    $("d-hud").classList.remove("good");
    on("d-meet", false);
    $("d-meet").dataset.cam = "off";
    on("d-mlist", false);
    $("d-opt-ua").classList.remove("hl");
    text("d-cam-name", "Integrated camera");
    ["d-tb-setup", "d-tb-app", "d-tb-meet", "d-dim", "d-near", "d-phone", "d-toggle"].forEach(function (id) { on(id, false); });
    $("d-phone").classList.remove("big");
    $("d-phone").dataset.screen = "settings";
    focus = F.desk;
  }

  // 1. Download. Run it. Finish.
  at(0, look(F.desk));
  at(400, function () { on("d-file", true); });
  move(880, 1730, "d-file");
  click(1870); click(2050);
  at(1870, function () { $("d-file").classList.add("sel"); });
  at(2350, function () { on("d-setup", true); on("d-tb-setup", true); $("d-file").classList.remove("sel"); focus = F.setup; layout(); });
  move(2690, 3560, "d-install");
  click(3760);
  at(3760, function () { $("d-install").classList.add("pressed"); });
  at(4000, function () { $("d-setup").dataset.page = "working"; text("d-status", "Closing uAndroid Webcam..."); });
  at(4250, function () { text("d-status", "Preparing..."); });
  at(4460, function () { text("d-status", "Unpacking..."); });
  at(4880, function () { text("d-status", "Installing..."); });
  at(6420, function () { text("d-status", "Done."); });
  at(6600, function () { $("d-setup").dataset.page = "finished"; });
  move(7120, 7980, "d-finish");
  click(8260);
  at(8260, function () { $("d-finish").classList.add("pressed"); });
  at(8500, function () { on("d-setup", false); on("d-tb-setup", false); on("d-short", true); });
  at(11200, function () { on("d-app", true); on("d-tb-app", true); focus = F.app; layout(); });
  move(11380, 11970, [560, 400]);

  // 2. Phone: USB debugging on. Plug in. Tap Allow.
  at(12500, function () { on("d-phone", true); focus = F.phone; layout(); });
  tap(13450, "d-toggle");
  at(13490, function () { on("d-toggle", true); });
  at(14140, function () { $("d-phone").dataset.screen = "allow"; });
  tap(15170, "d-allow");
  at(15300, function () { $("d-phone").dataset.screen = "settings"; });
  at(15600, function () { text("d-idle-sub", "phone found - MENU > INSTALL PHONE APP"); });

  // 3. MENU > INSTALL PHONE APP
  at(16900, look(F.drawer));
  move(16900, 17800, "d-menu");
  click(18000);
  at(18000, function () { $("d-drawer").classList.add("open"); $("d-menu").classList.add("lit"); });
  move(18300, 19100, "d-install-phone");
  click(19400);
  at(19400, function () { $("d-install-phone").classList.add("hot"); text("d-idle-sub", "installing the phone app..."); });
  at(20400, function () {
    $("d-install-phone").classList.remove("hot");
    $("d-phone").dataset.screen = "app";
    $("d-app").dataset.mode = "run";
    text("d-run", "STOP");
    text("d-hud", "streaming  /  no camera yet - MENU > INSTALL CAMERA");
  });
  // the phone app is on: the phone comes up close, so its overlay reads at its real fine size, and shows
  // its touch controls (pinch zoom, drag pan, hold reset; the PC follows); then its overlay fades off
  at(20900, function () { on("d-near", true); $("d-phone").classList.add("big"); focus = F.near; layout(); });
  move(20600, 21540, [1236, 92]);              // the mouse gets out of the way of the phone
  // back to its place for the hold, so the PC can be seen following (its picture between the black bars)
  at(26000, function () { on("d-near", false); $("d-phone").classList.remove("big"); focus = F.both; layout(); });
  at(29500, look(F.drawer));

  // 4. MENU > INSTALL CAMERA (one Windows prompt): the app asks, the screen dims, the prompt, Yes, done
  move(29900, 30630, "d-install-cam");
  click(30900);
  at(30900, function () {
    $("d-install-cam").classList.add("hot");
    text("d-hud", "installing uAndroid Camera - accept the Windows prompt");
  });
  at(31400, function () { on("d-dim", true); focus = F.uac; layout(); });
  move(32500, 33230, "d-yes");
  at(33140, function () { $("d-yes").classList.add("hover"); });
  click(33500);
  at(33500, function () { $("d-yes").classList.add("pressed"); });
  at(33800, function () {
    on("d-dim", false);
    text("d-hud", "installing uAndroid Camera...");
    focus = F.drawer; layout();
  });
  at(34700, function () {
    $("d-install-cam").classList.remove("hot");
    $("d-hud").classList.add("good");
    text("d-hud", "uAndroid Camera installed - pick it in any app");
  });
  move(35220, 35840, "d-menu");
  click(36100);
  at(36100, function () {
    $("d-drawer").classList.remove("open");
    $("d-menu").classList.remove("lit");
    $("d-hud").classList.remove("good");
  });

  // 5. In any app, pick uAndroid Camera.
  at(36600, function () { on("d-meet", true); on("d-tb-meet", true); focus = F.meet; layout(); });
  move(36990, 37850, "d-msel");
  click(38140);
  at(38140, function () { on("d-mlist", true); });
  move(38340, 39010, "d-opt-ua");
  at(38820, function () { $("d-opt-ua").classList.add("hl"); });
  click(39300);
  at(39300, function () {
    on("d-mlist", false);
    text("d-cam-name", "uAndroid Camera");
    $("d-meet").dataset.cam = "on";
  });
  move(39760, 40400, [1236, 92]);

  // the best use: AUTO SHADE on the phone; its screen fades to black while the call keeps going
  at(40400, look(F.end));                     // the call and the phone side by side

  E.sort(function (a, b) { return a[0] - b[0]; });

  // ------------------------------------------------------------------ positions and tweens

  function center(el) {                       // in stage units; transforms are ignored on purpose
    var x = el.offsetWidth / 2, y = el.offsetHeight / 2;
    while (el && el !== stage) { x += el.offsetLeft; y += el.offsetTop; el = el.offsetParent; }
    return [x, y];
  }
  function resolve() { targets = M.map(function (m) { return typeof m[2] === "string" ? center($(m[2])) : m[2]; }); }
  function ease(k) { return k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2; }
  function cursorAt(t) {
    var p = [700, 470];
    for (var i = 0; i < M.length; i++) {
      var m = M[i], q = targets[i];
      if (t <= m[0]) break;
      if (t < m[1]) {
        var k = ease((t - m[0]) / (m[1] - m[0]));
        return [p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k];
      }
      p = q;
    }
    return p;
  }
  function ripple(p, kind) {
    var r = document.createElement("i");
    r.className = "ripple" + kind;
    r.style.left = p[0] + "px";
    r.style.top = p[1] + "px";
    stage.appendChild(r);
    setTimeout(function () { r.remove(); }, 600);
  }

  // ---- the phone up close: where the fingers are and what the picture does, from T alone
  var G0 = 22500;                              // first touch, once the phone app's boot splash is over
  var PW = 304, PH = 144, PHC = 171;           // the phone screen, and the 16:9 feed drawn over it (sliced)
  var FACE = [330 / 640, 168 / 360];           // the person's face in the feed (feeds.js)
  var PINCH = [0.38, 0.64], ZMAX = 2, SEP = 26; // where the fingers come down; zoom; their first gap (px)
  var DRAG = [0.62, 0.30];                     // where the drag starts
  var HUD_OFF = G0 + 5500 + 1200;              // the phone app hides its overlay after the last touch
  var WAKE = 41200, AUTO = 41800;              // ending: a tap shows the overlay, a tap on AUTO SHADE turns it on
  var HUD_OFF2 = AUTO + 1300, SHADE = AUTO + 2000;    // real: 3.5 s and 4.2 s, shortened for the demo
  function within(el, root) {                  // an element's middle inside root, in px
    var x = el.offsetWidth / 2, y = el.offsetHeight / 2;
    while (el && el !== root) { x += el.offsetLeft; y += el.offsetTop; el = el.offsetParent; }
    return [x, y];
  }
  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
  function span(t, a, b) { return clamp((t - a) / (b - a), 0, 1); }
  function mix(a, b, k) { return a + (b - a) * k; }
  function feedY(y) { return (y * PH + (PHC - PH) / 2) / PHC; }      // phone screen fraction -> feed fraction
  function screenY(y) { return (y * PHC - (PHC - PH) / 2) / PH; }
  var under = [PINCH[0], feedY(PINCH[1])];     // the feed point under the fingers stays under them
  function pinched(z) { return [under[0] - (PINCH[0] - 0.5) / z, under[1] - (PINCH[1] - 0.5) * (PH / PHC) / z]; }
  function view(t) {                           // [zoom, feed point at the middle of the screen]
    var z = 1 + (ZMAX - 1) * ease(span(t, G0 + 300, G0 + 1500)), c = pinched(z);
    var k = ease(span(t, G0 + 2100, G0 + 3100));
    if (k > 0) c = [mix(c[0], FACE[0], k), mix(c[1], FACE[1], k)];
    var r = ease(span(t, G0 + 5200, G0 + 5600));
    return [mix(z, 1, r), [mix(c[0], 0.5, r), mix(c[1], 0.5, r)]];
  }
  function style(el, prop, v) { if (el["_" + prop] !== v) { el["_" + prop] = v; el.style[prop] = v; } }
  function place(el, v, h, hc) {               // the feed zoomed and moved inside its box
    if (!el) return;
    var z = v[0], x = v[1][0], y = (v[1][1] * hc - (hc - h) / 2) / h;
    style(el, "transform", z < 1.0005 ? "" : "translate(" + ((0.5 - x) * z * 100).toFixed(2) + "%," +
      ((0.5 - y) * z * 100).toFixed(2) + "%) scale(" + z.toFixed(4) + ")");
  }
  function finger(el, x, y, a, sc) {           // x, y in screen fractions; a = opacity
    style(el, "opacity", a.toFixed(2));
    style(el, "transform", "translate(" + (x * PW).toFixed(1) + "px," + (y * PH).toFixed(1) + "px)" + (sc ? " scale(" + sc.toFixed(3) + ")" : ""));
  }
  function gestures(t) {
    var v = view(t), z = v[0];
    place(stage.querySelector(".ps-app .feed"), v, PH, PHC);
    place(stage.querySelector(".pic .feed"), view(t - 120), 450, 450);       // the PC follows a beat later
    var zs = z.toFixed(2) + "x", pz = view(t - 120)[0];
    text("d-zoom", zs);
    $("d-zoom").classList.toggle("off", z < 1.005);
    text("d-pzoom", pz.toFixed(2) + "x");
    $("d-pzoom").classList.toggle("off", pz < 1.005);
    $("d-papp").classList.toggle("hud-off", (t >= HUD_OFF && t < WAKE) || t >= HUD_OFF2);
    $("d-auto").classList.toggle("off", t < AUTO);
    $("d-auto").classList.toggle("ink", t >= AUTO);
    on("d-pdot", $("d-phone").dataset.screen === "app");
    // the shade: black over 1.5 s, the splash fading in with it, holding 2 s, fading out over 1.5 s
    var sh = ease(span(t, SHADE, SHADE + 1500));
    style($("d-pshade"), "opacity", sh.toFixed(3));
    style($("d-psplash"), "opacity", Math.min(sh, 1 - ease(span(t, SHADE + 3500, SHADE + 5000))).toFixed(3));
    // pinch: two fingertips come down, spread as the zoom grows (the gap is the zoom), lift
    var a = Math.min(span(t, G0, G0 + 300), 1 - span(t, G0 + 1500, G0 + 1700)), sep = SEP * Math.max(1, Math.min(z, ZMAX)) / PW;
    var dx = 0.8 * sep / 2, dy = -0.6 * sep / 2 * (PW / PH);
    if (t > G0 + 1700) a = 0;
    finger($("d-f2"), PINCH[0] + dx, PINCH[1] + dy, a);
    var line = $("d-pline");
    style(line, "opacity", (a * 0.6).toFixed(2));
    style(line, "width", (sep * PW).toFixed(1) + "px");
    style(line, "transform", "translate(" + ((PINCH[0] - dx) * PW).toFixed(1) + "px," + ((PINCH[1] - dy) * PH).toFixed(1) + "px) rotate(-36.87deg)");
    // drag: one fingertip pulls the picture so the face comes to the middle
    var k = ease(span(t, G0 + 2100, G0 + 3100)), from = pinched(ZMAX);
    var mx = -(FACE[0] - from[0]) * ZMAX, my = -(screenY(FACE[1]) - screenY(from[1])) * ZMAX;
    var drag = Math.min(span(t, G0 + 1900, G0 + 2100), 1 - span(t, G0 + 3100, G0 + 3300));
    // hold: a fingertip on the middle, a ring grows, the view snaps back, the finger lifts
    var hold = Math.min(span(t, G0 + 4500, G0 + 4650), 1 - span(t, G0 + 5300, G0 + 5500));
    if (a > 0) finger($("d-f1"), PINCH[0] - dx, PINCH[1] - dy, a);
    else if (drag > 0) finger($("d-f1"), DRAG[0] + mx * k, DRAG[1] + my * k, drag);
    else finger($("d-f1"), 0.5, 0.5, hold);
    var g = span(t, G0 + 4650, G0 + 5200), pulse = span(t, G0 + 5200, G0 + 5550);
    finger($("d-ring"), 0.5, 0.5, hold > 0 ? (pulse > 0 ? 0.9 * (1 - pulse) : 0.9 * g) : 0, 1 + 1.2 * g + 0.9 * pulse);
    // ending: a tap on the picture, then a tap on AUTO SHADE (a fingertip and a quick ring each)
    [[WAKE, [0.5, 0.45]], [AUTO, null]].forEach(function (tp) {
      var t0 = tp[0], up = span(t, t0 - 140, t0) * (1 - span(t, t0 + 160, t0 + 320)), ring = span(t, t0, t0 + 450);
      if (t < t0 - 140 || t > t0 + 450) return;
      var pos = tp[1];
      if (!pos) { var c = within($("d-auto"), $("d-papp")); pos = [c[0] / PW, c[1] / PH]; }
      finger($("d-f1"), pos[0], pos[1], up);
      finger($("d-ring"), pos[0], pos[1], ring > 0 && ring < 1 ? 0.9 * (1 - ring) : 0, 1 + 1.5 * ring);
    });
  }

  // ---- the boot splash: the page's own camera animation (hero.js), as the apps play it when they open
  var BOOT = 2700, PC_BOOT = 8500, PHONE_BOOT = 20400, PHONE_LEN = 1900, boots = [];
  function bootPose(u) {                      // [hero frame, eyelids 0 open .. 1 shut] u ms into the splash
    if (u < 150) return [70, 0];
    if (u < 670) return [80 + (u - 150) * 0.06, 0];               // the click: the droid ducks, shutter, flash
    if (u < 1697) return [8.375 + (u - 670) * 0.06, 0];           // the big rise
    var b = u < 2150 ? u - 1850 : u - 2300;                       // two blinks
    return [70, b > 0 && b < 300 ? ease(Math.min(b, 300 - b) / 150) : 0];
  }
  function boot(i, u, len) {                  // player i: the splash u ms in (it lasts len), or nothing
    var a = boots[i];
    if (!a) return;
    var k = u * BOOT / len, seen = u >= 0 && u < len;
    style(a.box, "opacity", seen ? Math.min(1, (BOOT - k) / 200).toFixed(2) : "0");
    if (!seen) return;
    var p = bootPose(k), f = Math.round(p[0] * 2) / 2, lid = p[1].toFixed(2);
    if (a.at !== f) { a.at = f; a.goToAndStop(f, true); }
    if (a.lid !== lid) { a.lid = lid; a.box.style.setProperty("--lid", lid); }
  }

  function width(el, k) {                     // only touches the page when the value changes
    var w = (Math.max(0, Math.min(1, k)) * 100).toFixed(1) + "%";
    if (el._w !== w) { el._w = w; el.style.width = w; }
  }

  function frame() {
    var p = cursorAt(T);
    cursor.style.transform = "translate(" + p[0].toFixed(1) + "px," + p[1].toFixed(1) + "px)";
    var k = Math.max(0, Math.min(1, (T - 4000) / 2420));
    width($("d-bar"), k);
    text("d-fps", $("d-app").dataset.mode === "run" ? (Math.floor(T / 700) % 5 === 3 ? "29.9 FPS" : "30.0 FPS") : "");
    gestures(T);
    boot(0, T - PC_BOOT, BOOT);
    boot(1, T - PHONE_BOOT, PHONE_LEN);
    var c = 0;
    while (c + 1 < STEPS.length && T >= STEPS[c + 1].at) c++;
    for (var i = 0; i < bars.length; i++) {
      var a = STEPS[i].at, b = i + 1 < STEPS.length ? STEPS[i + 1].at : END;
      width(bars[i], (T - a) / (b - a));
    }
    if (c !== chapter) {
      chapter = c;
      for (var j = 0; j < items.length; j++) items[j].classList.toggle("now", j === c);
      cap.textContent = (c + 1) + ". " + STEPS[c].text;
    }
  }

  function seek(t) {
    stage.classList.add("instant");
    reset();
    next = 0;
    while (next < E.length && E[next][0] <= t) E[next++][1](true);
    T = t;
    layout();
    frame();
    void stage.offsetWidth;
    stage.classList.remove("instant");
  }

  // the screen fits the box; a small box follows the action instead
  function layout() {
    var bw = box.clientWidth, bh = box.clientHeight;
    if (!bw || !bh) return;
    var fit = Math.max(bw / W, bh / H), s = fit, tx = 0, ty = 0;
    zoomed = bw < 760;
    if (zoomed) {
      var f = focus;
      s = Math.max(fit, Math.min(bw / f[2], bh / f[3], 0.85));     // never bigger than life
      tx = Math.min(0, Math.max(bw - W * s, bw / 2 - (f[0] + f[2] / 2) * s));
      ty = Math.min(0, Math.max(bh - H * s, bh / 2 - (f[1] + f[3] / 2) * s));
    }
    stage.style.transform = "translate(" + tx.toFixed(1) + "px," + ty.toFixed(1) + "px) scale(" + s.toFixed(4) + ")";
  }

  // ------------------------------------------------------------------ playing

  function running() { return built && details.open && inView && !document.hidden && playing; }
  function tick(now) {
    raf = 0;
    if (!running()) return;
    T += lastNow ? Math.min(100, now - lastNow) : 0;
    lastNow = now;
    while (next < E.length && E[next][0] <= T) E[next++][1](false);
    frame();
    if (T >= END) {                           // the whole flow has played: fold away, ready to play again
      finished = true;
      details.open = false;
      return;
    }
    raf = requestAnimationFrame(tick);
  }
  function kick() {
    // nothing moves while nobody can see it: paused, scrolled away, closed or a hidden tab
    stage.classList.toggle("paused", !running());
    playBtn.classList.toggle("paused", !playing);
    playBtn.setAttribute("aria-label", playing ? "Pause" : "Play");
    steps.classList.toggle("playing", details.open);
    if (running() && !raf) { lastNow = 0; raf = requestAnimationFrame(tick); }
  }
  function jump(i) {
    seek(calm && !playing ? STEPS[i].still : STEPS[i].at);
    kick();
  }

  function build() {
    built = true;
    stage = document.createElement("div");
    stage.className = "stage";
    stage.setAttribute("aria-hidden", "true");
    stage.innerHTML = html();
    box.appendChild(stage);
    cursor = $("d-cursor");
    themeApp();
    if (window.lottie && window.UAW_HERO) {     // the splash players: the PC's, the phone's
      ["d-boot", "d-pboot-cam"].forEach(function (id, i) {
        var a = window.lottie.loadAnimation({ container: $(id), renderer: "svg", loop: false, autoplay: false,
                                              animationData: JSON.parse(JSON.stringify(window.UAW_HERO)) });
        a.box = i ? $("d-pboot") : $(id);
        boots.push(a);
      });
    }
    STEPS.forEach(function (s, i) {
      var b = document.createElement("button");
      b.type = "button";
      b.setAttribute("aria-label", "Step " + (i + 1) + ": " + s.text);
      var fill = document.createElement("span");
      b.appendChild(fill);
      bars.push(fill);
      b.addEventListener("click", function () { jump(i); });
      chaptersEl.appendChild(b);
    });
    for (var i = 0; i < items.length; i++) {
      (function (n) {
        items[n].addEventListener("click", function () { if (details.open) jump(n); });
      })(i);
    }
    playBtn.addEventListener("click", function () { playing = !playing; kick(); });
    new ResizeObserver(function () {
      stage.classList.add("instant");
      layout();
      void stage.offsetWidth;
      stage.classList.remove("instant");
    }).observe(box);
    new IntersectionObserver(function (es) { inView = es[0].isIntersecting; kick(); }).observe(box);
    document.addEventListener("visibilitychange", kick);
    resolve();
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { resolve(); frame(); });
    seek(calm ? STEPS[0].still : 0);
  }

  // every opening plays the whole flow from the start, with the next person from the deck
  var opened = 0, finished = false;
  details.addEventListener("toggle", function () {
    if (details.open && !built) build();
    else if (details.open) {
      if (opened > 0) nextPerson();
      playing = !calm;
      seek(calm ? STEPS[0].still : 0);
    }
    if (details.open) opened++;
    if (finished && !details.open && summaryLen) summaryLen.textContent = "again";
    if (built) kick();
    if (!details.open && steps) {
      steps.classList.remove("playing");
      for (var i = 0; i < items.length; i++) items[i].classList.remove("now");
      chapter = -1;
    }
  });
})();
