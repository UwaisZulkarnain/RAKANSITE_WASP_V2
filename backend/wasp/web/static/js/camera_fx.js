// Camera overlay effects. Drawing helpers only; camera.js owns the canvas, the packet and the loop.
// Motion is used only for abnormal states (ISA-101): missing PPE, HIGH/CRITICAL, a new worker lock-on.
(function (root) {
  "use strict";

  const V = root.WASPCamView;
  const ACQ_MS = 1000;
  const REACQUIRE_MS = 3000;
  const FORGET_MS = 10000;

  function createState() {
    return { seen: new Map(), acquired: new Map(), tags: new Map() };
  }

  // workers: [{ id, box: [x1, y1, x2, y2] (image px), level: "ok" | "warn" | "alarm" }]
  function notePacket(state, workers, now) {
    for (const w of workers) {
      const last = state.seen.get(w.id);
      if (last === undefined || now - last > REACQUIRE_MS) state.acquired.set(w.id, now);
      state.seen.set(w.id, now);
    }
    for (const [id, t] of state.seen) {
      if (now - t > FORGET_MS) {
        state.seen.delete(id);
        state.acquired.delete(id);
        state.tags.delete(id);
      }
    }
  }

  function acquiring(state, now) {
    for (const t of state.acquired.values()) if (now - t < ACQ_MS) return true;
    return false;
  }

  function rgba(color, a) {
    const m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec((color || "").trim());
    if (!m) return color;
    let h = m[1];
    if (h.length === 3) h = h.split("").map((c) => c + c).join("");
    const n = parseInt(h, 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
  }

  // Marching ants for missing-PPE outlines: call before stroke(), antsOff() after.
  function antsOn(ctx, now) {
    ctx.setLineDash([6, 4]);
    ctx.lineDashOffset = -(((now / 1000) * 24) % 10);
  }

  function antsOff(ctx) {
    ctx.setLineDash([]);
    ctx.lineDashOffset = 0;
  }

  // Inner glow on all four edges while the decision is HIGH/CRITICAL. 1 Hz, smooth (well under 3 flashes/s).
  function drawAlarmEdge(ctx, w, h, now, color, animate) {
    const a = animate ? 0.35 + 0.35 * (0.5 - 0.5 * Math.cos((now / 1000) * 2 * Math.PI)) : 0.6;
    const band = Math.max(10, Math.min(w, h) * 0.022);
    const solid = rgba(color, a);
    const clear = rgba(color, 0);
    const strips = [
      [0, 0, w, band, 0, 0, 0, band],
      [0, h - band, w, band, 0, h, 0, h - band],
      [0, 0, band, h, 0, 0, band, 0],
      [w - band, 0, band, h, w, 0, w - band, 0],
    ];
    ctx.save();
    for (const [x, y, sw, sh, x0, y0, x1, y1] of strips) {
      const g = ctx.createLinearGradient(x0, y0, x1, y1);
      g.addColorStop(0, solid);
      g.addColorStop(1, clear);
      ctx.fillStyle = g;
      ctx.fillRect(x, y, sw, sh);
    }
    ctx.restore();
  }

  // Lock-on brackets + checking ring, once per newly seen worker.
  function drawAcquire(ctx, state, workers, view, now) {
    for (const w of workers) {
      const t0 = state.acquired.get(w.id);
      if (t0 === undefined) continue;
      const t = now - t0;
      if (t < 0 || t >= ACQ_MS) continue;
      const p1 = V.toScreen(view, w.box[0], w.box[1]);
      const p2 = V.toScreen(view, w.box[2], w.box[3]);
      const k = Math.min(1, t / 450);
      const grow = 1 + 0.35 * Math.pow(1 - k, 3);
      const alpha = t < 750 ? 1 : 1 - (t - 750) / 250;
      const cx = (p1.x + p2.x) / 2;
      const cy = (p1.y + p2.y) / 2;
      const hw = ((p2.x - p1.x) / 2) * grow;
      const hh = ((p2.y - p1.y) / 2) * grow;
      const len = Math.max(10, Math.min(hw, hh) * 0.3);

      ctx.save();
      ctx.globalAlpha = Math.max(0, alpha);
      ctx.strokeStyle = "rgba(255,255,255,0.92)";
      ctx.lineWidth = 2;
      ctx.shadowColor = "rgba(0,0,0,0.6)";
      ctx.shadowBlur = 3;
      ctx.beginPath();
      for (const [sx, sy] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
        const x = cx + sx * hw;
        const y = cy + sy * hh;
        ctx.moveTo(x - sx * len, y);
        ctx.lineTo(x, y);
        ctx.lineTo(x, y - sy * len);
      }
      ctx.stroke();

      const ry = Math.max(12, cy - hh - 14);
      const sweep = Math.min(1, t / 700) * Math.PI * 2;
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      ctx.arc(cx, ry, 8, -Math.PI / 2, -Math.PI / 2 + sweep);
      ctx.stroke();
      ctx.restore();
    }
  }

  // FILL can crop a worker out of view: show an edge arrow so nobody disappears silently.
  function drawOffscreen(ctx, workers, view, w, h, colors, font) {
    for (const wk of workers) {
      const c = V.toScreen(view, (wk.box[0] + wk.box[2]) / 2, (wk.box[1] + wk.box[3]) / 2);
      const a = V.offscreenAnchor(c.x, c.y, w, h, 16);
      if (!a) continue;
      const color = wk.level === "alarm" ? colors.alarm : wk.level === "warn" ? colors.warn : "rgba(255,255,255,0.85)";
      const s = 9;
      const tri = {
        left: [[a.x - s, a.y], [a.x + s * 0.6, a.y - s], [a.x + s * 0.6, a.y + s]],
        right: [[a.x + s, a.y], [a.x - s * 0.6, a.y - s], [a.x - s * 0.6, a.y + s]],
        top: [[a.x, a.y - s], [a.x - s, a.y + s * 0.6], [a.x + s, a.y + s * 0.6]],
        bottom: [[a.x, a.y + s], [a.x - s, a.y - s * 0.6], [a.x + s, a.y - s * 0.6]],
      }[a.side];
      ctx.save();
      ctx.shadowColor = "rgba(0,0,0,0.7)";
      ctx.shadowBlur = 4;
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.moveTo(tri[0][0], tri[0][1]);
      ctx.lineTo(tri[1][0], tri[1][1]);
      ctx.lineTo(tri[2][0], tri[2][1]);
      ctx.closePath();
      ctx.fill();
      ctx.font = `600 12px ${font}`;
      ctx.textBaseline = "middle";
      const label = `#${wk.id}`;
      const tx = a.side === "right" ? a.x - s - 6 - ctx.measureText(label).width : a.side === "left" ? a.x + s + 6 : a.x + s + 4;
      const ty = a.side === "top" ? a.y + s + 2 : a.side === "bottom" ? a.y - s - 2 : a.y;
      ctx.fillText(label, tx, ty);
      ctx.restore();
    }
  }

  // Camera OSD, bottom-left: status dot, LIVE/STALLED, camera name, clock, optional FPS.
  function drawOSD(ctx, w, h, info, colors, font) {
    const clock = info.time.toLocaleTimeString("en-GB", { hour12: false });
    const parts = [info.live ? "LIVE" : "STALLED", info.camera || "CAM 1", clock];
    if (info.fps !== null && info.fps !== undefined) parts.push(`${Number(info.fps).toFixed(1)} FPS`);
    const text = parts.join("   ");
    ctx.save();
    ctx.font = `600 12px ${font}`;
    ctx.textBaseline = "middle";
    const tw = ctx.measureText(text).width;
    const ph = 24;
    const pw = tw + 30;
    const x = 10;
    const y = h - 10 - ph;
    ctx.fillStyle = "rgba(0,0,0,0.55)";
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(x, y, pw, ph, 3);
    else ctx.rect(x, y, pw, ph);
    ctx.fill();
    ctx.fillStyle = info.live ? colors.ok : colors.stale;
    ctx.beginPath();
    ctx.arc(x + 12, y + ph / 2, 4, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#ffffff";
    ctx.fillText(text, x + 22, y + ph / 2 + 0.5);
    ctx.restore();
  }

  // Soft, dimmed, blurred copy of the frame behind it, so letterbox bars never look empty.
  // cache: {} owned by the caller; key changes once per new frame (e.g. its arrival time).
  function drawAmbient(ctx, img, iw, ih, cw, ch, cache, key) {
    const sw = 24;
    const sh = Math.max(1, Math.round((sw * ih) / iw));
    if (!cache.small || cache.small.height !== sh) {
      cache.small = document.createElement("canvas");
      cache.small.width = sw;
      cache.small.height = sh;
      cache.mid = document.createElement("canvas");
      cache.mid.width = sw * 4;
      cache.mid.height = sh * 4;
      cache.key = null;
    }
    if (cache.key !== key) {
      const a = cache.small.getContext("2d");
      a.imageSmoothingEnabled = true;
      a.imageSmoothingQuality = "high";
      a.drawImage(img, 0, 0, sw, sh);
      const b = cache.mid.getContext("2d");
      b.imageSmoothingEnabled = true;
      b.imageSmoothingQuality = "high";
      b.drawImage(cache.small, 0, 0, cache.mid.width, cache.mid.height);
      cache.key = key;
    }
    const s = Math.max(cw / iw, ch / ih) * 1.08;
    const w = iw * s;
    const h = ih * s;
    ctx.save();
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(cache.mid, (cw - w) / 2, (ch - h) / 2, w, h);
    ctx.fillStyle = "rgba(0,0,0,0.55)";
    ctx.fillRect(0, 0, cw, ch);
    ctx.restore();
  }

  function needsFrames(state, now, opts) {
    if (!opts.fx) return false;
    return Boolean(opts.alarm || opts.missing || acquiring(state, now));
  }

  root.WASPCamFX = {
    ACQ_MS,
    createState,
    notePacket,
    acquiring,
    antsOn,
    antsOff,
    drawAlarmEdge,
    drawAcquire,
    drawOffscreen,
    drawOSD,
    drawAmbient,
    needsFrames,
    rgba,
  };
})(typeof window !== "undefined" ? window : globalThis);
