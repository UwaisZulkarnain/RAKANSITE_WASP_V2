import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path

from PIL import Image
from reportlab.lib import colors
from reportlab.pdfgen import canvas

from wasp.reports.brand import LogoBand, draw_mark, fonts

ROOT = Path(__file__).resolve().parents[1]
IMG = ROOT / "backend" / "wasp" / "web" / "static" / "img"
PORTAL = ROOT / "firmware" / "xiao_sensor_node" / "src" / "portal_logo.h"


def test_svg_assets_are_valid_xml():
    for name in ("wasp-mark.svg", "wasp-icon.svg", "wasp-lockup-dark.svg", "wasp-lockup-light.svg"):
        root = ET.parse(IMG / name).getroot()
        assert root.tag.endswith("svg")


def test_icon_pngs_have_the_right_size():
    assert Image.open(IMG / "favicon-32.png").size == (32, 32)
    assert Image.open(IMG / "apple-touch-icon.png").size == (180, 180)


def test_brand_fonts_register():
    assert fonts() == ("WaspStencil", "WaspMono")


def test_logo_draws_into_a_pdf():
    buf = BytesIO()
    c = canvas.Canvas(buf)
    draw_mark(c, 20, 700, 40, colors.black)
    LogoBand(400, title="SAFETY REPORT").drawOn(c, 20, 600)
    c.save()
    assert buf.getvalue().startswith(b"%PDF")


def test_portal_header_is_small_and_safe():
    text = PORTAL.read_text(encoding="utf-8")
    assert "PORTAL_LOGO_CSS" in text and "PORTAL_LOGO_HTML" in text
    assert text.count(')WL"') == 2
    assert len(text) < 6000
