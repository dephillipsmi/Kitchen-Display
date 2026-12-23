// Screen-saver sleep. When the app says nobody is near (awake=false) and sleep_mode is "blank" or "images", an
// overlay covers whatever page is showing: plain black ("blank"), or the pictures in assets/images shown one after
// another ("images"; /api/awake reports "blank" instead when that folder has no pictures). The monitor itself stays
// on, so waking is instant. A touch anywhere on the overlay (or someone walking up to the sensor) wakes it.
// Loaded by every page.
// Only the kiosk is covered: a browser that opened the app by a hostname not in "blank_hosts" (a phone or laptop
// using the Q's network address) never is. The kiosk browser must open the app as http://localhost:PORT.
(function () {
  var ov = document.createElement("div");
  ov.id = "kd-blank";
  ov.style.cssText = "position:fixed;left:0;top:0;right:0;bottom:0;background:#000;z-index:2147483647;display:none;cursor:none;touch-action:none;overflow:hidden";
  // two picture layers that cross-fade; object-fit:contain keeps each picture's aspect ratio (bars, never cropping or stretching)
  var layers = [0, 1].map(function () {
    var im = document.createElement("img");
    im.alt = "";
    im.draggable = false;
    im.style.cssText = "position:absolute;left:0;top:0;width:100%;height:100%;object-fit:contain;opacity:0;transition:opacity .8s ease;pointer-events:none;user-select:none";
    ov.appendChild(im);
    return im;
  });
  (document.body || document.documentElement).appendChild(ov);

  // ---- slideshow ----
  var list = [], idx = -1, front = 0, timer = null, running = false, secs = 15, fails = 0;
  function url(name) { return "images/" + encodeURIComponent(name); }
  function showImage(name) {
    var back = layers[1 - front], cur = layers[front], probe = new Image();
    probe.onload = function () {
      if (!running) return;
      fails = 0;
      back.src = probe.src;
      back.style.opacity = 1;
      cur.style.opacity = 0;
      front = 1 - front;
    };
    probe.onerror = function () {                  // unreadable file: skip it (stop if every picture fails)
      if (!running) return;
      if (++fails < list.length) next();
    };
    probe.src = url(name);
  }
  function next() {
    if (!list.length) return;
    idx = (idx + 1) % list.length;
    if (idx === 0 && running) refresh();           // pick up pictures added or removed, once per round
    showImage(list[idx]);
  }
  function refresh(first) {
    fetch("/api/images", { cache: "no-store" }).then(function (r) { return r.json(); }).then(function (j) {
      var fresh = (j && j.images) || [];
      if (!fresh.length) {                         // folder emptied meanwhile: go black
        list = [];
        layers.forEach(function (im) { im.style.opacity = 0; });
        return;
      }
      var cur = list[idx];
      list = fresh;
      if (first) { idx = (idx + 1) % list.length; showImage(list[idx]); }   // carry on after the last picture shown
      else if (cur !== undefined && list.indexOf(cur) >= 0) idx = list.indexOf(cur);
    }).catch(function () {});
  }
  function startShow() {
    if (running) return;
    running = true; fails = 0;
    refresh(true);
    timer = setInterval(next, Math.max(2, secs) * 1000);
  }
  function stopShow() {
    running = false;
    if (timer) { clearInterval(timer); timer = null; }
    layers.forEach(function (im) { im.style.opacity = 0; im.removeAttribute("src"); });
  }

  // ---- black screen / wake ----
  var holdOff = 0;                       // after a touch, stay uncovered until the app reports awake
  var shown = false;
  function show(v, mode) {
    ov.style.display = v ? "block" : "none";
    if (v && mode === "images") startShow(); else if (running) stopShow();
    if (v === shown) return;
    shown = v;
    // no pointer on the black screen: set it on the page too, and nudge the browser to re-evaluate the cursor
    document.documentElement.style.cursor = v ? "none" : "";
    if (v) { ov.style.cursor = "none"; requestAnimationFrame(function () { ov.dispatchEvent(new MouseEvent("mousemove", { bubbles: true })); }); }
  }
  function wake(e) {
    if (e) { e.preventDefault(); e.stopPropagation(); }
    holdOff = Date.now() + 3000;
    show(false);
    try { fetch("/api/wake", { cache: "no-store" }).catch(function () {}); } catch (x) {}
  }
  ov.addEventListener("touchend", wake, { passive: false });   // touchend preventDefault also stops the ghost click
  ov.addEventListener("click", wake);
  function poll() {
    fetch("/api/awake", { cache: "no-store" }).then(function (r) { return r.json(); }).then(function (j) {
      var hosts = j.blank_hosts || ["localhost", "127.0.0.1", "[::1]"];
      var kiosk = hosts.indexOf(location.hostname) >= 0 || hosts.indexOf("[" + location.hostname + "]") >= 0;
      var mode = j.sleep_mode;
      secs = j.image_seconds || 15;
      show(kiosk && (mode === "blank" || mode === "images") && j.awake === false && Date.now() > holdOff, mode);
    }).catch(function () { show(false); })      // app unreachable: never leave the screen black
      .then(function () { setTimeout(poll, 500); });
  }
  poll();
})();
