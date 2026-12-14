const POLL_MS = 1000;
let failCount = 0;
let lastSeq = null;
let modePosting = false;
let modeActionError = "";
let serialConfirmUntil = 0;
let latestState = null;
const history = { temperature: [], humidity: [], gas_raw: [], heat: [] };
const ITEMS = ["helmet", "vest", "goggles", "gloves", "boots"];
const FRAMING_WORD = { head: "Close-up", torso: "Waist-up", full: "Full body" };
const STATUS_ORDER = { VIOLATION: 0, WARN: 1, SAFE: 2, TOO_FAR: 3 };
const RANGES = {
  temp: { min: 15, max: 50 },
  humid: { min: 0, max: 100, warn: "humid_advice" },
  gas: { min: 0, max: 4095, warn: "gas_medium", alarm: "gas_high" },
  heat: { min: 20, max: 55, warn: "hi_moderate_c", alarm: "hi_high_c" },
};
const peopleCards = new Map();
const snapImages = new Map();

const RSSI_BANDS = [[-55, 4, "Excellent"], [-67, 3, "Good"], [-75, 2, "Fair"], [-85, 1, "Weak"]];
let netScanVisible = false;
let netScanRequestedAt = 0;
let netScanKey = "";
let netSavedKey = "";
let netNoteText = "";
let netNoteTone = "";
let netNoteUntil = 0;
let netConfirm = { key: "", until: 0 };

function rssiInfo(rssi) {
  if (typeof rssi !== "number" || rssi === 0 || rssi < -120) return { bars: 0, word: "--", weak: false };
  for (const [min, bars, word] of RSSI_BANDS) if (rssi >= min) return { bars, word, weak: bars <= 1 };
  return { bars: 0, word: "Very weak", weak: true };
}

function setNetNote(message, tone, ms) {
  netNoteText = message;
  netNoteTone = tone || "";
  netNoteUntil = Date.now() + (ms || 6000);
  const el = document.getElementById("net-note");
  el.textContent = message;
  el.dataset.tone = netNoteTone;
}

function confirmTwice(key, message) {
  const now = Date.now();
  if (netConfirm.key === key && now < netConfirm.until) {
    netConfirm = { key: "", until: 0 };
    return true;
  }
  netConfirm = { key, until: now + 5000 };
  setNetNote(message, "warn", 5000);
  return false;
}

async function wifiAction(body, pendingText) {
  const net = latestState && latestState.network;
  if (!net || !net.serial) {
    setNetNote("Needs the XIAO connected over USB", "warn");
    return false;
  }
  setNetNote(pendingText, "", 2500);
  try {
    const response = await fetch("/api/wifi", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await response.json();
    if (!response.ok || !data.sent) {
      setNetNote(data.error || "Not sent", "warn");
      return false;
    }
    return true;
  } catch (_) {
    setNetNote("Backend unreachable", "warn");
    return false;
  }
}

function ackText(ack) {
  const reasons = { "built-in": "already built into the firmware (edit secrets.h)", "list full": "saved list is full (5 added max)", "password length": "password must be 8 to 63 characters" };
  if (!ack.ok) return "Not done: " + (reasons[ack.reason] || ack.reason || "unknown");
  if (ack.wifi_ack === "add") return (ack.reason === "updated" ? "Updated " : "Saved ") + ack.ssid;
  if (ack.wifi_ack === "delete") return "Removed " + ack.ssid;
  if (ack.wifi_ack === "roam") return "Auto-switch " + ack.reason;
  if (ack.wifi_ack === "setup") return "Setup page " + ack.reason;
  if (ack.wifi_ack === "scan") return "Scanning...";
  return "";
}

function eventText(ev) {
  const names = { connected: "Connected to ", disconnected: "Lost ", roam_ok: "Switched to ", roam_none: "Stayed: no better hotspot", roam_start: "Checking other hotspots", portal_open: "Setup page open: ", portal_close: "Setup page closed", beacon: "Laptop found at " };
  const base = names[ev.wifi_event];
  if (!base) return "";
  if (ev.wifi_event === "portal_open") return base + (ev.ap || "");
  if (ev.wifi_event === "beacon") return base + (ev.why || "");
  if (ev.wifi_event === "roam_none" || ev.wifi_event === "roam_start" || ev.wifi_event === "portal_close") return base;
  return base + (ev.ssid || "");
}

function renderNetNote(net) {
  const el = document.getElementById("net-note");
  if (Date.now() < netNoteUntil) return;
  let message = "";
  let tone = "";
  if (net.ack && typeof net.ack_age_s === "number" && net.ack_age_s < 20) {
    message = ackText(net.ack);
    tone = net.ack.ok ? "ok" : "warn";
  } else if (net.event && typeof net.event_age_s === "number" && net.event_age_s < 30) {
    message = eventText(net.event);
  }
  el.textContent = message;
  el.dataset.tone = tone;
}

function renderSavedNetworks(net, currentSsid) {
  const box = document.getElementById("net-saved");
  const saved = net.saved || [];
  const key = JSON.stringify(saved.map((s) => [s.ssid, s.src])) + "|" + currentSsid + "|" + net.serial;
  if (key === netSavedKey) return;
  netSavedKey = key;
  clearChildren(box);
  if (!saved.length) {
    box.textContent = net.serial ? "--" : "-- (USB needed to read the list)";
    return;
  }
  saved.forEach((s) => {
    const chip = document.createElement("span");
    chip.className = "net-chip";
    chip.dataset.current = s.ssid === currentSsid ? "1" : "0";
    const name = document.createElement("span");
    name.textContent = s.ssid;
    chip.appendChild(name);
    if (s.src === "added") {
      const del = document.createElement("button");
      del.type = "button";
      del.textContent = "×";
      del.title = "Remove " + s.ssid;
      del.setAttribute("aria-label", "Remove " + s.ssid);
      del.addEventListener("click", async () => {
        if (!confirmTwice("del:" + s.ssid, "Click × again to remove " + s.ssid)) return;
        await wifiAction({ action: "delete", ssid: s.ssid }, "Removing " + s.ssid + "...");
      });
      chip.appendChild(del);
    }
    box.appendChild(chip);
  });
}

function renderScanList(net, currentSsid) {
  const list = document.getElementById("net-scan-list");
  if (!netScanVisible) { list.hidden = true; return; }
  list.hidden = false;
  const fresh = typeof net.scan_age_s === "number" && net.scan_age_s * 1000 <= Date.now() - netScanRequestedAt + 1000;
  const scan = fresh ? (net.scan || []) : null;
  const key = JSON.stringify(scan) + "|" + currentSsid;
  if (key === netScanKey) return;
  netScanKey = key;
  clearChildren(list);
  if (!scan || !scan.length) {
    const empty = document.createElement("div");
    empty.className = "net-empty";
    empty.textContent = scan ? "No networks found" : "Scanning...";
    list.appendChild(empty);
    return;
  }
  scan.slice().sort((a, b) => (b.rssi || -127) - (a.rssi || -127)).forEach((row) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "net-scan-row";
    const name = document.createElement("span");
    name.textContent = row.ssid || "(hidden)";
    const signal = document.createElement("span");
    signal.textContent = row.rssi + " dBm · " + rssiInfo(row.rssi).word;
    const tag = document.createElement("span");
    tag.className = "net-tag";
    tag.textContent = row.ssid === currentSsid ? "CURRENT" : row.known ? "SAVED" : "ADD";
    btn.append(name, signal, tag);
    btn.addEventListener("click", () => { if (!row.known) openNetForm(row.ssid); });
    list.appendChild(btn);
  });
}

function openNetForm(ssid) {
  const form = document.getElementById("net-form");
  const ssidEl = document.getElementById("net-form-ssid");
  const passEl = document.getElementById("net-form-pass");
  form.hidden = false;
  ssidEl.value = ssid || "";
  passEl.value = "";
  (ssid ? passEl : ssidEl).focus();
}

function closeNetForm() {
  document.getElementById("net-form").hidden = true;
  document.getElementById("net-form-ssid").value = "";
  document.getElementById("net-form-pass").value = "";
}

function renderNetwork(state) {
  const net = state.network;
  if (!document.getElementById("net-section")) return;
  const stateEl = document.getElementById("net-state");
  if (!net) { stateEl.textContent = "UNAVAILABLE"; stateEl.dataset.state = "idle"; return; }
  const live = net.live || {};
  const stale = state.decision && state.decision.sensor_stale;
  const wst = stale ? "no data" : (live.wst || (net.status && net.status.state) || "--");
  stateEl.textContent = String(wst).toUpperCase();
  stateEl.dataset.state = wst === "connected" ? "ok" : ["portal", "roaming", "connecting", "scanning", "no data"].includes(wst) ? "warn" : "idle";
  const connected = wst === "connected";
  text("net-ssid", live.ssid || "--");
  const info = rssiInfo(connected ? live.rssi : null);
  const bars = document.getElementById("net-bars");
  bars.dataset.level = String(info.bars);
  bars.dataset.weak = info.weak ? "1" : "0";
  text("net-rssi", connected && typeof live.rssi === "number" ? live.rssi + " dBm · " + info.word : "--");
  const source = { beacon: "auto-found", saved: "remembered", default: "fallback address" }[live.lapsrc] || "--";
  text("net-laptop", live.lap ? live.lap + " · " + source : "--");
  renderSavedNetworks(net, live.ssid);
  const roamOn = live.roam === 1 || live.roam === true;
  const last = net.status && net.status.last_switch && net.status.last_switch !== "none" ? " · last: " + net.status.last_switch : "";
  text("net-roam", live.roam === undefined || live.roam === null ? "--" : roamOn ? "ON · " + (live.wsw || 0) + " switches" + last : "OFF");
  document.getElementById("net-roam-toggle").setAttribute("aria-pressed", String(roamOn));
  const portalOpen = live.portal === 1 || live.portal === true;
  const portalOk = net.status ? net.status.portal_ok : null;
  text("net-portal", portalOpen ? "OPEN · " + ((net.status && net.status.ap) || "WASP-SETUP") : portalOk === false ? "DISABLED · set SETUP_AP_PASS" : "CLOSED");
  document.getElementById("net-setup").textContent = portalOpen ? "CLOSE SETUP" : "SETUP PAGE";
  renderScanList(net, live.ssid);
  renderNetNote(net);
}

function initNetwork() {
  document.getElementById("net-scan").addEventListener("click", async () => {
    if (await wifiAction({ action: "scan" }, "Scanning nearby networks...")) {
      netScanVisible = true;
      netScanRequestedAt = Date.now();
      netScanKey = "";
      if (latestState) renderNetwork(latestState);
    }
  });
  document.getElementById("net-add").addEventListener("click", () => openNetForm(""));
  document.getElementById("net-form-cancel").addEventListener("click", closeNetForm);
  document.getElementById("net-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const ssidEl = document.getElementById("net-form-ssid");
    const passEl = document.getElementById("net-form-pass");
    const ssid = ssidEl.value.trim();
    const password = passEl.value;
    passEl.value = "";
    if (!ssid) { setNetNote("Enter the hotspot name", "warn"); return; }
    if (password && (password.length < 8 || password.length > 63)) { setNetNote("Password must be 8 to 63 characters", "warn"); return; }
    if (await wifiAction({ action: "add", ssid, password }, "Saving " + ssid + "...")) closeNetForm();
  });
  document.getElementById("net-roam-toggle").addEventListener("click", async () => {
    const live = (latestState && latestState.network && latestState.network.live) || {};
    const on = !(live.roam === 1 || live.roam === true);
    await wifiAction({ action: "roam", on }, on ? "Turning auto-switch on..." : "Turning auto-switch off...");
  });
  document.getElementById("net-setup").addEventListener("click", async () => {
    const live = (latestState && latestState.network && latestState.network.live) || {};
    if (live.portal === 1 || live.portal === true) {
      await wifiAction({ action: "setup", on: false }, "Closing setup page...");
      return;
    }
    if (!confirmTwice("setup", "Opens WASP-SETUP for 3 min. LAN pauses, USB keeps working. Click again to confirm.")) return;
    await wifiAction({ action: "setup", on: true }, "Opening setup page...");
  });
}
let eventFilter = "all";

function text(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value;
}

function clearChildren(el) {
  while (el.firstChild) el.removeChild(el.firstChild);
}

function setBadge(el, risk) {
  el.setAttribute("data-risk", risk);
  el.textContent = risk;
}

function pushHistory(state) {
  const sensor = state.sensor || {};
  if (sensor.seq !== undefined && sensor.seq === lastSeq) return;
  lastSeq = sensor.seq;
  const decision = state.decision || {};
  const values = {
    temperature: sensor.temperature,
    humidity: sensor.humidity,
    gas_raw: sensor.gas_raw,
    heat: decision.heat_index_c,
  };
  Object.keys(values).forEach((key) => {
    if (typeof values[key] === "number") history[key].push(values[key]);
    else history[key].push(null);
    if (history[key].length > 120) history[key].shift();
  });
}

function drawSpark(canvas, values, lines, forecast) {
  if (!canvas) return;
  const rect = canvas.getBoundingClientRect();
  if (rect.width < 2 || rect.height < 2) return;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(rect.width * dpr);
  canvas.height = Math.round(rect.height * dpr);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, rect.width, rect.height);
  const nums = values.filter((v) => typeof v === "number");
  if (nums.length < 2) return;
  const fv = forecast && typeof forecast.v === "number" ? forecast.v : null;
  if (fv !== null) nums.push(fv);
  const span = fv !== null ? rect.width * 0.84 : rect.width;
  let min = Math.min(...nums), max = Math.max(...nums);
  const pad = (max - min) * 0.15 || 1;
  min -= pad; max += pad;
  const yOf = (v) => rect.height - ((v - min) / (max - min)) * (rect.height - 4) - 2;
  const css = getComputedStyle(document.documentElement);
  const tile = canvas.closest(".tile");
  const onFill = tile && (tile.dataset.state === "warn" || tile.dataset.state === "alarm");
  const ink = getComputedStyle(canvas).color;
  (lines || []).forEach((l) => {
    if (typeof l.v !== "number" || l.v < min || l.v > max) return;
    const y = Math.round(yOf(l.v)) + 0.5;
    ctx.save();
    ctx.setLineDash([4, 3]);
    ctx.lineWidth = 1;
    ctx.globalAlpha = 0.85;
    ctx.strokeStyle = onFill ? ink : css.getPropertyValue(l.color).trim();
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(rect.width, y); ctx.stroke();
    ctx.restore();
  });
  ctx.strokeStyle = onFill ? ink : css.getPropertyValue("--text-dim").trim();
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  let started = false, lx = 0, ly = 0;
  values.forEach((v, i) => {
    if (typeof v !== "number") { started = false; return; }
    const x = span * i / Math.max(values.length - 1, 1), y = yOf(v);
    if (started) ctx.lineTo(x, y); else { ctx.moveTo(x, y); started = true; }
    lx = x; ly = y;
  });
  ctx.stroke();
  ctx.fillStyle = onFill ? ink : css.getPropertyValue("--text").trim();
  ctx.beginPath(); ctx.arc(lx, ly, 2.2, 0, Math.PI * 2); ctx.fill();
  if (fv !== null && started) {
    const fx = rect.width - 3, fy = yOf(fv);
    ctx.save();
    ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(lx, ly); ctx.lineTo(fx, fy); ctx.stroke();
    ctx.setLineDash([]);
    ctx.beginPath(); ctx.arc(fx, fy, 2.6, 0, Math.PI * 2); ctx.stroke();
    ctx.restore();
  }
}

function renderRange(id, value, cfg, th) {
  const el = document.getElementById(id);
  if (!el) return;
  const pct = (v) => Math.max(0, Math.min(100, ((v - cfg.min) / (cfg.max - cfg.min)) * 100));
  const warn = cfg.warn && typeof th[cfg.warn] === "number" ? th[cfg.warn] : null;
  const alarm = cfg.alarm && typeof th[cfg.alarm] === "number" ? th[cfg.alarm] : null;
  el.style.setProperty("--warn-at", warn === null ? "100%" : pct(warn) + "%");
  el.style.setProperty("--alarm-at", alarm === null ? "100%" : pct(alarm) + "%");
  const ptr = el.querySelector(".range-ptr");
  if (typeof value !== "number") { el.dataset.state = "na"; return; }
  ptr.style.left = pct(value) + "%";
  el.dataset.state = alarm !== null && value >= alarm ? "alarm" : warn !== null && value >= warn ? "warn" : "normal";
  el.title = (warn === null ? "" : "warn " + warn) + (alarm === null ? "" : " · alarm " + alarm);
}

function renderHeader(state) {
  const risk = (state.decision && state.decision.risk) || "LOW";
  const tier = (state.decision && state.decision.tier) || 1;
  const chip = document.getElementById("risk-chip");
  if (!chip) return;
  chip.setAttribute("data-risk", risk);
  text("risk-word", risk);
  text("risk-tier", "TIER " + tier);
  document.body.dataset.risk = risk;

  const comm = state.comm || {};
  const active = comm.active_tier || "offline";
  const commChip = document.getElementById("comm-chip");
  const source = comm.sources && comm.sources[active];
  const noData = active === "offline" || (state.decision && state.decision.sensor_stale) || !source || source.alive !== true;
  if (noData) {
    commChip.setAttribute("data-state", "alarm");
    commChip.querySelector("span").textContent = "NO DATA";
  } else if (active === "lan") {
    commChip.setAttribute("data-state", "normal");
    const age = source.last_rx_age_s;
    commChip.querySelector("span").textContent = "LAN" + (age !== null && age !== undefined ? " " + age.toFixed(1) + "s" : "");
  } else {
    commChip.setAttribute("data-state", "warn");
    commChip.querySelector("span").textContent = active.toUpperCase() + " FALLBACK";
  }
  const cv = state.cv || {};
  const camChip = document.getElementById("cam-chip");
  camChip.textContent = !cv.online ? "CAM OFF" : WaspCam.mode() === "live" ? "CAM LIVE" : "CAM FALLBACK";
}

function renderBanners(state) {
  const alarm = document.getElementById("banner-alarm");
  const stale = document.getElementById("banner-stale");
  const offline = document.getElementById("banner-offline");
  const hazard = document.querySelector(".hazard");
  alarm.hidden = true;
  stale.hidden = true;
  offline.hidden = true;
  const decision = state.decision;
  const isAlarm = decision && (decision.risk === "HIGH" || decision.risk === "CRITICAL");
  alarm.hidden = !isAlarm;
  hazard.hidden = !isAlarm;
  if (isAlarm) {
    setBanner(alarm, "ALARM", " - " + decision.message + ((decision.reasons || []).length ? " " + decision.reasons.join("; ") : ""));
  }
  if (decision && decision.sensor_stale) {
    stale.hidden = false;
    const age = (state.sensor || {}).age_s;
    setBanner(stale, "SENSOR FEED STALE", " - last data " + (age === null || age === undefined ? "N/A" : age + "s") + " ago");
  }
  syncIdle();
}

function setBanner(element, prefix, detail) {
  clearChildren(element);
  const label = document.createElement("span");
  label.className = "banner-prefix";
  label.textContent = prefix;
  element.appendChild(label);
  element.appendChild(document.createTextNode(detail));
}

function syncIdle() {
  const any = ["banner-alarm", "banner-stale", "banner-offline"].some((id) => !document.getElementById(id).hidden);
  document.getElementById("msg-idle").hidden = any;
}

const TILE_WORD = { warn: " WARN", alarm: " ALARM", stale: " STALE", na: " N/A" };

function tileState(tile, stateName) {
  tile.setAttribute("data-state", stateName);
  const label = tile.querySelector(".tile-label");
  let word = label.querySelector(".label-state");
  if (!word) {
    word = document.createElement("span");
    word.className = "label-state";
    label.appendChild(word);
  }
  const next = TILE_WORD[stateName] || "";
  if (word.textContent !== next) word.textContent = next;
}

function renderEnv(state) {
  const sensor = state.sensor || {}, th = state.thresholds || {};
  const stale = state.decision && state.decision.sensor_stale;
  const temp = typeof sensor.temperature === "number" ? sensor.temperature : null;
  const humid = typeof sensor.humidity === "number" ? sensor.humidity : null;
  const gas = typeof sensor.gas_raw === "number" ? sensor.gas_raw : null;
  const heat = state.decision && typeof state.decision.heat_index_c === "number" ? state.decision.heat_index_c : null;
  text("temp-value", temp === null ? "--C" : temp.toFixed(1) + " C");
  text("humid-value", humid === null ? "--%" : humid.toFixed(0) + " %");
  text("gas-value", gas === null ? "--" : String(Math.round(gas)));
  const mv = sensor.gas_mv === undefined || sensor.gas_mv === null ? "--" : sensor.gas_mv;
  text("gas-sub", mv + " mV · warn " + th.gas_medium + " · alarm " + th.gas_high);
  text("humid-sub", "RH" + (typeof th.humid_advice === "number" ? " · advice " + th.humid_advice + " %" : ""));
  text("heat-sub", "warn " + th.hi_moderate_c + " · high " + th.hi_high_c + " · very high " + th.hi_very_high_c + " C");
  const dhtFailed = sensor.dht_ok === false || (temp === null && !stale);
  text("temp-sub", dhtFailed ? "DHT FAIL" : sensor.dht_ok === null || sensor.dht_ok === undefined ? "DHT11" : "DHT OK");
  text("motion-value", sensor.motion ? "DETECTED" : "CLEAR");
  text("heat-value", heat === null ? "-- C" : heat.toFixed(1) + " C");
  tileState(document.getElementById("temp-tile"), stale ? "stale" : dhtFailed ? "warn" : "normal");
  tileState(document.getElementById("humid-tile"), stale ? "stale" : "normal");
  tileState(document.getElementById("motion-tile"), "normal");
  const gasTile = document.getElementById("gas-tile");
  tileState(gasTile, stale ? "stale" : gas !== null && gas > th.gas_high ? "alarm" : gas !== null && gas > th.gas_medium ? "warn" : "normal");
  const heatTile = document.getElementById("heat-tile");
  tileState(heatTile, stale ? "stale" : heat !== null && heat >= th.hi_high_c ? "alarm" : heat !== null && heat >= th.hi_moderate_c ? "warn" : "normal");
  renderRange("temp-range", temp, RANGES.temp, th);
  renderRange("humid-range", humid, RANGES.humid, th);
  renderRange("gas-range", gas, RANGES.gas, th);
  renderRange("heat-range", heat, RANGES.heat, th);
  drawSpark(document.getElementById("temp-spark"), history.temperature);
  drawSpark(document.getElementById("humid-spark"), history.humidity, [{ v: th.humid_advice, color: "--warn" }]);
  const adv = state.advisory && state.advisory.ready ? state.advisory : null;
  drawSpark(document.getElementById("gas-spark"), history.gas_raw, [{ v: th.gas_medium, color: "--warn" }, { v: th.gas_high, color: "--alarm" }], adv ? { v: adv.gas.in5 } : null);
  drawSpark(document.getElementById("heat-spark"), history.heat, [{ v: th.hi_moderate_c, color: "--warn" }, { v: th.hi_high_c, color: "--alarm" }], adv ? { v: adv.heat.in5 } : null);
}

function renderPpe(state) {
  const names = ["helmet", "vest", "goggles", "gloves", "boots"];
  const labels = { helmet: "Helmet", vest: "Vest", goggles: "Goggles", boots: "Boots", gloves: "Gloves" };
  const rows = document.getElementById("ppe-rows");
  clearChildren(rows);
  names.forEach((item) => {
    const status = (state.ppe && state.ppe.items && state.ppe.items[item]) || "unknown";
    const row = document.createElement("div");
    row.className = "ppe-row";
    row.dataset.item = item;
    const name = document.createElement("span");
    name.textContent = labels[item];
    const badge = document.createElement("span");
    badge.className = "ppe-badge " + status;
    if (status === "missing") badge.className += item === "helmet" || item === "vest" ? " primary" : " secondary";
    badge.textContent = status === "ok" ? "OK" : status === "missing" ? "MISSING" : status === "unknown" ? "--" : "N/A";
    if (status === "na") badge.textContent = "N/A";
    row.appendChild(name); row.appendChild(badge); rows.appendChild(row);
  });
  text("worker-count", "Workers in view: " + ((state.cv && state.cv.person_count) || 0));
}

function renderDecision(state) {
  const a = state.decision;
  if (!a) return;
  const risk = document.getElementById("decision-risk");
  risk.textContent = a.risk;
  risk.setAttribute("data-risk", a.risk);
  text("decision-tier", "TIER " + a.tier);
  setBadge(document.getElementById("env-risk"), a.environment.risk);
  setBadge(document.getElementById("vision-risk"), a.vision.risk);
  const reasons = document.getElementById("decision-reasons");
  clearChildren(reasons);
  const items = a.reasons || [];
  items.slice(0, 3).forEach((reason) => {
    const line = document.createElement("div");
    line.textContent = reason;
    reasons.appendChild(line);
  });
  if (items.length > 3) {
    const more = document.createElement("div");
    more.className = "more";
    more.textContent = "+" + (items.length - 3) + " more";
    reasons.appendChild(more);
  }
  const clearCountdown = document.getElementById("clear-countdown");
  if (a.clear_in_s !== null && a.clear_in_s !== undefined) {
    clearCountdown.hidden = false;
    clearCountdown.textContent = "Clearing in " + Math.ceil(a.clear_in_s) + " s";
  } else {
    clearCountdown.hidden = true;
    clearCountdown.textContent = "";
  }
  const spoken = state.last_spoken;
  text("last-voice", spoken ? "Voice: " + spoken.text + " · " + spoken.at : "Voice: none");
}

function personCard() {
  const card = document.createElement("div");
  card.className = "person-card";
  card.innerHTML = '<canvas class="person-crop" width="144" height="192"></canvas><div class="person-info"><div class="person-head"><span class="person-id"></span><span class="status-badge"></span></div><div class="person-sub"></div><div class="person-chips"></div></div>';
  return card;
}

function renderPeople(state) {
  const cv = state.cv || {};
  const list = document.getElementById("people-list");
  const guide = document.getElementById("people-guidance");
  const g = cv.guidance;
  if (!cv.online || !g || g.level === "none" || !g.text) guide.hidden = true;
  else { guide.hidden = false; guide.dataset.level = g.level; guide.textContent = g.text; }
  const persons = cv.online ? (cv.persons || []).slice() : [];
  let empty = list.querySelector(".empty");
  if (!persons.length) {
    peopleCards.forEach((c) => c.remove());
    peopleCards.clear();
    if (!empty) { empty = document.createElement("div"); empty.className = "empty"; list.appendChild(empty); }
    empty.textContent = cv.online ? "No workers in view" : "Camera offline";
    return;
  }
  if (empty) empty.remove();
  persons.sort((a, b) => (STATUS_ORDER[a.too_far ? "TOO_FAR" : a.status] ?? 9) - (STATUS_ORDER[b.too_far ? "TOO_FAR" : b.status] ?? 9));
  const seen = new Set();
  persons.forEach((p) => {
    seen.add(p.id);
    let card = peopleCards.get(p.id);
    if (!card) { card = personCard(); peopleCards.set(p.id, card); }
    list.appendChild(card);
    card.dataset.status = p.too_far ? "TOO_FAR" : p.status;
    card.querySelector(".person-id").textContent = p.id;
    const badge = card.querySelector(".status-badge");
    badge.textContent = p.too_far ? "TOO FAR" : p.status;
    badge.className = "status-badge " + (p.too_far ? "far" : p.status === "VIOLATION" ? "violation" : p.status === "WARN" ? "warn" : "safe");
    const framing = FRAMING_WORD[p.framing || p.segment] || "--";
    card.querySelector(".person-sub").textContent = p.too_far ? "Too far to check" : framing + (p.pose ? " · pose" : "") + (p.track_id !== null && p.track_id !== undefined ? " · track " + p.track_id : "");
    const chips = card.querySelector(".person-chips");
    clearChildren(chips);
    const items = p.items || {};
    ITEMS.forEach((item) => {
      const st = items[item] || ((p.missing || []).includes(item) ? "missing" : (p.present || []).includes(item) ? "worn" : "na");
      if (st === "na" || p.too_far) return;
      const chip = document.createElement("span");
      chip.className = "chip " + st + (st === "missing" ? (item === "helmet" || item === "vest" ? " primary" : " secondary") : "");
      chip.textContent = item.toUpperCase() + (st === "not_visible" ? " ?" : st === "worn" ? " ✓" : "");
      chips.appendChild(chip);
    });
    WaspCam.crop(p.id, card.querySelector(".person-crop"));
  });
  peopleCards.forEach((card, id) => { if (!seen.has(id)) { card.remove(); peopleCards.delete(id); } });
}

function eventClass(type) {
  const t = String(type || "");
  if (t.indexOf("ML_") === 0) return "advisory";
  if (t.indexOf("CRITICAL") >= 0) return "critical";
  if (t.indexOf("HIGH") >= 0) return "high";
  if (t.indexOf("MEDIUM") >= 0) return "medium";
  return "system";
}

function renderEvents(state) {
  const body = document.getElementById("events-body");
  clearChildren(body);
  const all = state.alerts || [];
  const alerts = all.filter((a) => {
    const c = eventClass(a.alert_type);
    if (eventFilter === "all") return true;
    if (eventFilter === "high") return c === "high" || c === "critical";
    return c === eventFilter;
  });
  const total = (list) => list.reduce((n, a) => n + (a.count || 1), 0);
  text("events-count", total(alerts) + (eventFilter === "all" ? "" : " of " + total(all)) + " today");
  if (!alerts.length) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 3;
    td.textContent = all.length ? "No events match this filter" : "No events today";
    tr.appendChild(td); body.appendChild(tr); return;
  }
  alerts.forEach((alert) => {
    const tr = document.createElement("tr");
    const time = document.createElement("td");
    const ts = String(alert.timestamp || "");
    const hhmmss = ts.match(/\d{2}:\d{2}:\d{2}/);
    time.textContent = hhmmss ? hhmmss[0] : ts;
    const type = document.createElement("td");
    const badge = document.createElement("span");
    badge.className = "event-badge " + eventClass(alert.alert_type);
    badge.textContent = alert.alert_type;
    type.appendChild(badge);
    if (alert.count > 1) {
      const count = document.createElement("span");
      count.className = "ev-count";
      count.textContent = "\u00d7" + alert.count;
      type.appendChild(count);
      const since = String(alert.first || "").match(/\d{2}:\d{2}:\d{2}/);
      tr.title = "Repeated " + alert.count + " times" + (since ? ", first at " + since[0] : "");
    }
    const details = document.createElement("td");
    details.className = "ev-details";
    if (alert.snap) details.appendChild(snapImage(alert.id));
    const detailText = document.createElement("span");
    detailText.className = "ev-text";
    detailText.textContent = alert.details || "";
    details.appendChild(detailText);
    details.title = alert.details || "";
    tr.appendChild(time); tr.appendChild(type); tr.appendChild(details); body.appendChild(tr);
  });
  const keep = new Set(all.map((a) => a.id));
  snapImages.forEach((img, id) => { if (!keep.has(id)) snapImages.delete(id); });
}

function snapImage(id) {
  let img = snapImages.get(id);
  if (!img) {
    img = document.createElement("img");
    img.className = "ev-snap";
    img.alt = "";
    img.width = 64;
    img.height = 48;
    img.decoding = "async";
    img.src = "/api/snapshots/" + id + ".jpg";
    snapImages.set(id, img);
  }
  return img;
}

function initEventFilter() {
  const buttons = document.querySelectorAll("[data-filter]");
  buttons.forEach((b) => b.addEventListener("click", () => {
    eventFilter = b.dataset.filter;
    buttons.forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    if (latestState) renderEvents(latestState);
  }));
}

function renderStatus(state) {
  const sensor = state.sensor || {}, cv = state.cv || {};
  const modelLabel = (cv.model || (state.system && state.system.model) || "cv").toUpperCase();
  text("statusbar",
    "SENSOR seq " + (sensor.seq === undefined || sensor.seq === null ? "N/A" : sensor.seq) +
    " · boot " + (sensor.boot_id === undefined || sensor.boot_id === null ? "N/A" : ".." + String(sensor.boot_id).slice(-4)) +
    " · age " + (sensor.age_s === undefined || sensor.age_s === null ? "N/A" : sensor.age_s + "s") +
    " · src " + ((state.comm && state.comm.active_tier) || "offline") +
    "   |   CAMERA " + (cv.source || "off") + " · " + modelLabel + " · " + (cv.pose ? "POSE ON" : "POSE OFF") +
    " · CAP " + (((cv.capture || {}).fps_actual === undefined) ? "--" : (cv.capture || {}).fps_actual) + " " + (((cv.capture || {}).fourcc) || "--") +
    " · VIEW " + (WaspCam.mode() === "live" ? "LIVE" : "FALLBACK") +
    " · FPS " + (cv.fps === undefined ? "0" : cv.fps) +
    " · GPU " + (cv.gpu === null || cv.gpu === undefined ? "--" : cv.gpu + "%") +
    "   |   v" + state.version);
}

function renderLinks(state) {
  const mode = state.mode || {};
  const requested = mode.requested;
  const actual = mode.actual || {};
  const links = mode.links || {};
  const comm = state.comm || {};
  const active = comm.active_tier || "offline";
  const lan = links.lan || {};
  const serial = links.serial || {};
  const cloud = links.cloud || {};
  const lanChip = document.getElementById("link-lan");
  lanChip.dataset.state = lan.alive ? (active === "lan" ? "active" : "ok") : "down";
  lanChip.textContent = lan.alive
    ? "LAN OK " + (typeof lan.age_s === "number" ? lan.age_s.toFixed(1) : "--") + " s"
    : "LAN DOWN";
  const serialChip = document.getElementById("link-serial");
  serialChip.dataset.state = serial.alive ? (active === "serial" ? "active" : "ok") : "down";
  serialChip.textContent = serial.alive ? "SERIAL OK" : "SERIAL DOWN";
  const cloudChip = document.getElementById("link-cloud");
  cloudChip.dataset.state = cloud.uploading ? "ok" : "down";
  cloudChip.textContent = cloud.uploading ? "CLOUD SENDING" : "CLOUD IDLE";
  const uploadAge = typeof cloud.last_ok_age_s === "number"
    ? cloud.last_ok_age_s.toFixed(1) + " s ago" : "--";
  text("cloud-summary", "last upload " + uploadAge + " · " + (cloud.ok_count || 0) + " sent");

  const requestedMode = requested ? requested.mode : (actual.mode || "AUTO");
  const actualMode = actual.mode || "--";
  const copyValue = requested ? requested.copy : actual.copy;
  const copy = document.getElementById("copy-toggle");
  const copyReason = document.getElementById("copy-reason");
  const copyUnavailable = requestedMode === "CLOUD" || requestedMode === "SERIAL";
  copy.disabled = copyUnavailable || modePosting;
  copy.checked = copyValue === true || copyValue === 1;
  text("copy-label", "Cloud copy " + (copy.checked ? "ON" : "OFF"));
  copyReason.textContent = requestedMode === "CLOUD"
    ? "always on in CLOUD"
    : requestedMode === "SERIAL" ? "WiFi off" : "";
  document.querySelectorAll(".mode-button").forEach((button) => {
    button.setAttribute("aria-pressed", button.dataset.mode === requestedMode ? "true" : "false");
    button.disabled = modePosting;
  });
  const warning = document.getElementById("mode-warning");
  warning.hidden = !mode.warning;
  warning.textContent = mode.warning || "";
  const status = document.getElementById("mode-status");
  if (modePosting) {
    status.textContent = "Applying " + requestedMode + "...";
  } else if (modeActionError) {
    status.textContent = "Failed: " + modeActionError;
  } else if (Date.now() < serialConfirmUntil) {
    status.textContent = "WiFi turns off. Only USB can switch back. Click SERIAL again to confirm.";
  } else if (mode.state === "applying") {
    status.textContent = "Applying " + requestedMode + "... " +
      Number(mode.elapsed_s || 0).toFixed(1) + " s";
  } else if (mode.state === "failed") {
    status.textContent = "Failed: " + (mode.reason || "mode change timed out");
  } else if (mode.state === "ok" && requested) {
    status.textContent = "Requested " + requested.mode + " · Actual " + actualMode + " ✓";
  } else if (!requested) {
    status.textContent = "Actual " + (actualMode === "--" ? "AUTO" : actualMode) +
      " (device default)";
  } else {
    status.textContent = "Requested " + requested.mode + " · Actual " + actualMode;
  }
}

function renderFeed(state) {
  WaspCam.setOnline(!!(state.cv && state.cv.online));
}

function render(state) {
  latestState = state;
  failCount = 0;
  pushHistory(state);
  document.getElementById("banner-offline").hidden = true;
  renderHeader(state);
  renderBanners(state);
  renderEnv(state);
  renderPpe(state);
  renderDecision(state);
  renderPeople(state);
  renderEvents(state);
  renderStatus(state);
  renderLinks(state);
  renderNetwork(state);
  renderFeed(state);
  renderAdvisory(state);
  syncIdle();
  document.dispatchEvent(new CustomEvent("wasp:state", { detail: state }));
}

async function poll() {
  try {
    const response = await fetch("/api/state", { cache: "no-store", signal: AbortSignal.timeout(2500) });
    if (!response.ok) throw new Error("HTTP " + response.status);
    render(await response.json());
  } catch (_) {
    failCount += 1;
    const offline = document.getElementById("banner-offline");
    offline.hidden = failCount < 3;
    if (failCount >= 3) setBanner(offline, "BACKEND UNREACHABLE", "");
    const comm = document.getElementById("comm-chip");
    comm.setAttribute("data-state", "alarm");
    comm.querySelector("span").textContent = "NO DATA";
    syncIdle();
  }
  setTimeout(poll, POLL_MS);
}

function initReport() {
  const button = document.getElementById("report-button");
  button.addEventListener("click", async () => {
    button.textContent = "Generating...";
    try {
      const response = await fetch("/api/report/generate", { method: "POST" });
      if (!response.ok) throw new Error("report failed");
      const data = await response.json();
      button.textContent = "Report ready";
      window.open("/reports/" + data.report, "_blank");
      setTimeout(() => { button.textContent = "Generate report"; }, 3000);
    } catch (_) {
      button.textContent = "Report failed";
      setTimeout(() => { button.textContent = "Generate report"; }, 3000);
    }
  });
}

function initClock() {
  const update = () => {
    const now = new Date();
    text("clock", now.toLocaleTimeString("en-GB", { hour12: false }));
  };
  update();
  setInterval(update, 1000);
}

async function applyMode(mode, copy) {
  if (modePosting) return;
  modePosting = true;
  modeActionError = "";
  const status = document.getElementById("mode-status");
  status.textContent = "Applying...";
  document.querySelectorAll(".mode-button").forEach((button) => { button.disabled = true; });
  document.getElementById("copy-toggle").disabled = true;
  try {
    const response = await fetch("/api/mode", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode, copy }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || result.cloud_error || "mode request failed");
  } catch (error) {
    modeActionError = error.message || "mode request failed";
  } finally {
    modePosting = false;
    document.querySelectorAll(".mode-button").forEach((button) => { button.disabled = false; });
    document.getElementById("copy-toggle").disabled =
      mode === "CLOUD" || mode === "SERIAL";
    if (modeActionError) status.textContent = "Failed: " + modeActionError;
  }
}

function initModeControls() {
  const copy = document.getElementById("copy-toggle");
  document.querySelectorAll(".mode-button").forEach((button) => {
    button.addEventListener("click", () => {
      const mode = button.dataset.mode;
      if (mode === "SERIAL") {
        if (Date.now() > serialConfirmUntil) {
          serialConfirmUntil = Date.now() + 5000;
          text("mode-status", "WiFi turns off. Only USB can switch back. Click SERIAL again to confirm.");
          return;
        }
        serialConfirmUntil = 0;
      }
      const currentCopy = copy.checked;
      applyMode(mode, currentCopy);
    });
  });
  copy.addEventListener("change", () => {
    const modeState = (latestState && latestState.mode) || {};
    const mode = (modeState.requested && modeState.requested.mode) ||
      (modeState.actual && modeState.actual.mode) || "AUTO";
    applyMode(mode, copy.checked);
  });
}

function advisoryChips(state) {
  const a = state.advisory;
  const sensor = state.sensor || {};
  if (!a || !a.ready) {
    return sensor.ml === 0 ? [["idle", "EDGE ML WARMING UP", "The XIAO needs about 5 min of readings (2 min sensor warm-up + 5 min history) before its models run"]] : [];
  }
  const chips = [];
  if (a.anomaly.active) chips.push(["anomaly", "ML ANOMALY", "Readings don't match a normal site pattern. Check the area. Advisory only: the rules raise the real alarm."]);
  [["heat", "HEAT"], ["gas", "GAS"]].forEach(([key, name]) => {
    const w = a[key].warn;
    if (w) chips.push([w.level === "MEDIUM" ? "medium" : "high", name + " " + w.level + " IN " + Math.max(1, Math.round(w.eta_min)) + " MIN",
      "Edge ML forecast from the XIAO (estimate). Advisory only: the rules raise the real alarm."]);
  });
  if (!chips.length) chips.push(["ok", "EDGE ML NORMAL", "No unusual pattern and no limit predicted in the next 10 min"]);
  return chips;
}

function renderAdvisory(state) {
  const a = state.advisory || {};
  const simChip = document.getElementById("sim-chip");
  if (simChip) simChip.hidden = !a.sim;
  text("sim-clock", a.sim_time || "--:--");
  const btn = document.getElementById("sim-toggle");
  if (btn) {
    btn.setAttribute("aria-pressed", String(!!a.sim_requested));
    btn.textContent = a.sim_requested ? (a.sim ? "STOP REPLAY" : "STARTING...") : "SITE REPLAY";
  }
  const chips = advisoryChips(state);
  const sig = JSON.stringify(chips);
  document.querySelectorAll("[data-advisory]").forEach((box) => {
    if (box.dataset.sig === sig) return;
    box.dataset.sig = sig;
    clearChildren(box);
    chips.forEach(([kind, label, title]) => {
      const chip = document.createElement("span");
      chip.className = "adv-chip";
      chip.dataset.kind = kind;
      chip.textContent = label;
      chip.title = title;
      box.appendChild(chip);
    });
  });
}

async function toggleSim() {
  const on = !(latestState && latestState.advisory && latestState.advisory.sim_requested);
  try {
    await fetch("/api/sim", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ on }) });
  } catch (_) {}
}

function initSim() {
  const btn = document.getElementById("sim-toggle");
  if (btn) btn.addEventListener("click", () => { toggleSim(); btn.blur(); });
}

function initShortcuts() {
  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
    const tag = e.target && e.target.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    const key = e.key.toLowerCase();
    if (key === "f") { e.preventDefault(); WaspCam.fullscreen(); }
    else if (key === "e") { e.preventDefault(); if (!(window.WASPViews && window.WASPViews.isAlt())) WaspLayout.toggleEdit(); }
    else if (key === "l") { e.preventDefault(); if (window.WASPViews) window.WASPViews.cycle(); }
    else if (key === "c") { e.preventDefault(); if (window.WASPViews) window.WASPViews.cycleColour(); }
    else if (key === "t") { e.preventDefault(); window.WASPTheme.toggleMode(); }
    else if (key === "s") { e.preventDefault(); window.WASPTheme.cycleSkin(); }
    else if (key === "r") { e.preventDefault(); toggleSim(); }
    else if (key === "escape") WaspLayout.escape();
  });
}

WaspLayout.init();
WaspCam.init();
initReport();
initClock();
initModeControls();
initSim();
initNetwork();
initEventFilter();
initShortcuts();
window.addEventListener("wasp:layout", () => { if (latestState) renderEnv(latestState); });
poll();
