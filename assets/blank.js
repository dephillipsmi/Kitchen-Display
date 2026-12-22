// Black-screen sleep. When the app says nobody is near (awake=false) and sleep_mode is "blank", a black
// overlay covers whatever page is showing. The monitor itself stays on, so waking is instant.
// A touch anywhere on the overlay (or someone walking up to the sensor) wakes it. Loaded by every page.
// Only the kiosk blanks: a browser that opened the app by a hostname not in "blank_hosts" (a phone or laptop
// using the Q's network address) is never covered. The kiosk browser must open the app as http://localhost:PORT.
(function () {
  var ov = document.createElement("div");
  ov.id = "kd-blank";
  ov.style.cssText = "position:fixed;left:0;top:0;right:0;bottom:0;background:#000;z-index:2147483647;display:none;cursor:none;touch-action:none";
  (document.body || document.documentElement).appendChild(ov);
  var holdOff = 0;                       // after a touch, stay uncovered until the app reports awake
  var shown = false;
  function show(v) {
    ov.style.display = v ? "block" : "none";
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
      show(kiosk && j.sleep_mode === "blank" && j.awake === false && Date.now() > holdOff);
    }).catch(function () { show(false); })      // app unreachable: never leave the screen black
      .then(function () { setTimeout(poll, 500); });
  }
  poll();
})();
