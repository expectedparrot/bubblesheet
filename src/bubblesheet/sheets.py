"""Sheet layout and PDF generation."""
import hashlib
import json
import string
import tempfile
from pathlib import Path

from .envelope import BubbleError
from .forms import assign, printed_questions, on_page, page_count
from .rulers import continuous, settings as ruler_settings, ticks

import cv2
import qrcode
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

# ---- geometry, all in millimetres, origin at the top-left of the page ----
MARGIN = 10.0      # page edge -> corner marker
MARKER = 12.0      # corner marker size (ArUco 4x4, 6x6 cells of 2 mm)
QR_SIZE = 24.0
GRID_TOP = 48.0
BUBBLE_R = 2.5     # bubble radius (5 mm bubbles)
PITCH = 8.0        # centre-to-centre distance between options
ROW = 7.5          # centre-to-centre distance between question rows
BLOCK = 5          # rows per block
BLOCK_GAP = 3.0    # extra space between blocks of 5
NUM_W = 11.0       # width reserved for the question number
GUTTER = 7.0       # space between question columns
ALIGN = 3.0        # small black alignment square printed beside every block of rows
MULTI_TYPES = {"checkbox", "top_k"}

FONT, FONT_B = "Helvetica", "Helvetica-Bold"
for reg, bold in [
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/Library/Fonts/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf"),
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
]:
    try:  # a Unicode font, so names outside Western European alphabets print correctly
        pdfmetrics.registerFont(TTFont("Sheet", reg))
        pdfmetrics.registerFont(TTFont("Sheet-Bold", bold))
        FONT, FONT_B = "Sheet", "Sheet-Bold"
        break
    except Exception:
        pass


def die(msg):
    raise BubbleError("VALIDATION_ERROR", msg, exit_code=5)


# ---------------------------------------------------------------- inputs
def load_questions(data, legacy_rulers=False):
    raw = data["questions"] if isinstance(data, dict) else data
    writing = data.get("bubblesheet_lines", {}) if isinstance(data, dict) else {}
    if not isinstance(writing, dict) or set(writing) - {q["question_name"] for q in raw if q.get("question_type") == "free_text"}:
        die("line counts must map free_text question names to positive integers")
    overrides = data.get("bubblesheet_rulers", {}) if isinstance(data, dict) else {}
    if not isinstance(overrides, dict):
        die("ruler settings must map question names to settings")
    unknown = set(overrides) - {q["question_name"] for q in raw if q.get("question_type") == "numerical"}
    if unknown:
        die("ruler settings refer to unknown or non-numerical questions: " + ", ".join(sorted(unknown)))
    questions, skipped = [], []
    for q in raw:
        if q.get("question_type") == "free_text":
            name = q["question_name"]
            count = writing.get(name, q.get("lines", 6))
            if type(count) is not int or count < 1:
                die(f"{name} needs a positive integer line count")
            questions.append(dict(number=len(questions) + 1, name=name, text=q.get("question_text", ""),
                                  type="free_text", lines=count, multi=False, options=[], labels=[]))
            continue
        if q.get("question_type") == "numerical":
            config = overrides.get(q["question_name"], {})
            if not isinstance(config, dict) or set(config) - {"ruler_mode", "ruler_step", "ruler_decimals", "ruler_ticks"}:
                die(f"invalid ruler settings for {q['question_name']}")
            q = dict(q, **config)
            values, labels, step = ticks(q)
            settings = {} if legacy_rulers else ruler_settings(q)
            questions.append(dict(number=len(questions) + 1, name=q["question_name"],
                                  text=q.get("question_text", ""), type="numerical", multi=False,
                                  options=values, labels=labels, ruler_step=step, **settings))
            continue
        opts = q.get("question_options")
        if not isinstance(opts, list) or len(opts) < 2:
            skipped.append(q.get("question_name", "?"))
            continue
        if len(opts) > 26:
            die(f"question {q.get('question_name')} has more than 26 options")
        questions.append({
            "number": len(questions) + 1,
            "name": q["question_name"],
            "text": q.get("question_text", ""),
            "type": q.get("question_type", "multiple_choice"),
            "multi": q.get("question_type") in MULTI_TYPES,
            "options": opts,
            "labels": option_labels(opts),
            "min_selections": q.get("min_selections"),
            "max_selections": q.get("max_selections"),
        })
    if not questions:
        die("no supported questions found in the survey")
    names = [q["name"] for q in questions]
    if len(set(names)) != len(names):
        die("question_name values must be unique")
    return questions, skipped, raw


def option_labels(opts):
    low = [str(o).strip().lower() for o in opts]
    if set(low) in ({"true", "false"}, {"yes", "no"}):
        return [s[0].upper() for s in low]                       # T/F or Y/N
    if all(s.lstrip("-").isdigit() and len(s) <= 2 for s in low):
        return [str(o) for o in opts]                            # numeric scale
    return list(string.ascii_uppercase[: len(opts)])


def load_roster(data):
    if isinstance(data, dict):
        data = data.get("scenarios") or data.get("agent_list") or data.get("students") or die(
            "roster must be a list of students")
    students = []
    for i, item in enumerate(data, 1):
        if isinstance(item, str):
            item = {"name": item}
        item = item.get("traits", item)
        sid = item.get("id", item.get("student_id", f"S{i:03d}"))
        name = item.get("name", item.get("student_name", str(sid)))
        sid = str(sid).strip()
        if "|" in sid or not sid:
            die(f"student id {sid!r} is empty or contains '|'")
        students.append({"id": sid, "name": str(name).strip()})
    ids = [s["id"] for s in students]
    if not ids:
        die("the roster must contain at least one student")
    if len(set(ids)) != len(ids):
        die("student ids must be unique")
    return students


# ---------------------------------------------------------------- layout
def page_geometry(page_w, page_h):
    markers = {
        "0": [MARGIN, MARGIN],
        "1": [page_w - MARGIN - MARKER, MARGIN],
        "2": [MARGIN, page_h - MARGIN - MARKER],
        "3": [page_w - MARGIN - MARKER, page_h - MARGIN - MARKER],
    }
    return {
        "align_mm": ALIGN,
        "page_mm": [page_w, page_h],
        "markers": markers,
        "marker_mm": MARKER,
        "qr_mm": [page_w - MARGIN - MARKER - 6.0 - QR_SIZE, MARGIN, QR_SIZE],
        "bubble_r_mm": BUBBLE_R,
    }


def build_layout(questions, page_w, page_h):
    left, right = 14.0, page_w - 14.0
    bottom = page_h - MARGIN - MARKER - 4.0
    max_opts = max(len(q["options"]) for q in questions)
    col_w = NUM_W + max_opts * PITCH + GUTTER
    if col_w - GUTTER > right - left:
        die(f"{max_opts} options do not fit across the page")
    n_cols = int((right - left + GUTTER) // col_w)
    rows = 0
    while GRID_TOP + (rows + 1) * ROW + (rows // BLOCK) * BLOCK_GAP <= bottom:
        rows += 1
    per_page = rows * n_cols
    x0 = left + ((right - left) - (n_cols * col_w - GUTTER)) / 2
    for i, q in enumerate(questions):
        page, k = divmod(i, per_page)
        col, row = divmod(k, rows)
        y = GRID_TOP + ROW / 2 + row * ROW + (row // BLOCK) * BLOCK_GAP
        bx = x0 + col * col_w + NUM_W + PITCH / 2
        q["page"] = page + 1
        q["bubbles"] = [[round(bx + j * PITCH, 3), round(y, 3)] for j in range(len(q["options"]))]
        q["_block"] = (page + 1, col, row // BLOCK, round(x0 + col * col_w + 0.5, 3))
    # one alignment square per block, level with the middle of the block's rows; the reader
    # uses them to correct for paper that is not perfectly flat (phone photos)
    blocks = {}
    for q in questions:
        blocks.setdefault(q.pop("_block"), []).append(q["bubbles"][0][1])
    align = [{"page": k[0], "x": k[3], "y": round((min(ys) + max(ys)) / 2, 3)} for k, ys in blocks.items()]
    return dict(page_geometry(page_w, page_h), align_marks=align, pitch_mm=PITCH, n_pages=questions[-1]["page"])


def inline_block(q, width):
    """Measure once. Keep wrapped lines for identical reprints with upload codes."""
    def wrap(text, space):
        lines = simpleSplit(str(text), FONT, 11, space * mm) or [""]
        if any(pdfmetrics.stringWidth(line, FONT, 11) > space * mm for line in lines):
            die(f"{q['name']} has text too wide for inline bubbles. Shorten it or use --no-questions.")
        return lines

    prompt = wrap(q["text"] + (" (choose all that apply)" if q["multi"] else ""), width)
    if q["type"] == "free_text":
        return dict(prompt=prompt)
    if q["type"] == "numerical":
        return dict(prompt=prompt, height=34 + 5 * len(prompt))
    # Two columns only for single-line choices, so shuffling never changes block height.
    cols = 2 if all("\n" not in str(o) and pdfmetrics.stringWidth(str(o), FONT, 11) <= (width / 2 - 12) * mm
                    for o in q["options"]) else 1
    choices = [wrap(o, width / cols - 12) for o in q["options"]]
    rows = (len(choices) + cols - 1) // cols
    height = 10 + 5 * len(prompt) + 9 * rows + sum(5 * (len(lines) - 1) for lines in choices)
    return dict(prompt=prompt, choices=choices, cols=cols, height=height)


LINE_HEIGHT = 9  # mm


def writing_regions(page, top, bottom, prompt, count):
    """Keep short responses together. Split longer ones across numbered continuations."""
    regions = []
    while count:
        header = 6 + 5 * (1 if regions else len(prompt))
        capacity = int((bottom - top - header - 5) // LINE_HEIGHT)
        full = int((bottom - GRID_TOP - header - 5) // LINE_HEIGHT)
        if full < 1:
            die("written prompt leaves no space for an answer. Shorten the prompt.")
        if capacity < 1 or (capacity < count <= full):
            page, top, capacity = page + 1, GRID_TOP, full
        lines = min(count, capacity)
        end = top + header + lines * LINE_HEIGHT + 5
        regions.append(dict(page=page, top=top, bottom=end, start=top + header, count=lines))
        count -= lines
        if count:
            page, top = page + 1, GRID_TOP
    return regions


def inline_layout(questions, page_w, page_h, forms, individual=False):
    """Reserve each printed slot for its tallest assigned question across the class."""
    width = page_w - 46
    pool = {q["name"]: q for q in questions}
    # A long essay may occupy a different slot on each form. Plan each separately
    # instead of reserving multiple pages at every possible essay position.
    if forms and not individual and any(q["type"] == "free_text" for q in questions):
        pages, blocks = {}, {}
        largest = None
        for sid, form in forms.items():
            plan = inline_layout(questions, page_w, page_h, {sid: form}, individual=True)
            for entry, slot in zip(form, plan["slots"]):
                entry["slot"] = slot
            pages[sid] = plan["n_pages"]
            blocks.update(plan["inline_blocks"])
            if largest is None or plan["n_pages"] > largest["n_pages"]:
                largest = plan
        largest.update(inline_blocks=blocks, forms=forms, student_pages=pages,
                       slots=[{"number": i + 1} for i in range(len(largest["slots"]))])
        return largest
    blocks = {}
    assignments = list(forms.values()) if forms else [questions]
    slots = []
    page, top = 1, GRID_TOP
    bottom = page_h - MARGIN - MARKER - 4
    for number, entries in enumerate(zip(*assignments), 1):
        names = [e["question_name"] if forms else e["name"] for e in entries]
        for name in names:
            if name not in blocks:
                blocks[name] = inline_block(pool[name], width)
        if pool[names[0]]["type"] == "free_text":
            name = names[0]
            regions = writing_regions(page, top, bottom, blocks[name]["prompt"], pool[name]["lines"])
            slot = dict(number=number, page=regions[0]["page"], regions=regions)
            slots.append(slot)
            if not forms:
                entries[0].update(slot)
            entries[0]["bubbles"] = []
            page, top = regions[-1]["page"], regions[-1]["bottom"]
            continue
        height = max(blocks[name]["height"] for name in names)
        if height > bottom - GRID_TOP:
            die(f"question {number} cannot fit on one page with inline bubbles. Shorten it or use --no-questions.")
        if top + height > bottom:
            page, top = page + 1, GRID_TOP
        slot = dict(number=number, page=page, top=top, bottom=top + height)
        slots.append(slot)
        for e, name in zip(entries, names):
            block = blocks[name]
            if not forms:
                e.update(slot)
            y = top + 10 + 5 * len(block["prompt"])
            if pool[name]["type"] == "numerical":
                n = len(pool[name]["labels"])
                e["bubbles"] = [[30 + 160 * j / (n - 1), y + 9] for j in range(n)]
                continue
            e["bubbles"] = []
            for j, idx in enumerate(e.get("option_order", range(len(block["choices"])))):
                col = j % block["cols"]
                e["bubbles"].append([32 + col * width / block["cols"], y])
                if col == block["cols"] - 1:
                    y += 9 + 5 * (len(block["choices"][idx]) - 1)
        top += height
    # Sample both axes of page curvature, even on a sparse last page. The center
    # marks anchor the second answer column when a phone photo shows bowed paper.
    anchors = [(x, GRID_TOP + 12 + i * (bottom - GRID_TOP - 24) / 4)
               for i in range(5) for x in (11.5, page_w - 11.5)]
    anchors.extend([(page_w / 2, GRID_TOP), (page_w / 2, bottom + 3)])
    marks = [dict(page=p, x=x, y=y) for p in range(1, page + 1) for x, y in anchors]
    layout = dict(page_geometry(page_w, page_h), inline_blocks=blocks, align_marks=marks, n_pages=page)
    if forms:
        layout.update(forms=forms, slots=slots)
    return layout


# ---------------------------------------------------------------- drawing
class Page:
    """Thin wrapper so everything can be drawn in mm from the top-left."""

    def __init__(self, c, page_h):
        self.c, self.h = c, page_h

    def X(self, x):
        return x * mm

    def Y(self, y):
        return (self.h - y) * mm

    def cells(self, matrix, x, y, size):
        n = len(matrix)
        cell = size / n
        self.c.setFillGray(0)
        for r, row in enumerate(matrix):
            for col, on in enumerate(row):
                if on:  # slight overlap avoids hairline gaps between cells
                    self.c.rect(self.X(x + col * cell), self.Y(y + (r + 1) * cell),
                                cell * mm + 0.2, cell * mm + 0.2, stroke=0, fill=1)

    def text(self, x, y, s, size=9, bold=False, gray=0.0, align="left", max_w=None):
        font = FONT_B if bold else FONT
        if max_w:
            while size > 6 and pdfmetrics.stringWidth(s, font, size) > max_w * mm:
                size -= 0.5
        self.c.setFont(font, size)
        self.c.setFillGray(gray)
        fn = {"left": self.c.drawString, "right": self.c.drawRightString,
              "center": self.c.drawCentredString}[align]
        fn(self.X(x), self.Y(y), s)

    def bubble(self, x, y, square, label=None, filled=False):
        self.c.setStrokeGray(0.0 if filled else 0.55)
        self.c.setFillGray(0.0)
        self.c.setLineWidth(0.7)
        r = BUBBLE_R * mm
        if square:
            self.c.rect(self.X(x) - r, self.Y(y) - r, 2 * r, 2 * r, stroke=1, fill=int(filled))
        else:
            self.c.circle(self.X(x), self.Y(y), r, stroke=1, fill=int(filled))
        if label and not filled:
            self.text(x, y + 0.85, label, size=6.5 if len(label) < 2 else 5.5, gray=0.6, align="center")


ARUCO = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)


def marker_matrix(marker_id):
    img = cv2.aruco.generateImageMarker(ARUCO, marker_id, 6)   # 6x6 px = 6x6 cells
    return [[px == 0 for px in row] for row in img]


def qr_matrix(payload):
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_Q, border=0)
    qr.add_data(payload)
    qr.make(fit=True)
    return qr.get_matrix()


def draw_submit_qr(p, layout, url):
    """Keep the personal URL and its quiet zone outside the grading reader's crop."""
    x, y, size = layout["page_mm"][0] - 96, 9, 30
    p.cells(qr_matrix(url), x, y, size)
    p.text(x + size / 2, 44, "SCAN ME to submit", size=9, bold=True, align="center")
    p.c.linkURL(url, (p.X(x-2), p.Y(45), p.X(x+size+2), p.Y(y-2)), relative=0)
    qx, _, qs = layout["qr_mm"]
    p.text(qx + qs / 2, 39, "Grading ID", size=8, gray=0.3, align="center")


def draw_questions(p, layout):
    """Use the open area below a short quiz's grid without moving any bubbles."""
    width, height = layout["page_mm"]
    questions = layout["questions"]
    y = max(q["bubbles"][0][1] for q in questions) + 10
    available = height - MARGIN - MARKER - 4 - y
    text_width = width - 46
    blocks = []

    def wrap(text, size, space):
        lines = simpleSplit(str(text), FONT, size, space * mm)
        if any(pdfmetrics.stringWidth(line, FONT, size) > space * mm for line in lines):
            die("question text is too wide for the sheet. Use --no-questions for a separate handout")
        return lines

    for q in questions:
        prompt = q["text"] + (" (choose all that apply)" if q["multi"] else "")
        lines = wrap(prompt, 11, text_width)
        cols = min(4, len(q["options"]))
        while cols > 1 and any(pdfmetrics.stringWidth(str(o), FONT, 10.5) > (text_width / cols - 9) * mm
                               for o in q["options"]):
            cols //= 2
        options = [wrap(o, 10.5, text_width / cols - 9) for o in q["options"]]
        rows = [options[i:i+cols] for i in range(0, len(options), cols)]
        block_height = 10 + 5 * (len(lines) + sum(max(map(len, row)) for row in rows))
        blocks.append((q, lines, cols, rows, block_height))
    spare = available - sum(block[-1] for block in blocks)
    if layout["n_pages"] != 1 or spare < 0:
        die("questions do not fit below the grid. Use --no-questions for a separate handout")
    for q, lines, cols, rows, block_height in blocks:
        p.c.setStrokeGray(.7)
        p.c.setLineWidth(.55)
        p.c.line(p.X(16), p.Y(y), p.X(width - 16), p.Y(y))
        top = y + 7 + min(3, spare / len(blocks) / 3)
        p.text(16, top, f"{q['number']:02}", 13, bold=True, gray=.25)
        for line in lines:
            p.text(30, top, line, 11)
            top += 5
        top += 2
        for r, row in enumerate(rows):
            for col, option in enumerate(row):
                x = 30 + col * text_width / cols
                p.text(x, top, q["labels"][r * cols + col], 10, bold=True, gray=.25)
                for j, line in enumerate(option):
                    p.text(x + 7, top + j * 5, line, 10.5)
            top += max(map(len, row)) * 5
        y += block_height + min(8, spare / len(blocks))


def draw_ruler(p, q):
    points = q["bubbles"]
    left, y = points[0]
    right = points[-1][0]
    instruction = "Center one X anywhere on the line." if continuous(q) else "Center one X on a tick."
    if q.get("ruler_ticks", True):
        instruction += f" The tick spacing is {q['ruler_step']}."
    p.text(left, y - 9, instruction, size=9, gray=.2)
    p.c.setStrokeGray(.68)
    p.c.setLineWidth(.85)
    p.c.line(p.X(left), p.Y(y), p.X(right), p.Y(y))
    intervals = len(points) - 1
    stride = next(s for s in (1, 5, 2, 3, 4, 6, intervals) if intervals % s == 0 and intervals // s <= 10)
    for i, ((x, y), label) in enumerate(zip(points, q["labels"])):
        if not q.get("ruler_ticks", True) and i not in (0, intervals):
            continue
        major = i % stride == 0
        p.c.line(p.X(x), p.Y(y - (1.8 if major else 1)), p.X(x), p.Y(y + (1.8 if major else 1)))
        if major:
            p.text(x, y + 8, label, size=10, align="center", max_w=min(25, 160 * stride / intervals - 2))


def draw_inline(p, q, block, width):
    top = q["top"]
    p.c.setStrokeGray(.72)
    p.c.setLineWidth(.55)
    if top == GRID_TOP:  # Leave the center alignment square solid.
        p.c.line(p.X(15), p.Y(top), p.X(width / 2 - 4), p.Y(top))
        p.c.line(p.X(width / 2 + 4), p.Y(top), p.X(width - 15), p.Y(top))
    else:
        p.c.line(p.X(15), p.Y(top), p.X(width - 15), p.Y(top))
    p.text(15, top + 7, f"{q['number']:02}", 13, bold=True, gray=.25)
    prompt = block["prompt"]
    if q.get("part", 1) > 1:
        prompt = [f"Question {q['number']} continued    /    Part {q['part']} of {len(q['regions'])}"]
    for j, line in enumerate(prompt):
        p.text(30, top + 7 + j * 5, line, 11)
    if q["type"] == "free_text":
        # Keep the frame just inside the existing crop, with room for descenders.
        left, padding = 16, 2
        bottom = q["start"] + q["count"] * LINE_HEIGHT + 3
        p.c.setStrokeGray(.62)
        p.c.setLineWidth(.65)
        p.c.rect(p.X(left), p.Y(bottom), p.X(width - 2 * left), p.X(bottom - q["start"]),
                 stroke=1, fill=0)
        p.c.setStrokeGray(.76)
        p.c.setLineWidth(.5)
        for i in range(1, q["count"] + 1):
            y = p.Y(q["start"] + i * LINE_HEIGHT)
            p.c.line(p.X(left + padding), y, p.X(width - left - padding), y)
        return
    if q["type"] == "numerical":
        draw_ruler(p, q)
        return
    order = q.get("option_order", range(len(q["options"])))
    for (x, y), label, idx in zip(q["bubbles"], q["labels"], order):
        p.bubble(x, y, q["multi"], label)
        for j, line in enumerate(block["choices"][idx]):
            p.text(x + 5.5, y + 1.3 + j * 5, line, 11)


def draw_sheet(c, layout, student, page_no, submit_url=None, include_questions=False):
    W, H = layout["page_mm"]
    title, survey_id = layout["title"], layout["survey_id"]
    p = Page(c, H)
    for mid, (x, y) in layout["markers"].items():
        p.cells(marker_matrix(int(mid)), x, y, MARKER)
    qx, qy, qs = layout["qr_mm"]
    p.cells(qr_matrix(f"BS1|{survey_id}|{student['id']}|{page_no}"), qx, qy, qs)

    tx = MARGIN + MARKER + 6
    room = (W - 96 if submit_url else qx) - tx - 5
    p.text(tx, 17, student["name"], size=16, bold=True, max_w=room)
    p.text(tx, 23.5, f"ID {student['id']}", size=10, max_w=room)
    p.text(tx, 29.5, title, size=10, gray=0.25, max_w=room)
    page_questions = list(on_page(layout["questions"], page_no))
    has_ruler = any(q["type"] == "numerical" for q in page_questions)
    if submit_url:
        draw_submit_qr(p, layout, submit_url)
    if any(q["type"] == "free_text" for q in page_questions):
        p.text(tx, 37, "Write inside the boxes in dark pencil or black pen.", size=8, max_w=room)
        p.text(tx, 42.5, "Submit every numbered page, including continuations.", size=8, max_w=room)
    elif has_ruler:
        p.text(tx, 37, "Use dark pencil or black pen. Mark one X on each ruler.", size=8, max_w=room)
        p.text(tx, 42.5, "Fill bubbles completely for multiple-choice questions.", size=8, max_w=room)
    elif submit_url:
        p.text(tx, 37, "Fill marks completely with dark pencil or black pen.", size=8, max_w=room)
        p.text(tx, 42.5, "Circles: choose one. Squares: choose all that apply.", size=8, max_w=room)
    else:
        p.text(tx, 37, "Fill each bubble completely with dark pencil or black pen. Erase changes fully.",
               size=8, max_w=W - 2 * tx)
        y = 42.5
        p.bubble(tx + 2.5, y - 1, False)
        p.text(tx + 6.5, y, "choose one", size=8)
        p.bubble(tx + 30, y - 1, True)
        p.text(tx + 34, y, "choose all that apply", size=8)
        p.bubble(tx + 71, y - 1, False, filled=True)
        p.text(tx + 75, y, "a correctly filled bubble", size=8)

    c.setFillGray(0)
    for m in layout["align_marks"]:
        if m["page"] == page_no:
            c.rect(p.X(m["x"] - ALIGN / 2), p.Y(m["y"] + ALIGN / 2), ALIGN * mm, ALIGN * mm, stroke=0, fill=1)
    for q in page_questions:
        if "inline_blocks" in layout:
            draw_inline(p, q, layout["inline_blocks"][q["name"]], W)
            continue
        bx, by = q["bubbles"][0]
        p.text(bx - PITCH / 2 - 1.0, by + 1.1, str(q["number"]), size=9, bold=True, align="right")
        for (x, yb), label in zip(q["bubbles"], q["labels"]):
            p.bubble(x, yb, q["multi"], label)

    if include_questions and "inline_blocks" not in layout:
        draw_questions(p, layout)
    p.text(W / 2, H - MARGIN - 4, f"{title}  ·  form {survey_id}  ·  page {page_no} of {layout['n_pages']}",
           size=7, gray=0.35, align="center", max_w=W - 2 * (MARGIN + MARKER + 6))
    p.text(W / 2, H - MARGIN - 0.5, "Do not write on the black squares or the code.",
           size=7, gray=0.35, align="center")
    c.showPage()


def write_sheets(layout, path, include_questions=False, links=None):
    """Only replace the PDF after all pages render successfully."""
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        target = Path(tmp) / path.name
        c = canvas.Canvas(str(target), pagesize=letter if layout["paper"] == "letter" else A4)
        c.setTitle(layout["title"])
        for student in layout["students"]:
            form = dict(layout, questions=printed_questions(layout, student["id"]), n_pages=page_count(layout, student["id"]))
            for page_no in range(1, form["n_pages"] + 1):
                draw_sheet(c, form, student, page_no, links[student["id"]] if links else None,
                           include_questions)
        c.save()
        target.chmod(0o600)
        target.replace(path)


def draw_handout(path, layout, pagesize):
    c = canvas.Canvas(str(path), pagesize=pagesize)
    Wpt, Hpt = pagesize
    left, width = 20 * mm, Wpt - 40 * mm
    title = layout["title"]

    def start_page():
        nonlocal y, page
        page += 1
        y = Hpt - 20 * mm
        if student:
            label = f"{student['name']}   /   ID {student['id']}   /   Form {layout['survey_id']}   /   Page {page}"
            Page(c, Hpt / mm).text(20, 13, label, size=9, bold=True, max_w=width / mm)

    def line(s, font, size, indent=0.0, gap=1.25):
        nonlocal y
        for part in simpleSplit(s, font, size, width - indent) or [""]:
            if y < 18 * mm:
                c.showPage()
                start_page()
            c.setFont(font, size)
            c.drawString(left + indent, y, part)
            y -= size * gap

    for student in (layout["students"] if "forms" in layout else [None]):
        page, y = 0, 0
        start_page()
        line(title, FONT_B, 15, gap=1.6)
        questions = printed_questions(layout, student["id"]) if student else layout["questions"]
        for q in questions:
            y -= 5
            hint = "  (choose all that apply)" if q["multi"] else ""
            line(f"{q['number']}.  {q['text']}{hint}", FONT_B, 10.5)
            if q["type"] == "free_text":
                line(f"Write on the answer sheet ({q['lines']} lines).", FONT, 10.5, indent=7 * mm)
                continue
            if q["type"] == "numerical":
                where = "anywhere on the line" if continuous(q) else "on a tick"
                line(f"Mark one X {where} from {q['labels'][0]} to {q['labels'][-1]}.", FONT, 10.5, indent=7 * mm)
                continue
            for label, opt in zip(q["labels"], q["options"]):
                line(f"{label})  {opt}", FONT, 10.5, indent=7 * mm)
        c.showPage()
    c.save()


# ---------------------------------------------------------------- build
def build(survey, students, out, title, paper="letter", handout=True, include_questions=False, randomization=None,
          inline_bubbles=None, legacy_rulers=False):
    """Write sheets.pdf, layout.json (and questions.pdf) into `out`. Returns a summary dict."""
    questions, skipped, _ = load_questions(survey, legacy_rulers)
    rulers = {q["name"]: q["ruler_step"] for q in questions if q["type"] == "numerical"}
    writing = {q["name"]: q["lines"] for q in questions if q["type"] == "free_text"}
    if (rulers or writing) and inline_bubbles is False:
        die("rulers and written answers need inline placement. Omit the grid flag.")
    if inline_bubbles is None:
        inline_bubbles = bool(rulers or writing)
    pagesize = letter if paper == "letter" else A4
    page_w, page_h = round(pagesize[0] / mm, 2), round(pagesize[1] / mm, 2)
    forms = assign(questions, students, randomization) if randomization else None
    if inline_bubbles:
        layout = inline_layout(questions, page_w, page_h, forms)
        if forms:
            layout["randomization"] = randomization
    elif forms:
        # Use the same grid and page count for every selection, even with mixed option counts.
        widest = max(len(entry["option_order"]) for form in forms.values() for entry in form)
        slots = [{"number": i + 1, "options": range(widest)}
                 for i in range(randomization["sample"] or len(questions))]
        layout = build_layout(slots, page_w, page_h)
        for slot in slots:
            del slot["options"]
        layout.update(forms=forms, slots=slots, randomization=randomization)
    if inline_bubbles or forms:
        fingerprint = json.dumps([paper, questions, layout], sort_keys=True)
        survey_id = hashlib.sha256(fingerprint.encode()).hexdigest()[:12]
    else:
        layout = build_layout(questions, page_w, page_h)
        fingerprint = json.dumps([[q["name"], q["type"], q["options"]] for q in questions], sort_keys=True)
        survey_id = hashlib.sha1((fingerprint + paper).encode()).hexdigest()[:8]

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    version = 5 if rulers and not legacy_rulers else 4 if inline_bubbles else 3 if randomization else 2
    layout.update(version=6 if writing else version, survey_id=survey_id, title=title, paper=paper,
                  questions=questions, students=students)
    write_sheets(layout, out / "sheets.pdf", include_questions)
    (out / "layout.json").write_text(json.dumps(layout, indent=1, ensure_ascii=False), encoding="utf-8")
    files = {"sheets": str(out / "sheets.pdf"), "layout": str(out / "layout.json")}
    if handout:
        draw_handout(out / "questions.pdf", layout, pagesize)
        files["handout"] = str(out / "questions.pdf")
    return {"form_id": survey_id, "students": len(students), "questions": len(layout.get("slots", questions)),
            "pool_size": len(questions), "randomization": randomization, "ruler_steps": rulers,
            "ruler_modes": {q["name"]: q.get("ruler_mode", "legacy") for q in questions if q["type"] == "numerical"},
            "questions_on_sheet": include_questions or inline_bubbles, "inline_bubbles": inline_bubbles,
            "writing_lines": writing, "student_pages": layout.get("student_pages"),
            "pages_per_student": layout["n_pages"], "sheets_to_print": sum(page_count(layout, s["id"]) for s in students),
            "skipped_questions": skipped, "files": files}
