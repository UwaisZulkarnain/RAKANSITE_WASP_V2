const POLL_MS = 1000;
let failCount = 0;
let lastSeq = null;
let modePosting = false;
let modeActionError = "";
let serialConfirmUntil = 0;
let latestState = null;
const history = { temperature: [], humidity: [], gas_raw: [], heat: [] };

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

function setTheme() {
  const params = new URLSearchParams(window.location.search);
  let theme = params.get("theme");
  if (!theme) {
    try { theme = localStorage.getItem("wasp-theme"); } catch (_) {}
  }
  if (theme !== "site-light") theme = "site-dark";
  document.documentElement.setAttribute("data-theme", theme);
  document.getElementById("theme-toggle").textContent = theme === "site-light" ? "DARK" : "LIGHT";
}

function initTheme() {
  setTheme();
  document.getElementById("theme-toggle").addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "site-dark" ? "site-light" : "site-dark";
    document.documentElement.setAttribute("data-theme", next);
    document.getElementById("theme-toggle").textContent = next === "site-light" ? "DARK" : "LIGHT";
    try { localStorage.setItem("wasp-theme", next); } catch (_) {}
  });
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

function drawSpark(canvas, values) {
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.max(1, rect.width * dpr);
  canvas.height = Math.max(1, rect.height * dpr);
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, rect.width, rect.height);
  const nums = values.filter((v) => typeof v === "number");
  if (nums.length < 2) return;
  const min = Math.min(...nums), max = Math.max(...nums);
  const range = max - min || 1;
  ctx.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue("--text-dim");
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  values.forEach((value, i) => {
    if (typeof value !== "number") return;
    const x = rect.width * i / Math.max(values.length - 1, 1);
    const y = rect.height - ((value - min) / range) * (rect.height - 4) - 2;
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.stroke();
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
  camChip.textContent = cv.online ? "CAM ON" : "CAM OFF";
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
}

function setBanner(element, prefix, detail) {
  clearChildren(element);
  const label = document.createElement("span");
  label.className = "banner-prefix";
  label.textContent = prefix;
  element.appendChild(label);
  element.appendChild(document.createTextNode(detail));
}

function tileState(tile, stateName) {
  tile.setAttribute("data-state", stateName);
  const label = tile.querySelector(".tile-label");
  if (!label.dataset.base) label.dataset.base = label.textContent;
  label.textContent = label.dataset.base;
  if (stateName === "warn") label.textContent += " WARN";
  if (stateName === "alarm") label.textContent += " ALARM";
  if (stateName === "stale") label.textContent += " STALE";
  if (stateName === "na") label.textContent += " N/A";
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
  text("gas-sub", (sensor.gas_mv === undefined || sensor.gas_mv === null ? "--" : sensor.gas_mv) + " mV");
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
  text("heat-label", "HEAT INDEX · 60 S AVG");
  tileState(heatTile, stale ? "stale" : heat !== null && heat >= th.hi_high_c ? "alarm" : heat !== null && heat >= th.hi_moderate_c ? "warn" : "normal");
  drawSpark(document.getElementById("temp-spark"), history.temperature);
  drawSpark(document.getElementById("humid-spark"), history.humidity);
  drawSpark(document.getElementById("gas-spark"), history.gas_raw);
  drawSpark(document.getElementById("heat-spark"), history.heat);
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

function renderPeople(state) {
  const cv = state.cv || {};
  const list = document.getElementById("people-list");
  const guidance = cv.guidance || {};
  const guidanceEl = document.getElementById("people-guidance");
  guidanceEl.hidden = !guidance.text || guidance.level === "none";
  guidanceEl.textContent = guidance.text || "";
  guidanceEl.className = "people-guidance " + (guidance.level || "");
  clearChildren(list);
  if (!cv.online) {
    const empty = document.createElement("div"); empty.className = "empty"; empty.textContent = "Camera offline"; list.appendChild(empty); return;
  }
  if (!cv.persons || cv.persons.length === 0) {
    const empty = document.createElement("div"); empty.className = "empty"; empty.textContent = "No workers in view"; list.appendChild(empty); return;
  }
  cv.persons.forEach((p) => {
    const card = document.createElement("div"); card.className = "person-card";
    const head = document.createElement("div"); head.className = "person-head";
    const id = document.createElement("span"); id.textContent = p.id;
    const status = document.createElement("span");
    status.textContent = p.status;
    status.className = "status-badge " + (p.status === "VIOLATION" ? "violation" : p.status === "WARN" ? "warn" : p.status === "TOO_FAR" ? "stale" : "safe");
    head.appendChild(id); head.appendChild(status); card.appendChild(head);
    if (p.too_far) {
      const far = document.createElement("div"); far.className = "empty"; far.textContent = "Too far to check"; card.appendChild(far); list.appendChild(card); return;
    }
    const framing = p.framing || p.segment;
    const framingText = framing === "head" ? "Close-up" : framing === "torso" ? "Waist-up" : "Full body";
    const segment = document.createElement("div");
    segment.textContent = framingText + (p.pose ? " · pose" : "");
    card.appendChild(segment);
    ["helmet", "vest", "goggles", "gloves", "boots"].forEach((item) => {
      const state = (p.items || {})[item];
      if (!state || state === "na") return;
      const chip = document.createElement("span");
      chip.className = "chip";
      if (state === "missing") chip.className += " missing " + (item === "helmet" || item === "vest" ? "primary" : "secondary");
      if (state === "not_visible") chip.className += " not-visible";
      chip.textContent = item + (state === "not_visible" ? " ?" : "");
      card.appendChild(chip);
    });
    list.appendChild(card);
  });
}

function renderEvents(state) {
  const body = document.getElementById("events-body");
  clearChildren(body);
  const alerts = state.alerts || [];
  if (!alerts.length) {
    const tr = document.createElement("tr"); const td = document.createElement("td"); td.colSpan = 3; td.textContent = "No events today"; tr.appendChild(td); body.appendChild(tr); return;
  }
  alerts.forEach((alert) => {
    const tr = document.createElement("tr");
    const time = document.createElement("td"); time.textContent = (alert.timestamp || "").split(" ")[1] || alert.timestamp || "";
    const type = document.createElement("td"); const badge = document.createElement("span");
    badge.textContent = alert.alert_type; badge.className = "event-badge";
    if (alert.alert_type && alert.alert_type.indexOf("HIGH") >= 0) badge.className += " high";
    if (alert.alert_type && alert.alert_type.indexOf("CRITICAL") >= 0) badge.className += " critical";
    if (alert.alert_type && alert.alert_type.indexOf("MEDIUM") >= 0) badge.className += " medium";
    type.appendChild(badge);
    const details = document.createElement("td"); details.textContent = alert.details || "";
    tr.appendChild(time); tr.appendChild(type); tr.appendChild(details); body.appendChild(tr);
  });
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
  const cv = state.cv || {};
  const img = document.getElementById("feed");
  const off = document.getElementById("cam-off");
  if (cv.online) {
    off.style.display = "none";
    img.alt = "";
    img.hidden = false;
    if (!img.getAttribute("src")) img.setAttribute("src", "/video_feed");
  } else {
    img.hidden = true;
    img.removeAttribute("src");
    img.alt = "";
    off.style.display = "flex";
  }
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
  renderFeed(state);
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

initTheme();
initReport();
initClock();
initModeControls();
poll();
