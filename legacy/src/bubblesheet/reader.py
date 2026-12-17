"""Reading scans and phone photos: straighten, align, measure, decide, report."""
import csv
import json
from pathlib import Path

import cv2
import numpy as np

from .envelope import BubbleError
from .forms import original_indexes, printed_questions, on_page, page_count
from .groups import members
from . import digits, diagrams, fields, grids, plots, series, writing
from .rulers import continuous, label, number, read_x, reported, ruler_key

PX = 8                 # pixels per mm in the straightened page (about 200 dpi)
LO = 0.12              # darkness below this is never a mark
IMG_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".heic", ".heif"}
MAX_SIDE = 3000        # larger photos are reduced first (faster, less aliasing)

_params = cv2.aruco.DetectorParameters()
_params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
ARUCO = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50), _params)


# ---------------------------------------------------------------- loading
def iter_pages(inputs):
    files = []
    for item in inputs:
        p = Path(item)
        if p.is_dir():
            # oldest first, so that a student's later upload of the same page replaces the earlier one
            files += sorted((f for f in p.iterdir() if f.suffix.lower() in IMG_EXT | {".pdf"}),
                            key=lambda f: (f.stat().st_mtime, f.name))
        elif p.exists():
            files.append(p)
        else:
            raise BubbleError("NOT_FOUND", f"{p} not found", exit_code=3)
    for f in files:
        if f.suffix.lower() == ".pdf":
            import pymupdf
            doc = pymupdf.open(f)
            for i, page in enumerate(doc, 1):
                pix = page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
                img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)
                yield f"{f.name} p{i}", img.copy()
        else:
            yield f.name, load_image(f)


def load_image(path):
    """Grayscale image, or None if the file cannot be read. Handles iPhone HEIC if pillow-heif is installed."""
    img = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if img is None:
        try:
            from PIL import Image, ImageOps
            try:
                import pillow_heif
                pillow_heif.register_heif_opener()
            except ImportError:
                pass
            img = np.array(ImageOps.exif_transpose(Image.open(path)).convert("L"))
        except Exception:
            return None
    return img


# ---------------------------------------------------------------- page geometry
def straighten(gray, layout, *, single_card=False):
    """Find the corner markers and warp the page to canonical coordinates.
    Returns (page, None), or (None, reason) when the image should be redone."""
    if max(gray.shape) > MAX_SIDE:
        f = MAX_SIDE / max(gray.shape)
        gray = cv2.resize(gray, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    corners, ids, _ = ARUCO.detectMarkers(gray)
    best = {}
    for c, i in zip(corners, ids.flatten() if ids is not None else []):
        if str(i) in layout["markers"]:
            if single_card and int(i) in best:
                return None, "multiple cards detected (photograph each card separately)"
            area = cv2.contourArea(c)
            if area > best.get(int(i), (0, None))[0]:
                best[int(i)] = (area, c.reshape(4, 2))
    if len(best) < 3:
        return None, "corner squares not found (too blurry, corner cut off, or not a sheet)"
    s = layout["marker_mm"]
    src, dst = [], []
    for i, (_, c) in best.items():
        x, y = layout["markers"][str(i)]
        src += list(c)
        dst += [[x, y], [x + s, y], [x + s, y + s], [x, y + s]]
    src, dst = np.float32(src), np.float32(dst) * PX
    H, _ = cv2.findHomography(src, dst, 0)
    if H is None:
        return None, "corner squares not found (too blurry, corner cut off, or not a sheet)"
    # a flat page fits one perspective transform; a curled or folded one does not
    fit = cv2.perspectiveTransform(src.reshape(-1, 1, 2), H).reshape(-1, 2)
    if float(np.sqrt(((fit - dst) ** 2).sum(axis=1).mean())) / PX > 0.7:
        return None, "page is not lying flat (curled or folded)"
    # every corner square's position must be inside the picture, even one that was not detected
    spots = np.float32([[x + s / 2, y + s / 2] for x, y in layout["markers"].values()]) * PX
    back = cv2.perspectiveTransform(spots.reshape(-1, 1, 2), np.linalg.inv(H)).reshape(-1, 2)
    h, w = gray.shape
    if (back[:, 0] < 0).any() or (back[:, 0] > w).any() or (back[:, 1] < 0).any() or (back[:, 1] > h).any():
        return None, "part of the page is outside the picture"
    W, Hh = layout["page_mm"]
    page = cv2.warpPerspective(gray, H, (int(W * PX), int(Hh * PX)), flags=cv2.INTER_LINEAR, borderValue=255)
    return page, None


def accept(gray, layout):
    """The acceptance test for one image.
    Returns (info, None) or (info, reason); info["page"] is the straightened image if there is one."""
    info = {"page": None}
    if gray is None:
        return info, "file is not a readable image"
    info["page"], why = straighten(gray, layout)
    if why:
        return info, why
    code = read_qr(info["page"], layout)
    if code is None:
        return info, "code unreadable (blurry, too far away, glare, or something covering it)"
    _, form, info["student_id"], page_no = code.split("|")
    info["page_no"] = int(page_no)
    if form != layout["survey_id"]:
        return info, f"sheet belongs to a different form ({form})"
    if not 1 <= info["page_no"] <= page_count(layout, info["student_id"]):
        return info, "page number outside this student's form"
    if "forms" in layout or "peer_feedback" in layout:
        if info["student_id"] not in layout.get("forms", layout.get("peer_feedback")):
            return info, "student is not assigned to this form"
        layout = dict(layout, questions=printed_questions(layout, info["student_id"]))
    info["dark"] = darkness_map(info["page"], layout)
    info["questions"], why = align_questions(info["dark"], layout, info["page_no"])
    return info, why


def align_questions(dark, layout, page_no):
    """Find the small alignment squares beside each block of rows and shift the bubble
    positions to match, so gently curved paper is still read in the right places.
    Returns (questions of this page with corrected positions, None) or (None, reason)."""
    qs = list(on_page(layout["questions"], page_no))
    marks = [m for m in layout.get("align_marks", []) if m["page"] == page_no]
    if not marks:                                     # sheets printed without alignment squares
        return qs, None
    side = layout["align_mm"] * PX
    half = int(5 * PX)
    want, found = [], []
    for m in marks:
        cx, cy = int(round(m["x"] * PX)), int(round(m["y"] * PX))
        win = (dark[max(cy - half, 0):cy + half + 1, max(cx - half, 0):cx + half + 1] > 0.5).astype(np.uint8)
        n, _, stats, cent = cv2.connectedComponentsWithStats(win, 8)
        best = None
        for i in range(1, n):
            w, h, area = stats[i, 2], stats[i, 3], stats[i, 4]
            if 0.45 * side * side <= area <= 1.7 * side * side and area > 0.75 * w * h and 0.7 < w / h < 1.4:
                d = np.hypot(cent[i][0] - min(half, cx), cent[i][1] - min(half, cy))
                if best is None or d < best[0]:
                    best = (d, cent[i][0] - min(half, cx), cent[i][1] - min(half, cy))
        if best:
            want.append([m["x"], m["y"]])
            found.append([best[1] / PX, best[2] / PX])
    if len(found) < max(1, (len(marks) + 1) // 2):
        return None, "alignment squares not found (page curled, folded, or covered)"
    # smooth (quadratic) shift field through the squares; the corner markers are fixed points
    s = layout["marker_mm"]
    anchors = [[x + dx, y + dy] for x, y in layout["markers"].values() for dx in (0, s) for dy in (0, s)]
    pts = np.array(want + anchors) / 100.0
    shift = np.array(found + [[0, 0]] * len(anchors))

    def terms(p):
        x, y = p[:, 0], p[:, 1]
        return np.stack([np.ones_like(x), x, y, x * x, x * y, y * y], axis=1)

    coef, *_ = np.linalg.lstsq(terms(pts), shift, rcond=None)
    resid = (terms(pts[:len(want)]) @ coef) - np.array(found)
    if float(np.sqrt((resid ** 2).sum(axis=1).mean())) > 0.8:
        return None, "page is not lying flat (curled or folded)"
    out = []
    for q in qs:
        if "boxes" in q:
            # Follow the local page displacement at each field's center.
            boxes = []
            for box in q["boxes"]:
                center = np.array([[(box["left"] + box["right"])/2, (box["start"] + box["bottom"])/2]])
                dx, dy = (terms(center / 100.0) @ coef)[0]
                boxes.append({k: v + (dx if k in ("left", "right") else dy) for k, v in box.items()})
            q = dict(q, boxes=boxes)
        if not q["bubbles"]:
            out.append(q)
            continue
        b = np.array(q["bubbles"], dtype=float)
        out.append(dict(q, bubbles=(b + terms(b / 100.0) @ coef).tolist()))
    return out, None


def read_qr(page, layout):
    x, y, s = layout["qr_mm"]
    pad = 4
    crop = page[int((y - pad) * PX):int((y + s + pad) * PX), int((x - pad) * PX):int((x + s + pad) * PX)]
    big = cv2.resize(crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    _, binary = cv2.threshold(crop, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    variants = [crop, big, binary]
    try:
        import zxingcpp
        for v in variants:
            for r in zxingcpp.read_barcodes(v):
                if r.text.startswith("BS1|"):
                    return r.text
    except ImportError:
        pass
    det = cv2.QRCodeDetector()
    for v in variants:
        try:
            text, _, _ = det.detectAndDecode(v)
        except cv2.error:
            text = ""
        if text.startswith("BS1|"):
            return text
    return None


def darkness_map(page, layout):
    """0 = paper, 1 = as black as the printed corner squares. Paper brightness is
    measured locally, so shadows and uneven light in phone photos cancel out."""
    blur = cv2.GaussianBlur(page, (3, 3), 0)
    h, w = blur.shape
    small = cv2.resize(blur, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    k = int(7.5 * PX / 4) | 1                       # wider than a bubble: closing erases the marks
    paper = cv2.morphologyEx(small, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    paper = cv2.resize(cv2.GaussianBlur(paper, (0, 0), 4), (w, h), interpolation=cv2.INTER_LINEAR)
    paper = np.maximum(paper.astype(np.float32), 1)
    s = layout["marker_mm"]
    ratios = []
    for x, y in layout["markers"].values():         # solid top edge of each square vs the paper just above it
        cols = slice(int((x + 1) * PX), int((x + s - 1) * PX))
        black = float(np.median(blur[int((y + 0.5) * PX):int((y + 1.5) * PX), cols]))
        white = float(np.median(blur[int((y - 2.5) * PX):int((y - 1.0) * PX), cols]))
        if white > 0:
            ratios.append(black / white)
    black_ratio = min(float(np.median(ratios)), 0.6)
    return np.clip((1 - blur.astype(np.float32) / paper) / (1 - black_ratio), 0, 1)


def bubble_scores(dark, layout, questions):
    r = int(round(layout["bubble_r_mm"] * 0.72 * PX))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    mask = (xx * xx + yy * yy) <= r * r
    out = {}
    for q in questions:
        vals = []
        for x, y in q["bubbles"]:
            cx, cy = int(round(x * PX)), int(round(y * PX))
            vals.append(float(dark[cy - r:cy + r + 1, cx - r:cx + r + 1][mask].mean()))
        out[q["name"]] = vals
    return out


# ---------------------------------------------------------------- decisions
def classify_page(scores, questions):
    """Turn darkness scores into answers. Returns {name: (picked_indexes|None, issue|None, raw)}."""
    flat = np.array([v for q in questions for v in scores[q["name"]]])
    base = min(float(np.percentile(flat, 10)), 0.2)          # what an empty bubble looks like
    fills = flat[flat - base >= 0.25] - base
    ref = max(float(np.median(fills)) if len(fills) else 0.5, 0.3)   # this student's typical fill
    mark_t, faint_t = max(LO, 0.5 * ref), max(LO, 0.25 * ref)
    out = {}
    for q in questions:
        s = [v - base for v in scores[q["name"]]]
        marked = [j for j, v in enumerate(s) if v >= mark_t]
        faint = [j for j, v in enumerate(s) if faint_t <= v < mark_t]
        issue = None
        if q["type"] == "digits":
            out[q["name"]] = digits.decide(q, marked, faint)
            continue
        if q["type"] in grids.TYPES:
            out[q["name"]] = grids.decide(q, marked, faint)
            continue
        if q["multi"]:
            picked = marked
            # select-all boxes are judged one by one, so be stricter: a box much
            # lighter than this student's usual fill goes to review as well
            if faint or any(s[j] < 0.8 * ref for j in marked):
                issue = "unclear mark"
            else:
                lo, hi = q.get("min_selections"), q.get("max_selections")
                if (lo is not None and len(picked) < lo) or (hi is not None and len(picked) > hi):
                    issue = "too few selected" if len(picked) < (lo or 0) else "too many selected"
        elif len(marked) == 1:
            picked = marked
        elif len(marked) > 1:
            picked, issue = None, "multiple marks"
        elif len(faint) == 1:
            picked, issue = faint, "faint mark"
        elif faint:
            picked, issue = None, "unclear marks"
        else:
            picked = None
            if not q.get("allow_blank"):
                issue = "blank"
        out[q["name"]] = (picked, issue, marked + faint)
    return out


# ---------------------------------------------------------------- helpers
def letters(q, picked):
    if q["type"] == "plot":
        return grids.display(picked) if picked else ""
    if q["type"] == "digits":
        return str(digits.decode(q, picked)) if picked else "?" if picked is None else ""
    if q["type"] in series.TYPES:
        if not picked:
            return ""
        return grids.display(series.decode(q, picked) or dict(zip(q["series"], picked)))
    if q["type"] in grids.TYPES:
        return "" if picked == [] else grids.display(grids.decode(q, picked))
    if picked is None:
        return "?"
    if continuous(q):
        return label(number(to_answer(q, picked))) if picked else ""
    separator = " or " if q["type"] == "numerical" else "+"
    return separator.join(q["labels"][j] for j in picked)


def to_answer(q, picked):
    if q["type"] == "plot":
        return picked or None
    if q["type"] == "digits":
        return digits.decode(q, picked)
    if q["type"] in series.TYPES:
        return series.decode(q, picked)
    if q["type"] in grids.TYPES:
        return grids.decode(q, picked)
    if picked is None:
        return None
    if continuous(q):
        return reported(q, picked[0]) if picked else None
    if q["multi"]:
        return [q["options"][j] for j in picked]
    return q["options"][picked[0]] if picked else None


def parse_letters(q, text):
    text = text.strip()
    if text in ("-", ""):
        return []                                    # a confirmed blank
    if q["type"] == "plot":
        return plots.validate(q, json.loads(text))
    if q["type"] == "digits":
        return digits.encode(q, text)
    if q["type"] in series.TYPES:
        return series.encode(q, json.loads(text))
    if q["type"] in grids.TYPES:
        return grids.encode(q, json.loads(text))
    if continuous(q):
        value = number(text)
        if not number(q["labels"][0]) <= value <= number(q["labels"][-1]):
            raise ValueError("answer outside the ruler")
        return [float(value)]
    if q["type"] == "numerical":
        return [q["labels"].index(label(number(text)))]
    labels = [l.upper() for l in q["labels"]]
    picked = []
    for part in text.replace(",", "+").replace(";", "+").split("+"):
        part = part.strip().upper()
        if part not in labels:
            raise ValueError(f"{text!r} is not valid for question {q['number']}")
        picked.append(labels.index(part))
    if q["type"] in {"top_k", "checkbox_with_other"}:
        validate_count(q, picked)
    return sorted(set(picked))


def validate_count(q, indexes):
    lo, hi = q.get("min_selections") or 0, q.get("max_selections")
    if hi is None:
        hi = len(q["options"])
    if not lo <= len(set(indexes)) <= hi or len(set(indexes)) != len(indexes):
        raise ValueError(f"{q['name']} needs {lo} to {hi} distinct selections")


def grading_key(q, value):
    """Return accepted indexes, or a (target, tolerance) pair for continuous rulers."""
    if q["type"] in fields.WRITTEN:
        raise BubbleError("VALIDATION_ERROR", f"{q['name']} is written. Supply a rubric later with grade-written.", exit_code=5)
    if q["type"] in grids.TYPES | series.TYPES | {"digits", "plot"}:
        try:
            if q["type"] == "plot":
                return plots.validate(q, value, key=True)
            if q["type"] == "digits":
                return digits.encode(q, value)
            if q["type"] in series.TYPES:
                return series.encode(q, value)
            return grids.key(q, value)
        except ValueError as exc:
            raise BubbleError("VALIDATION_ERROR", f"answer key for {q['name']}: {exc}", exit_code=5) from exc
    if q["type"] == "numerical":
        return ruler_key(q, value)
    values = value if isinstance(value, list) else [value]
    idx = []
    for v in values:
        texts = [str(o) for o in q["options"]]
        if str(v) in texts:
            idx.append(texts.index(str(v)))
        elif str(v).upper() in q["labels"]:
            idx.append(q["labels"].index(str(v).upper()))
        else:
            raise BubbleError("VALIDATION_ERROR", f"answer key for {q['name']}: {v!r} is not one of its options", exit_code=5)
    if q["type"] in {"top_k", "checkbox_with_other"}:
        try:
            validate_count(q, idx)
        except ValueError as exc:
            raise BubbleError("VALIDATION_ERROR", str(exc), exit_code=5) from exc
    return sorted(set(idx))


def display_key(q, key):
    if q["type"] in grids.TYPES:
        return grids.display(key["answer"]) if key else ""
    if continuous(q) and key:
        target, tolerance = key
        return label(target) + (f" +/- {label(tolerance)}" if tolerance else "")
    return letters(q, key)


def save_crop(page, q, path):
    if "top" in q:  # Inline choices can wrap and occupy several rows.
        cv2.imwrite(str(path), page[int(q["top"] * PX):int(q["bottom"] * PX), int(9 * PX):-int(9 * PX)])
        return
    xs = [b[0] for b in q["bubbles"]]
    y = q["bubbles"][0][1]
    x0, x1 = int((xs[0] - 14) * PX), int((xs[-1] + 5) * PX)
    y0, y1 = int((y - 4.5) * PX), int((y + 4.5) * PX)
    cv2.imwrite(str(path), page[max(y0, 0):y1, max(x0, 0):x1])


def save_overlay(page, layout, questions, decisions, path):
    img = cv2.cvtColor(page, cv2.COLOR_GRAY2BGR)
    r = int(layout["bubble_r_mm"] * PX) + 4
    for q in questions:
        if not q["bubbles"]:
            continue
        picked, issue, seen = decisions[q["name"]]
        for i, j in enumerate(seen):
            if q["type"] in series.TYPES:
                if j is None:
                    continue
                scale = series.ruler(q, i)
                x, y = (np.interp(j, scale["options"], coords) for coords in zip(*scale["bubbles"]))
                ok = issue is None
            elif "ruler_mode" in q:
                x, y = (np.interp(j, q["options"], coords) for coords in zip(*q["bubbles"]))
                ok = issue is None
            else:
                x, y = q["bubbles"][j]
                ok = picked is not None and j in picked and issue is None
            cv2.circle(img, (int(x * PX), int(y * PX)), r, (0, 160, 0) if ok else (0, 110, 255), 3)
        if issue:
            x, y = q["bubbles"][-1]
            x, y = (16, q["top"] + 12) if "top" in q else (x + 4, y)
            cv2.putText(img, issue, (int(x * PX), int(y * PX) + 6),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1, cv2.LINE_AA)
    cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 80])


def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def write_form_keys(layout, key, path):
    """Instructor-only crosswalk from printed labels to the survey's answer key."""
    pool = {q["name"]: q for q in layout["questions"]}
    indexes = {n: grading_key(pool[n], value) for n, value in key.items() if n in pool}

    def rows():
        for student in layout["students"]:
            sid = student["id"]
            for q in printed_questions(layout, sid):
                name = q["name"]
                original = pool[name]
                original_key = display_key(original, indexes.get(name, []))
                if q["type"] == "plot":
                    mapping, printed_key = grids.display(q["bounds"]), original_key
                elif q["type"] == "digits":
                    mapping, printed_key = digits.hint(q), original_key
                elif q["type"] in series.TYPES:
                    mapping = grids.display(q["series"])
                    printed_key = original_key
                elif q["type"] in grids.TYPES:
                    mapping = grids.display(grids.rows(q))
                    printed_key = original_key
                elif continuous(q):
                    mapping = f"continuous {q['labels'][0]} to {q['labels'][-1]}"
                    printed_key = original_key
                else:
                    pairs = list(zip(q["labels"], q["option_order"]))
                    mapping = " ".join(f"{label}={original['labels'][i]}" for label, i in pairs)
                    printed_key = letters(q, [j for j, (_, i) in enumerate(pairs) if i in indexes.get(name, ())])
                yield [layout["survey_id"], sid, student["name"], q["page"], q["number"], name,
                       original["number"], mapping, printed_key, original_key]

    path.parent.mkdir(parents=True, exist_ok=True)
    write_csv(path, ["form_id", "student_id", "name", "page", "printed_question", "question_name",
                     "original_question", "printed_to_original", "printed_key", "original_key"], rows())
    return str(path)


def safe(s):
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(s))


# ---------------------------------------------------------------- scan: images -> raw decisions
def scan(layout, inputs, out, overlays=False, manifest=None):
    """Read every page image. Writes crops/problem images into `out` and returns the raw
    decisions (no grading, no corrections), which report() turns into the output files."""
    roster = {s["id"]: s["name"] for s in layout["students"]}
    manifest = manifest or {}
    out = Path(out)
    for sub in ("review", "problems") + (("overlays",) if overlays else ()):
        (out / sub).mkdir(parents=True, exist_ok=True)
        for f in (out / sub).iterdir():
            f.unlink()

    picked = {sid: {} for sid in roster}
    measurements = {sid: {} for sid in roster}
    written = {sid: {} for sid in roster}
    work = {sid: {} for sid in roster}
    ink = {sid: {} for sid in roster}
    issues = {sid: {} for sid in roster}
    pages_seen = {sid: [] for sid in roster}
    problems, n_inputs = [], 0

    for label, gray in iter_pages(inputs):
        n_inputs += 1

        def problem(why, img=gray, kind="unusable"):
            entry = {"input": label, "kind": kind, "problem": why, "image": ""}
            who = manifest.get(label)
            if who:
                entry["uploaded_by"] = who.get("student_id")
            if img is not None and kind == "unusable":
                name = f"{len(problems) + 1:03d}_{safe(label)}.jpg"
                if max(img.shape) > 1600:
                    f = 1600 / max(img.shape)
                    img = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
                cv2.imwrite(str(out / "problems" / name), img, [cv2.IMWRITE_JPEG_QUALITY, 70])
                entry["image"] = f"problems/{name}"
            problems.append(entry)

        info, why = accept(gray, layout)
        page = info["page"]
        if why:
            problem(why, gray if page is None else page)
            continue
        sid, page_no = info["student_id"], info["page_no"]
        if sid not in roster:
            problem(f"student {sid} is not on this roster", page)
            continue
        who = manifest.get(label)
        if who and who.get("student_id") and str(who["student_id"]) != sid:
            problem(f"sheet belongs to {roster[sid]} ({sid}) but was uploaded by {who['student_id']}; "
                    f"it was read for {roster[sid]}", kind="note")
        qs = info["questions"]
        if page_no in pages_seen[sid]:          # a retake: the newer readable copy wins
            problem(f"replaces an earlier copy of {roster[sid]} page {page_no}", kind="note")
            for q in qs:
                if not q.get("work"):
                    issues[sid].pop(q["name"], None)
        else:
            pages_seen[sid].append(page_no)

        choices = [q for q in qs if q["bubbles"] and q["type"] not in series.TYPES | {"numerical"}]
        decisions = classify_page(bubble_scores(info["dark"], layout, choices), choices) if choices else {}
        for q in qs:
            if "boxes" in q:
                written[sid][q["name"]] = {str(i): writing.crop(page, box, PX, out)
                                           for i, box in enumerate(q["boxes"])}
                if q["type"] in fields.STRUCTURED:
                    continue
                box = q["boxes"][0]
                area = info["dark"][int((box["start"]+1)*PX):int((box["bottom"]-1)*PX),
                                    int((box["left"]+1)*PX):int((box["right"]-1)*PX)]
                threshold = .49 if q["type"] == "diagram" else .35
                ink[sid][q["name"]] = bool(np.count_nonzero(area > threshold) > 8)
                if q["type"] == "diagram":
                    continue
            if q["type"] == "free_text":
                store = work if q.get("work") else written
                store[sid].setdefault(q["name"], {})[str(page_no)] = writing.crop(page, q, PX, out)
                continue
            if q["type"] == "plot":
                decisions[q["name"]] = plots.read(info["dark"], q, PX)
                measurements[sid][q["name"]] = decisions[q["name"]][0]
            if q["type"] in series.TYPES:
                decisions[q["name"]] = series.read(info["dark"], q, PX)
                measurements[sid][q["name"]] = dict(zip(q["series"], decisions[q["name"]][2]))
            if q["type"] == "numerical":
                decisions[q["name"]] = read_x(info["dark"], q, PX)
            idx, issue, seen = decisions[q["name"]]
            if "ruler_mode" in q:
                measurements[sid][q["name"]] = seen[0] if seen else None
            picked[sid][q["name"]] = idx
            if issue:
                crop = f"review/{safe(sid)}_q{q['number']}.png"
                save_crop(page, q, out / crop)
                issues[sid][q["name"]] = [issue, crop]
        if overlays:
            save_overlay(page, layout, qs, decisions, out / "overlays" / f"{safe(sid)}_p{page_no}.jpg")

    return {"form_id": layout["survey_id"], "inputs": n_inputs, "picked": picked, "issues": issues,
            "pages_seen": pages_seen, "problems": problems, "measurements": measurements, "written": written, "ink": ink, "work": work}


# ---------------------------------------------------------------- report: raw + key + corrections -> files
def credit(q, idx, key, flagged=False):
    """Score one original-order answer against a validated key."""
    if q["type"] == "plot":
        return plots.matches(idx, key)
    if q["type"] in fields.OTHER and flagged:
        return 0
    if q["type"] == "digits":
        return digits.decode(q, idx) == digits.decode(q, key)
    if q["type"] in series.TYPES:
        return idx == key
    if q["type"] in grids.TYPES:
        return grids.credit(q, idx, key)
    if continuous(q):
        target, tolerance = key
        return bool(idx) and abs(number(to_answer(q, idx)) - target) <= tolerance
    if q["type"] == "numerical":
        return bool(idx) and idx[0] in key
    return idx is not None and sorted(idx) == key


def report(layout, raw, out, key=None, corrections=None):
    """Write responses.csv, results.json, review.csv, missing.csv, problems.csv (and items.csv).
    `corrections` is {"student_id|question_name": "B" | "A+C" | "-"}. Returns a summary dict."""
    if raw["form_id"] != layout["survey_id"]:
        raise ValueError("the scan results belong to a different form. Restore its layout or read the new sheets")
    questions = layout["questions"]
    by_name = {q["name"]: q for q in questions}
    roster = {s["id"]: s["name"] for s in layout["students"]}
    owners = {s["id"]: members(s) for s in layout["students"]}
    grouped = bool(layout.get("grouping"))
    printed = {sid: {q["name"]: q for q in printed_questions(layout, sid)} for sid in roster}
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    written = writing.collect(layout, raw, out)
    texts = {(r["student_id"], r["question_name"]): r["text"] for r in written}
    picked = {sid: dict(v) for sid, v in raw["picked"].items()}
    issues = {sid: dict(v) for sid, v in raw["issues"].items()}
    corrected = {}
    for k, text in (corrections or {}).items():
        sid, _, name = k.partition("|")
        if sid in picked and name in by_name and name in picked[sid]:
            picked[sid][name] = parse_letters(printed[sid][name], text)
            issues[sid].pop(name, None)
            corrected.setdefault(sid, []).append(name)

    warnings = []
    key_idx = None
    if key:
        key_idx = {n: grading_key(by_name[n], v) for n, v in key.items() if n in by_name}
        unknown = [n for n in key if n not in by_name]
        if unknown:
            warnings.append(f"answer key has entries for questions not on the sheet: {', '.join(unknown)}")
        unkeyed = [q["name"] for q in questions if q["type"] not in fields.WRITTEN and q["name"] not in key_idx]
        if unkeyed:
            warnings.append(f"{len(unkeyed)} question(s) have no key and are not graded: {', '.join(unkeyed[:10])}")

    header = ["student_id", "name", "pages", "needs_review"]
    if key_idx:
        header += ["score", "out_of", "percent", "wrong"]
    header += [str(q["number"]) for q in layout.get("slots", questions)]
    original = {sid: {name: original_indexes(printed[sid][name], marks) for name, marks in answers.items()}
                for sid, answers in picked.items()}
    field_answers, drawings = {}, {}
    for r in written:
        sid, name = r["student_id"], r["question_name"]
        q = by_name[name]
        if q["type"] == "diagram" and not r["missing_pages"]:
            drawings[sid, name] = r["parts"][0]["image"]
        if r["missing_pages"] or q["type"] not in fields.TYPES:
            continue
        if q["type"] in fields.OTHER:
            answer, issue = fields.with_other(q, original[sid].get(name), r["text"],
                                              raw.get("ink", {}).get(sid, {}).get(name))
        else:
            answer, issue = r.get("answer"), ", ".join(r.get("issues", []))
        field_answers[sid, name] = answer
        if issue:
            part = next((p for p in r["parts"] if issue.startswith(p["field"] + " needs ")), r["parts"][0])
            issues[sid].setdefault(name, [issue, part["image"]])

    def answer_for(sid, name):
        if by_name[name]["type"] == "diagram":
            return diagrams.answer(writing.verified(out, drawings[sid, name])) if (sid, name) in drawings else None
        if by_name[name]["type"] in fields.TYPES:
            return field_answers.get((sid, name))
        if by_name[name]["type"] == "free_text":
            return texts.get((sid, name))
        return to_answer(by_name[name], original[sid].get(name))

    rows, results = [], []
    for sid, name in roster.items():
        if not raw["pages_seen"][sid]:
            continue
        ans = picked[sid]
        n_pages = page_count(layout, sid)
        assigned = printed[sid].values()
        row = [sid, name, f"{len(raw['pages_seen'][sid])}/{n_pages}", len(issues[sid])]
        rec = {"student_id": sid, "name": name,
               "answer": {n: answer_for(sid, n) for n in printed[sid]},
               "needs_review": {n: v[0] for n, v in issues[sid].items()},
               "corrected": corrected.get(sid, [])}
        solutions = {n: texts.get((sid, n)) for n in printed[sid] if "work_lines" in by_name[n]}
        if solutions:
            rec["work"] = solutions
        graph_images = {n: raw["written"][sid][n]["0"] for n in printed[sid]
                        if by_name[n]["type"] == "plot" and n in raw["written"][sid]}
        if graph_images:
            rec["graph_images"] = graph_images
        if raw.get("measurements", {}).get(sid):
            rec["raw_measurements"] = raw["measurements"][sid]
        if "forms" in layout:
            rec["printed_order"] = list(printed[sid])
        if key_idx:
            graded = [q for q in assigned if q["name"] in key_idx]
            points = {n: credit(by_name[n], original[sid].get(n), key_idx[n], n in issues[sid])
                      for n in (q["name"] for q in graded)}
            wrong = [q for q in graded if points[q["name"]] < 1]
            score = round(sum(points.values()), 8)
            rec["points"] = {k: float(v) for k, v in points.items()}
            for q in graded:
                if q["type"] == "matrix":
                    expected = key_idx[q["name"]]["answer"]
                    actual = rec["answer"][q["name"]] or {}
                    rec.setdefault("matrix_rows", {})[q["name"]] = {item: actual.get(item) == v
                                                                    for item, v in expected.items()}
            row += [score, len(graded), round(100 * score / len(graded), 1) if graded else "",
                    " ".join(str(q["number"]) for q in wrong)]
            rec.update(score=score, out_of=len(graded), wrong=[q["name"] for q in wrong])
        row += [drawings.get((sid, q["name"]), "") if q["type"] == "diagram" else
                grids.display(rec["answer"][q["name"]]) if q["type"] in fields.TYPES else
                writing.cell(texts.get((sid, q["name"]))) if q["type"] == "free_text" else
                letters(q, ans[q["name"]]) if q["name"] in ans else "" for q in assigned]
        if "peer_feedback" in layout:
            row.extend([""] * (len(questions) - len(assigned)))
        # Review, corrections and item statistics stay at the packet level.
        for member in owners[sid]:
            if grouped:
                rows.append([member["id"], member["name"], *row[2:], sid, name])
                results.append(dict(rec, student_id=member["id"], name=member["name"], group_id=sid, group_name=name))
            else:
                rows.append(row)
                results.append(rec)
    if grouped:
        header += ["group_id", "group_name"]
    write_csv(out / "responses.csv", header, rows)
    (out / "results.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")

    review = []
    for sid in roster:
        for name, (issue, crop) in issues[sid].items():
            q = printed[sid][name]
            valid = q["labels"]
            if continuous(q):
                valid = {"min": q["options"][0], "max": q["options"][-1]}
            elif q["type"] == "plot":
                valid = q["bounds"]
            elif q["type"] in grids.TYPES:
                valid = {"items": grids.rows(q), "options": q["options"], "columns": q["columns"]}
            elif q["type"] in series.TYPES:
                valid = {"keys": q["series"], "ticks": q["scale"]["options"],
                         "unit": "probability (0 to 1)" if q["type"] == "distribution" else "printed units"}
            elif q["type"] in fields.STRUCTURED:
                valid = q["fields"]
            review.append({"student_id": sid, "name": roster[sid], "question": q["number"], "question_name": name,
                           "issue": issue, "detected": letters(q, picked[sid].get(name)),
                           "valid_answers": valid,
                           "choose": plots.hint(q) if q["type"] == "plot" else digits.hint(q) if q["type"] == "digits" else series.hint(q) if q["type"] in series.TYPES
                           else "correct transcript with transcribe --text-file" if crop.startswith("writing/")
                           else grids.hint(q) if q["type"] in grids.TYPES else "any value in range" if continuous(q) else "one tick" if q["type"] == "numerical"
                           else "any number" if q["multi"] else "one",
                           "image": str(out / crop)})
    review.sort(key=lambda r: (r["name"], r["question"]))
    write_csv(out / "review.csv", ["student_id", "name", "question", "question_name", "issue", "detected", "image"],
              [[r[k] for k in ("student_id", "name", "question", "question_name", "issue", "detected", "image")]
               for r in review])

    missing = []
    for sid, name in roster.items():
        n_pages = page_count(layout, sid)
        gone = sorted(set(range(1, n_pages + 1)) - set(raw["pages_seen"][sid]))
        if gone:
            status = "no usable sheet" if len(gone) == n_pages else "missing page " + ", ".join(map(str, gone))
            for member in owners[sid]:
                entry = {"student_id": member["id"], "name": member["name"], "status": status}
                if grouped:
                    entry["group_id"] = sid
                missing.append(entry)
    columns = ["student_id", "name", "status"] + (["group_id"] if grouped else [])
    write_csv(out / "missing.csv", columns, [[m[k] for k in columns] for m in missing])
    write_csv(out / "problems.csv", ["input", "kind", "problem", "uploaded_by", "image"],
              [[p["input"], p["kind"], p["problem"], p.get("uploaded_by", ""), p["image"]] for p in raw["problems"]])

    files = {k: str(out / f"{k}.csv") for k in ("responses", "review", "missing", "problems")}
    files["results_json"] = str(out / "results.json")
    if key_idx:
        items = []
        for q in questions:
            if q["name"] not in key_idx:
                continue
            respondents = [sid for sid in roster if q["name"] in original[sid]]
            got = [original[sid][q["name"]] for sid in respondents]
            counts = [] if continuous(q) or q["type"] in grids.TYPES | series.TYPES else [
                sum(1 for g in got if g is not None and j in g) for j in range(len(q["labels"]))]
            right = sum(1 for sid, g in zip(respondents, got) if credit(q, g, key_idx[q["name"]], q["name"] in issues[sid]) == 1)
            items.append([q["number"], q["name"], display_key(q, key_idx[q["name"]]),
                          len(got), round(100 * right / len(got), 1) if got else "",
                          "  ".join(f"{l}:{c}" for l, c in zip(q["labels"], counts))])
        write_csv(out / "items.csv", ["question", "question_name", "key", "responses", "percent_correct",
                                      "times_each_option_was_marked"], items)
        files["items"] = str(out / "items.csv")

    unusable = [p for p in raw["problems"] if p["kind"] == "unusable"]
    summary = {
        "inputs": raw["inputs"],
        "students_on_roster": sum(map(len, owners.values())),
        "students_read": len(rows),
        "answers_needing_review": len(review),
        "answers_corrected": sum(len(v) for v in corrected.values()),
        "students_missing_or_incomplete": missing,
        "unusable_inputs": unusable,
        "notes": [p for p in raw["problems"] if p["kind"] == "note"],
        "graded": bool(key_idx),
        "files": files,
    }
    if grouped:
        summary.update(groups_on_roster=len(roster), groups_read=sum(bool(p) for p in raw["pages_seen"].values()))
    pct = [r[6] for r in rows if r[5]] if key_idx else []
    if written:
        files["written"] = str(out / "written.json")
        files["written_grades"] = str(out / "written-grades.csv")
        summary["written"] = writing.counts(written)
        if summary["written"]["diagrams"]:
            warnings.append("Review diagram crops in written.json. A diagram rubric sends the crop to a vision model.")
        if any(r.get("type") in (fields.WRITTEN | {"work"}) - {"diagram"} for r in written):
            warnings.append("Written responses have separate rubric scores. Use transcribe, then grade-written.")
    if pct:
        summary["score_summary"] = {"mean_percent": round(sum(pct) / len(pct), 1), "min_percent": min(pct),
                                    "max_percent": max(pct),
                                    "provisional": len(review) > 0}
    return summary, review, warnings


def check_photo(layout, path):
    """Accept / retake verdict for one image file."""
    info, why = accept(load_image(path), layout)
    if why:
        return {"usable": False, "reason": why}
    names = {s["id"]: s["name"] for s in layout["students"]}
    sid = info["student_id"]
    if sid not in names:
        return {"usable": False, "reason": f"student {sid} is not on this roster"}
    return {"usable": True, "student_id": sid, "name": names[sid], "page": info["page_no"]}
