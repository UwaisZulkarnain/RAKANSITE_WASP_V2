"""WASP logo drawing for ReportLab (vector, no image files)."""
from pathlib import Path

from reportlab.lib import colors
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Flowable

FONT_DIR = Path(__file__).resolve().parents[1] / "web" / "static" / "fonts"
YELLOW = colors.HexColor("#f5c400")
DARK = colors.HexColor("#1d1f22")
TEXT = colors.HexColor("#e6e6e3")
DIM = colors.HexColor("#9a9fa5")
TAGLINE = "WARDEN | AUTONOMOUS | SAFETY"

_fonts = None


def fonts():
    """Register brand fonts once. Returns (logo_font, mono_font); falls back to built-ins."""
    global _fonts
    if _fonts is None:
        logo, mono = "Helvetica-Bold", "Courier-Bold"
        try:
            pdfmetrics.registerFont(TTFont("WaspStencil", str(FONT_DIR / "SairaStencilOne-Regular.ttf")))
            logo = "WaspStencil"
        except Exception:
            pass
        try:
            pdfmetrics.registerFont(TTFont("WaspMono", str(FONT_DIR / "JetBrainsMono-Medium.ttf")))
            mono = "WaspMono"
        except Exception:
            pass
        _fonts = (logo, mono)
    return _fonts


def draw_mark(c, x, y, size, color):
    """Draw the circuit-shield mark with its bottom-left corner at (x, y)."""
    c.saveState()
    c.translate(x, y + size)
    c.scale(size / 48.0, -size / 48.0)
    c.setStrokeColor(color)
    c.setFillColor(color)

    c.setLineWidth(3.5)
    c.setLineJoin(1)
    c.setLineCap(0)
    p = c.beginPath()
    p.moveTo(20, 6)
    p.lineTo(9, 6)
    p.lineTo(9, 24)
    p.curveTo(9, 34, 16.5, 40, 24, 43)
    p.curveTo(31.5, 40, 39, 34, 39, 24)
    p.lineTo(39, 6)
    p.lineTo(28, 6)
    c.drawPath(p, stroke=1, fill=0)

    p = c.beginPath()
    p.moveTo(24, 2)
    p.lineTo(28.5, 10)
    p.lineTo(19.5, 10)
    p.close()
    c.drawPath(p, stroke=0, fill=1)

    c.setLineCap(1)
    p = c.beginPath()
    p.moveTo(15, 16)
    p.lineTo(19, 32)
    p.lineTo(24, 22)
    p.lineTo(29, 32)
    p.lineTo(33, 16)
    c.drawPath(p, stroke=1, fill=0)

    c.setLineCap(0)
    c.setLineWidth(2.5)
    c.line(9, 20, 4, 20)
    c.line(39, 20, 44, 20)
    c.circle(3.5, 20, 2.4, stroke=0, fill=1)
    c.circle(44.5, 20, 2.4, stroke=0, fill=1)
    c.restoreState()


def draw_wordmark(c, x, baseline, size, text_color, tri_color, dot_color):
    """W, warning-triangle A, S, P. Returns the drawn width."""
    logo_font, _ = fonts()
    cap = size * 0.688
    track = size * 0.04
    c.saveState()
    c.setFillColor(text_color)
    c.setFont(logo_font, size)
    c.drawString(x, baseline, "W")
    cx = x + pdfmetrics.stringWidth("W", logo_font, size) + track
    tri_w = cap * 1.1
    c.setFillColor(tri_color)
    p = c.beginPath()
    p.moveTo(cx + tri_w / 2, baseline + cap)
    p.lineTo(cx + tri_w, baseline)
    p.lineTo(cx, baseline)
    p.close()
    c.drawPath(p, stroke=0, fill=1)
    c.setFillColor(dot_color)
    c.circle(cx + tri_w / 2, baseline + cap * 13 / 40, cap * 4.5 / 40, stroke=0, fill=1)
    sx = cx + tri_w + track
    c.setFillColor(text_color)
    c.setFont(logo_font, size)
    c.drawString(sx, baseline, "S")
    px = sx + pdfmetrics.stringWidth("S", logo_font, size) + track
    c.drawString(px, baseline, "P")
    c.restoreState()
    return px + pdfmetrics.stringWidth("P", logo_font, size) - x


class LogoBand(Flowable):
    """Full-width dark band: mark, wordmark, tagline and an optional right-hand title."""

    def __init__(self, width, height=74, title=""):
        super().__init__()
        self.width = width
        self.height = height
        self.title = title

    def wrap(self, avail_w, avail_h):
        return self.width, self.height

    def draw(self):
        c = self.canv
        _, mono = fonts()
        c.saveState()
        c.setFillColor(DARK)
        c.roundRect(0, 0, self.width, self.height, 6, stroke=0, fill=1)
        mark = 46
        pad = (self.height - mark) / 2
        draw_mark(c, 16, pad, mark, YELLOW)
        tx = 16 + mark + 12
        draw_wordmark(c, tx, self.height / 2 + 1, 30, TEXT, YELLOW, DARK)
        c.setFillColor(DIM)
        c.setFont(mono, 8)
        c.drawString(tx, self.height / 2 - 13, TAGLINE)
        if self.title:
            c.setFillColor(YELLOW)
            c.setFont(mono, 9)
            c.drawRightString(self.width - 16, self.height / 2 - 3, self.title)
        c.restoreState()


def page_header(c, doc):
    """Small mark, name and page number on every page."""
    _, mono = fonts()
    w, h = doc.pagesize
    c.saveState()
    draw_mark(c, doc.leftMargin, h - doc.topMargin + 14, 14, DARK)
    c.setFont(mono, 7.5)
    c.setFillColor(colors.HexColor("#55554f"))
    c.drawString(doc.leftMargin + 19, h - doc.topMargin + 18, "WASP SAFETY REPORT")
    c.drawRightString(w - doc.rightMargin, h - doc.topMargin + 18, f"PAGE {doc.page}")
    c.setStrokeColor(colors.HexColor("#d4d4d1"))
    c.setLineWidth(0.6)
    c.line(doc.leftMargin, h - doc.topMargin + 10, w - doc.rightMargin, h - doc.topMargin + 10)
    c.restoreState()
