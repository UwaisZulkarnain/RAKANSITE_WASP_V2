// Pure view math for the camera canvas (FILL/FIT, auto-centre, easing). No DOM access.
(function (root) {
  "use strict";

  function clamp(v, lo, hi) {
    return Math.min(hi, Math.max(lo, v));
  }

  function fitView(cw, ch, iw, ih) {
    const s = Math.min(cw / iw, ch / ih);
    return { s, ox: (cw - iw * s) / 2, oy: (ch - ih * s) / 2 };
  }

  // Place one axis: centre when the image is smaller than the view, else follow the focus and
  // keep the focus box start (head) at least 8 px inside, then clamp so no empty edge shows.
  function place(view, size, focusPx, startPx) {
    if (size <= view) return (view - size) / 2;
    let o = view / 2 - focusPx;
    if (startPx !== null && startPx + o < 8) o = 8 - startPx;
    return clamp(o, view - size, 0);
  }

  // Zoom in on the focus. maxCrop caps how much of the frame may be cut (0.2 = at least 80 % stays
  // visible on each axis); leftover space becomes side bars. Without maxCrop it covers the canvas.
  function fillView(cw, ch, iw, ih, focus, maxCrop) {
    const cover = Math.max(cw / iw, ch / ih);
    const fit = Math.min(cw / iw, ch / ih);
    const s = maxCrop > 0 && maxCrop < 1 ? Math.min(cover, fit / (1 - maxCrop)) : cover;
    const fx = focus ? focus.x : iw / 2;
    const fy = focus ? focus.y : ih / 2;
    const top = focus && typeof focus.top === "number" ? focus.top * s : null;
    return { s, ox: place(cw, iw * s, fx * s, null), oy: place(ch, ih * s, fy * s, top) };
  }

  function union(boxes) {
    if (!boxes.length) return null;
    let x1 = Infinity, y1 = Infinity, x2 = -Infinity, y2 = -Infinity;
    for (const b of boxes) {
      x1 = Math.min(x1, b[0]); y1 = Math.min(y1, b[1]);
      x2 = Math.max(x2, b[2]); y2 = Math.max(y2, b[3]);
    }
    return [x1, y1, x2, y2];
  }

  // Workers with a violation win the frame; otherwise everyone; nobody -> null (image centre).
  // Aim at the upper body (head, vest, hands) and report the box top so the head is never cut.
  function focusFor(workers) {
    const alarm = workers.filter((w) => w.level === "alarm").map((w) => w.box);
    const box = union(alarm.length ? alarm : workers.map((w) => w.box));
    if (!box) return null;
    return { x: (box[0] + box[2]) / 2, y: box[1] + (box[3] - box[1]) * 0.3, top: box[1] };
  }

  // True when the drawn frame leaves part of the canvas uncovered (letterbox or capped zoom).
  function hasBars(view, cw, ch, iw, ih) {
    return view.ox > 0.5 || view.oy > 0.5 || iw * view.s < cw - 0.5 || ih * view.s < ch - 0.5;
  }

  // Exponential approach. tau in ms; tau <= 0 jumps straight to the target.
  function ease(cur, target, dtMs, tauMs) {
    if (cur === null || cur === undefined || !isFinite(cur) || tauMs <= 0) return target;
    const k = 1 - Math.exp(-Math.max(0, dtMs) / tauMs);
    return cur + (target - cur) * k;
  }

  // Ease a whole view; returns { view, moving }.
  function easeView(cur, target, dtMs, tauMs) {
    if (!cur || cur.s !== target.s) return { view: { ...target }, moving: false };
    const view = {
      s: target.s,
      ox: ease(cur.ox, target.ox, dtMs, tauMs),
      oy: ease(cur.oy, target.oy, dtMs, tauMs),
    };
    const moving = Math.abs(view.ox - target.ox) > 0.5 || Math.abs(view.oy - target.oy) > 0.5;
    if (!moving) { view.ox = target.ox; view.oy = target.oy; }
    return { view, moving };
  }

  // Keep the old target unless the new one moved more than deadPx on screen (stops jitter panning).
  function settleTarget(prev, next, deadPx) {
    if (!prev || prev.s !== next.s) return next;
    if (Math.abs(prev.ox - next.ox) > deadPx || Math.abs(prev.oy - next.oy) > deadPx) return next;
    return prev;
  }

  function toScreen(view, x, y) {
    return { x: x * view.s + view.ox, y: y * view.s + view.oy };
  }

  // Edge anchor for a point outside the canvas, or null if visible.
  function offscreenAnchor(px, py, cw, ch, margin) {
    if (px >= 0 && px <= cw && py >= 0 && py <= ch) return null;
    const x = clamp(px, margin, cw - margin);
    const y = clamp(py, margin, ch - margin);
    let side = "left";
    if (px > cw) side = "right";
    else if (px < 0) side = "left";
    else if (py < 0) side = "top";
    else side = "bottom";
    return { x, y, side };
  }

  // Per-id smoothed anchor for worker tags. store: Map id -> {x, y, t}
  function glide(store, id, x, y, now, tauMs) {
    const prev = store.get(id);
    if (!prev || now - prev.t > 1000) {
      store.set(id, { x, y, t: now });
      return { x, y };
    }
    const dt = now - prev.t;
    const nx = ease(prev.x, x, dt, tauMs);
    const ny = ease(prev.y, y, dt, tauMs);
    store.set(id, { x: nx, y: ny, t: now });
    return { x: nx, y: ny };
  }

  const api = { clamp, fitView, fillView, place, union, focusFor, hasBars, ease, easeView, settleTarget, toScreen, offscreenAnchor, glide };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.WASPCamView = api;
})(typeof window !== "undefined" ? window : globalThis);
