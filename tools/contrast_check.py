"""WCAG contrast check for every skin (reads tokens.css + skins.css). Site is reported, new skins must pass."""
import argparse
import re
import sys
from pathlib import Path

COLOR_VARS = ["bg", "panel", "panel-2", "line", "text", "text-dim", "text-faint", "brand", "brand-ink",
              "warn", "warn-ink", "alarm", "alarm-ink", "stale", "link-ok", "cam-bg", "cam-hatch"]
# (foreground, background, minimum). 4.5 = WCAG AA text, 3.0 = WCAG 1.4.11 non-text / large.
PAIRS = [
    ("text", "bg", 4.5), ("text", "panel", 4.5), ("text", "panel-2", 4.5),
    ("text-dim", "bg", 4.5), ("text-dim", "panel", 4.5), ("text-dim", "panel-2", 4.5),
    ("text-faint", "panel", 3.0),
    ("brand-ink", "brand", 4.5), ("warn-ink", "warn", 4.5), ("alarm-ink", "alarm", 4.5),
    ("alarm", "panel", 3.0), ("link-ok", "panel", 3.0), ("stale", "panel", 3.0),
    ("warn-text", "panel", 4.5), ("warn-text", "panel-2", 4.5),
]
THEMES = [f"{s}-{m}" for s in ("site", "steel", "carbon", "field") for m in ("dark", "light")]


def blocks(css):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        yield [s.strip() for s in sel.split(",")], dict(re.findall(r"--([\w-]+)\s*:\s*([^;]+);", body))


def palettes(tokens_css, skins_css):
    root, site_light, skins = {}, {}, {t: {} for t in THEMES}
    for sels, decl in blocks(tokens_css):
        if ":root" in sels:
            root.update(decl)
        if '[data-theme="site-light"]' in sels:
            site_light.update(decl)
    out = {"site-dark": dict(root), "site-light": {**root, **site_light}}
    for sels, decl in blocks(skins_css):
        for s in sels:
            m = re.fullmatch(r'\[data-theme="([\w-]+)"\]', s)
            if m and m.group(1) in skins:
                skins[m.group(1)].update(decl)
    for t in THEMES:
        if t.startswith("site-"):
            continue
        missing = [v for v in COLOR_VARS if v not in skins[t]]
        if missing:
            raise SystemExit(f"{t}: missing colour vars {missing}")
        out[t] = {**root, **skins[t]}
    for t, p in out.items():
        p.setdefault("warn-text", p["warn"])
    return out


def resolve(p, value, depth=0):
    value = value.strip()
    m = re.fullmatch(r"var\(--([\w-]+)\)", value)
    if m and depth < 5:
        return resolve(p, p[m.group(1)], depth + 1)
    return value


def lum(hexcolor):
    h = hexcolor.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        raise ValueError(hexcolor)
    def ch(c):
        c = int(c, 16) / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = ch(h[0:2]), ch(h[2:4]), ch(h[4:6])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a, b):
    la, lb = lum(a), lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    root = Path(ap.parse_args().root)
    css = root / "backend" / "wasp" / "web" / "static" / "css"
    pals = palettes((css / "tokens.css").read_text(encoding="utf-8"), (css / "skins.css").read_text(encoding="utf-8"))
    failed = 0
    for theme in THEMES:
        p = pals[theme]
        is_site = theme.startswith("site-")
        bad = []
        for fg, bg, need in PAIRS:
            if is_site and fg == "warn-text":
                continue
            r = ratio(resolve(p, p[fg]), resolve(p, p[bg]))
            if r < need:
                bad.append(f"{fg} on {bg} {r:.2f} < {need}")
        if not bad:
            print(f"PASS {theme}")
        elif is_site:
            print(f"INFO {theme} (baseline, unchanged): " + "; ".join(bad))
        else:
            failed += 1
            print(f"FAIL {theme}: " + "; ".join(bad))
    print("contrast_check:", "FAIL" if failed else "PASS")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
