"""Generate WASP brand assets: logo SVGs, favicons, PDF font, XIAO setup page header."""
import argparse
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw

YELLOW = "#f5c400"
INK = "#111111"
DARK = "#1d1f22"
TEXT = "#e6e6e3"
DIM = "#9a9fa5"
TAGLINE = "WARDEN | AUTONOMOUS | SAFETY"

SHIELD = "M20 6H9V24C9 34 16.5 40 24 43C31.5 40 39 34 39 24V6H28"
BEACON = "M24 2L28.5 10H19.5Z"
W_PATH = "M15 16L19 32L24 22L29 32L33 16"
BARS = "M9 20H4M39 20H44"


def num(v):
    s = f"{v:.1f}"
    return s[:-2] if s.endswith(".0") else s


def mark_svg(color):
    return (
        f'<path d="{SHIELD}" fill="none" stroke="{color}" stroke-width="3.5" stroke-linejoin="round"/>'
        f'<path d="{BEACON}" fill="{color}"/>'
        f'<path d="{W_PATH}" fill="none" stroke="{color}" stroke-width="3.5" stroke-linejoin="round" stroke-linecap="round"/>'
        f'<path d="{BARS}" stroke="{color}" stroke-width="2.5"/>'
        f'<circle cx="3.5" cy="20" r="2.4" fill="{color}"/>'
        f'<circle cx="44.5" cy="20" r="2.4" fill="{color}"/>'
    )


def glyph_paths(font_path, text, size, tracking_em=0.0):
    font = TTFont(str(font_path))
    gs = font.getGlyphSet()
    cmap = font.getBestCmap()
    upm = font["head"].unitsPerEm
    scale = size / upm
    cap = font["OS/2"].sCapHeight * scale
    x = 0.0
    out = []
    for ch in text:
        name = cmap.get(ord(ch))
        if name is None:
            raise SystemExit(f"glyph missing for {ch!r} in {font_path.name}")
        pen = SVGPathPen(gs, ntos=num)
        gs[name].draw(TransformPen(pen, (scale, 0, 0, -scale, x, cap)))
        d = pen.getCommands()
        if d:
            out.append(d)
        x += gs[name].width * scale + tracking_em * size
    return " ".join(out), x - tracking_em * size, cap


def wordmark(stencil_ttf, size, text_color, tri_color, dot_color):
    """W, warning-triangle A, S, P. Top of caps at y=0, baseline at y=cap."""
    track = 0.04 * size
    w_d, w_w, cap = glyph_paths(stencil_ttf, "W", size)
    sp_d, sp_w, _ = glyph_paths(stencil_ttf, "SP", size, 0.04)
    tri_w = cap * 1.1
    tri_x = w_w + track
    sp_x = tri_x + tri_w + track
    cx = tri_x + tri_w / 2
    tri = f"M{num(cx)} 0L{num(tri_x + tri_w)} {num(cap)}H{num(tri_x)}Z"
    dot = f'<circle cx="{num(cx)}" cy="{num(cap * 27 / 40)}" r="{num(cap * 4.5 / 40)}" fill="{dot_color}"/>'
    svg = (
        f'<path d="{w_d}" fill="{text_color}"/>'
        f'<path d="{tri}" fill="{tri_color}"/>{dot}'
        f'<g transform="translate({num(sp_x)} 0)"><path d="{sp_d}" fill="{text_color}"/></g>'
    )
    return svg, sp_x + sp_w, cap


def lockup(stencil_ttf, mono_ttf, bg, mark_c, text_c, dim_c, with_tagline=True):
    mark_h = 58
    word_size = 40
    gap = 14
    pad = 12
    word, word_w, cap = wordmark(stencil_ttf, word_size, text_c, mark_c, bg)
    parts = [f'<g transform="translate({pad} {pad})">{_scaled_mark(mark_c, mark_h)}</g>']
    col_x = pad + mark_h + gap
    col_w = word_w
    if with_tagline:
        tag_d, tag_w, tag_cap = glyph_paths(mono_ttf, TAGLINE, 11, 0.5 / 11)
        col_h = cap + 8 + tag_cap
        top = pad + (mark_h - col_h) / 2
        parts.append(f'<g transform="translate({num(col_x)} {num(top)})">{word}</g>')
        parts.append(f'<g transform="translate({num(col_x)} {num(top + cap + 8)})"><path d="{tag_d}" fill="{dim_c}"/></g>')
        col_w = max(word_w, tag_w)
    else:
        top = pad + (mark_h - cap) / 2
        parts.append(f'<g transform="translate({num(col_x)} {num(top)})">{word}</g>')
    w = col_x + col_w + pad
    h = mark_h + 2 * pad
    rect = f'<rect width="{num(w)}" height="{h}" rx="8" fill="{bg}"/>' if bg != "none" else ""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {num(w)} {h}" role="img" '
        f'aria-label="WASP, Warden Autonomous Safety Platform">{rect}{"".join(parts)}</svg>'
    )


def _scaled_mark(color, size):
    return f'<g transform="scale({num(size / 48)})">{mark_svg(color)}</g>'


def cubic(p0, p1, p2, p3, n=24):
    pts = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        pts.append((
            u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
            u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1],
        ))
    return pts


def render_icon_png(size, rounded):
    k = 8
    S = size * k
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    radius = int(S * 0.22) if rounded else 0
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=radius, fill=YELLOW)
    m = S * 0.75 / 48
    ox = S * 0.125
    oy = S * 0.125 + 1.5 * m

    def P(x, y):
        return (ox + x * m, oy + y * m)

    def stroke(points, w, round_caps):
        pts = [P(*p) for p in points]
        d.line(pts, fill=INK, width=max(1, int(round(w * m))), joint="curve")
        if round_caps:
            r = w * m / 2
            for x, y in (pts[0], pts[-1]):
                d.ellipse([x - r, y - r, x + r, y + r], fill=INK)

    shield = [(20, 6), (9, 6), (9, 24)]
    shield += cubic((9, 24), (9, 34), (16.5, 40), (24, 43))
    shield += cubic((24, 43), (31.5, 40), (39, 34), (39, 24))
    shield += [(39, 6), (28, 6)]
    stroke(shield, 3.5, False)
    stroke([(15, 16), (19, 32), (24, 22), (29, 32), (33, 16)], 3.5, True)
    stroke([(9, 20), (4, 20)], 2.5, False)
    stroke([(39, 20), (44, 20)], 2.5, False)
    d.polygon([P(24, 2), P(28.5, 10), P(19.5, 10)], fill=INK)
    for cx, cy in ((3.5, 20), (44.5, 20)):
        x, y = P(cx, cy)
        r = 2.4 * m
        d.ellipse([x - r, y - r, x + r, y + r], fill=INK)
    return img.resize((size, size), Image.LANCZOS)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {path} ({path.stat().st_size} B)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    root = Path(ap.parse_args().root)
    fonts = root / "backend/wasp/web/static/fonts"
    img = root / "backend/wasp/web/static/img"
    stencil = fonts / "SairaStencilOne-Regular.ttf"
    mono_woff = fonts / "jetbrains-mono-latin-500-normal.woff"
    mono_ttf = fonts / "JetBrainsMono-Medium.ttf"
    if not mono_woff.exists():
        raise SystemExit(f"missing {mono_woff}; run tools/fetch_fonts.py first")

    f = TTFont(str(mono_woff))
    f.flavor = None
    f.save(str(mono_ttf))
    print(f"wrote {mono_ttf} ({mono_ttf.stat().st_size} B)")

    write(img / "wasp-mark.svg",
          f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">{mark_svg("currentColor")}</svg>\n')
    write(img / "wasp-icon.svg",
          f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="{YELLOW}"/>'
          f'<g transform="translate(8 9.5)">{mark_svg(INK)}</g></svg>\n')
    write(img / "wasp-lockup-dark.svg", lockup(stencil, mono_ttf, DARK, YELLOW, TEXT, DIM) + "\n")
    write(img / "wasp-lockup-light.svg", lockup(stencil, mono_ttf, "#e3e3e0", INK, "#1b1b1b", "#55554f") + "\n")

    img.mkdir(parents=True, exist_ok=True)
    render_icon_png(32, True).save(img / "favicon-32.png")
    render_icon_png(180, False).convert("RGB").save(img / "apple-touch-icon.png")
    print("wrote favicon-32.png, apple-touch-icon.png")

    portal_svg = lockup(stencil, mono_ttf, "none", YELLOW, TEXT, DIM, with_tagline=False)
    css = (".wl{background:#1d1f22;padding:10px 14px 12px;margin:0 0 16px;border-radius:6px}"
           ".wl svg{display:block;height:46px;width:auto;margin-left:-10px}"
           ".wl-t{color:#9a9fa5;font:500 11px ui-monospace,Menlo,Consolas,monospace;letter-spacing:.5px;margin-top:2px}")
    html = f'<div class="wl">{portal_svg}<div class="wl-t">{TAGLINE}</div></div>'
    header = (
        "#pragma once\n"
        "// Generated by tools/make_brand_assets.py. Do not edit by hand.\n"
        f'static const char PORTAL_LOGO_CSS[] = R"WL({css})WL";\n'
        f'static const char PORTAL_LOGO_HTML[] = R"WL({html})WL";\n'
    )
    write(root / "firmware/xiao_sensor_node/src/portal_logo.h", header)


if __name__ == "__main__":
    main()
