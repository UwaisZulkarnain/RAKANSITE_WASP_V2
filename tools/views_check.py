"""Browser check for the Rails and Showcase layouts (Playwright + installed Edge).

- every skin: Rails and Showcase screenshots, no console errors, no failed requests
- the fixed panels never scroll (Events and Links may scroll by design)
- the camera knows about the rails (insets) and the people/events panels moved in
- switching back to Monitor / Camera Focus puts every panel back in the grid
- a dragged grid layout survives a reload, /api/insights answers

Needs the backend running (camera live is best). Screenshots: data\\ui_check\\views_*.png
Usage: .venv\\Scripts\\python.exe tools\\views_check.py
"""
import argparse
import json
import sys
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

THEMES = [f"{s}-{m}" for s in ("site", "steel", "carbon", "field") for m in ("dark", "light")]
MUST_FIT = {
    "rails": ["DECISION", "ENVIRONMENT", "PPE", "SITE TODAY"],
    "showcase": ["ENVIRONMENT", "PPE", "RISK \u00b7 LAST 60 MIN", "PPE COMPLIANCE TODAY", "HEAT INDEX"],
}
OVERFLOW_JS = """
() => {
  const out = {};
  document.querySelectorAll(".alt-view .panel").forEach((p) => {
    const title = ((p.querySelector(".panel-title") || {}).textContent || "").trim();
    let worst = 0;
    [p, ...p.querySelectorAll("*")].forEach((el) => {
      if (el.closest(".rail")) return;
      const oy = getComputedStyle(el).overflowY;
      if ((oy === "auto" || oy === "scroll") && el.scrollHeight > el.clientHeight + 2) worst = Math.max(worst, el.scrollHeight - el.clientHeight);
    });
    out[title] = worst;
  });
  return out;
}
"""
PLACEMENT_JS = """
() => ({
  view: document.documentElement.dataset.view,
  colour: document.documentElement.dataset.envcolor,
  insets: Object.assign({}, document.getElementById("camera-view").dataset),
  peopleInRail: !!document.querySelector(".rail #people-list"),
  eventsInRail: !!document.querySelector(".rail .events-body"),
  ribbon: !!document.querySelector(".alt-view .sc-ribbon"),
  gaugeDrawn: !!document.querySelector(".alt-view .gauge .g-band"),
  timelineSegs: document.querySelectorAll(".alt-view .tl-seg").length,
})
"""
RESTORED_JS = """
() => {
  const bad = [...document.querySelectorAll(".grid-stack-item")]
    .filter((i) => i.querySelectorAll(":scope > .grid-stack-item-content > .panel").length !== 1)
    .map((i) => i.getAttribute("gs-id"));
  return {
    bad,
    rails: document.querySelectorAll(".rail").length,
    peopleHome: !!document.querySelector(".people-panel > #people-list"),
    eventsHome: !!document.querySelector(".events-panel > .events-body"),
    toolsHome: !!document.querySelector(".events-panel .panel-header .panel-tools"),
    gridVisible: !document.getElementById("grid").hidden,
    altHidden: document.getElementById("alt-view").hidden,
  };
}
"""
LAYOUT_JS = "() => [...document.querySelectorAll('.grid-stack-item')].map(i => { const n = i.gridstackNode || {}; return i.getAttribute('gs-id') + ':' + [n.x, n.y, n.w, n.h].join(','); }).sort().join(' ')"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:5000")
    ap.add_argument("--viewport", default="1920x955")
    ap.add_argument("--channel", default="msedge")
    ap.add_argument("--browser-exe", default=None)
    ap.add_argument("--wait", type=float, default=5.0)
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "data" / "ui_check"))
    a = ap.parse_args()
    vw, vh = (int(x) for x in a.viewport.lower().split("x"))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    base = a.base.rstrip("/") + "/"
    rep = {"errors": [], "bad_requests": [], "views": {}, "restore": {}, "persist": {}, "insights": None, "failures": []}

    try:
        with urllib.request.urlopen(base + "api/insights", timeout=5) as r:
            data = json.loads(r.read().decode("utf-8"))
        rep["insights"] = sorted(data.keys())
        for key in ("timeline", "safe", "compliance", "summary"):
            if key not in data:
                rep["failures"].append(f"/api/insights missing {key}")
    except Exception as exc:
        rep["failures"].append(f"/api/insights failed: {exc}")

    with sync_playwright() as p:
        launch = {"headless": True}
        if a.browser_exe:
            launch["executable_path"] = a.browser_exe
        else:
            launch["channel"] = a.channel
        browser = p.chromium.launch(**launch)

        def new_page():
            ctx = browser.new_context(viewport={"width": vw, "height": vh})
            page = ctx.new_page()
            page.on("pageerror", lambda e: rep["errors"].append(str(e)))
            page.on("console", lambda m: m.type == "error" and "favicon" not in (m.location or {}).get("url", "") and rep["errors"].append(m.text))
            page.on("response", lambda r: r.status >= 400 and rep["bad_requests"].append(f"{r.status} {r.url}"))
            return ctx, page

        for view in ("rails", "showcase"):
            for theme in THEMES:
                ctx, page = new_page()
                page.goto(f"{base}?view={view}&theme={theme}", wait_until="domcontentloaded")
                page.wait_for_timeout(int(a.wait * 1000))
                over = page.evaluate(OVERFLOW_JS)
                place = page.evaluate(PLACEMENT_JS)
                page.screenshot(path=str(out / f"views_{view}_{theme}.png"))
                rep["views"][f"{view}/{theme}"] = {"overflow": {k: v for k, v in over.items() if v}, "placement": place}
                for name in MUST_FIT[view]:
                    if name not in over:
                        rep["failures"].append(f"{view}/{theme}: panel {name} not found")
                    elif over[name] > 0:
                        rep["failures"].append(f"{view}/{theme}: {name} scrolls by {over[name]} px")
                if place["view"] != view:
                    rep["failures"].append(f"{view}/{theme}: view is {place['view']}")
                if not place["peopleInRail"]:
                    rep["failures"].append(f"{view}/{theme}: people list not in the camera rail")
                if not place["insets"].get("insetLeft"):
                    rep["failures"].append(f"{view}/{theme}: camera has no left inset")
                if view == "rails" and (not place["eventsInRail"] or not place["insets"].get("insetRight")):
                    rep["failures"].append(f"{view}/{theme}: events rail missing")
                if view == "showcase" and (not place["ribbon"] or not place["gaugeDrawn"]):
                    rep["failures"].append(f"{view}/{theme}: ribbon or gauge missing")
                ctx.close()

        ctx, page = new_page()
        page.goto(base + "?theme=site-dark", wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        for view in ("rails", "monitor", "showcase", "camera", "rails", "monitor"):
            page.select_option("#view-select", view)
            page.wait_for_timeout(1200)
            if view in ("monitor", "camera"):
                state = page.evaluate(RESTORED_JS)
                rep["restore"][view] = state
                if state["bad"] or state["rails"] or not all(state[k] for k in ("peopleHome", "eventsHome", "toolsHome", "gridVisible", "altHidden")):
                    rep["failures"].append(f"switch to {view}: panels not restored {state}")
        page.select_option("#view-select", "camera")
        page.wait_for_timeout(1200)
        before = page.evaluate(LAYOUT_JS)
        page.reload(wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        after = page.evaluate(LAYOUT_JS)
        rep["persist"] = {"before": before, "after": after, "view": page.evaluate("() => document.getElementById('view-select').value")}
        if before != after or rep["persist"]["view"] != "camera":
            rep["failures"].append("Camera Focus layout or view not kept after reload")
        page.select_option("#view-select", "monitor")
        page.wait_for_timeout(800)
        ctx.close()
        browser.close()

    if rep["errors"]:
        rep["failures"].append(f"{len(rep['errors'])} console/page errors")
    if rep["bad_requests"]:
        rep["failures"].append(f"{len(rep['bad_requests'])} failed requests")
    rep["result"] = "FAIL" if rep["failures"] else "PASS"
    (out / "views_report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
    print(json.dumps({k: rep[k] for k in ("result", "failures", "errors", "bad_requests", "restore", "persist", "insights")}, indent=2))
    sys.exit(0 if rep["result"] == "PASS" else 1)


if __name__ == "__main__":
    main()
