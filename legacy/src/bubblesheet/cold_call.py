"""One instructor packet per class meeting, with a scannable row per student."""
from collections import Counter
from datetime import date
import hashlib
import json
from pathlib import Path
import random
import secrets
import shutil

from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen import canvas

from . import reader, sheets
from .branding import draw_brand
from .native import save_survey
from .project import Project
from .writing import cell


OPTIONS = ["Answered", "Answered well", "Pass", "Not present"]
ATTENDANCE = ["Present", "Absent", "Late", "Excused"]
CALLED = {"Answered", "Answered well", "Pass"}
PACKET = "instructor"
ROW = 10


def class_date(day):
    try:
        meeting = date.fromisoformat(day) if day is not None else date.today()
    except ValueError:
        sheets.die("Use a valid class date in YYYY-MM-DD format.")
    if day is not None and day != meeting.isoformat():
        sheets.die("Use a class date in YYYY-MM-DD format.")
    return meeting.isoformat()


def build(project, students, day=None, seed=None, paper="letter", output=None, *, attendance=False, priority=None):
    day = class_date(day)
    if output and (Path(output).suffix.lower() != ".pdf" or Path(output).is_dir()):
        sheets.die("--output must be a PDF file.")
    kind = "attendance" if attendance else "cold_call"
    options = ATTENDANCE if attendance else OPTIONS
    order = sorted(students, key=lambda s: s["id"])
    if attendance:
        order.sort(key=lambda s: s["name"].casefold())
    else:
        seed = secrets.randbits(32) if seed is None else seed
        random.Random(seed).shuffle(order)
        if priority is not None:
            # Stable sort preserves a random tie break after count and last turn.
            order.sort(key=lambda s: priority.get(s["id"], (0, "")))
    names = Counter(s["name"].casefold() for s in order)
    survey = []
    for i, student in enumerate(order, 1):
        label = student["name"] or student["id"]
        if student["name"] and names[student["name"].casefold()] > 1:
            label += f" ({student['id']})"
        if pdfmetrics.stringWidth(label, sheets.FONT, 6) > 71 * mm:
            sheets.die(f"Shorten the name or duplicate-name ID for row {i} to fit the sheet.")
        survey.append(dict(question_name=f"student_{i:03d}", question_text=label, question_options=options))

    questions, _, _ = sheets.load_questions(survey)
    width, height = [round(v / mm, 2) for v in (letter if paper == "letter" else A4)]
    bottom = height - sheets.MARGIN - sheets.MARKER - 4
    per_page = int((bottom - sheets.GRID_TOP) // ROW)
    columns = [width - d for d in (98, 69, 45, 24)]
    for i, q in enumerate(questions):
        page, row = divmod(i, per_page)
        top = sheets.GRID_TOP + row * ROW
        q.update(page=page+1, top=top, bottom=top+ROW, allow_blank=not attendance,
                 bubbles=[[x, top+ROW/2] for x in columns])
    pages = questions[-1]["page"]
    session = dict(date=day, seed=seed, order=order)
    if priority is not None:
        session["least_called"] = True
    fingerprint = json.dumps([paper, session, questions], sort_keys=True)
    form = hashlib.sha256(fingerprint.encode()).hexdigest()[:12]
    title = ("Attendance" if attendance else "Cold calling") + f" - {day}"
    # The scanner sees a single instructor packet. Each question represents one
    # student in the immutable calling order, even when scans arrive out of order.
    owners = [{"id": PACKET, "name": title}]
    layout = dict(sheets.page_geometry(width, height), version=2, survey_id=form, paper=paper,
                  title=title, n_pages=pages, students=owners, questions=questions,
                  align_marks=sheets.alignment_marks(width, bottom, pages), collection_mode="local")
    layout[kind] = session
    folder = Project(project.path("attendance" if attendance else "cold_calls", f"{day}-{form}"))
    folder.root.mkdir(parents=True, exist_ok=True, mode=0o700)
    pdf = folder.path("sheets", f"{kind.replace('_', '-')}-{day}.pdf")
    if not pdf.exists() or not folder.path("sheets", "layout.json").exists():
        save_survey(survey, folder.path("survey.ep"))
        folder.save(survey, "survey.json")
        folder.save(order, "roster.json")
        folder.save(layout, "sheets", "layout.json")
        folder.update_meta(title=title, paper=paper, collection_mode="local")
        _draw(layout, pdf)
        pdf.chmod(0o600)
    if output and Path(output).resolve() != pdf.resolve():
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(pdf, output)
        pdf = Path(output)
    instruction = ("Fill one circle per student." if attendance else "Fill one circle for each student called.")
    return dict(session, project=str(folder.root), pdf=str(pdf), pages=pages, students=len(order),
                options=options, next_steps=["Print at actual size. " + instruction,
                                             f"To record marks, run bubblesheet read --project {folder.root} SCAN.pdf"])


def _draw(layout, pdf):
    width, height = layout["page_mm"]
    c = canvas.Canvas(str(pdf), pagesize=(width * mm, height * mm))
    c.setTitle(layout["title"])
    p = sheets.Page(c, height)
    attendance = "attendance" in layout
    session = layout["attendance" if attendance else "cold_call"]
    instruction = ("Fill one circle per student. Check every row before scanning." if attendance else
                   "Fill one circle per student called. Leave uncalled rows blank.")
    size = len(layout["questions"])
    roster = f"{size} student" if size == 1 else f"{size} students"
    for page in range(1, layout["n_pages"] + 1):
        sheets.draw_identifiers(p, layout, PACKET, page)
        p.text(28, 16, "Attendance" if attendance else "Cold calling", 21, bold=True)
        p.text(86, 16, session["date"], 15, gray=.25)
        p.text(28, 23, f"{roster}    /    Page {page} of {layout['n_pages']}", 10)
        p.text(16, 32, instruction, 11)
        p.text(24, 44, "No.", 9, bold=True, align="right")
        p.text(28, 44, "Student", 10, bold=True)
        for (x, _), label in zip(layout["questions"][0]["bubbles"], layout["questions"][0]["options"]):
            p.text(x, 44, label, 10, bold=True, align="center")
        c.setLineWidth(1)
        for left, right in [(15, width/2-4), (width/2+4, width-15)]:
            c.line(p.X(left), p.Y(sheets.GRID_TOP), p.X(right), p.Y(sheets.GRID_TOP))
        for q in sheets.on_page(layout["questions"], page):
            y = q["bubbles"][0][1]
            p.text(24, y+1.3, str(q["number"]), 10, gray=.4, align="right")
            p.text(28, y+1.3, q["text"], 11, max_w=71)
            for (x, by), label in zip(q["bubbles"], q["labels"]):
                p.bubble(x, by, False, label)
            c.setStrokeGray(.77)
            c.setLineWidth(.5)
            c.line(p.X(15), p.Y(q["bottom"]), p.X(width-15), p.Y(q["bottom"]))
        draw_brand(c, 28, 16)
        p.text(width-28, height-16, f"{layout['title']}   /   {layout['survey_id']}   /   {page} of {layout['n_pages']}",
               8, gray=.35, align="right")
        c.showPage()
    c.save()


def entries(folder, layout, raw):
    """Read reviewed answers by stable student ID, without parsing spreadsheet-formatted IDs."""
    session = layout.get("attendance") or layout["cold_call"]
    records = folder.load("results", "results.json")
    record = records[0] if records else {}
    seen = raw["pages_seen"][PACKET]
    for student, q in zip(session["order"], layout["questions"]):
        key = q["name"]
        if q["page"] not in seen:
            status = "Missing page"
        elif key in record["needs_review"]:
            status = "Needs review"
        else:
            status = record["answer"][key] or ("Unmarked" if "attendance" in layout else "Uncalled")
        yield student, q, status


def report(folder, layout, raw, summary):
    kind = "attendance" if "attendance" in layout else "cold_call"
    session = layout[kind]
    rows, counts, missing = [], Counter(), []
    for student, q, status in entries(folder, layout, raw):
        if status == "Missing page":
            missing.append(dict(student_id=student["id"], name=student["name"], status=f"missing page {q['page']}"))
        rows.append([session["date"], q["number"], cell(student["id"]), cell(student["name"]), status])
        counts[status] += 1
    path = folder.path("results", kind.replace("_", "-") + ".csv")
    reader.write_csv(path, ["date", "position", "student_id", "name", "status"], rows)
    reader.write_csv(summary["files"]["missing"], ["student_id", "name", "status"],
                     [[cell(s["student_id"]), cell(s["name"]), s["status"]] for s in missing])
    seen = raw["pages_seen"][PACKET]
    summary["packet_count"] = int(bool(seen))
    summary["files"][kind] = str(path)
    summary[kind] = {"date": session["date"], "counts": dict(counts), "csv": str(path),
                            "missing_pages": sorted(set(range(1, layout["n_pages"]+1)) - set(seen))}
    summary.update(students_on_roster=len(rows), students_read=len(rows)-len(missing),
                   students_missing_or_incomplete=missing)
    steps = []
    if summary["answers_needing_review"]:
        steps.append(f"bubblesheet review --project {folder.root}")
    if missing:
        steps.append("Include the missing roster pages and read all scans together.")
    summary["next_steps"] = steps or [f"Review the class record in {path}."]
