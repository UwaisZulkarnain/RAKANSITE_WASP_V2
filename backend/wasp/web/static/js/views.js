// Layouts beyond the Gridstack grid (Rails, Showcase), environment state colours and the live
// site insights. Rails and Showcase reuse the real panels: they are moved, never copied, so all
// existing rendering keeps working. Monitor and Camera Focus stay the Gridstack layouts.
(function () {
  "use strict";

  const VIEWS = ["monitor", "camera", "rails", "showcase"];
  const ALT = ["rails", "showcase"];
  const COLOURS = ["auto", "grey", "soft", "full"];
  const COLOUR_DEFAULT = { monitor: "grey", camera: "grey", rails: "soft", showcase: "full" };
  const ITEMS = ["helmet", "vest", "goggles", "gloves"];
  const ITEM_LABEL = { helmet: "Helmet", vest: "Vest", goggles: "Goggles", gloves: "Gloves" };
  const GAUGE = { min: 20, max: 55, cx: 120, cy: 120, r: 96 };
  const SVG = "http://www.w3.org/2000/svg";

  const html = document.documentElement;
  const altEl = document.getElementById("alt-view");
  const gridEl = document.getElementById("grid");
  const camView = document.getElementById("camera-view");
  const select = document.getElementById("view-select");
  const colourBtn = document.getElementById("env-color");
  const q = (sel) => document.querySelector(sel);
  const grid = typeof WaspLayout !== "undefined" ? WaspLayout : null;
  const PANELS = {
    camera: q(".camera-panel"), decision: q(".decision-panel"), environment: q(".environment-panel"),
    ppe: q(".ppe-panel"), people: q(".people-panel"), events: q(".events-panel"), links: q(".links-panel"),
  };
  const NODES = {
    "people-list": q("#people-list"),
    "events-count": q("#events-count"), "events-tools": q(".events-panel .panel-tools"),
    "events-body": q(".events-panel .events-body"),
  };

  let view = "monitor";
  let colour = "auto";
  let moved = [];
  let parts = [];
  let state = null;
  let insights = null;
  let insightsAt = 0;
  let pollTimer = null;
  let insetsKey = "";

  function read(key) { try { return localStorage.getItem(key); } catch (_) { return null; } }
  function write(key, value) { try { localStorage.setItem(key, value); } catch (_) {} }
  const narrow = () => document.body.classList.contains("stacked");

  function move(node, target) {
    if (!node || !target) return;
    moved.push({ node, parent: node.parentNode, next: node.nextSibling });
    target.appendChild(node);
  }

  function slot(root, key) { return root.querySelector('[data-slot="' + key + '"]'); }

  function build(name) {
    const tpl = document.getElementById("tpl-" + name);
    altEl.replaceChildren(tpl.content.cloneNode(true));
    altEl.hidden = false;
    ["camera", "decision", "environment", "ppe", "links", "events"].forEach((key) => move(PANELS[key], slot(altEl, key)));
    const cameraSlot = slot(altEl, "camera");
    const rails = Array.from(altEl.querySelectorAll('[data-part$="-rail"]'));
    rails.forEach((rail) => {
      parts.push(rail);
      if (narrow()) cameraSlot.appendChild(rail);
      else camView.appendChild(rail);
      ["people-list", "events-count", "events-tools", "events-body"].forEach((key) => {
        const target = slot(rail, key);
        if (target) move(NODES[key], target);
      });
    });
    const timeline = altEl.querySelector('[data-part="timeline"]');
    if (timeline) { parts.push(timeline); PANELS.camera.appendChild(timeline); }
    updateInsets();
  }

  function teardown() {
    for (let i = moved.length - 1; i >= 0; i--) {
      const m = moved[i];
      m.parent.insertBefore(m.node, m.next && m.next.parentNode === m.parent ? m.next : null);
    }
    moved = [];
    parts.forEach((p) => p.remove());
    parts = [];
    altEl.replaceChildren();
    altEl.hidden = true;
    delete camView.dataset.insetLeft;
    delete camView.dataset.insetRight;
    insetsKey = "";
  }

  function updateInsets() {
    let left = 0, right = 0;
    if (ALT.includes(view) && !narrow()) {
      const l = camView.querySelector(".rail-left"), r = camView.querySelector(".rail-right");
      if (l) left = l.offsetWidth;
      if (r) right = r.offsetWidth;
    }
    const key = left + "|" + right;
    if (key === insetsKey) return;
    insetsKey = key;
    if (left) camView.dataset.insetLeft = String(left); else delete camView.dataset.insetLeft;
    if (right) camView.dataset.insetRight = String(right); else delete camView.dataset.insetRight;
    window.dispatchEvent(new Event("wasp:view"));
  }

  function setView(next, opts) {
    const options = opts || {};
    if (!VIEWS.includes(next)) next = "monitor";
    if (ALT.includes(view)) teardown();
    view = next;
    html.dataset.view = next;
    if (select) select.value = next;
    if (options.save !== false) write("wasp-view", next);
    if (ALT.includes(next)) {
      if (grid && grid.isEditing()) grid.toggleEdit();
      gridEl.hidden = true;
      build(next);
      startPolling();
    } else {
      gridEl.hidden = false;
      stopPolling();
      if (grid && !options.keepGrid) grid.usePreset(next);
      if (grid) grid.refresh();
    }
    applyColour();
    window.dispatchEvent(new Event("wasp:view"));
    window.dispatchEvent(new Event("wasp:layout"));
    if (state) renderState(state);
    renderInsights();
  }

  function cycle() { setView(VIEWS[(VIEWS.indexOf(view) + 1) % VIEWS.length]); }

  function applyColour() {
    const effective = colour === "auto" ? COLOUR_DEFAULT[view] : colour;
    html.dataset.envcolor = effective;
    if (colourBtn) {
      colourBtn.textContent = colour === "auto" ? "AUTO \u00b7 " + effective.toUpperCase() : effective.toUpperCase();
      colourBtn.setAttribute("aria-label", "State colours: " + colourBtn.textContent);
    }
  }

  function setColour(next) {
    colour = COLOURS.includes(next) ? next : "auto";
    write("wasp-envcolor", colour);
    applyColour();
    window.dispatchEvent(new Event("wasp:layout"));
  }

  function cycleColour() { setColour(COLOURS[(COLOURS.indexOf(colour) + 1) % COLOURS.length]); }

  function all(name) { return altEl.querySelectorAll('[data-bind="' + name + '"]'); }
  function set(name, value) { all(name).forEach((el) => { if (el.textContent !== value) el.textContent = value; }); }
  function pad(n) { return String(n).padStart(2, "0"); }
  function hms(total) {
    const s = Math.max(0, Math.floor(total));
    return pad(Math.floor(s / 3600)) + ":" + pad(Math.floor((s % 3600) / 60)) + ":" + pad(s % 60);
  }

  function renderState(s) {
    if (!ALT.includes(view)) return;
    const cv = s.cv || {};
    set("people-count", cv.online ? (cv.person_count || 0) + " in view" : "camera offline");
    if (view === "showcase") { renderRibbon(s); renderGauge(s); }
  }

  function badge(name, risk) {
    all(name).forEach((el) => { el.dataset.risk = risk || "LOW"; el.textContent = risk || "--"; });
  }

  function renderRibbon(s) {
    const ribbon = altEl.querySelector(".sc-ribbon");
    if (!ribbon) return;
    const d = s.decision;
    const stale = !!(d && d.sensor_stale);
    ribbon.dataset.risk = d ? d.risk : "NONE";
    ribbon.dataset.stale = stale ? "1" : "0";
    set("risk", d ? d.risk : "NO DATA");
    set("tier", d ? "TIER " + d.tier : "");
    set("message", !d ? "Waiting for data" : stale ? "Sensor feed stale. Treat readings as unknown." : d.message || "");
    set("reasons", d && d.reasons && d.reasons.length ? d.reasons.slice(0, 3).join(" \u00b7 ") + (d.reasons.length > 3 ? " \u00b7 +" + (d.reasons.length - 3) + " more" : "") : "");
    badge("env", d && d.environment ? d.environment.risk : "LOW");
    badge("vision", d && d.vision ? d.vision.risk : "LOW");
    set("clear", d && d.clear_in_s !== null && d.clear_in_s !== undefined ? "Clearing in " + Math.ceil(d.clear_in_s) + " s" : "");
  }

  function polar(value, radius) {
    const t = Math.max(0, Math.min(1, (value - GAUGE.min) / (GAUGE.max - GAUGE.min)));
    const a = Math.PI * (1 - t);
    return [GAUGE.cx + radius * Math.cos(a), GAUGE.cy - radius * Math.sin(a)];
  }

  function arc(from, to) {
    const a = polar(from, GAUGE.r), b = polar(to, GAUGE.r);
    return "M" + a[0].toFixed(1) + " " + a[1].toFixed(1) + " A" + GAUGE.r + " " + GAUGE.r + " 0 0 1 " + b[0].toFixed(1) + " " + b[1].toFixed(1);
  }

  function svgEl(tag, attrs) {
    const el = document.createElementNS(SVG, tag);
    Object.keys(attrs).forEach((k) => el.setAttribute(k, attrs[k]));
    return el;
  }

  function renderGauge(s) {
    const svg = altEl.querySelector('[data-bind="gauge"]');
    if (!svg) return;
    const th = s.thresholds || {};
    const marks = [th.hi_moderate_c, th.hi_high_c, th.hi_very_high_c];
    const key = marks.join("|");
    if (svg.dataset.key !== key && marks.every((m) => typeof m === "number")) {
      svg.dataset.key = key;
      svg.replaceChildren();
      const bands = [[GAUGE.min, marks[0], "g-ok"], [marks[0], marks[1], "g-warn"], [marks[1], marks[2], "g-alarm"], [marks[2], GAUGE.max, "g-crit"]];
      bands.forEach(([a, b, cls]) => svg.appendChild(svgEl("path", { d: arc(a, b), class: "g-band " + cls })));
      marks.forEach((m) => {
        const p = polar(m, GAUGE.r + 16);
        const label = svgEl("text", { x: p[0].toFixed(1), y: (p[1] + 4).toFixed(1), class: "g-mark", "text-anchor": "middle" });
        label.textContent = String(m);
        svg.appendChild(label);
      });
      svg.appendChild(svgEl("circle", { class: "g-forecast", cx: GAUGE.cx, cy: GAUGE.cy - GAUGE.r, r: 9 }));
      svg.appendChild(svgEl("circle", { class: "g-marker", cx: GAUGE.cx, cy: GAUGE.cy - GAUGE.r, r: 10 }));
      const value = svgEl("text", { class: "g-value", x: GAUGE.cx, y: GAUGE.cy - 14, "text-anchor": "middle" });
      svg.appendChild(value);
    }
    const heat = s.decision && typeof s.decision.heat_index_c === "number" ? s.decision.heat_index_c : null;
    const marker = svg.querySelector(".g-marker"), value = svg.querySelector(".g-value");
    if (!marker || !value) return;
    marker.style.display = heat === null ? "none" : "";
    if (heat !== null) {
      const t = Math.max(0, Math.min(1, (heat - GAUGE.min) / (GAUGE.max - GAUGE.min)));
      marker.style.transform = "rotate(" + (-90 + t * 180).toFixed(1) + "deg)";
    }
    value.textContent = heat === null ? "-- C" : heat.toFixed(1) + " C";
    const ghost = svg.querySelector(".g-forecast");
    const adv = s.advisory;
    const next = adv && adv.ready && adv.heat && typeof adv.heat.in5 === "number" ? adv.heat.in5 : null;
    if (ghost) {
      ghost.style.display = next === null ? "none" : "";
      if (next !== null) {
        const t = Math.max(0, Math.min(1, (next - GAUGE.min) / (GAUGE.max - GAUGE.min)));
        ghost.style.transform = "rotate(" + (-90 + t * 180).toFixed(1) + "deg)";
      }
    }
    svg.setAttribute("aria-label", "Heat index " + value.textContent);
  }

  async function pollInsights() {
    try {
      const response = await fetch("/api/insights", { cache: "no-store", signal: AbortSignal.timeout(3000) });
      if (!response.ok) throw new Error("HTTP " + response.status);
      insights = await response.json();
      insightsAt = Date.now();
      set("ins-state", "LIVE");
    } catch (_) {
      set("ins-state", "OFFLINE");
    }
    renderInsights();
  }

  function startPolling() {
    stopPolling();
    pollInsights();
    pollTimer = setInterval(pollInsights, 5000);
  }

  function stopPolling() {
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = null;
  }

  function renderInsights() {
    if (!ALT.includes(view) || !insights) return;
    renderTimeline();
    renderCompliance();
    renderSummary();
    renderSafe();
  }

  function renderTimeline() {
    const t = insights.timeline || {};
    const win = t.window_s || 3600;
    all("timeline").forEach((bar) => {
      bar.replaceChildren();
      (t.segments || []).forEach(([start, end, level]) => {
        const seg = document.createElement("i");
        seg.className = "tl-seg";
        seg.dataset.l = String(level);
        seg.style.left = (((start + win) / win) * 100).toFixed(3) + "%";
        seg.style.width = Math.max(0.15, ((end - start) / win) * 100).toFixed(3) + "%";
        bar.appendChild(seg);
      });
    });
  }

  function band(pct) {
    if (pct === null || pct === undefined) return "na";
    return pct >= 90 ? "ok" : pct >= 75 ? "warn" : "alarm";
  }

  function renderCompliance() {
    const c = insights.compliance || {};
    const overall = typeof c.overall === "number" ? c.overall : null;
    const circumference = 2 * Math.PI * 42;
    all("ring").forEach((ring) => {
      ring.style.strokeDasharray = ((overall || 0) / 100 * circumference).toFixed(1) + " " + circumference.toFixed(1);
      ring.dataset.band = band(overall);
    });
    set("ring-text", overall === null ? "--" : overall + "%");
    all("bars").forEach((box) => {
      box.replaceChildren();
      ITEMS.forEach((item) => {
        const pct = (c.items || {})[item];
        const label = document.createElement("span");
        label.textContent = ITEM_LABEL[item];
        const bar = document.createElement("span");
        bar.className = "ins-bar";
        bar.dataset.band = band(pct);
        const fill = document.createElement("i");
        fill.style.width = (typeof pct === "number" ? pct : 0) + "%";
        bar.appendChild(fill);
        const value = document.createElement("span");
        value.className = "ins-pct";
        value.textContent = typeof pct === "number" ? String(pct) : "--";
        box.append(label, bar, value);
      });
    });
  }

  function renderSummary() {
    const s = insights.summary || {};
    set("people", String(s.people_seen ?? "--"));
    all("alerts").forEach((el) => {
      el.replaceChildren();
      const high = document.createElement("span");
      high.className = "ins-high";
      high.textContent = (s.alerts_high || 0) + " HIGH";
      const med = document.createElement("span");
      med.className = "ins-med";
      med.textContent = (s.alerts_medium || 0) + " MED";
      el.append(high, document.createTextNode(" \u00b7 "), med);
    });
    set("missed", s.most_missed ? ITEM_LABEL[s.most_missed] || s.most_missed : "None");
    set("worst", s.worst_hour || "None");
  }

  function renderSafe() {
    if (!insights || !insights.safe) return;
    const safe = insights.safe;
    const elapsed = (Date.now() - insightsAt) / 1000;
    const risk = state && state.decision ? state.decision.risk : null;
    const alarm = risk ? risk === "HIGH" || risk === "CRITICAL" : safe.alarm;
    const current = alarm ? 0 : safe.alarm ? elapsed : safe.current_s + elapsed;
    set("safe", hms(current));
    set("safe-label", alarm ? "ALARM ACTIVE" : "WORKING SAFE FOR");
    set("safe-best", "best today " + hms(Math.max(safe.best_today_s || 0, current)));
    altEl.querySelectorAll('[data-bind-alarm="safe"]').forEach((el) => { el.dataset.alarm = alarm ? "1" : "0"; });
  }

  function everySecond() {
    if (!ALT.includes(view)) return;
    set("clock", new Date().toLocaleTimeString("en-GB", { hour12: false }));
    renderSafe();
    updateInsets();
  }

  function init() {
    colour = COLOURS.includes(read("wasp-envcolor")) ? read("wasp-envcolor") : "auto";
    const params = new URLSearchParams(location.search);
    const urlView = params.get("view");
    const urlLayout = params.get("layout");
    if (select) select.addEventListener("change", () => { setView(select.value); select.blur(); });
    if (colourBtn) colourBtn.addEventListener("click", () => { cycleColour(); colourBtn.blur(); });
    document.addEventListener("wasp:state", (e) => { state = e.detail; renderState(state); });
    window.addEventListener("resize", () => requestAnimationFrame(updateInsets));
    setInterval(everySecond, 1000);
    if (VIEWS.includes(urlView)) setView(urlView, { save: false });
    else if (urlLayout === "camera" || urlLayout === "monitor") setView(urlLayout, { save: false, keepGrid: true });
    else {
      const saved = read("wasp-view");
      const start = ALT.includes(saved) ? saved : grid ? grid.current() : "monitor";
      setView(start, { save: false, keepGrid: !ALT.includes(start) });
    }
  }

  window.WASPViews = {
    setView,
    cycle,
    cycleColour,
    setColour,
    isAlt: () => ALT.includes(view),
    current: () => view,
  };

  init();
})();
