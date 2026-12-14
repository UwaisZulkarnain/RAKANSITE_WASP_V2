// Skin + light/dark. Loaded in <head> without defer so the page paints in the right skin.
(function () {
  "use strict";

  const SKINS = ["site", "steel", "carbon", "field"];
  const html = document.documentElement;
  let skin = "site";
  let mode = "dark";

  function read(key) {
    try { return localStorage.getItem(key); } catch (_) { return null; }
  }

  function write(key, value) {
    try { localStorage.setItem(key, value); } catch (_) {}
  }

  function parse(value) {
    const m = /^(site|steel|carbon|field)-(dark|light)$/.exec(value || "");
    return m ? { skin: m[1], mode: m[2] } : null;
  }

  function resolve() {
    const q = new URLSearchParams(location.search);
    const urlTheme = parse(q.get("theme"));
    const urlSkin = q.get("skin");
    const stored = parse(read("wasp-theme"));
    const storedSkin = read("wasp-skin");
    if (SKINS.includes(urlSkin)) skin = urlSkin;
    else if (urlTheme) skin = urlTheme.skin;
    else if (SKINS.includes(storedSkin)) skin = storedSkin;
    if (urlTheme) mode = urlTheme.mode;
    else if (stored) mode = stored.mode;
  }

  function apply() {
    html.setAttribute("data-theme", skin + "-" + mode);
    html.setAttribute("data-skin", skin);
    const select = document.getElementById("skin-select");
    if (select) select.value = skin;
    const toggle = document.getElementById("theme-toggle");
    if (toggle) toggle.textContent = mode === "light" ? "DARK" : "LIGHT";
    document.dispatchEvent(new CustomEvent("wasp:theme", { detail: { skin, mode } }));
  }

  function setSkin(next) {
    if (!SKINS.includes(next) || next === skin) return;
    skin = next;
    write("wasp-skin", skin);
    apply();
  }

  function setMode(next) {
    if ((next !== "dark" && next !== "light") || next === mode) return;
    mode = next;
    // Same key and value format as before, so /classic keeps reading it.
    write("wasp-theme", "site-" + mode);
    apply();
  }

  function toggleMode() {
    setMode(mode === "dark" ? "light" : "dark");
  }

  function cycleSkin() {
    setSkin(SKINS[(SKINS.indexOf(skin) + 1) % SKINS.length]);
  }

  resolve();
  apply();

  document.addEventListener("DOMContentLoaded", () => {
    const select = document.getElementById("skin-select");
    if (select) {
      select.addEventListener("change", () => {
        setSkin(select.value);
        select.blur();
      });
    }
    const toggle = document.getElementById("theme-toggle");
    if (toggle) toggle.addEventListener("click", toggleMode);
    apply();
  });

  window.WASPTheme = {
    get skin() { return skin; },
    get mode() { return mode; },
    setSkin,
    setMode,
    toggleMode,
    cycleSkin,
  };
})();
