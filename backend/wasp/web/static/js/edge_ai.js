// Edge AI view: the XIAO's anomaly score and 5 min forecasts next to the rules.
// Advisory only: the rules decide. Renders on every "wasp:state" event from app.js.
(function () {
  const LIMIT_AT = 0.7;
  const STEP = { heat: 0.2, gas: 15 };

  const num = (v) => typeof v === "number" && isFinite(v);
  const mmss = (s) => Math.floor(s / 60) + ":" + String(Math.floor(s % 60)).padStart(2, "0");
  const etaText = (w) => w.level + " IN " + Math.max(1, Math.round(w.eta_min)) + " MIN";

  function status(a) {
    if (!a) return ["offline", "OFFLINE"];
    if (a.sim && a.ready) return ["sim", "REPLAY " + (a.sim_time || "")];
    if (a.status === "ready") return ["ready", "LIVE \u00b7 EVERY 10 S"];
    if (a.status === "warming") return ["warming", num(a.warm_s) && !a.sim ? "WARMING UP " + mmss(a.warm_s) : "WARMING UP"];
    return ["offline", "OFFLINE"];
  }

  function meter(score, limit) {
    if (!num(score) || !num(limit) || limit <= 0) return 0;
    return Math.max(0, Math.min(1, LIMIT_AT * Math.log10(1 + Math.max(0, score)) / Math.log10(1 + limit)));
  }

  function trend(key, f) {
    if (!num(f.now) || !num(f.in5)) return "flat";
    const d = f.in5 - f.now;
    return Math.abs(d) < STEP[key] ? "flat" : d > 0 ? "up" : "down";
  }

  function fmt(key, v) {
    if (!num(v)) return "--";
    return key === "heat" ? v.toFixed(1) + " C" : String(Math.round(v));
  }

  function set(root, name, value) {
    const el = root.querySelector('[data-ai="' + name + '"]');
    if (el && el.textContent !== value) el.textContent = value;
    return el;
  }

  function attr(root, name, key, value) {
    const el = root.querySelector('[data-ai="' + name + '"]');
    if (el && el.getAttribute(key) !== value) el.setAttribute(key, value);
  }

  function footText(a) {
    if (a.lead && num(a.lead.lead_min)) {
      const what = a.lead.what === "heat" ? "heat index" : "gas";
      return ["lead", "AI warned <b>" + a.lead.lead_min.toFixed(1) + " min</b> before the rules (" + what + " " + a.lead.level +
        (a.lead.sim ? ", replay time" : ", " + a.lead.at) + ")"];
    }
    const t = a.today || {};
    const best = num(t.best_lead_min) ? " \u00b7 best lead " + t.best_lead_min.toFixed(1) + " min" : "";
    return ["today", "Today: <b>" + (t.anomalies || 0) + "</b> anomalies \u00b7 <b>" + (t.forecasts || 0) + "</b> early warnings" + best];
  }

  function renderFull(box, a) {
    const [state, label] = status(a);
    attr(box, "status", "data-state", state);
    set(box, "status", label);
    const ready = !!(a && a.ready);
    const anom = (a && a.anomaly) || {};
    attr(box, "anom-row", "data-state", ready && anom.active ? "alert" : "");
    const fill = box.querySelector('[data-ai="anom-fill"]');
    if (fill) fill.style.width = (ready ? meter(anom.score, anom.threshold) * 100 : 0).toFixed(1) + "%";
    set(box, "anom-state", !ready ? "--" : anom.active ? "UNUSUAL" : "NORMAL");
    const row = box.querySelector('[data-ai="anom-row"]');
    if (row) row.title = ready && num(anom.score) ? "Score " + anom.score.toFixed(1) + (num(anom.threshold) ? " / limit " + anom.threshold.toFixed(0) : "") : "";
    ["heat", "gas"].forEach((key) => {
      const f = (a && a[key]) || {};
      const w = ready ? f.warn : null;
      attr(box, key + "-row", "data-state", w ? (w.level === "MEDIUM" ? "medium" : "high") : "");
      set(box, key + "-now", ready && num(f.now) ? (key === "heat" ? f.now.toFixed(1) : String(Math.round(f.now))) : "--");
      set(box, key + "-in5", ready ? fmt(key, f.in5) : "--");
      attr(box, key + "-dir", "data-dir", ready ? trend(key, f) : "flat");
      const dir = trend(key, f);
      const row = box.querySelector('[data-ai="' + key + '-row"]');
      if (row) row.title = ready ? "Now " + fmt(key, f.now) + ", forecast in 5 min " + fmt(key, f.in5) : "";
      set(box, key + "-warn", !ready ? "--" : w ? etaText(w) : dir === "up" ? "RISING" : dir === "down" ? "FALLING" : "STEADY");
    });
    const foot = box.querySelector('[data-ai="foot"]');
    if (foot) {
      const [kind, html] = a && a.status !== "offline" ? footText(a) : ["off", "Edge AI offline: no ML data from the XIAO"];
      if (foot.dataset.html !== html) { foot.dataset.html = html; foot.innerHTML = html; foot.dataset.kind = kind; }
    }
  }

  function compactChips(a) {
    const [state, label] = status(a);
    if (!a || !a.ready) return [[state === "offline" ? "ai-off" : "ai", "EDGE AI " + label, "Edge AI on the XIAO"]];
    const chips = [["ai", "EDGE AI " + (a.sim ? "REPLAY" : "LIVE"), "Anomaly detection and 5 min forecasts running on the XIAO"]];
    const warns = [["heat", "HEAT"], ["gas", "GAS"]].filter(([key]) => (a[key] || {}).warn).map(([key, name]) => {
      const w = a[key].warn;
      return [w.level === "MEDIUM" ? "medium" : "high", name + " " + etaText(w), "Edge AI forecast (estimate). The rules raise the real alarm."];
    });
    warns.filter((c) => c[0] === "high").forEach((c) => chips.push(c));
    if (a.anomaly.active) chips.push(["anomaly", "ANOMALY", "Readings don't match a normal site. Check the area."]);
    warns.filter((c) => c[0] === "medium").forEach((c) => chips.push(c));
    if (chips.length === 1) {
      const title = "Heat index in 5 min: " + fmt("heat", (a.heat || {}).in5) + ", gas in 5 min: " + fmt("gas", (a.gas || {}).in5);
      chips.push(["ok", "NORMAL \u00b7 NO LIMIT AHEAD", title]);
    }
    return chips;
  }

  function renderCompact(box, a) {
    let chips = compactChips(a);
    const max = parseInt(box.dataset.aiMax || "0", 10);
    if (max && chips.length > max) {
      const extra = chips.slice(max - 1);
      chips = chips.slice(0, max - 1).concat([[extra[0][0], extra[0][1] + " +" + (extra.length - 1), extra.map((c) => c[1]).join(", ")]]);
    }
    const sig = JSON.stringify(chips);
    if (box.dataset.sig === sig) return;
    box.dataset.sig = sig;
    box.replaceChildren(...chips.map(([kind, label, title]) => {
      const chip = document.createElement("span");
      chip.className = "adv-chip";
      chip.dataset.kind = kind;
      chip.textContent = label;
      chip.title = title;
      return chip;
    }));
  }

  function renderHeader(a) {
    const chip = document.getElementById("ai-chip");
    if (!chip) return;
    let [state, label] = status(a);
    if (a && a.ready && (a.anomaly.active || a.heat.warn || a.gas.warn)) state = "alert";
    if (state === "ready") label = "LIVE";
    if (state === "sim") label = "REPLAY";
    if (state === "alert") label = a.anomaly.active ? "ANOMALY" : "WARNING";
    if (chip.dataset.state !== state) chip.dataset.state = state;
    const b = document.getElementById("ai-chip-state");
    if (b && b.textContent !== label) b.textContent = label;
  }

  function render(state) {
    const a = state && state.advisory;
    renderHeader(a);
    document.querySelectorAll("[data-ai-full]").forEach((box) => renderFull(box, a));
    document.querySelectorAll("[data-ai-compact]").forEach((box) => renderCompact(box, a));
  }

  document.addEventListener("wasp:state", (e) => render(e.detail));
})();
