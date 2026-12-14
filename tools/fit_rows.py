"""Find the Camera Focus rows that make Decision and Environment fit, by measuring in a real browser.

Tries row splits for the right-hand column (Decision / Environment / Links) inside the live page
through the GridStack API (no file edits), measures scroll overflow for each, and prints the
first split where both fit. Links keeps at least 3 rows.
Usage (backend running): .venv\\Scripts\\python.exe tools\\fit_rows.py
"""
import argparse
import json
import sys

from playwright.sync_api import sync_playwright

FIND_JS = """
() => {
  const grid = document.querySelector(".grid-stack");
  const gs = grid && grid.gridstack;
  if (!gs) return { error: "no GridStack instance on .grid-stack" };
  const find = (name) => {
    for (const el of gs.getGridItems()) {
      const id = String((el.gridstackNode && el.gridstackNode.id) || el.getAttribute("gs-id") || "").toUpperCase();
      const head = el.querySelector(".panel-header");
      const title = (head ? head.textContent : "").trim().toUpperCase();
      if (id.startsWith(name) || title.startsWith(name)) return el;
    }
    return null;
  };
  window.__fit = { gs, decision: find("DECISION"), environment: find("ENVIRONMENT"), links: find("LINKS") };
  const node = (el) => (el && el.gridstackNode ? { x: el.gridstackNode.x, y: el.gridstackNode.y, w: el.gridstackNode.w, h: el.gridstackNode.h } : null);
  return { decision: node(window.__fit.decision), environment: node(window.__fit.environment), links: node(window.__fit.links) };
}
"""

APPLY_JS = """
({ d, e, l }) => {
  const f = window.__fit;
  const wasStatic = f.gs.opts.staticGrid;
  if (wasStatic) f.gs.setStatic(false);
  f.gs.update(f.links, { y: d + e, h: l });
  f.gs.update(f.decision, { y: 0, h: d });
  f.gs.update(f.environment, { y: d, h: e });
  if (wasStatic) f.gs.setStatic(true);
  const n = (el) => ({ y: el.gridstackNode.y, h: el.gridstackNode.h });
  return { decision: n(f.decision), environment: n(f.environment), links: n(f.links) };
}
"""

OVERFLOW_JS = """
() => {
  const f = window.__fit;
  const over = (item) => {
    const els = [item, ...item.querySelectorAll("*")];
    let worst = 0;
    for (const el of els) {
      const oy = getComputedStyle(el).overflowY;
      if ((oy === "auto" || oy === "scroll") && el.scrollHeight > el.clientHeight + 2) {
        worst = Math.max(worst, el.scrollHeight - el.clientHeight);
      }
    }
    return worst;
  };
  return { decision: over(f.decision), environment: over(f.environment) };
}
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:5000")
    ap.add_argument("--page", default="/?theme=site-dark&layout=camera")
    ap.add_argument("--viewport", default="1920x955")
    ap.add_argument("--channel", default="msedge")
    ap.add_argument("--browser-exe", default=None)
    ap.add_argument("--rows", type=int, default=24)
    a = ap.parse_args()
    vw, vh = (int(x) for x in a.viewport.lower().split("x"))

    splits = []
    for d in (7, 6):
        for e in range(9, a.rows):
            l = a.rows - d - e
            if l >= 3:
                splits.append((d, e, l))
    splits.sort(key=lambda s: (s[0] != 7, s[1]))

    report = {"viewport": a.viewport, "tried": [], "best": None}
    with sync_playwright() as p:
        launch = {"headless": True}
        if a.browser_exe:
            launch["executable_path"] = a.browser_exe
        else:
            launch["channel"] = a.channel
        browser = p.chromium.launch(**launch)
        ctx = browser.new_context(viewport={"width": vw, "height": vh})
        page = ctx.new_page()
        page.goto(a.base + a.page, wait_until="domcontentloaded")
        page.wait_for_timeout(5000)
        found = page.evaluate(FIND_JS)
        report["start"] = found
        if "error" in found or not all(found.values()):
            report["error"] = "could not find the Decision / Environment / Links grid items"
            print(json.dumps(report, indent=2))
            sys.exit(2)

        for d, e, l in splits:
            got = page.evaluate(APPLY_JS, {"d": d, "e": e, "l": l})
            page.wait_for_timeout(700)
            over = page.evaluate(OVERFLOW_JS)
            row = {"decision_h": d, "environment_h": e, "links_h": l, "applied": got, "overflow_px": over}
            report["tried"].append(row)
            applied_ok = got["decision"]["h"] == d and got["environment"]["h"] == e and got["links"]["h"] == l
            if applied_ok and over["decision"] == 0 and over["environment"] == 0:
                report["best"] = {"decision": [9, 0, 3, d], "environment": [9, d, 3, e], "links": [9, d + e, 3, l]}
                break
        browser.close()

    print(json.dumps(report, indent=2))
    sys.exit(0 if report["best"] else 1)


if __name__ == "__main__":
    main()
