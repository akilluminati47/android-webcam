// Pictures can't be dragged off the page, the demo's too (Chrome, Edge and Safari also stop it in the CSS).
document.addEventListener("dragstart", function (e) {
  if (e.target && e.target.nodeName === "IMG") e.preventDefault();
});

// The icon as a Lottie (hero.js, from make_site.py). Without the player the drawn pictures stay.
(function () {
  var root = document.documentElement, L = window.lottie;
  var calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  function still() { root.classList.remove("js"); }
  var json = window.UAW_HERO && JSON.stringify(window.UAW_HERO);    // each player gets its own copy
  if (!L || !json) { still(); return; }

  try {
    function make(id, rest) {
      var box = document.getElementById(id);
      var a = L.loadAnimation({ container: box, renderer: "svg", loop: false, autoplay: false,
                                animationData: JSON.parse(json) });
      a.busy = false;
      a.addEventListener("complete", function () { a.busy = false; });
      a.go = function (from, to) {
        if (calm || a.busy) return;
        a.busy = true;
        a.playSegments([from, to], true);
      };
      box.classList.add("live");
      if (calm) a.goToAndStop(rest, true);
      return a;
    }
    var mini = make("mini", 69), cam = make("cam", 69), camBox = document.getElementById("cam");
    mini.go(0, 70);                                                   // title icon: slides up, once
    setTimeout(function () { cam.go(0, 70); }, 300);                  // camera: slides up
    // mouse over: the droid blinks, every time, even mid-slide (CSS on its lids, not a Lottie segment)
    camBox.addEventListener("pointerenter", function (e) {
      if (e.pointerType !== "mouse" || calm) return;
      camBox.classList.remove("blink");
      void camBox.offsetWidth;
      camBox.classList.add("blink");
    });
    camBox.addEventListener("animationend", function () { camBox.classList.remove("blink"); });
    camBox.addEventListener("click", function () { cam.go(80, 140); });   // takes a picture: ducks, flash, back
  } catch (e) {
    still();
  }
})();
