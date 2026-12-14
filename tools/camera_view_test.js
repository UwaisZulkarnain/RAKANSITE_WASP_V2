// node tools/camera_view_test.js
const assert = require("assert");
const path = require("path");
const V = require(path.join(__dirname, "..", "backend", "wasp", "web", "static", "js", "camera_view.js"));

const near = (a, b, eps = 1e-6) => assert.ok(Math.abs(a - b) <= eps, `${a} != ${b}`);
let n = 0;
const t = (name, fn) => { fn(); n += 1; console.log("ok", name); };

t("fit letterboxes a 4:3 frame in a 16:9 canvas", () => {
  const v = V.fitView(1600, 900, 640, 480);
  near(v.s, 900 / 480);
  near(v.oy, 0);
  near(v.ox, (1600 - 640 * v.s) / 2);
});

t("fill covers the canvas with no empty edge", () => {
  const v = V.fillView(1600, 900, 640, 480, null);
  near(v.s, 1600 / 640);
  assert.ok(640 * v.s >= 1600 && 480 * v.s >= 900);
  near(v.ox, 0);
  near(v.oy, (900 - 480 * v.s) / 2);
});

t("fill centres on a worker but clamps at the frame edge", () => {
  const top = V.fillView(1600, 900, 640, 480, { x: 320, y: 0 });
  near(top.oy, 0);
  const bottom = V.fillView(1600, 900, 640, 480, { x: 320, y: 480 });
  near(bottom.oy, 900 - 480 * bottom.s);
  const mid = V.fillView(1600, 900, 640, 480, { x: 320, y: 240 });
  near(mid.oy, 450 - 240 * mid.s);
});

t("violating workers win the focus", () => {
  const f = V.focusFor([
    { id: 1, box: [0, 0, 100, 100], level: "ok" },
    { id: 2, box: [500, 300, 600, 400], level: "alarm" },
  ]);
  near(f.x, 550);
  near(f.y, 330);
  near(f.top, 300);
  assert.strictEqual(V.focusFor([]), null);
});

t("ease converges and tau 0 jumps", () => {
  near(V.ease(0, 100, 50, 0), 100);
  let x = 0;
  for (let i = 0; i < 200; i += 1) x = V.ease(x, 100, 33, 600);
  near(x, 100, 0.01);
  assert.strictEqual(V.ease(null, 5, 10, 100), 5);
});

t("settleTarget ignores small jitter", () => {
  const a = { s: 2, ox: 0, oy: -100 };
  assert.strictEqual(V.settleTarget(a, { s: 2, ox: 0, oy: -105 }, 12), a);
  const b = { s: 2, ox: 0, oy: -140 };
  assert.strictEqual(V.settleTarget(a, b, 12), b);
});

t("easeView stops moving at the target", () => {
  let cur = { s: 2, ox: 0, oy: 0 };
  const target = { s: 2, ox: 0, oy: -200 };
  let r;
  for (let i = 0; i < 300; i += 1) { r = V.easeView(cur, target, 33, 600); cur = r.view; }
  assert.strictEqual(r.moving, false);
  near(cur.oy, -200);
});

t("offscreen anchor only for hidden points", () => {
  assert.strictEqual(V.offscreenAnchor(10, 10, 100, 100, 8), null);
  const a = V.offscreenAnchor(150, 50, 100, 100, 8);
  assert.strictEqual(a.side, "right");
  near(a.x, 92);
  const b = V.offscreenAnchor(50, -20, 100, 100, 8);
  assert.strictEqual(b.side, "top");
});

t("glide smooths and resets after a gap", () => {
  const store = new Map();
  V.glide(store, 7, 0, 0, 0, 70);
  const p = V.glide(store, 7, 100, 0, 33, 70);
  assert.ok(p.x > 0 && p.x < 100);
  const q = V.glide(store, 7, 300, 0, 2000, 70);
  near(q.x, 300);
});

t("capped zoom keeps at least 80 % of the frame and leaves side bars", () => {
  const v = V.fillView(1100, 480, 640, 480, null, 0.2);
  near(v.s, 1.25);
  assert.ok(480 / (480 * v.s) >= 0.8 - 1e-9);
  near(v.ox, (1100 - 640 * v.s) / 2);
  assert.ok(V.hasBars(v, 1100, 480, 640, 480));
});

t("capped zoom never exceeds plain cover", () => {
  const v = V.fillView(800, 600, 640, 480, null, 0.2);
  near(v.s, 1.25);
  assert.ok(!V.hasBars(v, 800, 600, 640, 480));
});

t("head stays in view when zoomed on a tall worker", () => {
  const f = V.focusFor([{ id: 1, box: [200, 20, 420, 470], level: "alarm" }]);
  const v = V.fillView(1100, 480, 640, 480, f, 0.2);
  assert.ok(f.top * v.s + v.oy >= 8 - 1e-9);
  assert.ok(v.oy <= 0 && v.oy >= 480 - 480 * v.s);
});

t("fit view reports bars on a wide panel", () => {
  assert.ok(V.hasBars(V.fitView(1100, 480, 640, 480), 1100, 480, 640, 480));
  assert.ok(!V.hasBars(V.fitView(640, 480, 640, 480), 640, 480, 640, 480));
});

console.log(`camera_view: ${n}/${n} passed`);
