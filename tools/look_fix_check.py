"""Checks for the look fix pass, with a real browser (Playwright + installed Edge).

1. Decision and Environment panels have no scrollbar in both presets.
2. Camera: FX on really animates (ants frames grow), FX off does not, redraw stays <= ~30 fps.
3. Zoom (FIT off) keeps >= 79 % of the frame on each axis and the focused worker's head in view.

Needs the backend running with the camera live (start it yourself) and, for check 2/3,
someone in front of the camera with PPE missing.
Usage: .venv\\Scripts\\python.exe tools\\look_fix_check.py
"""
import argparse
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

PANEL_JS = """
(names) => {
  const out = {};
  for (const panel of document.querySelectorAll(".panel")) {
    const head = panel.querySelector(".panel-header");
    const title = (head ? head.textContent : "").trim().toUpperCase();
    const item = panel.closest(".grid-stack-item");
    const tags = (panel.className + " " + (item ? item.getAttribute("gs-id") || "" : "")).toUpperCase();
    const name = names.find((n) => title.startsWith(n) || tags.includes(n));
    if (!name) continue;
    const els = [panel.closest(".grid-stack-item-content"), panel, ...panel.querySelectorAll("*")].filter(Boolean);
    const scrolling = els.filter((el) => {
      const oy = getComputedStyle(el).overflowY;
      return (oy === "auto" || oy === "scroll") && el.scrollHeight > el.clientHeight + 2;
    });
    out[name] = { ok: scrolling.length === 0, overflow_px: Math.max(0, ...scrolling.map((el) => el.scrollHeight - el.clientHeight)) };
  }
  return out;
}
"""
STATE_JS = "() => (window.WASPCamState ? window.WASPCamState() : null)"


def sample(page, seconds):
    a = page.evaluate(STATE_JS)
    page.wait_for_timeout(int(seconds * 1000))
    b = page.evaluate(STATE_JS)
    if not a or not b:
        return None
    b["draws_per_s"] = (b["draws"] - a["draws"]) / seconds
    b["ants_delta"] = b["ants"] - a["ants"]
    return b


def focus_top_on_screen(state):
    workers = state.get("workers") or []
    group = [w for w in workers if w.get("level") == "alarm"] or workers
    if not group or not state.get("view"):
        return None
    top = min(w["box"][1] for w in group)
    v = state["view"]
    return top * v["s"] + v["oy"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:5000")
    ap.add_argument("--page", default="/")
    ap.add_argument("--viewport", default="1920x955")
    ap.add_argument("--channel", default="msedge")
    ap.add_argument("--browser-exe", default=None)
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "data" / "ui_check"))
    a = ap.parse_args()
    vw, vh = (int(x) for x in a.viewport.lower().split("x"))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    url = a.base + a.page
    rep = {"viewport": a.viewport, "panels": {}, "camera": {}, "warnings": [], "errors": []}

    with sync_playwright() as p:
        launch = {"headless": True}
        if a.browser_exe:
            launch["executable_path"] = a.browser_exe
        else:
            launch["channel"] = a.channel
        browser = p.chromium.launch(**launch)

        for preset, query in (("monitor", "?theme=site-dark"), ("camera", "?theme=site-dark&layout=camera")):
            ctx = browser.new_context(viewport={"width": vw, "height": vh})
            page = ctx.new_page()
            page.on("pageerror", lambda e: rep["errors"].append(str(e)))
            page.goto(url + query, wait_until="domcontentloaded")
            page.wait_for_timeout(5000)
            rep["panels"][preset] = page.evaluate(PANEL_JS, ["DECISION", "ENVIRONMENT"])
            page.screenshot(path=str(out / f"fix_{preset}.png"))
            ctx.close()

        for name, query in (("fx_on", "?fx=on&camfit=fit"), ("fx_off", "?fx=off&camfit=fit"), ("zoom", "?fx=on&camfit=fill")):
            ctx = browser.new_context(viewport={"width": vw, "height": vh})
            page = ctx.new_page()
            page.on("pageerror", lambda e: rep["errors"].append(str(e)))
            page.goto(url + query, wait_until="domcontentloaded")
            page.wait_for_timeout(5000)
            st = sample(page, 2.0)
            page.screenshot(path=str(out / f"fix_{name}.png"))
            rep["camera"][name] = st
            ctx.close()
        browser.close()

    ok = not rep["errors"]
    for preset, panels in rep["panels"].items():
        for name in ("DECISION", "ENVIRONMENT"):
            if name not in panels:
                ok = False
                rep["warnings"].append(f"{preset}: {name} panel not found")
            elif not panels[name]["ok"]:
                ok = False

    on, off, zoom = rep["camera"]["fx_on"], rep["camera"]["fx_off"], rep["camera"]["zoom"]
    if not (on and off and zoom):
        ok = False
        rep["warnings"].append("window.WASPCamState missing or camera not running")
    else:
        if on["age"] is None or on["age"] > 2000:
            ok = False
            rep["warnings"].append("camera not live (no fresh packets)")
        if not on["fxOn"] or off["fxOn"]:
            ok = False
        if on["camFit"] != "fit" or zoom["camFit"] != "fill":
            ok = False
        for st in (on, off, zoom):
            if st["draws_per_s"] > 31:
                ok = False
        if any(w.get("missing") for w in on["workers"]):
            if on["ants_delta"] <= 0:
                ok = False
        else:
            rep["warnings"].append("nobody with missing PPE in view: ants not tested")
        if off["ants_delta"] != 0:
            ok = False
        v, fr, cv = zoom["view"], zoom["frame"], zoom["canvas"]
        if v and fr and cv:
            vis_x = min(1.0, cv["w"] / (fr["w"] * v["s"]))
            vis_y = min(1.0, cv["h"] / (fr["h"] * v["s"]))
            rep["camera"]["zoom_visible"] = [round(vis_x, 3), round(vis_y, 3)]
            if vis_x < 0.79 or vis_y < 0.79:
                ok = False
            top = focus_top_on_screen(zoom)
            rep["camera"]["zoom_head_top_px"] = top
            if top is not None and top < 0:
                ok = False

    rep["result"] = "PASS" if ok else "FAIL"
    (out / "look_fix_report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
    print(json.dumps(rep, indent=2))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
