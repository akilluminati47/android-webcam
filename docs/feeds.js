/* The person on the demo's camera feed (demo.js): four rooms (suit, gamer, artsy, musician), a guy or a
   girl, and five looks (skin and hair) = 40 people. The demo deals them from a shuffled deck, a new one
   each time it is played, none twice until all 40 have been on. Flat shapes on a 640 x 360 frame; the
   person sways, waves and blinks. */
(function () {
  "use strict";

  var STYLES = ["suit", "gamer", "artsy", "musician"];
  // skin, its shade, ear, hair, hair highlight, brows/eyes, mouth line, lips (girls), nose
  var LOOKS = [
    { name: "light skin", skin: "#f1c6a3", shade: "#dfae88", ear: "#e8b994", hair: "#7a4b2a", hi: "#9a6640",
      brow: "#4e321f", line: "#9a5644", lips: "#c4626c", nose: "#d49a74" },
    { name: "brown skin", skin: "#c98a5e", shade: "#b37650", ear: "#c08155", hair: "#2a1f17", hi: "#43342a",
      brow: "#2a1f17", line: "#5b2f1f", lips: "#8e3f3f", nose: "#a96d45" },
    { name: "deep brown skin", skin: "#7b4a2e", shade: "#663b23", ear: "#714128", hair: "#17110e", hi: "#2e241e",
      brow: "#17110e", line: "#2e150c", lips: "#4d2219", nose: "#5d351f" },
    { name: "East Asian", skin: "#eec39b", shade: "#dbab80", ear: "#e4b68e", hair: "#15110f", hi: "#2f2925",
      brow: "#1d1714", line: "#9a5a44", lips: "#c0646a", nose: "#cf9a72" },
    { name: "Arab", skin: "#d6a47c", shade: "#c18d65", ear: "#cc9a72", hair: "#271a14", hi: "#45332a",
      brow: "#231712", line: "#7a3e2c", lips: "#a4545a", nose: "#b47f58" }
  ];
  var EYE = "#22180f";

  // every person once, in a seeded shuffled order; dealt again (reshuffled) after the last
  function deck(seed) {
    var s = seed >= 0 ? seed : Math.floor(Math.random() * 4294967296);
    var state = s >>> 0;
    function rnd() {                                    // mulberry32
      state = (state + 0x6D2B79F5) >>> 0;
      var t = state;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    }
    var all = [];
    STYLES.forEach(function (style) {
      [false, true].forEach(function (girl) {
        for (var look = 0; look < LOOKS.length; look++) all.push({ style: style, girl: girl, look: look });
      });
    });
    var i = all.length;
    return {
      seed: s,
      next: function () {
        if (i >= all.length) {                          // Fisher-Yates, then deal from the top
          for (var j = all.length - 1; j > 0; j--) {
            var r = Math.floor(rnd() * (j + 1)), x = all[j];
            all[j] = all[r];
            all[r] = x;
          }
          i = 0;
        }
        return all[i++];
      }
    };
  }

  // ------------------------------------------------------------------ the person

  function hairTop(o) {
    if (o.girl) return [88, 86, 36, 86, 80][o.look];
    return [98, 100, 92, 94, 92][o.look];
  }

  function hairBack(o, L) {
    if (!o.girl) return "";
    if (o.look === 0) {          // long and straight
      return '<path d="M268 168C264 108 296 88 330 88C364 88 396 108 392 168L398 290C382 296 364 292 356 282H304C296 292 278 296 262 290Z" fill="' + L.hair + '"/>' +
        '<path d="M276 180C276 220 278 250 284 280" stroke="' + L.hi + '" stroke-width="4" fill="none" stroke-linecap="round"/>' +
        '<path d="M384 180C384 220 382 250 376 280" stroke="' + L.hi + '" stroke-width="4" fill="none" stroke-linecap="round"/>';
    }
    if (o.look === 1) {          // long and wavy
      return '<path d="M266 170C262 106 296 86 330 86C366 86 398 106 394 170C398 212 390 242 400 284C388 298 372 286 362 296C352 284 340 292 330 284C320 292 308 284 298 296C288 286 272 298 260 284C270 242 262 212 266 170Z" fill="' + L.hair + '"/>' +
        '<path d="M274 196C268 226 278 250 270 274" stroke="' + L.hi + '" stroke-width="4" fill="none" stroke-linecap="round"/>' +
        '<path d="M388 196C394 226 384 250 392 274" stroke="' + L.hi + '" stroke-width="4" fill="none" stroke-linecap="round"/>';
    }
    if (o.look === 3) {          // straight, blunt ends
      return '<path d="M268 166C266 104 298 86 330 86C362 86 394 104 392 166L396 288H264Z" fill="' + L.hair + '"/>' +
        '<path d="M278 186V278M382 186V278" stroke="' + L.hi + '" stroke-width="4" stroke-linecap="round"/>';
    }
    if (o.look === 4) {          // full and wavy
      return '<path d="M262 168C256 100 294 80 330 80C368 80 404 100 398 168C404 214 394 246 406 290C392 302 376 290 364 300C352 288 340 296 330 288C320 296 308 288 296 300C284 290 268 302 254 290C266 246 256 214 262 168Z" fill="' + L.hair + '"/>' +
        '<path d="M272 190C262 222 276 248 266 280M390 190C400 222 386 248 396 280" stroke="' + L.hi + '" stroke-width="4" fill="none" stroke-linecap="round"/>';
    }
    // a big curly cloud
    var c = [[330, 128, 80], [262, 146, 38], [398, 146, 38], [282, 86, 38], [378, 86, 38], [330, 66, 42],
             [256, 196, 28], [404, 196, 28]];
    var out = c.map(function (p) { return '<circle cx="' + p[0] + '" cy="' + p[1] + '" r="' + p[2] + '" fill="' + L.hair + '"/>'; }).join("");
    var dots = [[300, 60], [356, 54], [266, 118], [396, 112], [330, 92], [248, 176], [414, 176], [300, 100], [364, 98]];
    return out + dots.map(function (p) { return '<circle cx="' + p[0] + '" cy="' + p[1] + '" r="5" fill="' + L.hi + '"/>'; }).join("");
  }

  function hairFront(o, L) {
    if (o.girl) {
      if (o.look === 0) return '<path d="M283 166C280 118 306 100 332 100C362 100 384 120 378 166C368 140 348 126 322 124C304 132 292 146 283 166Z" fill="' + L.hair + '"/>';
      if (o.look === 1) return '<path d="M284 168C278 112 310 96 336 98C366 100 386 124 377 170C368 134 330 118 300 142C292 150 287 158 284 168Z" fill="' + L.hair + '"/>';
      if (o.look === 3) return '<path d="M283 164C280 110 306 92 330 92C356 92 380 110 377 164C376 154 374 150 372 147H288C286 150 284 156 283 164Z" fill="' + L.hair + '"/>';
      if (o.look === 4) return '<path d="M283 170C276 108 312 90 340 94C370 98 388 124 378 172C368 132 326 116 296 140C290 148 286 158 283 170Z" fill="' + L.hair + '"/>';
      return '<path d="M286 158C285 124 306 110 330 110C354 110 375 124 374 158C366 142 350 134 330 134C310 134 294 142 286 158Z" fill="' + L.hair + '"/>';
    }
    if (o.look === 3) {          // straight, with a fringe
      return '<path d="M283 168C277 116 304 94 332 94C362 94 387 114 378 168C376 156 372 148 366 144L360 153L352 142L342 151L332 140L322 151L312 141L302 152L294 144C289 150 285 158 283 168Z" fill="' + L.hair + '"/>';
    }
    if (o.look === 4) {          // short, a wave on top
      return '<path d="M282 170C274 116 302 92 332 92C364 92 390 114 379 170C376 150 366 136 348 130C340 138 324 136 316 130C302 136 290 150 282 170Z" fill="' + L.hair + '"/>' +
        '<path d="M298 112C312 102 330 106 346 100" stroke="' + L.hi + '" stroke-width="4" fill="none" stroke-linecap="round"/>';
    }
    if (o.look === 0) {          // side-swept
      return '<path d="M283 170C276 120 302 98 332 98C364 98 388 118 378 170C376 150 366 136 346 130C330 140 306 146 290 150C286 156 284 162 283 170Z" fill="' + L.hair + '"/>' +
        '<path d="M300 118C320 108 350 108 366 122" stroke="' + L.hi + '" stroke-width="4" fill="none" stroke-linecap="round"/>';
    }
    if (o.look === 1) {          // short and wavy
      return '<path d="M283 168C278 118 306 100 332 100C360 100 384 118 377 168C372 146 356 132 334 131C308 131 290 144 283 168Z" fill="' + L.hair + '"/>';
    }
    // short coils, a little height on top
    var dots = [[298, 108], [314, 99], [332, 96], [350, 99], [366, 108], [306, 120], [324, 112], [342, 112], [358, 120]];
    return '<path d="M284 160C282 110 304 90 330 90C356 90 380 108 376 160C372 140 356 130 330 130C306 130 290 140 284 160Z" fill="' + L.hair + '"/>' +
      dots.map(function (p) { return '<circle cx="' + p[0] + '" cy="' + p[1] + '" r="3.2" fill="' + L.hi + '"/>'; }).join("");
  }

  function face(o, L) {
    var rx = o.girl ? 45 : 47, ry = o.girl ? 55 : 57, ex = o.girl ? 286 : 283, ex2 = o.girl ? 374 : 377;
    var s = '<ellipse cx="' + ex + '" cy="176" rx="9" ry="14" fill="' + L.ear + '"/>' +
      '<ellipse cx="' + ex2 + '" cy="176" rx="9" ry="14" fill="' + L.ear + '"/>';
    if (o.girl && o.look === 4) {         // small gold hoops
      s += '<circle cx="' + ex + '" cy="197" r="6" fill="none" stroke="#e2b23c" stroke-width="2.5"/>' +
        '<circle cx="' + ex2 + '" cy="197" r="6" fill="none" stroke="#e2b23c" stroke-width="2.5"/>';
    } else if (o.girl) {
      s += '<circle cx="' + ex + '" cy="193" r="3.6" fill="#f2c14e"/><circle cx="' + ex2 + '" cy="193" r="3.6" fill="#f2c14e"/>';
    }
    s += '<ellipse cx="330" cy="168" rx="' + rx + '" ry="' + ry + '" fill="' + L.skin + '"/>';
    // soft cheeks
    s += '<ellipse cx="302" cy="190" rx="9" ry="6" fill="' + L.shade + '" opacity=".45"/>' +
      '<ellipse cx="358" cy="190" rx="9" ry="6" fill="' + L.shade + '" opacity=".45"/>';
    if (!o.girl && (o.look === 2 || o.look === 4)) {      // a beard (short, or full and neat), then a smile with teeth
      s += (o.look === 2
          ? '<path d="M292 188C296 226 316 236 330 236C344 236 364 226 368 188C362 208 348 214 330 214C312 214 298 208 292 188Z" fill="' + L.hair + '"/>'
          : '<path d="M286 170C286 222 310 244 330 244C350 244 374 222 374 170C368 196 356 208 330 210C304 208 292 196 286 170Z" fill="' + L.hair + '"/>') +
        '<path d="M313 197Q321 189 330 194Q339 189 347 197Q339 200 330 198Q321 200 313 197Z" fill="' + L.hair + '"/>' +
        '<path d="M318 201Q330 212 342 201Z" fill="#fff"/>';
    } else {
      s += '<path d="M312 200Q330 216 348 200" stroke="' + (o.girl ? L.lips : L.line) + '" stroke-width="' + (o.girl ? 5.5 : 5) + '" fill="none" stroke-linecap="round"/>';
    }
    s += '<path d="M330 174Q325 188 334 190" stroke="' + L.nose + '" stroke-width="4" fill="none" stroke-linecap="round"/>';
    s += hairFront(o, L);
    s += '<path d="M302 154Q312 148 322 153M338 153Q348 148 358 154" stroke="' + L.brow + '" stroke-width="' + (o.girl ? 4 : 5) + '" stroke-linecap="round" fill="none"/>';
    s += '<g class="eyes"><ellipse cx="312" cy="170" rx="4.6" ry="5.6" fill="' + EYE + '"/><ellipse cx="348" cy="170" rx="4.6" ry="5.6" fill="' + EYE + '"/>' +
      '<circle cx="313.6" cy="168" r="1.5" fill="#fff"/><circle cx="349.6" cy="168" r="1.5" fill="#fff"/>' +
      (o.girl ? '<path d="M306 166l-5-3M354 166l5-3" stroke="' + EYE + '" stroke-width="2.2" stroke-linecap="round"/>' : "") + "</g>";
    return s;
  }

  // per room: torso colour, sleeve, cuff, and what goes over the torso
  function outfit(o, L, k) {
    var narrow = o.girl;
    var torso = narrow ? "M200 360C204 304 236 272 296 262H364C424 272 456 304 460 360Z"
                       : "M188 360C192 302 228 268 292 258H368C432 268 468 302 472 360Z";
    var f = { torso: torso, before: "", over: "", arm: "", sleeve: "", forearm: "", cuff: "", hand: "" };
    if (o.style === "suit") {
      var navy = narrow ? "#1f3a5a" : "#22344c", lapel = narrow ? "#172d47" : "#1a293d";
      f.fill = navy; f.arm = navy; f.forearm = navy; f.cuff = "#f4f7fa";
      if (narrow) {
        f.over = '<path d="M302 262L330 330L358 262Z" fill="#eaf2fb"/>' +
          '<path d="M310 266Q330 294 350 266" stroke="#e2b23c" stroke-width="2" fill="none"/><circle cx="330" cy="288" r="4" fill="#e2b23c"/>' +
          '<path d="M302 262L288 268L316 334L322 302ZM358 262L372 268L344 334L338 302Z" fill="' + lapel + '"/>';
      } else {
        f.over = '<path d="M300 258L330 334L360 258Z" fill="#fff"/>' +
          '<path d="M300 258L316 250L326 280ZM360 258L344 250L334 280Z" fill="#eef3f8"/>' +
          '<path d="M322 264H338L335 276H325Z" fill="#27a463"/><path d="M325 276H335L342 330L330 346L318 330Z" fill="#2fb872"/>' +
          '<path d="M300 258L284 264L314 334L320 300ZM360 258L376 264L346 334L340 300Z" fill="#1a293d"/>' +
          '<path d="M392 300L414 296L410 306Z" fill="#fff"/>';
      }
    } else if (o.style === "gamer") {
      var hood = narrow ? "#4c3a8f" : "#2f3550", hoodDark = narrow ? "#3d2e75" : "#262b43";
      f.fill = hood; f.arm = hood; f.forearm = hood; f.cuff = hoodDark;
      f.before = '<path d="M280 268C282 236 378 236 380 268Z" fill="' + hoodDark + '"/>';
      f.over = '<path d="M296 262C306 276 354 276 364 262" stroke="' + hoodDark + '" stroke-width="8" fill="none"/>' +
        '<path d="M318 270L315 318M342 270L345 318" stroke="#5eead4" stroke-width="3" stroke-linecap="round"/>' +
        '<circle cx="315" cy="320" r="3.5" fill="#5eead4"/><circle cx="345" cy="320" r="3.5" fill="#5eead4"/>' +
        '<path d="M282 350H378" stroke="' + hoodDark + '" stroke-width="4"/>';
    } else if (o.style === "artsy") {
      f.fill = "url(#fp" + k + ")"; f.arm = L.skin; f.forearm = L.skin; f.cuff = "";
      f.armW = narrow ? 33 : 38; f.foreW = narrow ? 29 : 34;          // bare arms, a little slimmer than sleeves
      f.sleeve = '<path d="M246 300L228 276" stroke="url(#fp' + k + ')" stroke-width="50" stroke-linecap="round"/>';
      f.over = '<path d="M290 300H370V360H290Z" fill="#4f7cac"/>' +
        '<path d="M262 278L292 304M398 278L368 304" stroke="#4f7cac" stroke-width="12" stroke-linecap="round"/>' +
        '<circle cx="292" cy="306" r="4" fill="#d9e3ee"/><circle cx="368" cy="306" r="4" fill="#d9e3ee"/>' +
        '<path d="M318 322H342V340H318Z" fill="#456f9c"/>' +
        '<circle cx="306" cy="334" r="4" fill="#ffd23f"/><circle cx="352" cy="318" r="3" fill="#ff7a59"/>' +
        '<circle cx="344" cy="348" r="3.5" fill="#3ddc84"/>';
      f.hand = '<circle cx="200" cy="140" r="3" fill="#ff7a59"/><circle cx="212" cy="150" r="2.5" fill="#5bb8ff"/>';
    } else {                                   // musician
      var jacket = narrow ? "#7a3b2e" : "#3d5a80", jDark = narrow ? "#62301f" : "#2f4866";
      f.fill = "#1f2024"; f.arm = jacket; f.forearm = jacket; f.cuff = jDark;
      f.before = '<path d="M292 258C292 230 368 230 368 258" stroke="#26262c" stroke-width="9" fill="none"/>';
      // tee: two beamed notes
      f.over = '<path d="M324 322V298L346 292V316" stroke="#3ddc84" stroke-width="3.5" fill="none" stroke-linejoin="round"/>' +
        '<path d="M324 298L346 292" stroke="#3ddc84" stroke-width="7"/>' +
        '<ellipse cx="318" cy="322" rx="7" ry="5.5" fill="#3ddc84" transform="rotate(-20 318 322)"/>' +
        '<ellipse cx="340" cy="316" rx="7" ry="5.5" fill="#3ddc84" transform="rotate(-20 340 316)"/>' +
        (narrow ? '<path d="M200 360C204 304 236 272 296 262L308 266L300 360ZM460 360C456 304 424 272 364 262L352 266L360 360Z" fill="' + jacket + '"/>'
                : '<path d="M188 360C192 302 228 268 292 258L306 262L300 360ZM472 360C468 302 432 268 368 258L354 262L360 360Z" fill="' + jacket + '"/>') +
        '<path d="M292 260L304 284L310 264ZM368 260L356 284L350 264Z" fill="' + jDark + '"/>' +
        // headphones resting round the neck: the band behind it, the cups on the collar, tipped out
        '<g transform="rotate(-24 298 264)"><rect x="284" y="248" width="28" height="34" rx="12" fill="#26262c"/>' +
          '<rect x="290" y="254" width="16" height="22" rx="7" fill="#3a3a44"/><path d="M286 258V272" stroke="#3ddc84" stroke-width="3" stroke-linecap="round"/></g>' +
        '<g transform="rotate(24 362 264)"><rect x="348" y="248" width="28" height="34" rx="12" fill="#26262c"/>' +
          '<rect x="354" y="254" width="16" height="22" rx="7" fill="#3a3a44"/><path d="M374 258V272" stroke="#3ddc84" stroke-width="3" stroke-linecap="round"/></g>';
    }
    return f;
  }

  function headgear(o, L) {
    var top = hairTop(o);
    if (o.style === "gamer") {
      var a = "#38e8ff";
      var band = "M274 178C266 " + (top - 20) + " 394 " + (top - 20) + " 386 178";
      return '<path d="' + band + '" stroke="#1d1f2b" stroke-width="11" fill="none" stroke-linecap="round"/>' +
        '<path d="' + band + '" pathLength="100" stroke-dasharray="0 32 36 32" stroke="' + a + '" stroke-width="3" fill="none" stroke-linecap="round"/>' +
        '<ellipse cx="278" cy="178" rx="14" ry="21" fill="#1d1f2b"/><ellipse cx="382" cy="178" rx="14" ry="21" fill="#1d1f2b"/>' +
        '<ellipse cx="274" cy="178" rx="5" ry="11" fill="' + a + '"/><ellipse cx="386" cy="178" rx="5" ry="11" fill="' + a + '"/>' +
        '<path d="M280 194C284 220 300 224 314 216" stroke="#1d1f2b" stroke-width="5" fill="none" stroke-linecap="round"/>' +
        '<circle cx="316" cy="215" r="5.5" fill="' + a + '"/>';
    }
    if (o.style === "artsy") {
      var g = '<g fill="rgba(255,255,255,.18)" stroke="#2b2420" stroke-width="3.5"><circle cx="312" cy="170" r="13"/><circle cx="348" cy="170" r="13"/></g>' +
        '<path d="M325 168Q330 164 335 168M299 168L287 165M361 168L373 165" stroke="#2b2420" stroke-width="3" fill="none" stroke-linecap="round"/>';
      if (o.girl) {
        g += '<path d="M287 ' + (o.look === 2 ? 132 : 138) + 'C302 110 358 110 373 ' + (o.look === 2 ? 132 : 138) + '" stroke="#ff7a59" stroke-width="10" fill="none" stroke-linecap="round"/>' +
          '<path d="M300 122l3 3M318 116l3 3M340 116l3 3M358 122l3 3" stroke="#ffd23f" stroke-width="3" stroke-linecap="round"/>';
      } else if (o.look !== 2) {
        g += '<path d="M282 140C280 108 308 92 336 94C366 96 388 112 380 138C360 128 306 128 282 140Z" fill="#c8553d"/>' +
          '<circle cx="334" cy="92" r="5" fill="#c8553d"/>';
      }
      return g;
    }
    return "";
  }

  function person(o, L, k) {
    var f = outfit(o, L, k), narrow = o.girl;
    var neck = narrow ? "M314 214H346V264Q330 272 314 264Z" : "M312 214H348V262Q330 272 312 262Z";
    return '<g class="sway">' +
      hairBack(o, L) + f.before +
      '<path d="M246 300L198 236" stroke="' + f.arm + '" stroke-width="' + (f.armW || (narrow ? 40 : 46)) + '" stroke-linecap="round"/>' + f.sleeve +
      '<path d="' + neck + '" fill="' + L.shade + '"/>' +
      '<path d="' + f.torso + '" fill="' + f.fill + '"/>' + f.over +
      face(o, L) + headgear(o, L) +
      '<g class="wave">' +
        '<path d="M198 236L204 178" stroke="' + f.forearm + '" stroke-width="' + (f.foreW || (narrow ? 34 : 40)) + '" stroke-linecap="round"/>' +
        (f.cuff ? '<rect x="186" y="158" width="38" height="14" rx="5" fill="' + f.cuff + '"/>' : "") +
        '<rect x="184" y="112" width="42" height="50" rx="16" fill="' + L.skin + '"/>' +
        '<rect x="185" y="92" width="9.5" height="30" rx="4.75" fill="' + L.skin + '"/>' +
        '<rect x="196" y="86" width="9.5" height="34" rx="4.75" fill="' + L.skin + '"/>' +
        '<rect x="207" y="88" width="9.5" height="32" rx="4.75" fill="' + L.skin + '"/>' +
        '<rect x="218" y="96" width="9" height="26" rx="4.5" fill="' + L.skin + '"/>' +
        '<rect x="222" y="120" width="11" height="28" rx="5.5" fill="' + L.skin + '" transform="rotate(32 227 134)"/>' +
        '<path d="M194 128v10M205 126v12M216 128v10" stroke="' + L.shade + '" stroke-width="2" stroke-linecap="round" opacity=".7"/>' +
        f.hand +
      "</g>" +
    "</g>";
  }

  // ------------------------------------------------------------------ the rooms

  function room(o, k) {
    if (o.style === "suit") {
      return '<rect width="640" height="360" fill="#e1eaf2"/>' +
        '<path d="M34 34H210L330 360H0V300Z" fill="#fff" opacity=".22"/>' +
        '<rect x="34" y="34" width="176" height="206" rx="8" fill="url(#fs' + k + ')"/>' +
        '<path d="M38 200C84 176 142 172 206 192V232Q206 236 202 236H42Q38 236 38 232Z" fill="#8fe3b4"/>' +
        '<rect x="34" y="34" width="176" height="206" rx="8" fill="none" stroke="#fff" stroke-width="9"/>' +
        '<path d="M122 36V238M36 137H208" stroke="#fff" stroke-width="6"/>' +
        '<rect x="470" y="60" width="96" height="70" rx="4" fill="#fff"/><rect x="478" y="68" width="80" height="54" fill="#bfe3ff"/>' +
        '<circle cx="500" cy="88" r="9" fill="#ffd23f"/><path d="M478 122L506 98L526 112L540 102L558 122Z" fill="#3ddc84"/>' +
        '<path d="M540 238H608L600 300H548Z" fill="#fff"/>' +
        '<ellipse cx="552" cy="200" rx="18" ry="44" fill="#3ddc84" transform="rotate(-22 552 238)"/>' +
        '<ellipse cx="574" cy="192" rx="17" ry="50" fill="#2fb872" transform="rotate(6 574 238)"/>' +
        '<ellipse cx="596" cy="206" rx="16" ry="40" fill="#3ddc84" transform="rotate(28 596 240)"/>';
    }
    if (o.style === "gamer") {
      return '<rect width="640" height="360" fill="#171a2e"/>' +
        // the light strip: a repeating gradient that slides (cheap), twice as wide as the frame
        '<g class="led"><rect x="-640" y="0" width="1280" height="10" fill="url(#fl' + k + ')"/>' +
        '<rect x="-640" y="10" width="1280" height="90" fill="url(#fl' + k + ')" opacity=".18"/></g>' +
        '<circle cx="110" cy="130" r="48" fill="none" stroke="#f472b6" stroke-width="5"/>' +
        '<circle cx="110" cy="130" r="48" fill="none" stroke="#f472b6" stroke-width="16" opacity=".15"/>' +
        '<path d="M92 112h8v-4h8v4h4v-4h8v4h8v14h-4v6h-6v6h-6v6h-4v-6h-6v-6h-6v-6h-4z" fill="#f472b6"/>' +
        '<path d="M470 168H612" stroke="#2c3252" stroke-width="6" stroke-linecap="round"/>' +
        '<rect x="486" y="138" width="24" height="27" rx="4" fill="#38e8ff"/>' +
        '<circle cx="536" cy="152" r="13" fill="#a78bfa"/>' +
        '<rect x="560" y="140" width="44" height="25" rx="12" fill="#3a405f"/><circle cx="572" cy="152" r="4" fill="#f472b6"/><circle cx="592" cy="152" r="4" fill="#38e8ff"/>' +
        '<path d="M250 360V122C250 74 280 54 330 54C380 54 410 74 410 122V360Z" fill="#232741"/>' +
        '<path d="M262 360V126C262 96 276 80 296 74M398 360V126C398 96 384 80 364 74" stroke="#f472b6" stroke-width="7" fill="none" stroke-linecap="round"/>';
    }
    if (o.style === "artsy") {
      return '<rect width="640" height="360" fill="#f6ead9"/>' +
        '<path d="M20 26Q170 56 320 26T620 26" stroke="#b9a58c" stroke-width="2" fill="none"/>' +
        [[60, 34, "#ffd23f"], [120, 42, "#ff7a59"], [180, 44, "#5bb8ff"], [240, 38, "#3ddc84"], [400, 38, "#ffd23f"], [460, 44, "#ff7a59"], [520, 42, "#5bb8ff"], [580, 34, "#3ddc84"]]
          .map(function (p) { return '<circle cx="' + p[0] + '" cy="' + p[1] + '" r="5" fill="' + p[2] + '"/>'; }).join("") +
        '<path d="M86 360L120 220M190 360L156 220M138 220V360" stroke="#b07a4a" stroke-width="7" stroke-linecap="round"/>' +
        '<rect x="54" y="64" width="150" height="166" rx="3" fill="#fffdf8" stroke="#e3d6c4" stroke-width="3"/>' +
        '<circle cx="104" cy="122" r="30" fill="#ff7a59"/><path d="M128 190C148 140 186 150 190 108" stroke="#2f8f9d" stroke-width="12" fill="none" stroke-linecap="round"/>' +
        '<path d="M70 206Q100 186 130 206T190 206" stroke="#ffd23f" stroke-width="8" fill="none" stroke-linecap="round"/>' +
        '<rect x="478" y="86" width="104" height="76" rx="3" fill="#fffdf8" stroke="#e3d6c4" stroke-width="3"/>' +
        '<path d="M488 150L516 112L538 140L552 124L572 150Z" fill="#5bb8ff"/><circle cx="560" cy="106" r="9" fill="#ffd23f"/>' +
        '<path d="M490 214H600" stroke="#c9b293" stroke-width="5" stroke-linecap="round"/>' +
        '<rect x="500" y="190" width="18" height="24" rx="3" fill="#ff7a59"/><rect x="524" y="184" width="18" height="30" rx="3" fill="#5bb8ff"/>' +
        '<rect x="548" y="194" width="18" height="20" rx="3" fill="#3ddc84"/><path d="M576 214L586 168M582 214L596 172" stroke="#b07a4a" stroke-width="3"/>';
    }
    // musician
    var foam = "";
    for (var r = 0; r < 3; r++) {
      for (var c = 0; c < 3; c++) {
        var x = 36 + c * 54, y = 40 + r * 54;
        foam += '<rect x="' + x + '" y="' + y + '" width="50" height="50" fill="#3a3046"/>' +
          '<path d="M' + x + ' ' + y + 'L' + (x + 50) + ' ' + (y + 50) + 'H' + x + 'Z" fill="#332a3e"/>';
      }
    }
    return '<rect width="640" height="360" fill="#2a2233"/>' +
      '<circle cx="520" cy="60" r="150" fill="url(#fw' + k + ')"/>' + foam +
      '<path d="M556 46V150" stroke="#8a5a2b" stroke-width="10"/><rect x="546" y="26" width="20" height="26" rx="4" fill="#6b4422"/>' +
      '<path d="M548 44l-8-2M548 36l-8-2M564 44l8-2M564 36l8-2" stroke="#d9c39a" stroke-width="2.5" stroke-linecap="round"/>' +
      '<circle cx="556" cy="176" r="30" fill="#d08b45"/><circle cx="556" cy="230" r="40" fill="#d08b45"/>' +
      '<circle cx="556" cy="214" r="12" fill="#2a2233"/><path d="M546 260H566" stroke="#5a3a1c" stroke-width="5"/>' +
      '<path d="M552 52V256M560 52V256" stroke="#e8e1d4" stroke-width="1.2"/>';
  }

  function front(o) {
    if (o.style !== "musician") return "";
    return '<path d="M640 238L494 252" stroke="#1d1d22" stroke-width="7" stroke-linecap="round"/>' +
      '<rect x="470" y="236" width="40" height="78" rx="20" fill="#2b2b31"/>' +
      '<path d="M474 262H506M474 276H506M474 290H506" stroke="#4a4a52" stroke-width="3"/>' +
      '<circle cx="440" cy="268" r="34" fill="#1d1d22" opacity=".28"/><circle cx="440" cy="268" r="34" fill="none" stroke="#1d1d22" stroke-width="4"/>';
  }

  function svg(o, k) {
    k = k || "x";
    var L = LOOKS[o.look];
    return '<svg class="feed" viewBox="0 0 640 360" preserveAspectRatio="xMidYMid slice" aria-hidden="true">' +
      '<defs>' +
        '<linearGradient id="fs' + k + '" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#a9dbff"/><stop offset="1" stop-color="#e9f6ff"/></linearGradient>' +
        '<linearGradient id="fl' + k + '" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="640" y2="0" spreadMethod="repeat">' +
          '<stop offset="0" stop-color="#8b5cf6"/><stop offset=".33" stop-color="#22d3ee"/><stop offset=".66" stop-color="#f472b6"/><stop offset="1" stop-color="#8b5cf6"/></linearGradient>' +
        '<radialGradient id="fw' + k + '"><stop offset="0" stop-color="#ffb35c" stop-opacity=".35"/><stop offset="1" stop-color="#ffb35c" stop-opacity="0"/></radialGradient>' +
        '<pattern id="fp' + k + '" width="14" height="14" patternUnits="userSpaceOnUse"><rect width="14" height="14" fill="#fbfbf8"/><rect width="14" height="6" fill="#ff7a59"/></pattern>' +
        '<radialGradient id="fv' + k + '" cx="50%" cy="46%" r="72%"><stop offset=".62" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".2"/></radialGradient>' +
      "</defs>" +
      room(o, k) + person(o, L, k) + front(o) +
      '<rect width="640" height="360" fill="url(#fv' + k + ')"/></svg>';
  }

  // the motion, shared by every copy
  if (!document.getElementById("uaw-feed-css")) {
    var st = document.createElement("style");
    st.id = "uaw-feed-css";
    st.textContent =
      ".feed .sway{transform-origin:330px 360px;animation:uaw-sway 3.4s ease-in-out infinite alternate}" +
      ".feed .wave{transform-origin:198px 236px;animation:uaw-wave .55s ease-in-out infinite alternate}" +
      ".feed .eyes{transform-origin:330px 170px;animation:uaw-blink 4.2s infinite}" +
      ".feed .led{animation:uaw-led 8s linear infinite}" +
      ".idle .feed *{animation-play-state:paused!important}" +
      "@keyframes uaw-sway{from{transform:rotate(-1.2deg)}to{transform:rotate(1.2deg)}}" +
      "@keyframes uaw-wave{from{transform:rotate(-16deg)}to{transform:rotate(12deg)}}" +
      "@keyframes uaw-blink{0%,45%,49%,100%{transform:none}47%{transform:scaleY(.1)}}" +
      "@keyframes uaw-led{to{transform:translateX(640px)}}" +
      "@media (prefers-reduced-motion:reduce){.feed *{animation:none!important}}";
    document.head.appendChild(st);
  }

  window.uawFeed = { STYLES: STYLES, LOOKS: LOOKS.length, LOOK_NAMES: LOOKS.map(function (l) { return l.name; }),
                     deck: deck, svg: svg };
})();
