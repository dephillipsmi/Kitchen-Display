// Applies the theme chosen by "theme" in config.json (see assets/theme.css). Loaded in <head> by every page.
// The last theme is remembered in localStorage so a page opens in the right look at once; the app is then
// asked (/api/awake) in case the config changed. Adding ?theme=NAME to a page address previews a theme.
(function () {
  var d = document.documentElement, ok = /^[a-z0-9-]{1,24}$/;
  function use(t) { if (t && ok.test(t)) d.setAttribute("data-theme", t); }
  var preview = "";
  try { preview = new URLSearchParams(location.search).get("theme") || ""; } catch (e) {}
  if (preview) { use(preview); return; }
  try { use(localStorage.getItem("kd-theme")); } catch (e) {}
  fetch("/api/awake", { cache: "no-store" }).then(function (r) { return r.json(); }).then(function (j) {
    if (j && j.theme && ok.test(j.theme) && d.getAttribute("data-theme") !== j.theme) use(j.theme);
    try { if (j && j.theme) localStorage.setItem("kd-theme", j.theme); } catch (e) {}
  }).catch(function () {});
})();
