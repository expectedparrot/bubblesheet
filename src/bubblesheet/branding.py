"""Quiet footer branding, kept outside the areas used to read answers."""
from functools import lru_cache
from importlib import resources
from io import BytesIO

from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader


@lru_cache(maxsize=1)
def logo():
    asset = resources.files("bubblesheet").joinpath("assets", "expected-parrot.jpg")
    return ImageReader(BytesIO(asset.read_bytes()))


def draw_brand(c, left_mm, baseline_mm):
    """Draw the supplied logo unchanged, scaled and faded, beside the website."""
    picture = logo()
    width, height = picture.getSize()
    c.saveState()
    c.setFillAlpha(0.3)
    c.drawImage(picture, left_mm * mm, (baseline_mm - 1) * mm,
                width=8 * mm, height=8 * height / width * mm)
    c.setFillAlpha(1)
    c.setFillGray(0.5)
    c.setFont("Helvetica", 7)
    c.drawString((left_mm + 10) * mm, baseline_mm * mm, "expectedparrot.com")
    c.restoreState()


def draw_draft(c, page_width_mm, page_height_mm):
    """A conspicuous review watermark; pale ink keeps draft previews readable."""
    c.saveState()
    c.translate(page_width_mm * mm / 2, page_height_mm * mm / 2)
    c.rotate(35)
    c.setFillAlpha(0.14)
    c.setFillColorRGB(0.85, 0.05, 0.2)
    c.setFont("Helvetica-Bold", 100)
    c.drawCentredString(0, 0, "DRAFT")
    c.setFont("Helvetica-Bold", 22)
    c.drawCentredString(0, -30, "NOT READY TO PRINT")
    c.restoreState()
