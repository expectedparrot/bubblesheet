"""Sheet layout and PDF generation."""
import hashlib
import json
import string
import tempfile
from pathlib import Path

from . import digits, diagrams, fields, grids, plots, sections, series
from .branding import draw_brand, draw_draft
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
MULTI_TYPES = {"checkbox", "top_k", "checkbox_with_other"}
CHOICES = (MULTI_TYPES - fields.OTHER) | {"multiple_choice", "yes_no", "likert_five", "linear_scale", "dropdown"}
SUPPORTED = series.TYPES | fields.TYPES | CHOICES | grids.TYPES | {"numerical", "free_text", "diagram"}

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


def question_warnings(questions):
    unusual = [f"{q['name']} ({q['type']})" for q in questions
               if q["type"] not in {"multiple_choice", "checkbox"} or q.get("work_lines")]
    return (["Non-default paper question formats: " + ", ".join(unusual) +
             ". Review their printed instructions and grading requirements with the instructor."] if unusual else [])


# ---------------------------------------------------------------- inputs
def load_questions(data, legacy_rulers=False):
    raw = data["questions"] if isinstance(data, dict) else data
    raw, scopes = sections.resolve(raw)
    unsupported = [f"{q.get('question_name', '?')} ({q['question_type']})" for q in raw
                   if q.get("question_type", "multiple_choice") not in SUPPORTED]
    if unsupported:
        die("Unsupported questions: " + ", ".join(unsupported))
    paper = data.get("bubblesheet_options", {}) if isinstance(data, dict) else {}
    if not isinstance(paper, dict) or set(paper) - {q.get("question_name") for q in raw}:
        die("paper options must map existing question names to settings")
    writing = data.get("bubblesheet_lines", {}) if isinstance(data, dict) else {}
    if not isinstance(writing, dict) or set(writing) - {q["question_name"] for q in raw if q.get("question_type") in {"free_text", "list"}}:
        die("line counts must map free_text or list question names to positive integers")
    overrides = data.get("bubblesheet_rulers", {}) if isinstance(data, dict) else {}
    if not isinstance(overrides, dict):
        die("ruler settings must map question names to settings")
    unknown = set(overrides) - {q["question_name"] for q in raw if q.get("question_type") in series.TYPES | {"numerical"}}
    if unknown:
        die("ruler settings refer to unknown or non-numerical questions: " + ", ".join(sorted(unknown)))
    templates = data.get("bubblesheet_diagrams", {}) if isinstance(data, dict) else {}
    names = {q["question_name"] for q in raw if q.get("question_type") == "diagram"}
    if not isinstance(templates, dict) or set(templates) - names:
        die("diagram settings must map diagram question names to settings")
    questions, skipped = [], []
    for q in raw:
        name = q["question_name"]
        settings = paper.get(name, {})
        if not isinstance(settings, dict):
            die(f"{name}: paper options must be an object")
        fmt = settings.get("format")
        formats = {"matching": "matrix", "digits": "numerical", "point": "diagram", "line": "diagram"}
        if fmt is not None and (not isinstance(fmt, str) or formats.get(fmt) != q.get("question_type", "multiple_choice")):
            die(f"{name}: incompatible paper format {fmt}")
        allowed = {"digits", "decimals", "signed"} if fmt == "digits" else set()
        if fmt in ("point", "line"):
            allowed = {"x", "y"}
        if set(settings) - {"format", "work_lines"} - allowed:
            die(f"{name}: unknown paper options")
        if fmt in ("point", "line"):
            if name in templates:
                die(f"{name}: use paper options alone for measured graphs")
            try:
                spec = plots.setup(settings)
            except ValueError as exc:
                die(f"{name}: {exc}")
            questions.append(dict(number=len(questions)+1, name=name, text=q.get("question_text", ""),
                                  type="plot", options=[], labels=[], multi=False, **spec))
            continue
        if fmt == "digits":
            if name in overrides:
                die(f"{name}: choose digits or a ruler")
            try:
                spec = digits.setup(q, settings)
            except ValueError as exc:
                die(f"{name}: {exc}")
            questions.append(dict(number=len(questions)+1, name=name, text=q.get("question_text", ""),
                                  type="digits", options=[], labels=[], multi=False, **spec))
            continue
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
        kind = q.get("question_type", "multiple_choice")
        if kind == "diagram":
            name = q["question_name"]
            questions.append(dict(number=len(questions)+1, name=name, type=kind, multi=False,
                                  options=[], labels=[], **diagrams.setup(q, templates.get(name, {}))))
            continue
        if kind in series.TYPES:
            name = q["question_name"]
            try:
                spec = series.setup(q, overrides.get(name, {}))
            except ValueError as exc:
                die(f"{name}: {exc}")
            questions.append(dict(number=len(questions)+1, name=name, text=q.get("question_text", ""),
                                  type=kind, multi=False, options=[], labels=[], **spec))
            continue
        if kind in fields.STRUCTURED:
            name = q["question_name"]
            try:
                spec = fields.setup(q, writing.get(name, q.get("lines")))
            except (TypeError, ValueError) as exc:
                die(f"{name}: {exc}")
            questions.append(dict(number=len(questions)+1, name=name, text=q.get("question_text", ""),
                                  type=kind, multi=False, options=[], labels=[], **spec))
            continue
        defaults = {"yes_no": ["No", "Yes"], "likert_five": [
            "Strongly disagree", "Disagree", "Neutral", "Agree", "Strongly agree"]}
        opts = q.get("question_options", defaults.get(kind))
        if kind in fields.OTHER and isinstance(opts, list):
            other = q.get("other_option_text", "Other")
            if not isinstance(other, str) or not other.strip():
                die(f"{q['question_name']} needs a nonempty other_option_text")
            opts = [o for o in opts if o != other] + [other]
        if not isinstance(opts, list) or len(opts) < 2:
            die(f"{q['question_name']} ({kind}) needs at least two options")
        if len(set(map(str, opts))) != len(opts):
            die(f"{q['question_name']} needs distinct options")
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
        item = questions[-1]
        if kind in fields.OTHER:
            item["fields"] = [other]
        if kind == "checkbox_with_other":
            lo, hi = item["min_selections"], item["max_selections"]
            lo, hi = 0 if lo is None else lo, len(opts) if hi is None else hi
            if type(lo) is not int or type(hi) is not int or not 0 <= lo <= hi <= len(opts):
                die(f"{item['name']} needs valid selection limits")
        if kind in {"linear_scale", "matrix"} and q.get("option_labels"):
            item["option_labels"] = {str(k): str(v) for k, v in q["option_labels"].items()}
        if kind in grids.TYPES:
            try:
                grids.setup(item, q)
                if fmt == "matching":
                    if len(item["items"]) > item["columns"]:
                        die(f"{name}: matching needs at least one distinct option per row")
                    item["matching"] = True
            except ValueError as exc:
                die(f"{item['name']}: {exc}")
        if kind == "top_k":
            k = q.get("min_selections", q.get("k", q.get("max_selections")))
            if type(k) is not int or not 1 <= k <= len(opts) or q.get("max_selections", k) != k:
                die(f"{item['name']} needs equal minimum and maximum selections between 1 and {len(opts)}")
            item.update(min_selections=k, max_selections=k)
    if not questions:
        die("no supported questions found in the survey")
    names = [q["name"] for q in questions]
    if len(set(names)) != len(names):
        die("question_name values must be unique")
    for item in questions:
        options = paper.get(item["name"], {})
        if "work_lines" in options:
            count = options["work_lines"]
            if type(count) is not int or count < 1 or item["type"] in fields.CAPTURE:
                die(f"{item['name']}: work_lines needs a positive integer and an objective question without write-ins")
            item["work_lines"] = count
    sections.attach(questions, scopes)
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


def choice_text(q):
    labels = q.get("option_labels", {})
    return [f"{v} - {labels[str(v)]}" if str(v) in labels else str(v) for v in q["options"]]


def hint(q):
    if q["type"] == "plot":
        return " " + plots.hint(q)
    if q["type"] == "digits":
        return " " + digits.hint(q)
    if q["type"] in series.TYPES:
        return " " + series.hint(q)
    if q["type"] in grids.TYPES:
        return " " + grids.hint(q)
    if q["type"] == "list":
        return f" Write one item per box. Minimum: {q['minimum']}." if q["minimum"] else " Write one item per box."
    if q["type"] in fields.OTHER:
        limits = ""
        if q["multi"]:
            limits = f" Choose {q.get('min_selections') or 0} to {q.get('max_selections') or len(q['options'])}."
        return limits + " If you choose the last option, fill in the box."
    if q["type"] == "top_k":
        return f" (choose exactly {q['min_selections']})"
    return " (choose all that apply)" if q["multi"] else ""


def part_text(q):
    if q.get("part_count", 1) > 1:
        i = q["part_number"]
        label = string.ascii_lowercase[i-1] if i <= 26 else str(i)
        return f"({label}) {q['text']}"
    return q["text"]


def inline_block(q, width):
    """Measure once. Keep wrapped lines for identical reprints with upload codes."""
    def wrap(text, space):
        lines = simpleSplit(str(text), FONT, 11, space * mm) or [""]
        if any(pdfmetrics.stringWidth(line, FONT, 11) > space * mm for line in lines):
            die(f"{q['name']} has text too wide for inline bubbles. Shorten it or use --no-questions.")
        return lines

    prompt = wrap(part_text(q) + hint(q), width)
    if q.get("peer_prompt"):
        prompt.insert(0, "")  # Reserve the first line for the teammate's name.
    if q["type"] == "digits":
        return dict(prompt=prompt, height=104 + 5*len(prompt))
    if q["type"] in {"diagram", "plot"}:
        return dict(prompt=prompt, height=11 + 5*len(prompt) + q["height_mm"])
    if q["type"] == "free_text":
        return dict(prompt=prompt)
    if q["type"] == "numerical":
        return dict(prompt=prompt, height=34 + 5 * len(prompt))
    if q["type"] in {"linear_scale", "likert_five"}:
        pitch = width / len(q["options"])
        labels = [simpleSplit(v, FONT, 9, (pitch-1)*mm) for v in choice_text(q)]
        if pitch >= PITCH and all(lines and all(pdfmetrics.stringWidth(s, FONT, 9) <= (pitch-1)*mm
                                               for s in lines) for lines in labels):
            return dict(prompt=prompt, scale_labels=labels, pitch=pitch,
                        height=16 + 5*len(prompt) + 4*max(map(len, labels)))
    if q["type"] in series.TYPES:
        if any(len(wrap(k, width)) > 1 for k in q["series"]):
            die(f"{q['name']} needs shorter ruler labels")
        pitch = 18 if len(q["series"]) > 8 else 22
        return dict(prompt=prompt, row_pitch=pitch, height=10 + 5*len(prompt) + pitch*len(q["series"]))
    if q["type"] in grids.TYPES:
        n = q["columns"]
        pitch = min(26, (width - 48) / n)
        row_lines = [wrap(v, width - pitch * n - 3) for v in grids.rows(q)]
        headers = choice_text(q) if q["type"] == "matrix" else list(map(str, range(1, n + 1)))
        header_lines = [wrap(v, pitch - 1) for v in headers]
        header_h = 5 * max(map(len, header_lines))
        row_h = max(9, 5 * max(map(len, row_lines)) + 3)
        return dict(prompt=prompt, row_lines=row_lines, headers=header_lines, pitch=pitch,
                    header_h=header_h, row_h=row_h,
                    height=12 + 5 * len(prompt) + header_h + row_h * len(row_lines))
    if q["type"] in fields.STRUCTURED:
        space = 12 if q["type"] == "list" else min(width*.40, 68)
        labels = [wrap(v, space - 2) for v in fields.labels(q)]
        heights = [max(14, 5 * len(lines) + 3) for lines in labels]
        return dict(prompt=prompt, field_labels=labels, field_heights=heights, space=space,
                    height=10 + 5 * len(prompt) + sum(heights))
    # Two columns only for single-line choices, so shuffling never changes block height.
    cols = 2 if all("\n" not in str(o) and pdfmetrics.stringWidth(str(o), FONT, 11) <= (width / 2 - 12) * mm
                    for o in choice_text(q)) else 1
    choices = [wrap(o, width / cols - 12) for o in choice_text(q)]
    rows = (len(choices) + cols - 1) // cols
    height = 10 + 5 * len(prompt) + 9 * rows + sum(5 * (len(lines) - 1) for lines in choices)
    if q["type"] in fields.OTHER:
        height += 16
    return dict(prompt=prompt, choices=choices, cols=cols, height=height)


LINE_HEIGHT = 9  # mm


def writing_regions(page, top, bottom, prompt, count, keep_first=False):
    """Keep short responses together. Split longer ones across numbered continuations."""
    regions = []
    while count:
        header = 6 + 5 * (1 if regions else len(prompt))
        capacity = int((bottom - top - header - 5) // LINE_HEIGHT)
        full = int((bottom - GRID_TOP - header - 5) // LINE_HEIGHT)
        if full < 1:
            die("written prompt leaves no space for an answer. Shorten the prompt.")
        if capacity < 1 or (capacity < count <= full and not (keep_first and not regions)):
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
    if forms and not individual and any("section" in q or "work_lines" in q or q["type"] not in CHOICES | {"numerical"} for q in questions):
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
    bottom = page_h - MARGIN - MARKER - 4.0
    previous_section = None
    for number, entries in enumerate(zip(*assignments), 1):
        names = [e["question_name"] if forms else e["name"] for e in entries]
        for name in names:
            if name not in blocks:
                blocks[name] = inline_block(pool[name], width)
        current = pool[names[0]]
        context = []
        if "work_lines" in current:
            # Keep a short solution on the same page when both parts fit together.
            full_height = blocks[names[0]]["height"] + 16 + LINE_HEIGHT*current["work_lines"]
            if top + full_height > bottom and full_height <= bottom-GRID_TOP:
                page, top = page+1, GRID_TOP
                previous_section = None
        if "section" in current:
            block = blocks[names[0]]
            required = block.get("height", 11 + 5*len(block["prompt"]) + LINE_HEIGHT*current.get("lines", 1))
            if previous_section != current["section"] or top + required > bottom:
                for text in current["instructions"].values():
                    context.extend(simpleSplit(text, FONT, 10, (width-4)*mm))
                if any(pdfmetrics.stringWidth(line, FONT, 10) > (width-4)*mm for line in context):
                    die(f"{current['name']}: instruction text is too wide")
                extra = 7 + 4.5*len(context)
                minimum = required if "height" in block else 11 + 5*len(block["prompt"]) + LINE_HEIGHT
                if minimum + extra > bottom - GRID_TOP:
                    die(f"{current['name']}: shorten the shared prompt or question to fit a page")
                if top > GRID_TOP and top + extra + required > bottom:
                    page, top = page + 1, GRID_TOP
                top += extra
        previous_section = current.get("section")
        if current["type"] == "free_text":
            name = names[0]
            regions = writing_regions(page, top, bottom, blocks[name]["prompt"], pool[name]["lines"],
                                      keep_first=bool(context))
            if context:
                regions[0]["context_lines"] = context
            slot = dict(number=number, page=regions[0]["page"], regions=regions)
            slots.append(slot)
            if not forms:
                entries[0].update(slot)
            entries[0]["bubbles"] = []
            page, top = regions[-1]["page"], regions[-1]["bottom"]
            continue
        height = max(blocks[name]["height"] for name in names)
        if height > bottom - GRID_TOP:
            die(f"question {number} ({names[0]}) cannot fit on one page. Shorten it or split the question.")
        if top + height > bottom:
            page, top = page + 1, GRID_TOP
        slot = dict(number=number, page=page, top=top, bottom=top + height)
        if context:
            slot["context_lines"] = context
        slots.append(slot)
        for e, name in zip(entries, names):
            block = blocks[name]
            if not forms:
                e.update(slot)
            y = top + 10 + 5 * len(block["prompt"])
            if pool[name]["type"] == "digits":
                e["bubbles"] = digits.positions(pool[name], y+15, width)
                continue
            if "scale_labels" in block:
                e["bubbles"] = [[30+(i+.5)*block["pitch"], y] for i in range(len(block["scale_labels"]))]
                continue
            if pool[name]["type"] in {"diagram", "plot"}:
                e["boxes"] = [dict(left=17, right=page_w-17, start=y-4, bottom=y-4+pool[name]["height_mm"])]
                e["bubbles"] = []
                continue
            if pool[name]["type"] in series.TYPES:
                n = len(pool[name]["scale"]["options"])
                e["bubbles"] = [[30 + 160 * j / (n-1), y + 8 + i * block["row_pitch"]]
                                for i in range(len(pool[name]["series"])) for j in range(n)]
                continue
            if pool[name]["type"] in fields.TYPES:
                box_y = y - 4 if pool[name]["type"] in fields.STRUCTURED else top + block["height"] - 17
                e["boxes"] = []
                for h in block.get("field_heights", [14]):
                    e["boxes"].append(dict(left=30 + block.get("space", 0), right=30 + width,
                                           start=box_y, bottom=box_y + h - 3))
                    box_y += h
                if pool[name]["type"] in fields.STRUCTURED:
                    e["bubbles"] = []
                    continue
            if pool[name]["type"] in grids.TYPES:
                n = pool[name]["columns"]
                e["bubbles"] = [[30 + width - (n - col - .5) * block["pitch"],
                                 y + block["header_h"] + (row + .5) * block["row_h"]]
                                for row in range(len(block["row_lines"])) for col in range(n)]
                continue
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
        if "work_lines" in current:
            work = writing_regions(page, top, bottom, ["Show your work"], current["work_lines"])
            slot["work_regions"] = work
            if not forms:
                current["work_regions"] = work
            page, top = work[-1]["page"], work[-1]["bottom"]
    marks = alignment_marks(page_w, bottom, page)
    layout = dict(page_geometry(page_w, page_h), inline_blocks=blocks, align_marks=marks, n_pages=page)
    if forms:
        layout.update(forms=forms, slots=slots)
    return layout


def alignment_marks(page_w, bottom, pages):
    # Sample both axes of page curvature, even on a sparse last page.
    anchors = [(x, GRID_TOP + 12 + i * (bottom - GRID_TOP - 24) / 4)
               for i in range(5) for x in (11.5, page_w - 11.5)]
    anchors.extend([(page_w / 2, GRID_TOP), (page_w / 2, bottom + 3)])
    return [dict(page=p, x=x, y=y) for p in range(1, pages + 1) for x, y in anchors]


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
    x, y, size = 28, 9, 30
    p.cells(qr_matrix(url), x, y, size)
    p.text(x + size / 2, 44, "Scan to complete", size=9, bold=True, align="center")
    p.c.linkURL(url, (p.X(x-2), p.Y(45), p.X(x+size+2), p.Y(y-2)), relative=0)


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
        prompt = q["text"] + hint(q)
        lines = wrap(prompt, 11, text_width)
        cols = min(4, len(q["options"]))
        while cols > 1 and any(pdfmetrics.stringWidth(str(o), FONT, 10.5) > (text_width / cols - 9) * mm
                               for o in choice_text(q)):
            cols //= 2
        options = [wrap(o, 10.5, text_width / cols - 9) for o in choice_text(q)]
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


def draw_ruler(p, q, title=None, compact=False):
    points = q["bubbles"]
    left, y = points[0]
    right = points[-1][0]
    instruction = "Center one X anywhere on the line." if continuous(q) else "Center one X on a tick."
    if q.get("ruler_ticks", True):
        instruction += f" The tick spacing is {q['ruler_step']}."
    p.text(left, y - (6 if compact else 8), title or instruction, size=10 if title else 9, bold=bool(title), gray=.2)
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
            p.text(x, y + 8, label, size=9 if compact else 10, align="center", max_w=min(25, 160 * stride / intervals - 2))


def draw_inline(p, q, block, width):
    top = q["top"]
    if q.get("context_lines"):
        lines = q["context_lines"]
        start = top - 4.5*len(lines) - 4
        p.c.setFillGray(.94)
        p.c.rect(p.X(15), p.Y(top-1), p.X(width-30), p.X(top-1-start), fill=1, stroke=0)
        for i, line in enumerate(lines):
            p.text(29, start + 4.5*(i+1), line, size=10)
    p.c.setStrokeGray(.72)
    p.c.setLineWidth(.55)
    if top == GRID_TOP:  # Leave the center alignment square solid.
        p.c.line(p.X(15), p.Y(top), p.X(width / 2 - 4), p.Y(top))
        p.c.line(p.X(width / 2 + 4), p.Y(top), p.X(width - 15), p.Y(top))
    else:
        p.c.line(p.X(15), p.Y(top), p.X(width - 15), p.Y(top))
    if not q.get("work"):
        p.text(15, top + 7, f"{q['number']:02}", 13, bold=True, gray=.25)
    prompt = [f"Show your work for question {q['number']}."] if q.get("work") else block["prompt"]
    if q.get("part", 1) > 1:
        prompt = [f"Question {q['number']} continued    /    Part {q['part']} of {len(q['regions'])}"]
    if "peer_id" in q:
        if pdfmetrics.stringWidth(q["text"], FONT_B, 6) > (width - 46) * mm:
            die("Shorten the names on the group sheet to fit the peer feedback rows.")
        p.text(30, top + 7, q["text"], 12, bold=True, max_w=width-46)
        if q.get("peer_prompt"):
            for j, line in enumerate(prompt[1:], 1):
                p.text(30, top + 7 + j * 5, line, 11)
    else:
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
    if q["type"] == "digits":
        digits.draw(p, q)
        return
    if "scale_labels" in block:
        for (x, y), label, lines in zip(q["bubbles"], q["labels"], block["scale_labels"]):
            p.bubble(x, y, False, label)
            for i, line in enumerate(lines):
                p.text(x, y+7+i*4, line, size=9, align="center")
        return
    if q["type"] in series.TYPES:
        for i, title in enumerate(q["series"]):
            draw_ruler(p, series.ruler(q, i), title, block["row_pitch"] < 22)
        return
    if q["type"] == "plot":
        plots.draw(p, q)
        return
    if q["type"] == "diagram":
        diagrams.draw(p, q)
        return
    if "boxes" in q:
        for i, box in enumerate(q["boxes"]):
            if "field_labels" in block:
                for j, line in enumerate(block["field_labels"][i]):
                    p.text(30, box["start"] + 5 + 5*j, line, 10)
            p.c.rect(p.X(box["left"]), p.Y(box["bottom"]), p.X(box["right"] - box["left"]),
                     p.X(box["bottom"] - box["start"]), stroke=1, fill=0)
        if q["type"] in fields.STRUCTURED:
            return
    if q["type"] == "numerical":
        draw_ruler(p, q)
        return
    if q["type"] in grids.TYPES:
        n = q["columns"]
        for (x, y), lines in zip(q["bubbles"], block["headers"]):
            for i, line in enumerate(lines):
                p.text(x, y - block["row_h"]/2 - 2 - (len(lines)-1-i) * 5, line, 10, bold=True, align="center")
        order = q.get("option_order") if q["type"] == "rank" else None
        for row, idx in enumerate(order or range(len(block["row_lines"]))):
            y = q["bubbles"][row * n][1]
            lines = block["row_lines"][idx]
            for i, line in enumerate(lines):
                p.text(30, y + 1.3 + (i - (len(lines)-1)/2)*5, line, 11)
            for x, cy in q["bubbles"][row*n:(row+1)*n]:
                p.bubble(x, cy, False)
        return
    order = q.get("option_order", range(len(q["options"])))
    for (x, y), label, idx in zip(q["bubbles"], q["labels"], order):
        p.bubble(x, y, q["multi"], label)
        for j, line in enumerate(block["choices"][idx]):
            p.text(x + 5.5, y + 1.3 + j * 5, line, 11)


def draw_submission_instructions(p, layout, page_questions, submit_url, x, width):
    """Fit the student workflow in the existing header without moving response areas."""
    count = layout["n_pages"]
    marking = "Dark pencil or pen. Circles: one; squares: multiple."
    if any(q["type"] == "plot" for q in page_questions):
        marking = "Dark pencil or pen. Keep graphs clear of notes."
    elif any(q["type"] == "digits" for q in page_questions):
        marking = "Fill digit bubbles fully; small boxes are for planning."
    elif any(q["type"] in fields.CAPTURE for q in page_questions):
        marking = "Write inside the boxes in dark pencil or black pen."
    elif any(q["type"] in series.TYPES | {"numerical"} for q in page_questions):
        marking = "Dark pencil or pen. Mark one X on each ruler."
    opening = ('Scan "Scan to complete" for your EP upload form.' if submit_url else
               "DRAFT - NOT READY TO PRINT: submission link pending.")
    if submit_url and layout.get("grouping"):
        opening = 'One person scans "Scan to complete" for the group.'
    upload = ("Upload this page in the page_1 field." if count == 1 else
              "Upload page 1 to page_1, page 2 to page_2, etc.")
    finish = f"Attach all {count} answer " + ("page" if count == 1 else "pages") + ", then submit once."
    if layout.get("post_upload_questions"):
        finish = "After uploading, answer the follow-ups and submit once."
    lines = [marking, opening, "One photo per page. Include all four corners and both codes.", upload,
             f"If asked for the answer-page count, enter {count}.", finish]
    if "peer_feedback" in layout:
        marking = ("Rate each teammate. Fill one circle per row." if page_questions[0].get("peer_prompt")
                   else "Rate each teammate's contribution. Fill one circle per row.")
        lines = [marking,
                 "Work privately. Your instructor can identify your ratings.",
                 'Scan "Scan to complete" for the class upload.' if submit_url else opening,
                 "Upload your own feedback only. Include all corners and codes.",
                 upload, "Submit once after attaching your photo." if count == 1 else
                 f"Attach all {count} feedback pages, then submit once."]
    if layout.get("collection_mode") == "local" and not submit_url:
        lines = [marking, "Return all numbered answer pages to your instructor.",
                 "Keep all four corner squares and the identifier clear.",
                 "The identifier is for grading. Do not scan it yourself.",
                 "The instructor will scan both sides if both have answers.",
                 "Skip spacer pages and question-only handouts."]
    for i, line in enumerate(lines):
        p.text(x, 28 + i * 3.2, line, size=8, max_w=width)


def draw_group(p, group, heading, x, width):
    """Fit up to three rows of complete names in the existing header."""
    label = f"{group['name']}  /  {group['id']}  /  {heading}"
    if pdfmetrics.stringWidth(label, FONT_B, 6) > width * mm:
        die("Shorten the group label or exam title to fit the header.")
    p.text(x, 11.5, label, size=11, bold=True, max_w=width)
    names = [m["name"] for m in group["members"]]
    for size in (10, 9, 8, 7):
        lines = []
        for name in names:
            joined = f"{lines[-1]}   /   {name}" if lines else ""
            if lines and pdfmetrics.stringWidth(joined, FONT, size) <= width * mm:
                lines[-1] = joined
            else:
                lines.append(name)
        if len(lines) <= 3 and all(pdfmetrics.stringWidth(line, FONT, size) <= width * mm for line in lines):
            for i, line in enumerate(lines):
                p.text(x, 16 + i * 4, line, size=size)
            return
    die(f"Names in {group['name']} do not fit the header. Shorten names or use smaller groups.")


def draw_identifiers(p, layout, sid, page_no):
    for mid, (x, y) in layout["markers"].items():
        p.cells(marker_matrix(int(mid)), x, y, MARKER)
    p.cells(qr_matrix(f"BS1|{layout['survey_id']}|{sid}|{page_no}"), *layout["qr_mm"])
    p.c.setFillGray(0)
    for m in layout["align_marks"]:
        if m["page"] == page_no:
            p.c.rect(p.X(m["x"] - ALIGN / 2), p.Y(m["y"] + ALIGN / 2), ALIGN * mm, ALIGN * mm, stroke=0, fill=1)


def draw_sheet(c, layout, student, page_no, submit_url=None, include_questions=False, draft=True):
    W, H = layout["page_mm"]
    title = layout["title"]
    survey_id = layout["survey_id"]
    p = Page(c, H)
    if draft:
        draw_draft(c, W, H)
    draw_identifiers(p, layout, student["id"], page_no)
    qx, qy, qs = layout["qr_mm"]
    p.text(qx + qs / 2, 39, "Exam / page ID", size=8, gray=0.3, align="center")
    p.text(qx + qs / 2, 43, "Do not scan", size=8, bold=True, align="center")

    tx = 65 if submit_url else MARGIN + MARKER + 6
    room = qx - tx - 5
    if "members" in student:
        # Reserve submission QR space even in drafts so names fit at deployment.
        draw_group(p, student, title, tx, qx - 65 - 5 if draft else room)
    else:
        reviewer = "peer_feedback" in layout
        heading = f"Reviewer: {student['name']}" if reviewer else student["name"]
        identifier = f"ID {student['id']}" + (f"   /   Group {student['group_id']}" if reviewer else "")
        p.text(tx, 14, heading, size=16, bold=True, max_w=room)
        p.text(tx, 19, identifier, size=10, max_w=room)
        p.text(tx, 24, title, size=10, gray=0.25, max_w=room)
    page_questions = list(on_page(layout["questions"], page_no))
    if submit_url:
        draw_submit_qr(p, layout, submit_url)
    draw_submission_instructions(p, layout, page_questions, submit_url, tx, room)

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
    draw_brand(c, 28, 18)
    p.text(W - 28, H - 18, f"{title}  ·  form {survey_id}  ·  page {page_no} of {layout['n_pages']}",
           size=7, gray=0.35, align="right", max_w=W - 56 - 43)
    skip = "Skip covers, spacers and question-only handouts." if layout.get("cover_instructions") else (
        "Skip spacers and question-only handouts.")
    footer_lines = [
        "Photos: flat, good light, no glare. For double-sided answers, photograph each side separately.",
        skip + " Exam / page ID is for grading. Keep your link private.",
        "Print at 100% actual size. " + ("Duplex: flip on long edge; keep spacer pages." if layout.get("duplex")
                                      else "Print single-sided.") + " Hand in papers as directed.",
    ]
    if "peer_feedback" in layout:
        footer_lines[1] = "Everyone uses the same link. The page ID identifies your sheet. Keep your answers private."
    for i, line in enumerate(footer_lines):
        p.text(W / 2, H - 14.5 + i * 3.5, line, size=7.5, align="center", max_w=W - 56)
    c.showPage()


def draw_cover(c, layout, draft):
    """Print only the supplied directions, outside the numbered answer pages."""
    text = layout.get("cover_instructions")
    if not text:
        return
    width, height = layout["page_mm"]
    available = (width - 52) * mm
    lines = []
    for i, paragraph in enumerate(text.splitlines()):
        if i == 1:
            lines.append(("", 13, 5, False))
        font, size, leading = (FONT_B, 19, 9) if i == 0 else (FONT, 13, 6.5)
        for line in simpleSplit(paragraph, font, size, available) or [""]:
            if pdfmetrics.stringWidth(line, font, size) > available:
                die("A word on the cover is too wide. Shorten it or add spaces.")
            lines.append((line, size, leading, i == 0))
    block = sum(line[2] for line in lines)
    if block > height - 50:
        die("Cover instructions must fit on one page. Shorten the text.")
    if draft:
        draw_draft(c, width, height)
    page = Page(c, height)
    y = (height - block) * 0.43
    for line, size, leading, heading in lines:
        y += leading
        page.text(width / 2, y, line, size=size, bold=heading, align="center")
    c.showPage()
    if layout.get("duplex"):
        # Keep the first question off the reverse of the cover.
        if draft:
            draw_draft(c, width, height)
        c.showPage()


def draw_spacer(c, height, width, draft=False):
    if draft:
        draw_draft(c, width, height)
    Page(c, height).text(20, 25, "Intentionally blank - duplex spacer. Do not upload.", size=10, gray=0.5)
    draw_brand(c, 20, 10)
    c.showPage()


def print_counts(layout, duplex=False):
    counts = [page_count(layout, s["id"]) for s in layout["students"]]
    covers = len(counts) if layout.get("cover_instructions") else 0
    spacers = covers + sum(n % 2 for n in counts) if duplex else 0
    pages = sum(counts) + covers + spacers
    return {"answer_pages": sum(counts), "cover_pages": covers, "spacer_pages": spacers, "pdf_pages": pages,
            "sheets_to_print": pages // 2 if duplex else pages, "duplex": duplex}


def write_sheets(layout, path, include_questions=False, links=None, duplex=None):
    """Only replace the PDF after all pages render successfully."""
    duplex = layout.get("duplex", False) if duplex is None else duplex
    draft = not links and layout.get("collection_mode") != "local"
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        target = Path(tmp) / path.name
        c = canvas.Canvas(str(target), pagesize=letter if layout["paper"] == "letter" else A4)
        c.setTitle(layout["title"])
        for student in layout["students"]:
            form = dict(layout, questions=printed_questions(layout, student["id"]),
                        n_pages=page_count(layout, student["id"]), duplex=duplex)
            draw_cover(c, form, draft)
            for page_no in range(1, form["n_pages"] + 1):
                draw_sheet(c, form, student, page_no, links[student["id"]] if links else None,
                           include_questions, draft=draft)
            if duplex and form["n_pages"] % 2:
                draw_spacer(c, layout["page_mm"][1], layout["page_mm"][0], draft=draft)
        c.save()
        target.chmod(0o600)
        target.replace(path)


def draw_handout(path, layout, pagesize, draft=True):
    c = canvas.Canvas(str(path), pagesize=pagesize)
    Wpt, Hpt = pagesize
    left, width = 20 * mm, Wpt - 40 * mm
    title = layout["title"]

    def start_page():
        nonlocal y, page
        page += 1
        y = Hpt - 20 * mm
        if draft:
            draw_draft(c, Wpt / mm, Hpt / mm)
        if student and "members" in student:
            draw_group(Page(c, Hpt / mm), student, f"Form {layout['survey_id']}   /   Page {page}", 20, width / mm)
            y = Hpt - 33 * mm
        elif student:
            label = f"{student['name']}   /   ID {student['id']}   /   Form {layout['survey_id']}   /   Page {page}"
            Page(c, Hpt / mm).text(20, 13, label, size=9, bold=True, max_w=width / mm)
        draw_brand(c, 20, 10)
        Page(c, Hpt / mm).text(Wpt / mm - 20, Hpt / mm - 10,
                              "Question-only handout. Mark and upload your answer sheet instead. Do not upload this page.",
                              size=7.5, align="right", max_w=width / mm - 43)

    def line(s, font, size, indent=0.0, gap=1.25):
        nonlocal y
        for part in simpleSplit(s, font, size, width - indent) or [""]:
            if y < 18 * mm:
                c.showPage()
                start_page()
            c.setFont(font, size)
            c.drawString(left + indent, y, part)
            y -= size * gap

    for student in (layout["students"] if "forms" in layout or layout.get("grouping") else [None]):
        draw_cover(c, layout, draft)
        page, y = 0, 0
        start_page()
        line(title, FONT_B, 15, gap=1.6)
        questions = printed_questions(layout, student["id"]) if student else layout["questions"]
        for q in questions:
            y -= 5
            if q.get("part_number") == 1:
                for text in q["instructions"].values():
                    line(text, FONT, 11, gap=1.5)
            line(f"{q['number']}.  {part_text(q)}{hint(q)}", FONT_B, 10.5)
            if q["type"] in series.TYPES:
                line("Rulers: " + " / ".join(q["series"]), FONT, 10.5, indent=7 * mm)
                continue
            if q["type"] in fields.STRUCTURED:
                line("Fields: " + " / ".join(fields.labels(q)), FONT, 10.5, indent=7 * mm)
                continue
            if q["type"] == "matrix":
                line("Rows: " + " / ".join(q["items"]), FONT, 10.5, indent=7 * mm)
            if q["type"] == "free_text":
                line(f"Write on the answer sheet ({q['lines']} lines).", FONT, 10.5, indent=7 * mm)
                continue
            if q["type"] == "numerical":
                where = "anywhere on the line" if continuous(q) else "on a tick"
                line(f"Mark one X {where} from {q['labels'][0]} to {q['labels'][-1]}.", FONT, 10.5, indent=7 * mm)
                continue
            for label, opt in zip(q["labels"], choice_text(q)):
                line(f"{label})  {opt}", FONT, 10.5, indent=7 * mm)
        c.showPage()
        if layout.get("duplex") and page % 2:
            draw_spacer(c, Hpt / mm, Wpt / mm, draft=draft)
    c.save()


# ---------------------------------------------------------------- build
def build(survey, students, out, title, paper="letter", handout=True, include_questions=False, randomization=None,
          inline_bubbles=None, legacy_rulers=False, duplex=False, collection_mode="humanize",
          cover_instructions=None, post_upload_questions=False, grouping=None, peer_feedback=None):
    """Write sheets.pdf, layout.json (and questions.pdf) into `out`. Returns a summary dict."""
    questions, skipped, _ = load_questions(survey, legacy_rulers)
    if peer_feedback and "question" in next(iter(peer_feedback.values()))[0]:
        for q in questions:
            q["peer_prompt"] = True
    rulers = {q["name"]: q["ruler_step"] for q in questions if q["type"] == "numerical"}
    writing = {q["name"]: q["lines"] for q in questions if q["type"] == "free_text"}
    work = {q["name"]: q["work_lines"] for q in questions if "work_lines" in q}
    needs_inline = bool(work) or any(q["type"] not in CHOICES for q in questions)
    sections_present = any("section" in q for q in questions)
    if sections_present and inline_bubbles is False and include_questions:
        die("Use --inline-bubbles for shared instructions or --no-questions for a separate booklet.")
    if needs_inline and inline_bubbles is False:
        die("this survey needs inline placement. Omit the grid flag.")
    if inline_bubbles is None:
        inline_bubbles = needs_inline or sections_present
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

    if grouping:
        # A reused packet ID must never silently transfer scores to a different team.
        fingerprint = json.dumps([survey_id, students], sort_keys=True)
        survey_id = hashlib.sha256(fingerprint.encode()).hexdigest()[:12]
        layout["grouping"] = grouping
    if peer_feedback:
        # All reviewers use the same scale geometry, with only their teammates' rows.
        layout["peer_feedback"] = peer_feedback
        layout["student_pages"] = {sid: questions[len(peers)-1]["page"] for sid, peers in peer_feedback.items()}
        fingerprint = json.dumps([survey_id, students, peer_feedback], sort_keys=True)
        survey_id = hashlib.sha256(fingerprint.encode()).hexdigest()[:12]
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    version = 5 if rulers and not legacy_rulers else 4 if inline_bubbles else 3 if randomization else 2
    if writing:
        version = 6
    if any(q["type"] in grids.TYPES | grids.FIXED | fields.TYPES | series.TYPES | {"diagram"} for q in questions):
        version = 7
    if work or sections_present or any(q["type"] in {"digits", "plot"} or q.get("matching") for q in questions):
        version = 8
    layout.update(version=version, survey_id=survey_id, title=title, paper=paper,
                  questions=questions, students=students)
    layout["collection_mode"] = collection_mode
    if cover_instructions:
        layout["cover_instructions"] = cover_instructions
    if duplex:
        layout["duplex"] = True
    write_sheets(dict(layout, post_upload_questions=post_upload_questions), out / "sheets.pdf", include_questions)
    (out / "layout.json").write_text(json.dumps(layout, indent=1, ensure_ascii=False), encoding="utf-8")
    files = {"sheets": str(out / "sheets.pdf"), "layout": str(out / "layout.json")}
    if handout:
        draw_handout(out / "questions.pdf", layout, pagesize, draft=collection_mode != "local")
        files["handout"] = str(out / "questions.pdf")
    return {"form_id": survey_id, "print_ready": collection_mode == "local",
            "students": sum(len(s["members"]) for s in students) if grouping else len(students),
            "packets": len(students), "grouping": grouping, "questions": len(layout.get("slots", questions)),
            "pool_size": len(questions), "randomization": randomization, "ruler_steps": rulers,
            "ruler_modes": {q["name"]: q.get("ruler_mode", "legacy") for q in questions if q["type"] == "numerical"},
            "questions_on_sheet": include_questions or inline_bubbles, "inline_bubbles": inline_bubbles,
            "writing_lines": writing, "work_lines": work, "student_pages": layout.get("student_pages"),
            "pages_per_student": layout["n_pages"], **print_counts(layout, duplex),
            "skipped_questions": skipped, "files": files}
