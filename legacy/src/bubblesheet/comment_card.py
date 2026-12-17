"""A 4 × 6 inch guest card. All layout coordinates are in mm from the top left."""
from hashlib import sha256
import json

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

from . import sheets

W, H = 101.6, 152.4
INK, OLIVE, CLAY = "#183e33", "#536646", "#9f4029"
RULE, PAPER = "#acb39e", "#fffdf6"
SERIF, ITALIC = "Times-Roman", "Times-Italic"
SANS, BOLD = "Helvetica", "Helvetica-Bold"
PROMPT = "What would you like us to know?"
DEFAULT = ["Food", "Service", "Atmosphere", "Value"]


def layout(title, labels, counter=None):
    if not title or stringWidth(title, SERIF, 14) > 52 * mm:
        sheets.die("Choose a short restaurant name that fits on the card.")
    if not 1 <= len(labels) <= 4 or len(set(s.casefold() for s in labels)) != len(labels):
        sheets.die("Use one to four distinct --question labels.")
    if any(not s or stringWidth(s, SANS, 9) > 31 * mm for s in labels):
        sheets.die("Choose short rating labels that fit on one line.")
    if counter is not None and (not counter.strip() or len(counter) > 30):
        sheets.die("Choose a short location line for --counter (up to 30 characters).")
    try:
        " ".join([title, *labels, counter or ""]).encode("cp1252")
    except UnicodeEncodeError:
        sheets.die("Use Western European characters for the printed name and ratings.")
    # Encode the template in the four registration marks, leaving only one QR for the guest.
    template = [1, title, labels]
    if counter:
        template.append(counter)
    digest = sha256(json.dumps(template).encode()).digest()
    available = list(range(4, 50))
    markers = {}
    for byte, pos in zip(digest, [[4, 4], [W-10, 4], [4, H-10], [W-10, H-10]]):
        markers[str(available.pop(byte % len(available)))] = pos
    questions = [
        dict(name=f"rating_{i+1}", text=label, type="linear_scale", multi=False, allow_blank=True,
             bubbles=[[44 + 11.5*j, 51 + i*8.2] for j in range(5)])
        for i, label in enumerate(labels)]
    extra = dict(counter=counter, prompt="What did you try? What would you change?") if counter else {}
    return dict(**extra, title=title, page_mm=[W, H], markers=markers, marker_mm=6, bubble_r_mm=2.25,
                questions=questions, comment=dict(left=6, right=W-6, start=63+8.2*(len(labels)-1), bottom=115))


def _sprig(c, x, y, flip=1):
    """Draw a small olive branch as vector artwork."""
    c.saveState()
    c.translate(x*mm, (H-y)*mm)
    c.scale(flip, 1)
    c.setLineCap(1)
    c.setStrokeColor(HexColor(OLIVE))
    c.setLineWidth(.75)
    c.bezier(0, 0, 10, 1, 19, 9, 25, 16)
    for u, v, angle, size in [(4, 1, 72, 14), (8, 2.8, -12, 15), (13, 5.8, 77, 13),
                              (17, 8.8, 7, 13), (21, 12, 49, 13)]:
        c.saveState()
        c.translate(u, v)
        c.rotate(angle)
        leaf = c.beginPath()
        leaf.moveTo(0, 0)
        leaf.curveTo(size*.35, 3.4, size*.7, 3, size, 0)
        leaf.curveTo(size*.7, -2.5, size*.3, -2, 0, 0)
        c.setFillColor(HexColor(OLIVE))
        c.drawPath(leaf, fill=1, stroke=0)
        c.restoreState()
    c.setFillColor(HexColor(INK))
    for u, v in [(8, 8), (18, 3)]:
        c.ellipse(u-2, v-2.9, u+2, v+2.9, stroke=0, fill=1)
    c.restoreState()


def _counter(c, p, card, url, bleed):
    """Counter-service cards use embedded type and process inks, with a writable white face."""
    from reportlab.pdfbase.pdfmetrics import registerFont
    from reportlab.pdfbase.ttfonts import TTFont

    for font, filename in (("Counter", "Vera.ttf"), ("CounterBold", "VeraBd.ttf")):
        registerFont(TTFont(font, filename))
    red, ink, muted = (0, .97, .71, .23), (0, 0, 0, .93), (0, 0, 0, .68)

    def label(x, y, value, size, bold=False, color=ink, center=False, width=None, tracking=0):
        font = "CounterBold" if bold else "Counter"
        if width:
            size = min(size, (width*mm - tracking*(len(value)-1)) / stringWidth(value, font, 1))
        length = stringWidth(value, font, size) + tracking*(len(value)-1)
        t = c.beginText(x*mm - (length/2 if center else 0), p.Y(y))
        t.setFont(font, size)
        t.setFillColorCMYK(*color)
        t.setCharSpace(tracking)
        t.textOut(value)
        c.drawText(t)

    def line(y, thickness=.5, gray=.7):
        c.setStrokeGray(gray)
        c.setLineWidth(thickness)
        c.line(8*mm, p.Y(y), (W-8)*mm, p.Y(y))

    c.setFillColorCMYK(*red)
    c.rect(-bleed, H*mm-1.65*mm, W*mm+2*bleed, 1.65*mm+bleed, fill=1, stroke=0)
    label(16, 9.1, card["counter"].upper(), 8.2, True, red, width=58, tracking=1.15)
    label(7.5, 20.6, card["title"], 20, True, width=74, tracking=-.45)
    # A small takeaway cup with a sleeve and rising steam.
    c.saveState()
    c.translate(88*mm, p.Y(21))
    c.scale(mm, mm)
    c.setStrokeColorCMYK(*red)
    c.setLineWidth(.49)
    c.setLineJoin(1)
    c.setLineCap(1)
    for x in (-1, 1):
        c.bezier(x, 10, x+1.2, 11.1, x-.9, 11.6, x, 12.7)
    cup = c.beginPath()
    cup.moveTo(-3.2, 7.6)
    for point in [(-2.35, 0), (2.35, 0), (3.2, 7.6), (3.9, 7.6),
                  (3.45, 9), (-3.45, 9), (-3.9, 7.6), (3.2, 7.6)]:
        cup.lineTo(*point)
    c.drawPath(cup)
    c.rect(-2.67, 2.4, 5.34, 3.1, stroke=0, fill=1)
    c.restoreState()
    line(25, 1, .1)
    label(8, 33.6, "How was your visit?", 14, True)
    label(8, 41.5, "Fill one circle", 8.4, color=muted)
    label(8, 45.4, "per row.", 8.4, color=muted)
    label(44, 40.8, "POOR", 6.3, True, red, True, tracking=.5)
    label(89, 40.8, "EXCELLENT", 6.3, True, red, True, tracking=.25)
    for i, (x, _) in enumerate(card["questions"][0]["bubbles"], 1):
        label(x, 46, str(i), 9.1, True, center=True)
    for q in card["questions"]:
        y = q["bubbles"][0][1]
        label(8, y+1.2, q["text"], 9.5, width=31)
        c.setLineWidth(.8)
        c.setStrokeGray(.28)
        for x, y in q["bubbles"]:
            c.circle(x*mm, p.Y(y), card["bubble_r_mm"]*mm)
    line(y+5.1, .8, .15)
    label(8, y+11.1, card["prompt"], 10, True, width=W-16)
    for i in range(7-len(card["questions"])):
        line(112.6-8.2*i)
    line(117, .8, .15)
    if url:
        label(8, 124.8, "Share your feedback", 11.5, True, red, width=53)
        label(8, 131, "Scan the QR code to upload", 9)
        label(8, 135.4, "a photo of your card. Include", 9)
        label(8, 139.8, "all four corner squares.", 9)
    else:
        label(W/2, 131, "Thank you for sharing your feedback.", 11, True, red, True)
    label(W/2, 147.3, "NO NAME NEEDED", 6.9, True, muted, True, tracking=1.15)


def _upload_code(c, p, url):
    p.cells(sheets.qr_matrix(url), 65.5, 120.7, 23)
    c.linkURL(url, (63*mm, p.Y(146), 91*mm, p.Y(118)), relative=1)


def _draw(c, card, url, bleed=0):
    p = sheets.Page(c, H)

    def text(x, y, value, font=SANS, size=10, color=INK, center=False, spacing=0):
        width = stringWidth(value, font, size) + spacing*(len(value)-1)
        t = c.beginText(x*mm - (width/2 if center else 0), p.Y(y))
        t.setFont(font, size)
        t.setFillColor(HexColor(color))
        t.setCharSpace(spacing)
        t.textOut(value)
        c.drawText(t)

    def rule(y, x=8, end=W-8, color=RULE, stroke=.5):
        c.setStrokeColor(HexColor(color))
        c.setLineWidth(stroke)
        c.line(x*mm, p.Y(y), end*mm, p.Y(y))

    if not card.get("counter"):
        c.setFillColor(HexColor(PAPER))
        c.rect(-bleed, -bleed, W*mm+2*bleed, H*mm+2*bleed, fill=1, stroke=0)
    for mid, (x, y) in card["markers"].items():
        p.cells(sheets.marker_matrix(int(mid)), x, y, card["marker_mm"])
    if card.get("counter"):
        _counter(c, p, card, url, bleed)
        if url:
            _upload_code(c, p, url)
        return
    _sprig(c, 23, 18, -1)
    _sprig(c, W-23, 18)
    title = card["title"]
    size = min(24, 52*mm / stringWidth(title, SERIF, 1))
    text(W/2, 16.6, title, SERIF, size, center=True)
    text(W/2, 23, "GUEST COMMENT CARD", BOLD, 6.8, CLAY, True, 1.45)
    rule(27, color=INK, stroke=.8)
    text(W/2, 35.4, "How was your visit?", ITALIC, 18, center=True)
    text(8, 41.7, "Fill one circle", SANS, 8.5, OLIVE)
    text(8, 45.4, "in each row.", SANS, 8.5, OLIVE)
    text(44, 41, "POOR", BOLD, 6.5, CLAY, True, .45)
    text(90, 41, "EXCELLENT", BOLD, 6.5, CLAY, True, .35)
    for i, (x, _) in enumerate(card["questions"][0]["bubbles"], 1):
        text(x, 46, str(i), BOLD, 9, center=True)
    for q in card["questions"]:
        y = q["bubbles"][0][1]
        size = min(10.5, 31*mm / stringWidth(q["text"], SANS, 1))
        text(8, y+1.2, q["text"], SANS, size)
        c.setLineWidth(.85)
        c.setStrokeColor(HexColor(OLIVE))
        for x, y in q["bubbles"]:
            c.circle(x*mm, p.Y(y), card["bubble_r_mm"]*mm)
    rule(y+5.2, color=INK, stroke=.8)
    text(8, y+11.3, PROMPT, ITALIC, 12.5)
    for i in range(7-len(card["questions"])):
        rule(112.6 - 8.2*i)
    rule(117, color=INK, stroke=.8)
    if url:
        text(8, 124, "Send us your card", SERIF, 14)
        text(8, 129.4, "Scan the code and upload a photo", size=9)
        text(8, 133.5, "of the whole card, corners included.", size=9)
        text(8, 139, "Or leave it with your server.", ITALIC, 10, OLIVE)
        _upload_code(c, p, url)
    else:
        text(W/2, 128, "Please leave this card with your server.", SERIF, 12.5, center=True)
        _sprig(c, W/2-2, 139, -1)
        _sprig(c, W/2+2, 139)
    text(W/2, 147.3, "THANK YOU FOR DINING WITH US", BOLD, 6.6, CLAY, True, 1)


def render(card, path, url=None, two_up=False, press=False):
    bleed = 9 if press else 0  # 1/8 inch on each edge
    size = letter if two_up else (288+2*bleed, 432+2*bleed)
    boxes = dict(trimBox=(9, 9, 297, 441), bleedBox=(0, 0, *size)) if press else {}
    c = Canvas(str(path), pagesize=size, **boxes)
    c.setTitle(card["title"] + " | Guest comment card")
    if two_up:
        # Two adjacent cards, one shared cut. Keep crop marks outside the artwork.
        c.setLineWidth(.5)
        for x in (18, 306, 594):
            for y, dy in [(180, -12), (612, 12)]:
                c.line(x, y, x, y+dy)
        for y in (180, 612):
            c.line(8, y, 17, y)
            c.line(595, y, 604, y)
        c.setFont(SANS, 9)
        c.drawCentredString(306, 120, "Print at actual size (100%). Trim to 4 × 6 inches. Photograph each card separately.")
    for x, y in ([(18, 180), (306, 180)] if two_up else [(bleed, bleed)]):
        c.saveState()
        c.translate(x, y)
        _draw(c, card, url, bleed)
        c.restoreState()
    c.showPage()
    c.save()
    return str(path)
