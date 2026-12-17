"""BubbleSheet by Expected Parrot

Build paper exams from EDSL surveys and grade local scans or Expected Parrot Humanize uploads.
Every invocation prints exactly one JSON envelope on stdout.

  {"status": "ok", "data": {...}, "warnings": [...]}
  {"status": "error", "error": {"code": "...", "message": "...", "suggestion": "..."}}

`data.next_steps` says what to run next. `bubblesheet commands` lists everything.
"""
import argparse
import contextlib
import csv
from datetime import datetime, timezone
import json
import shutil
import sys
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import __version__, diagrams, fields, grids, groups, plots, series
from .forms import printed_questions, settings, page_count
from .envelope import (BubbleError, EXIT_NOT_FOUND, EXIT_USAGE, EXIT_VALIDATION, emit_error, emit_ok)
from .project import Project
from .rulers import continuous

COMMANDS = [
    ("guide", "Build a real exam from survey.ep, review the PDF, and collect pages through EP Humanize."),
    ("demo", "Create a local practice quiz for three fictional students in a new project."),
    ("setup", "One step: import survey + roster (+ key), build sheets, build the upload survey. Add --deploy to publish it."),
    ("import-survey", "Import an EDSL survey (.ep, JSON from Survey.to_dict(), or --coop UUID) into the project."),
    ("import-roster", "Import the student list (JSON or CSV with id and name)."),
    ("course", "Create or update a course roster and link existing assignments."),
    ("course-report", "Summarize course assignments, attendance and participation by student."),
    ("attendance", "Print a dated alphabetical roster with Present, Absent, Late and Excused bubbles."),
    ("cold-call", "Print a dated, shuffled roster with four response bubbles per student. Local only."),
    ("groups", "Preview random or named groups, or show the current shared packets. No files changed."),
    ("feedback", "Create reusable 4 × 6 restaurant comment cards, collect photos and report guest ratings."),
    ("peer-feedback", "Build individual paper feedback sheets. Use --deploy for one class upload link or --fetch to read ratings."),
    ("import-key", "Import and validate a JSON answer key by original question name."),
    ("build-sheets", "Build sheets and handout, or use --submit-qr after deploy for a copy with personal upload codes."),
    ("build-upload-survey", "Build the EDSL survey with one upload per page, optional follow-up questions and a roster. Local only."),
    ("deploy", "Publish the Humanize upload survey and export one private link per student or group. Network + API key."),
    ("fetch", "Download student photos and any post-upload answers. Network + API key."),
    ("check-photo", "Accept / retake verdict for a single photo."),
    ("read", "Read photos or scans, apply corrections and the key, write results/."),
    ("review", "List answers the reader was unsure about (with image paths)."),
    ("correct", "Record a reviewed answer with its source and regrade."),
    ("preflight", "Pilot the exam with synthetic EDSL agents. With --model, sends exam content and profiles to Expected Parrot."),
    ("export-edsl", "Regenerate native EDSL Results locally in results/responses.ep."),
    ("grade", "Re-run reporting from the last read (after import-key or corrections). No images re-read."),
    ("transcribe", "Transcribe local handwriting crops via an EDSL vision model or import reviewed text."),
    ("grade-written", "Score transcripts or diagram crops against a rubric with an EDSL model. Returns draft scores for review."),
    ("status", "Where the project stands and what to do next."),
    ("simulate", "Testing only: fake a stack of scans or phone photos with known answers and score the reader on them."),
    ("commands", "List commands."),
]


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise BubbleError("USAGE_ERROR", message, suggestion="Run: bubblesheet commands   or   bubblesheet <command> --help",
                          exit_code=EXIT_USAGE)

    def print_help(self, file=None):
        raise _Help(self.format_help())


class _Help(Exception):
    pass


def _read_json(path, what):
    p = Path(path)
    if not p.exists():
        raise BubbleError("NOT_FOUND", f"{what} file {p} not found", exit_code=EXIT_NOT_FOUND)
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise BubbleError("VALIDATION_ERROR", f"{p} is not valid JSON: {e}", exit_code=EXIT_VALIDATION)


# ------------------------------------------------------------------ commands
def cmd_commands(a, pr):
    return {"version": __version__, "commands": [{"name": n, "summary": s} for n, s in COMMANDS],
            "global_options": ["--project DIR (default: current directory)"],
            "envelope": {"ok": {"status": "ok", "data": {}, "warnings": []},
                         "error": {"status": "error", "error": {"code": "", "message": "", "suggestion": ""}}},
            "exit_codes": {"0": "ok", "1": "error", "2": "usage", "3": "not found / not ready", "4": "auth",
                           "5": "validation", "6": "remote"}}, []


def cmd_feedback(a, pr):
    from . import feedback
    return feedback.run(a, pr)


def cmd_status(a, pr):
    if pr.path("feedback.json").exists():
        from . import feedback
        return feedback.status(pr), []
    if pr.path("course.json").exists():
        from . import course
        return course.status(pr), []
    return pr.status(), []


def cmd_course(a, pr):
    from . import course, sheets
    if a.weight is not None and not a.add_project:
        sheets.die("Use --weight with --add-project.")
    roster = sheets.load_roster(_load_roster_file(a.roster)) if a.roster else None
    course.configure(pr, roster, a.title)
    if a.add_project or a.remove_project:
        course.link(pr, Project(a.add_project or a.remove_project), a.weight, remove=bool(a.remove_project))
    return course.status(pr), []


def cmd_course_report(a, pr):
    from . import course
    return course.report(pr, a.below, a.assignment)


def cmd_guide(a, pr):
    guide = "WRITTEN_GRADING.md" if a.written else "SKILL.md"
    instructions = resources.files("bubblesheet.guides").joinpath(guide).read_text(encoding="utf-8")
    return {"version": __version__, "instructions": instructions}, []


def cmd_demo(a, pr):
    # Never let practice data replace a real exam or a previous run.
    try:
        pr.root.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise BubbleError("VALIDATION_ERROR", f"{pr.root} already exists",
                          suggestion="Run bubblesheet demo --project NEW_FOLDER with an unused name.",
                          exit_code=EXIT_VALIDATION)
    inputs = resources.files("bubblesheet.quickstart")
    with contextlib.ExitStack() as stack:
        if a.problem_set:
            config = stack.enter_context(resources.as_file(inputs.joinpath("practice-options.json")))
            args = ["setup", "--title", "Consumer choice / Budget constraints", "--no-handout",
                    "--paper-options", str(config)]
        elif a.all_types:
            config = stack.enter_context(resources.as_file(inputs.joinpath("types-diagrams.json")))
            args = ["setup", "--title", "Coffee markets and consumer choice", "--no-handout", "--diagrams", str(config)]
        elif a.written:
            config = stack.enter_context(resources.as_file(inputs.joinpath("written-lines.json")))
            args = ["setup", "--title", "The economics of opportunity cost", "--no-handout", "--lines", str(config)]
        elif a.numerical:
            config = stack.enter_context(resources.as_file(inputs.joinpath("numerical-rulers.json")))
            args = ["setup", "--title", "Numbers on a line", "--inline-bubbles", "--no-handout", "--rulers", str(config)]
        else:
            args = ["setup", "--title", "Marketplace Economics", "--sample", "5", "--seed", "42",
                    "--shuffle-questions", "--shuffle-options", "--inline-bubbles" if a.inline_bubbles else "--include-questions"]
        prefix = ("practice-" if a.problem_set else "types-" if a.all_types else
                  "written-" if a.written else "numerical-" if a.numerical else "")
        for name in ("survey", "roster", "key"):
            filename = ("" if name == "roster" else prefix) + name + ".json"
            path = stack.enter_context(resources.as_file(inputs.joinpath(filename)))
            args.extend(["--" + name, str(path)])
        data, warnings = cmd_setup(build_parser().parse_args(args), pr)
        if a.written or a.all_types or a.problem_set:
            source = prefix + "rubric.json"
            rubric = json.loads(inputs.joinpath(source).read_text(encoding="utf-8"))
            data["practice_rubric"] = pr.save(rubric, "rubric.json")
        if a.written:
            examples = json.loads(inputs.joinpath("written-answers.json").read_text(encoding="utf-8"))
            data["practice_answers"] = pr.save(examples, "practice-answers.json")
    data["next_steps"] = ["Show the instructor the generated PDF and get feedback."]
    return data, warnings


def _read_survey(path):
    if Path(path).suffix.lower() != ".ep":
        return _read_json(path, "survey")
    from edsl import Survey
    try:
        return Survey.load(str(path)).to_dict()
    except Exception as exc:
        raise BubbleError("VALIDATION_ERROR", f"Cannot open the EDSL Survey package {path}.",
                          exit_code=EXIT_VALIDATION) from exc


def cmd_import_survey(a, pr):
    from . import sheets
    warnings = []
    if a.coop:
        from .humanize import _edsl, _remote
        edsl = _edsl()
        data = _remote(lambda: edsl.Survey.pull(a.coop), "pulling the survey from Expected Parrot").to_dict()
    elif a.survey:
        data = _read_survey(a.survey)
    else:
        raise BubbleError("USAGE_ERROR", "give --survey FILE or --coop UUID", exit_code=EXIT_USAGE)
    if a.paper_options:
        if isinstance(data, list):
            data = {"questions": data}
        data["bubblesheet_options"] = _read_json(a.paper_options, "paper options")
    if a.diagrams:
        if isinstance(data, list):
            data = {"questions": data}
        data["bubblesheet_diagrams"] = diagrams.embed(_read_json(a.diagrams, "diagram settings"),
                                                       Path(a.diagrams).parent)
    if a.rulers:
        if isinstance(data, list):
            data = {"questions": data}
        data["bubblesheet_rulers"] = _read_json(a.rulers, "ruler settings")
    if a.lines:
        if isinstance(data, list):
            data = {"questions": data}
        data["bubblesheet_lines"] = _read_json(a.lines, "line counts")
    questions, skipped, _ = sheets.load_questions(data)
    from .native import save_survey
    try:
        native_file = save_survey(data, pr.path("survey.ep"))
    except Exception as exc:
        raise BubbleError("VALIDATION_ERROR", f"Cannot save survey.ep ({type(exc).__name__}).",
                          suggestion="Supply a valid EDSL Survey .ep file or Survey.to_dict() JSON.",
                          exit_code=EXIT_VALIDATION) from exc
    warnings.extend(sheets.question_warnings(questions))
    pr.save(data, "survey.json")
    if a.title or not pr.meta.get("title"):
        pr.update_meta(title=a.title or "Answer sheet")
    types = {}
    for q in questions:
        types[q["type"]] = types.get(q["type"], 0) + 1
    sections = {q["section"]: {"instructions": list(q["instructions"]), "parts": q["part_count"]}
                for q in questions if q.get("part_number") == 1}
    return {"sections": sections, "paper_options": data.get("bubblesheet_options", {}) if isinstance(data, dict) else {},
            "questions_on_sheet": len(questions), "by_type": types, "skipped": skipped,
            "max_options": max((len(q["options"]) for q in questions if q["type"] != "numerical"), default=0),
            "ruler_steps": {q["name"]: q["ruler_step"] for q in questions if q["type"] == "numerical"},
            "saved": native_file, "paper_source": str(pr.path("survey.json")),
            "next_steps": pr.status()["next_steps"]}, warnings


def _load_roster_file(path):
    p = Path(path)
    if not p.exists():
        raise BubbleError("NOT_FOUND", f"roster file {p} not found", exit_code=EXIT_NOT_FOUND)
    if p.suffix.lower() == ".csv":
        with open(p, newline="", encoding="utf-8-sig") as f:
            rows = [{k.strip().lower(): (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]
        if not rows:
            raise BubbleError("VALIDATION_ERROR", "the roster CSV has no rows", exit_code=EXIT_VALIDATION)
        if not ({"name", "student_name"} & set(rows[0])):
            raise BubbleError("VALIDATION_ERROR", f"the roster CSV needs a 'name' column (found: {', '.join(rows[0])})",
                              suggestion="Columns: id,name  (id is optional; ids are generated if absent)",
                              exit_code=EXIT_VALIDATION)
        return rows
    return _read_json(p, "roster")


def cmd_import_roster(a, pr):
    from . import sheets
    students = sheets.load_roster(_load_roster_file(a.roster))
    warnings = []
    names = [s["name"] for s in students]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        warnings.append("students share a name (ids keep them apart): " + ", ".join(dup))
    pr.save(students, "roster.json")
    return {"students": len(students), "first": students[:3], "saved": str(pr.path("roster.json")),
            "next_steps": pr.status()["next_steps"]}, warnings


def _packets(a, students, old):
    named = _read_json(a.groups, "groups") if a.groups else None
    if a.groups and named is None:
        groups.invalid("Expected a list or mapping of groups.")
    return groups.plan(students, old, size=a.group_size, seed=a.group_seed, named=named,
                       individual=a.individual, history=getattr(a, "pair_counts", None))


def _roster(a, pr):
    from . import sheets
    return sheets.load_roster(_load_roster_file(a.roster) if a.roster else
                              pr.load("roster.json", required="Pass --roster FILE or import a roster first."))


def cmd_meeting(a, pr):
    from . import cold_call, course
    warnings, priority = [], None
    day = cold_call.class_date(a.date)
    roster = _roster(a, pr)
    if pr.path("course.json").exists():
        course.check_students(course.load(pr), roster)
    if a.least_called:
        priority = course.priority(pr, day, warnings)
    return cold_call.build(pr, roster, day, a.seed, a.paper, a.output, priority=priority,
                           attendance=a.command == "attendance"), warnings


def cmd_groups(a, pr):
    if a.rotate:
        from . import course
        if a.roster:
            groups.invalid("Use the course roster for --rotate.")
        a.pair_counts = course.pair_counts(pr)
    roster = _roster(a, pr)
    packets, settings = _packets(a, roster, pr.load("sheets", "layout.json"))
    steps = ["Use --groups FILE or --group-size N to preview teams."]
    if settings:
        flags = (f"--group-size {settings['size']} --group-seed {settings['seed']}" if settings["mode"] == "random"
                 else "--groups FILE")
        if settings.get("rotate") and pr.path("course.json").exists():
            steps = [f"Use {flags} --rotate --course {pr.root} on setup with a new project folder."]
        elif settings.get("rotate"):
            steps = ["Reprint the existing teams with build-sheets, omitting group options."]
        else:
            steps = [f"Use {flags} on setup or build-sheets to apply this assignment."]
    return {"students": len(roster), "grouping": settings, "groups": packets if settings else [],
            "assignment": {g["name"]: [m["id"] for m in g["members"]] for g in packets} if settings else {},
            "packets": len(packets), "next_steps": steps}, []


def cmd_peer_feedback(a, pr):
    from . import peer_feedback
    folder, data, warnings = peer_feedback.prepare(pr, fetch=a.fetch, questions=a.question)
    if a.deploy:
        data.update(peer_feedback.deploy(folder))
    elif a.fetch:
        fetched, issues = cmd_fetch(a, folder)
        warnings.extend(issues)
        reading, issues = cmd_read(argparse.Namespace(inputs=[], overlays=False), folder)
        warnings.extend(issues)
        data.update(reading["peer_feedback"], photos_saved=fetched["photos_saved"],
                    students_missing_or_incomplete=reading["students_missing_or_incomplete"],
                    answers_needing_review=reading["answers_needing_review"],
                    unusable_inputs=reading["unusable_inputs"], notes=reading["notes"], next_steps=reading["next_steps"])
    return data, warnings


def _form_keys(pr, layout, key):
    from .reader import write_form_keys
    return write_form_keys(layout, key, pr.path("grading", f"forms-{layout['survey_id']}.csv"))


def _legacy_rulers(pr):
    """Keep old grading IDs and discrete answers for pre-continuous reprints."""
    layout = pr.load("sheets", "layout.json")
    return bool(layout and layout.get("version") == 4 and
                any(q["type"] == "numerical" for q in layout["questions"]) and
                pr.path("survey.json").stat().st_mtime <= pr.path("sheets", "layout.json").stat().st_mtime)


def cmd_import_key(a, pr):
    from . import reader, sheets
    key = _read_json(a.key, "answer key")
    if not isinstance(key, dict):
        raise BubbleError("VALIDATION_ERROR", "the answer key must be a JSON object {question_name: answer}",
                          exit_code=EXIT_VALIDATION)
    survey = pr.load("survey.json", required="Run: bubblesheet import-survey first")
    questions, _, _ = sheets.load_questions(survey, _legacy_rulers(pr))
    by_name = {q["name"]: q for q in questions}
    warnings = []
    unknown = [n for n in key if n not in by_name]
    if unknown:
        warnings.append("key entries for questions that are not on the sheet (ignored): " + ", ".join(unknown))
    for n, v in key.items():
        if n in by_name:
            idx = reader.grading_key(by_name[n], v)
            if continuous(by_name[n]) and by_name[n]["ruler_decimals"] is None and not idx[1]:
                warnings.append(f"{n} requires an exact match on an unrounded scan. "
                                "Consider a grading tolerance or ruler_decimals for measurement error.")
            if by_name[n]["type"] not in grids.TYPES | series.TYPES | {"numerical", "digits", "plot"} and not by_name[n]["multi"] and len(idx) != 1:
                raise BubbleError("VALIDATION_ERROR", f"key for {n} has {len(idx)} answers but it is a choose-one question",
                                  exit_code=EXIT_VALIDATION)
    missing = [q["name"] for q in questions if q["type"] not in fields.WRITTEN and q["name"] not in key]
    if missing:
        warnings.append(f"{len(missing)} question(s) have no key and will not be graded: " + ", ".join(missing[:15]))
    pr.save(key, "key.json")
    nxt = ["bubblesheet grade"] if pr.path("results", "raw.json").exists() else pr.status()["next_steps"]
    data = {"keyed_questions": len(key) - len(unknown), "unkeyed_questions": missing,
            "saved": str(pr.path("key.json")), "next_steps": nxt}
    layout = pr.load("sheets", "layout.json")
    if layout and "forms" in layout and layout["questions"] == questions:
        data["form_keys"] = _form_keys(pr, layout, key)
    return data, warnings


def _submission_sheets(pr, include_questions, duplex=None, cover=None):
    from . import sheets
    deployment = pr.meta.get("humanize", {})
    uuid = deployment.get("uuid")
    path = pr.path("upload", "links.csv")
    if not uuid or not path.is_file():
        raise BubbleError("NOT_READY", "personal upload links are missing",
                          suggestion="Run bubblesheet deploy" + (f" --uuid {uuid}" if uuid else ""),
                          exit_code=EXIT_NOT_FOUND)
    layout = pr.layout()
    if cover is not None:
        layout["cover_instructions"] = cover
    if pr.status()["sheets_out_of_date"] or deployment.get("form_id") != layout["survey_id"]:
        raise BubbleError("VALIDATION_ERROR", "the sheets must match the current roster, survey and deployment",
                          exit_code=EXIT_VALIDATION)
    roster = {s["id"]: s["name"] for s in layout["students"]}
    links, tokens = {}, set()
    with path.open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            sid, url = row.get("student_id"), row.get("url") or ""
            try:
                parsed = urlsplit(url)
                query = parse_qs(parsed.query)
            except ValueError:
                sheets.die("invalid personal upload URL")
            token = query.get("token", [])
            if (sid not in roster or sid in links or row.get("student_name") != roster[sid]
                    or parsed.scheme != "https" or parsed.netloc not in ("expectedparrot.com", "www.expectedparrot.com")
                    or parsed.path != f"/respond/human-surveys/{uuid}" or "save_response" in query
                    or len(token) != 1 or token[0] in tokens):
                sheets.die("invalid or duplicate personal link for this roster and deployment")
            links[sid] = url
            tokens.add(token[0])
    if links.keys() != roster.keys():
        sheets.die("missing personal links for one or more students")
    pdf = pr.path("sheets", "quiz-submit.pdf" if include_questions else "sheets-submit.pdf")
    duplex = pr.meta.get("duplex", layout.get("duplex", False)) if duplex is None else duplex
    sheets.write_sheets(dict(layout, post_upload_questions=deployment.get("post_upload_questions")),
                        pdf, include_questions, links, duplex=duplex)
    files = {"sheets": str(pdf)}
    if pr.meta.get("handout", pr.path("sheets", "questions.pdf").exists()):
        handout = pr.path("sheets", "questions-submit.pdf")
        sheets.draw_handout(handout, dict(layout, duplex=duplex),
                            sheets.letter if layout["paper"] == "letter" else sheets.A4, draft=False)
        files["handout"] = str(handout)
    owner = "group" if layout.get("grouping") else "student"
    return {"files": files, "form_id": layout["survey_id"], "print_ready": True,
            "questions_on_sheet": include_questions, "inline_bubbles": "inline_blocks" in layout,
            **sheets.print_counts(layout, duplex),
            "print_instructions": ("Print duplex, flip on long edge" if duplex else "Print single-sided") +
                                  f" at 100%. Keep links private. Give each {owner} only their own pages. "
                                  "Upload every numbered answer page in one Humanize submission. Skip covers and spacers.",
            "next_steps": pr.status()["next_steps"]}, []


def _cover_instructions(a):
    text = a.cover_page
    if a.cover_file:
        try:
            text = Path(a.cover_file).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            raise BubbleError("VALIDATION_ERROR", f"Cannot read cover instructions: {exc}",
                              exit_code=EXIT_VALIDATION) from exc
    if text is None:
        return None
    if text is False:
        return ""
    if not text.strip():
        raise BubbleError("VALIDATION_ERROR", "Cover instructions cannot be empty.",
                          suggestion="Use --cover-page for the default instructions or --no-cover-page to remove it.",
                          exit_code=EXIT_VALIDATION)
    return text.strip()


def cmd_build_sheets(a, pr):
    from . import sheets
    old = pr.load("sheets", "layout.json")
    cover = _cover_instructions(a)
    if cover is None:
        cover = (old or {}).get("cover_instructions")
    duplex = a.duplex if a.duplex is not None else pr.meta.get("duplex", False)
    was_inline = bool(old and "inline_blocks" in old)
    placement = a.placement or ("inline" if was_inline else "grid")
    inline = placement == "inline"
    include = placement != "grid"
    design = settings((old or {}).get("randomization"), a.shuffle_questions, a.shuffle_options,
                      a.sample, a.seed, a.no_randomization)
    if a.submit_qr:
        if a.groups or a.group_size is not None or a.group_seed is not None or a.individual:
            groups.invalid("--submit-qr reuses the deployed groups. Choose groups before deployment.")
        if inline != was_inline:
            raise BubbleError("VALIDATION_ERROR", "--submit-qr cannot change bubble positions. "
                              "Choose the layout before creating and deploying the upload survey.", exit_code=EXIT_VALIDATION)
        if design != (old or {}).get("randomization"):
            raise BubbleError("VALIDATION_ERROR", "--submit-qr reprints the existing assignments. "
                             "Build the new forms before deployment.", exit_code=EXIT_VALIDATION)
        if a.paper:
            raise BubbleError("USAGE_ERROR", "--submit-qr uses the existing layout. Omit --paper.",
                              exit_code=EXIT_USAGE)
        data, warnings = _submission_sheets(pr, include, duplex, cover)
        pr.update_meta(duplex=duplex)
        return data, warnings
    survey = pr.load("survey.json", required="Run: bubblesheet import-survey --survey FILE")
    roster = pr.load("roster.json", required="Run: bubblesheet import-roster --roster FILE")
    students, grouping = _packets(a, roster, old)
    paper = a.paper or pr.meta.get("paper") or "letter"
    post_upload = getattr(a, "post_upload_questions", None)
    if post_upload is None:
        from . import humanize
        post_upload = humanize.followups(pr.load("upload", "upload_survey.json", default={}))
    data = sheets.build(survey, students, pr.path("sheets"), pr.meta.get("title", "Answer sheet"), paper,
                        handout=not a.no_handout, include_questions=include, randomization=design,
                        inline_bubbles=inline if a.placement or was_inline else None, legacy_rulers=_legacy_rulers(pr),
                        duplex=duplex, collection_mode=pr.meta.get("collection_mode", "humanize"),
                        cover_instructions=cover, post_upload_questions=bool(post_upload), grouping=grouping)
    pr.update_meta(paper=paper, duplex=duplex, questions_on_sheet=data["questions_on_sheet"], handout=not a.no_handout)
    warnings = sheets.question_warnings(pr.layout()["questions"])
    if design:
        data["files"]["form_keys"] = _form_keys(pr, pr.layout(), pr.load("key.json", default={}))
    if design and not data["questions_on_sheet"] and a.no_handout:
        warnings.append("No personalized handouts generated. Supply each student the exact order from sheets/layout.json.")
    if old and old["survey_id"] != data["form_id"]:
        warnings.append(f"the form changed ({old['survey_id']} -> {data['form_id']}): sheets printed earlier "
                        "cannot be read with this project any more")
    if old and pr.meta.get("humanize", {}).get("uuid") and (
            old["n_pages"] != data["pages_per_student"] or old["students"] != students):
        warnings.append("the roster or page count changed after the upload survey was deployed; "
                        "rebuild and redeploy it (build-upload-survey, deploy --force)")
    if pr.path("results", "raw.json").exists():
        warnings.append("results/ holds a reading made with the previous sheets")
    data["print_instructions"] = ("Print duplex, flip on long edge" if duplex else "Print single-sided") + \
        " at 100% scale (actual size, not fit-to-page)."
    if not data["print_ready"]:
        data["print_instructions"] += " DRAFT - NOT READY TO PRINT. Deploy, then review the final Scan to complete PDF."
    if cover:
        data["print_instructions"] += " Keep covers on top until the start. Skip covers when uploading or scanning."
    if grouping:
        data["print_instructions"] += " Give each group one packet. Check every printed member name."
        if any(len(g["members"]) == 1 for g in students):
            warnings.append("At least one group has only one student. Check the assignment with bubblesheet groups.")
    if data["pages_per_student"] > 1:
        warnings.append("Multi-page exam: confirm inline bubbles versus a separate answer sheet with the instructor. "
                        "A separate grid may fit on one page; writing and other special formats require inline pages. "
                        "Upload all numbered answer pages in one submission, excluding spacers and question-only handouts.")
    if data["writing_lines"]:
        data["print_instructions"] += " Write in the ruled areas and submit all pages, including continuations."
    elif data["ruler_steps"]:
        data["print_instructions"] += " Mark one X on each ruler as directed. Scan every page."
    elif inline:
        data["print_instructions"] += " Fill the bubbles beside the choices. Scan every numbered answer page."
    elif design and not a.no_handout:
        data["print_instructions"] += " Match each personalized handout to the student ID and form on the sheet."
    data["next_steps"] = pr.status()["next_steps"]
    return data, warnings


def _post_upload_questions(a, pr):
    from . import humanize
    if a.post_upload_questions:
        return humanize.parse_followups(_read_survey(a.post_upload_questions))
    if a.clear_post_upload_questions:
        return []
    previous = humanize.followups(pr.load("upload", "upload_survey.json", default={}))
    return humanize.parse_followups(previous) if previous else []


def cmd_build_upload_survey(a, pr):
    return _build_upload_survey(pr, _post_upload_questions(a, pr))


def _build_upload_survey(pr, questions):
    from . import humanize
    from .native import save_survey
    layout = pr.layout()
    try:
        survey, agents = humanize.build_upload_survey(layout, questions)
        native_file = save_survey(survey, pr.path("upload", "upload_survey.ep"))
    except BubbleError:
        raise
    except Exception as exc:
        raise BubbleError("VALIDATION_ERROR", f"Cannot build the EDSL upload survey ({type(exc).__name__}).",
                          suggestion="Check the post-upload questions and their EDSL definitions.",
                          exit_code=EXIT_VALIDATION) from exc
    files = {"upload_survey": pr.save(survey, "upload", "upload_survey.json"),
             "upload_survey_ep": native_file,
             "agent_list": pr.save(agents, "upload", "agent_list.json")}
    finish = "answer the follow-up questions, " if questions else ""
    warnings = []
    if pr.meta.get("humanize", {}).get("uuid"):
        warnings.append("Rebuilding only changes the local survey. Existing links still open the deployed version.")
    pr.update_meta(upload_form_id=layout["survey_id"])
    owner = "one group link per team" if layout.get("grouping") else "one personal link"
    return {"upload_questions": [f"page_{i}" for i in range(1, layout["n_pages"] + 1)],
            "post_upload_questions": [q.question_name for q in questions],
            "respondents": len(layout["students"]), "files": files,
            "note": f"Use {owner}, upload each numbered answer page to its matching field, "
                    f"{finish}and submit once. Skip covers, duplex spacers and question-only handouts.",
            "next_steps": ["bubblesheet deploy  (publishes on Expected Parrot; proceed when authorized)"]}, warnings


def cmd_deploy(a, pr):
    from . import humanize
    meta = pr.meta
    layout = pr.layout()
    existing = meta.get("humanize", {}).get("uuid")
    if a.uuid:
        if a.uuid == existing and meta["humanize"].get("form_id") != layout["survey_id"]:
            groups.invalid("The deployed survey belongs to a different form. Restore its layout before reprinting.")
        uuid, details = a.uuid, {"adopted": True}
        survey = pr.load("upload", "upload_survey.json", default={})
    elif existing and not a.force:
        raise BubbleError("ALREADY_DEPLOYED", f"this project already has an upload survey ({existing})",
                          suggestion="Use it (bubblesheet fetch), or pass --force to create a second one "
                                     "(students holding old links would upload to the old one).",
                          exit_code=EXIT_VALIDATION)
    else:
        survey = pr.load("upload", "upload_survey.json", required="Run: bubblesheet build-upload-survey")
        agents = pr.load("upload", "agent_list.json", required="Run: bubblesheet build-upload-survey")
        if meta.get("upload_form_id") != layout["survey_id"] and (layout.get("grouping") or meta.get("upload_form_id")):
            groups.invalid("The upload survey belongs to another form. Run build-upload-survey before deploying.")
        name = a.name or f"{meta.get('title', 'Answer sheet')} - sheet upload"
        uuid, details = humanize.deploy(survey, agents, name)
    names = [q["question_name"] for q in humanize.followups(survey)]
    if uuid == existing and a.uuid:
        names = meta["humanize"].get("post_upload_questions", names)
    pr.update_meta(humanize={"uuid": uuid, "details": details, "form_id": layout["survey_id"],
                             "post_upload_questions": names})
    warnings = []
    links = None
    try:
        links = humanize.export_links(uuid, pr.path("upload", "links.csv"))
    except BubbleError as e:
        warnings.append(f"survey deployed, but the personal links could not be exported: {e.message}. "
                        f"Retry with: bubblesheet deploy --uuid {uuid}")
    printable = None
    if links:
        printable, print_warnings = _submission_sheets(pr, pr.meta.get("questions_on_sheet", "inline_blocks" in pr.layout()))
        warnings.extend(print_warnings)
    owner = "group" if layout.get("grouping") else "student"
    return {"humanize_uuid": uuid, "links_file": links,
            "printable": printable,
            "links_are_sensitive": f"links.csv holds one private link per {owner}. Give each {owner} only their "
                                   "own link. Do not paste the file's contents into chat.",
            "next_steps": ["show the final PDFs in printable.files and verify the submission QR before printing; "
                           "earlier draft approval covered exam content only" if printable
                           else "export personal links and build-sheets --submit-qr before printing",
                           "after the exam: bubblesheet fetch, then bubblesheet read"]}, warnings


def cmd_fetch(a, pr):
    from . import humanize
    deployment = pr.meta.get("humanize", {})
    uuid = deployment.get("uuid")
    if not uuid:
        raise BubbleError("NOT_READY", "no upload survey has been deployed for this project",
                          suggestion="Run: bubblesheet deploy  (or put photos in uploads/ by hand and run read)",
                          exit_code=EXIT_NOT_FOUND)
    layout = pr.layout()
    if deployment.get("form_id", layout["survey_id"]) != layout["survey_id"]:
        groups.invalid("The deployment belongs to a different form. Restore its layout before fetching.")
    rows = humanize.fetch(uuid)
    uploads = pr.path("uploads")
    if uploads.exists():                 # the server holds every response, so start clean
        for f in uploads.iterdir():
            if f.is_file():
                f.unlink()
    manifest, warnings = humanize.save_uploads(rows, uploads)
    pr.save(manifest, "uploads", "manifest.json")
    answers_file = None
    if names := deployment.get("post_upload_questions"):
        answers_file = pr.save(humanize.post_upload_answers(rows, names), "upload", "post_upload_answers.json")
    students = {m["student_id"] for m in manifest.values() if m["student_id"]}
    roster = layout["students"]
    not_yet = [s for s in roster if s["id"] not in students]
    counts = {"students_who_uploaded": len(students), "students_with_no_upload": not_yet}
    if "peer_feedback" in layout:
        counts = {}  # The shared link has no identity. Read the page IDs first.
    if layout.get("grouping"):
        counts = {"groups_who_uploaded": len(roster) - len(not_yet), "groups_with_no_upload": not_yet,
                  "students_with_no_upload": [dict(m, group_id=g["id"]) for g in not_yet for m in g["members"]]}
    return {"photos_saved": len(manifest), **counts,
            "post_upload_answers": answers_file,
            "uploads_dir": str(uploads),
            "next_steps": ["bubblesheet read"]}, warnings


def cmd_check_photo(a, pr):
    from . import reader
    if not Path(a.photo).exists():
        raise BubbleError("NOT_FOUND", f"{a.photo} not found", exit_code=EXIT_NOT_FOUND)
    return reader.check_photo(pr.layout(), a.photo), []


def _report(pr, raw, require_edsl=False):
    from . import reader
    layout = pr.layout()
    try:
        summary, review, warnings = reader.report(layout, raw, pr.path("results"), key=pr.load("key.json"),
                                                  corrections=pr.load(pr.corrections_file(layout), default={}))
    except ValueError as e:
        raise BubbleError("VALIDATION_ERROR", str(e), exit_code=EXIT_VALIDATION)
    if "peer_feedback" in layout:
        from . import peer_feedback
        summary["peer_feedback"] = peer_feedback.report(pr, layout)
    elif "cold_call" in layout or "attendance" in layout:
        from . import cold_call
        cold_call.report(pr, layout, raw, summary)
    elif not summary["graded"] and any(q["type"] not in fields.WRITTEN for q in layout["questions"]):
        warnings.append("no answer key imported: answers are captured but not graded")
    from . import native
    try:
        summary["files"].update(native.export(pr))
    except Exception as exc:
        # The CSV/JSON report must remain usable even for custom or legacy survey JSON.
        pr.path("results", "responses.ep").unlink(missing_ok=True)
        pr.path("results", "assignments.csv").unlink(missing_ok=True)
        reason = str(exc) if isinstance(exc, BubbleError) else type(exc).__name__
        if require_edsl:
            raise BubbleError("EXPORT_ERROR", reason, exit_code=EXIT_VALIDATION) from exc
        warnings.append(f"Native EDSL export unavailable: {reason}")
    if "cold_call" in layout or "attendance" in layout:
        return summary, review, warnings
    nxt = []
    if "peer_feedback" in layout:
        if summary["answers_needing_review"]:
            nxt.append(f"bubblesheet review --project {pr.root}")
        if summary["students_missing_or_incomplete"]:
            nxt.append("Request missing feedback pages, then fetch again from the group project.")
        summary["next_steps"] = nxt or ["Review the private peer feedback summary. Group grades are unchanged."]
        return summary, review, warnings
    if summary["answers_needing_review"]:
        nxt.append("bubblesheet review  (inspect crops; resolve clear marks with correct --source agent --note; ask the instructor about ambiguous marks)")
    if summary["students_missing_or_incomplete"]:
        nxt.append("pull the paper sheets of students_missing_or_incomplete, scan or photograph them, "
                   "add the files to uploads/ and run read again")
    if summary.get("written"):
        from .writing import next_steps
        nxt.extend(next_steps(summary["written"]))
    if not summary["graded"] and any(q["type"] not in fields.WRITTEN for q in layout["questions"]):
        nxt.append("bubblesheet import-key --key KEY.json  (then grade)")
    summary["next_steps"] = nxt or ["done: share results/responses.csv with the instructor"]
    return summary, review, warnings


def cmd_read(a, pr):
    from . import reader
    layout = pr.layout()
    inputs = a.inputs or [str(pr.path("uploads"))]
    if not a.inputs and not pr.path("uploads").exists():
        raise BubbleError("NOT_READY", "nothing to read: uploads/ does not exist and no input was given",
                          suggestion="Run bubblesheet fetch, or pass a scan: bubblesheet read SCAN.pdf",
                          exit_code=EXIT_NOT_FOUND)
    manifest = pr.load("uploads", "manifest.json", default={}) if not a.inputs else {}
    raw = reader.scan(layout, inputs, pr.path("results"), overlays=a.overlays, manifest=manifest)
    pr.save(raw, "results", "raw.json")
    summary, _, warnings = _report(pr, raw)
    if raw["inputs"] == 0:
        warnings.append("no images or PDFs were found in the input")
    return summary, warnings


def cmd_written(a, pr):
    from . import writing
    a.student = groups.packet_id(pr.layout(), a.student)
    if a.command == "transcribe":
        changed = writing.transcribe(pr, a)
    else:
        changed = writing.grade(pr, a, _read_json(a.rubric, "written rubric"))
    summary, _, warnings = _report(pr, pr.load("results", "raw.json"))
    return {"updated": changed, "written": summary["written"], "files": summary["files"],
            "next_steps": summary["next_steps"]}, warnings


def cmd_preflight(a, pr):
    from .preflight import run
    profiles = _read_json(a.profiles, "synthetic profiles") if a.profiles else None
    return run(pr, a.model, a.respondents, profiles, a.plan, a.reuse, a.compare)


def cmd_export_edsl(a, pr):
    raw = pr.load("results", "raw.json", required="Run: bubblesheet read")
    summary, _, warnings = _report(pr, raw, require_edsl=True)
    return {"path": summary["files"]["edsl_results"], "assignments": summary["files"]["assignments"],
            "rows": summary.get("packet_count", summary["students_read"]),
            "missing_or_incomplete": summary["students_missing_or_incomplete"],
            "answers_needing_review": summary["answers_needing_review"]}, warnings


def cmd_grade(a, pr):
    raw = pr.load("results", "raw.json", required="Run: bubblesheet read")
    summary, _, warnings = _report(pr, raw)
    return summary, warnings


def cmd_review(a, pr):
    raw = pr.load("results", "raw.json", required="Run: bubblesheet read")
    summary, review, warnings = _report(pr, raw)
    if a.student:
        sid = groups.packet_id(pr.layout(), a.student)
        review = [r for r in review if r["student_id"] == sid]
    total = len(review)
    return {"pending": total, "showing": min(total, a.limit), "items": review[:a.limit],
            "how_to_resolve": "Inspect each saved crop. Resolve a clear mark with bubblesheet correct "
                              "--student ID --question N --answer B --source agent --note 'visual evidence'. "
                              "Ask the instructor only when the evidence is ambiguous; use --source instructor for their answer. "
                              "Use A+C for several, a number for a ruler, JSON for grids, plots or linked rulers, - for blank. "
                              "Use transcribe --text-file for handwriting.",
            "next_steps": ["bubblesheet correct ..."] if total else ["nothing to review"]}, warnings


def cmd_correct(a, pr):
    from . import reader
    if a.source == "agent" and not (a.note or "").strip():
        raise BubbleError("VALIDATION_ERROR", "Agent corrections require --note describing the visual evidence.",
                          exit_code=EXIT_VALIDATION)
    layout = pr.layout()
    a.student = groups.packet_id(layout, a.student)
    raw = pr.load("results", "raw.json", required="Run: bubblesheet read")
    if raw["form_id"] != layout["survey_id"]:
        raise BubbleError("VALIDATION_ERROR", "scan results belong to a different form", exit_code=EXIT_VALIDATION)
    if a.student not in raw["picked"]:
        raise BubbleError("VALIDATION_ERROR", f"no student {a.student!r} on the roster", exit_code=EXIT_VALIDATION)
    assigned = printed_questions(layout, a.student)
    q = next((q for q in assigned if str(q["number"]) == a.question or q["name"] == a.question), None)
    if q is None:
        raise BubbleError("VALIDATION_ERROR", f"no question {a.question!r} on this sheet", exit_code=EXIT_VALIDATION)
    if q["type"] in fields.WRITTEN:
        raise BubbleError("VALIDATION_ERROR", "Use transcribe --text-file for handwriting or review the diagram crop.",
                          exit_code=EXIT_VALIDATION)
    if q["name"] not in raw["picked"][a.student]:
        raise BubbleError("VALIDATION_ERROR", f"student {a.student} has no readable page with question {q['number']}",
                          exit_code=EXIT_VALIDATION)
    try:
        idx = reader.parse_letters(q, a.answer)
    except ValueError as e:
        valid = f"{q['labels'][0]} to {q['labels'][-1]}" if continuous(q) else ", ".join(q["labels"])
        if q["type"] in series.TYPES:
            valid = "JSON object with keys " + ", ".join(q["series"])
        elif q["type"] == "plot":
            valid = "JSON coordinates or line coefficients"
        elif q["type"] in grids.TYPES:
            valid = "JSON with original option values " + json.dumps(q["options"])
        hint = ", A+C style for several" if q["multi"] else ""
        raise BubbleError("VALIDATION_ERROR", f"{e}; valid: {valid}{hint}, - for blank",
                          exit_code=EXIT_VALIDATION)
    if q["type"] not in grids.TYPES | series.TYPES | {"digits", "plot"} and not q["multi"] and idx is not None and len(idx) > 1:
        raise BubbleError("VALIDATION_ERROR", f"question {q['number']} is choose-one", exit_code=EXIT_VALIDATION)
    was_flagged = q["name"] in raw["issues"][a.student]
    corrections = pr.load(pr.corrections_file(layout), default={})
    history = pr.load("grading", "correction-history.json", default=[])
    history.append(dict(timestamp=datetime.now(timezone.utc).isoformat(), form_id=layout["survey_id"],
                        student_id=a.student, question_name=q["name"], answer=a.answer,
                        previous_answer=corrections.get(f"{a.student}|{q['name']}"),
                        source=a.source, note=a.note, reader_issue=raw["issues"][a.student].get(q["name"])))
    pr.save(history, "grading", "correction-history.json")
    corrections[f"{a.student}|{q['name']}"] = a.answer
    pr.save(corrections, pr.corrections_file(layout))
    summary, _, warnings = _report(pr, raw)
    if not was_flagged:
        warnings.append("this answer was not flagged for review; it has been overridden anyway")
    return {"recorded": {"student_id": a.student, "question": q["number"], "question_name": q["name"],
                         "answer": reader.letters(q, idx) or "(blank)", "was_flagged": was_flagged,
                         "source": a.source, "note": a.note},
            "correction_history": str(pr.path("grading", "correction-history.json")),
            "answers_still_needing_review": summary["answers_needing_review"],
            "next_steps": summary["next_steps"]}, warnings


def cmd_setup(a, pr):
    steps, warnings = {}, []
    history = None
    if a.course:
        from . import course
        source = Project(a.course)
        course.validate_link(source, pr, a.weight)
        a.roster = source.path("roster.json")
        course.check_students(course.load(source), source.load("roster.json", required="Restore the course roster."))
        if pr.path("results", "raw.json").exists() or pr.meta.get("humanize"):
            groups.invalid("Use a new assignment folder or link this existing project with course --add-project.")
        if a.rotate:
            if a.group_size is None:
                groups.invalid("--rotate requires --group-size.")
            history = course.pair_counts(source, exclude=pr)
    elif a.rotate or a.weight is not None:
        groups.invalid("--rotate and --weight require --course DIR.")
    questions = [] if a.no_upload_survey else _post_upload_questions(a, pr)

    def record(name, result):
        data, w = result
        data.pop("next_steps", None)
        steps[name] = data
        warnings.extend(w)

    def run(step, fn, **kw):
        record(step, fn(argparse.Namespace(**kw), pr))

    run("import-survey", cmd_import_survey, survey=a.survey, coop=a.coop, title=a.title, rulers=a.rulers, lines=a.lines,
        diagrams=a.diagrams, paper_options=a.paper_options)
    run("import-roster", cmd_import_roster, roster=a.roster)
    if a.key:
        run("import-key", cmd_import_key, key=a.key)
    pr.update_meta(collection_mode="local" if a.no_upload_survey else "humanize")
    run("build-sheets", cmd_build_sheets, paper=a.paper, no_handout=a.no_handout, pair_counts=history,
        group_size=a.group_size, group_seed=a.group_seed, groups=a.groups, individual=a.individual,
        cover_page=a.cover_page, cover_file=a.cover_file, post_upload_questions=questions,
        submit_qr=False, duplex=a.duplex, placement=a.placement, shuffle_questions=a.shuffle_questions,
        shuffle_options=a.shuffle_options, sample=a.sample, seed=a.seed, no_randomization=a.no_randomization)
    if a.course:
        steps["course"] = course.link(source, pr, a.weight)
    if not a.no_upload_survey:
        record("build-upload-survey", _build_upload_survey(pr, questions))
        if a.deploy:
            run("deploy", cmd_deploy, uuid=None, force=False, name=None)
    return {"steps": steps, "next_steps": pr.status()["next_steps"]}, warnings


def cmd_simulate(a, pr):
    from . import reader, simulate
    layout = pr.layout()
    sim = pr.path("simulation")
    if sim.exists():
        shutil.rmtree(sim)
    made = simulate.run(str(pr.path("sheets", "sheets.pdf")), layout, sim, skip=a.skip, seed=a.seed, phone=a.phone,
                        examples=pr.load("practice-answers.json", default={}))
    raw = reader.scan(layout, [made["inputs"]], sim / "results")
    summary, review, _ = reader.report(layout, raw, sim / "results")
    truth = json.loads(Path(made["truth"]).read_text())
    flagged = {(r["student_id"], r["question_name"]) for r in review}
    by_name = {q["name"]: q for q in layout["questions"]}
    n = right = silent = amb = 0
    ruler_errors = []
    for sid, answers in truth["answers"].items():
        for name, t in answers.items():
            idx = raw["picked"].get(sid, {}).get(name, "unread")
            if idx == "unread":
                continue
            ok = idx == t["marks"] or (idx is None and not t["marks"] and not by_name[name]["multi"])
            must_flag = t["kind"] in ("blank", "double", "unclear")
            q = by_name[name]
            if q["type"] == "plot":
                ok = plots.matches(idx, plots.validate(q, t["marks"], key=True))
            if continuous(q) and not must_flag and idx:
                error = abs(idx[0] - t["marks"][0]) * 160 / (q["options"][-1] - q["options"][0])
                ruler_errors.append(error)
                ok = error <= 1.0
            if must_flag:
                amb += 1
            else:
                n += 1
                right += ok
            if ((not ok) or must_flag) and (sid, name) not in flagged:
                silent += 1
    return {"simulated": made["kind"], "inputs": made["count"], "clearly_marked_answers": n, "of_those_read_correctly": right,
            "deliberately_ambiguous_answers": amb, "sent_to_review": len(review), "silent_errors": silent,
            "continuous_measurements": len(ruler_errors),
            "max_position_error_mm": round(max(ruler_errors), 3) if ruler_errors else None,
            "refused_inputs": [p["problem"] for p in summary["unusable_inputs"]],
            "deliberately_bad_inputs": [b["defect"] for b in made["deliberately_bad"]],
            "note": "silent_errors must be 0: a wrong or ambiguous answer that was not sent to review. "
                    "Continuous readings are checked within 1 mm. Written answers are cropped, not transcribed or scored.",
            "files": str(sim)}, []


# ------------------------------------------------------------------ wiring
def build_parser():
    p = Parser(prog="bubblesheet", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    common = Parser(add_help=False)
    common.add_argument("--project", default=".", help="project folder (default: current directory)")
    sub = p.add_subparsers(dest="command", parser_class=Parser)
    summaries = dict(COMMANDS)

    def add(name, fn, **kw):
        sp = sub.add_parser(name, parents=[common], help=summaries[name], description=summaries[name], **kw)
        sp.set_defaults(fn=fn)
        return sp

    def upload_options(sp, setup=False):
        group = sp.add_mutually_exclusive_group()
        group.add_argument("--post-upload-questions", metavar="FILE",
                           help="Append questions from an EDSL Survey .ep or JSON after all photos. Replaces prior follow-ups.")
        group.add_argument("--clear-post-upload-questions", action="store_true",
                           help="Remove saved follow-ups. By default rebuilds keep them.")
        if setup:
            group.add_argument("--no-upload-survey", action="store_true", help="sheets will be scanned; skip the upload survey")

    def group_options(sp, rotate=False):
        mode = sp.add_mutually_exclusive_group()
        mode.add_argument("--group-size", type=int, metavar="N", help="Random balanced groups of at most N students.")
        mode.add_argument("--groups", metavar="FILE", help="JSON groups of roster names or IDs, one packet per group.")
        mode.add_argument("--individual", action="store_true", help="Restore individual packets.")
        if rotate:
            sp.add_argument("--rotate", action="store_true", help="Reduce repeat pairings from linked course assignments.")
        sp.add_argument("--group-seed", type=int, help="Reproduce a random --group-size assignment.")

    def question_options(sp, rotate=False):
        group_options(sp, rotate)
        cover = sp.add_mutually_exclusive_group()
        cover.add_argument("--cover-page", nargs="?", const="Do not turn the page until instructed.", metavar="TEXT",
                           help="Add an instructions-only cover to each packet. Optionally supply custom text.")
        cover.add_argument("--cover-file", metavar="FILE", help="Use the contents of a UTF-8 text file as the cover.")
        cover.add_argument("--no-cover-page", dest="cover_page", action="store_const", const=False,
                           help="Remove the saved cover.")
        printing = sp.add_mutually_exclusive_group()
        printing.add_argument("--duplex", action="store_true", default=None,
                              help="Pad each student's odd page count with a non-upload spacer for two-sided printing.")
        printing.add_argument("--simplex", dest="duplex", action="store_false", help="Print single-sided without spacers.")
        sp.add_argument("--shuffle-questions", "--randomize-questions", action="store_true",
                        help="Shuffle questions per student, keeping shared Instruction parts together.")
        sp.add_argument("--shuffle-options", "--randomize-options", action="store_true",
                        help="Randomize each question's options per student. Use the original key.")
        sp.add_argument("--sample", "--sample-size", type=int, metavar="N",
                        help="Draw distinct sets of N questions, keeping shared Instruction parts together.")
        sp.add_argument("--seed", type=int, help="Reproducible print seed. Saved automatically with the layout.")
        sp.add_argument("--no-randomization", action="store_true", help="Reset a randomized project to the full survey in order.")
        placement = sp.add_mutually_exclusive_group()
        placement.add_argument("--inline-bubbles", dest="placement", action="store_const", const="inline",
                               help="Print each bubble beside its answer choice. Scan every page.")
        placement.add_argument("--include-questions", dest="placement", action="store_const", const="combined",
                               help="Print a short quiz below the answer grid if it fits on one page.")
        placement.add_argument("--no-questions", dest="placement", action="store_const", const="grid",
                               help="Print only the answer grid on the sheet (default).")
        sp.add_argument("--no-handout", action="store_true", help="Skip generating the separate questions.pdf.")

    add("commands", cmd_commands)
    sp = add("guide", cmd_guide)
    guide_kind = sp.add_mutually_exclusive_group()
    guide_kind.add_argument("--exam", action="store_true", help="Show instructions for a real exam.")
    guide_kind.add_argument("--written", action="store_true", help="Show rubric development and image-based EDSL grading jobs.")
    demo = sub.add_parser("demo", help=summaries["demo"], description=summaries["demo"])
    demo.add_argument("--project", default="exams/first-run", help="New folder for the practice exam.")
    demo.add_argument("--inline-bubbles", action="store_true", help="Print each bubble beside its answer choice.")
    variants = demo.add_mutually_exclusive_group()
    variants.add_argument("--numerical", action="store_true", help="Try four numerical rulers and one multiple-choice question.")
    variants.add_argument("--problem-set", action="store_true", help="Try matching, digit entry, shared instructions, plots and written work.")
    variants.add_argument("--all-types", action="store_true", help="Try the 14 additional EDSL types in a coffee market exam.")
    variants.add_argument("--written", action="store_true", help="Try short answers, an essay and a separate rubric.")
    demo.set_defaults(fn=cmd_demo)
    add("status", cmd_status)
    sp = add("course", cmd_course)
    sp.add_argument("--roster", help="Create or update a course with a CSV or JSON roster. Keep IDs stable.")
    sp.add_argument("--title", help="Course and semester name.")
    action = sp.add_mutually_exclusive_group()
    action.add_argument("--add-project", metavar="DIR", help="Link an existing assignment or revise its weight.")
    action.add_argument("--remove-project", metavar="DIR", help="Unlink an assignment without deleting it.")
    sp.add_argument("--weight", type=float, help="Relative weight of the linked assignment. Defaults to 1.")
    sp = add("course-report", cmd_course_report)
    sp.add_argument("--below", type=float, help="List IDs with a scored objective average below this percentage.")
    sp.add_argument("--assignment", action="append", metavar="PATH",
                    help="Limit scores to a linked assignment path from status. Repeat for several assignments.")
    for name in ("attendance", "cold-call"):
        sp = add(name, cmd_meeting)
        sp.set_defaults(seed=None, least_called=False)
        selection = sp.add_mutually_exclusive_group()
        selection.add_argument("--roster", help="CSV or JSON class list. Defaults to the project's roster.")
        if name == "cold-call":
            selection.add_argument("--least-called", action="store_true", help="Use prior scanned course meetings to prioritize fewer turns.")
            sp.add_argument("--seed", type=int, help="Reproduce a shuffle. Defaults to a fresh shuffle.")
        sp.add_argument("--date", help="Class date as YYYY-MM-DD. Defaults to today.")
        sp.add_argument("--paper", choices=("letter", "a4"), default="letter")
        sp.add_argument("--output", metavar="FILE.pdf", help="Also copy the printed roster to this path.")
    sp = add("groups", cmd_groups)
    group_options(sp, rotate=True)
    sp.add_argument("--roster", help="Preview with a CSV or JSON roster instead of the project's roster.")
    sp = add("feedback", cmd_feedback)
    sp.add_argument("--title", help="Restaurant name. Defaults to Olive & Fig.")
    sp.add_argument("--counter", metavar="LOCATION", help="Create a counter-service card with a short location line.")
    sp.add_argument("--question", action="append", metavar="LABEL", help="Repeat for up to four short rating labels.")
    action = sp.add_mutually_exclusive_group()
    action.add_argument("--deploy", action="store_true", help="Publish or reuse one Humanize photo form and print its QR.")
    action.add_argument("--fetch", action="store_true", help="Read new Humanize submissions.")
    action.add_argument("--read", nargs="+", metavar="PATH", help="Read images, folders or PDFs, one card per page.")
    for name in ("date", "location", "shift", "server"):
        sp.add_argument("--" + name, help=f"Service {name} for new cards in this batch." + (" YYYY-MM-DD." if name == "date" else ""))
    sp.add_argument("--model", help="Send comment crops for transcription and texts for a summary via Expected Parrot.")
    sp = add("peer-feedback", cmd_peer_feedback)
    prompts = sp.add_mutually_exclusive_group()
    prompts.add_argument("--question", action="append", metavar="TEXT",
                         help="Repeat for each 1–5 prompt printed per teammate. Omit to reuse saved questions.")
    prompts.add_argument("--default-questions", dest="question", action="store_const", const=[],
                         help="Reset an undeployed draft to one contribution rating per teammate.")
    action = sp.add_mutually_exclusive_group()
    action.add_argument("--deploy", action="store_true", help="Create or reuse one class upload link and print it on every feedback sheet.")
    action.add_argument("--fetch", action="store_true", help="Download feedback photos, scan ratings and summarize by student.")
    sp = add("setup", cmd_setup)
    sp.add_argument("--paper-options", help="JSON keyed by EDSL name for paper formats including matching, digits, point, line and work_lines.")
    sp.add_argument("--diagrams", help="JSON of paper drawing templates keyed by diagram question name.")
    sp.add_argument("--lines", help="JSON mapping free_text and list names to line counts.")
    question_options(sp, rotate=True)
    sp.add_argument("--rulers", help="JSON mapping numerical, demand, budget or distribution names to ruler settings.")
    sp.add_argument("--survey", help="EDSL Survey .ep file or JSON from Survey.to_dict().")
    sp.add_argument("--coop", help="Expected Parrot survey UUID or URL instead of --survey")
    roster = sp.add_mutually_exclusive_group(required=True)
    roster.add_argument("--roster", help="CSV or JSON class list.")
    roster.add_argument("--course", metavar="DIR", help="Use this course's roster and link the assignment.")
    sp.add_argument("--weight", type=float, help="Relative weight for --course. Defaults to 1.")
    sp.add_argument("--key")
    sp.add_argument("--title")
    sp.add_argument("--paper", choices=["letter", "a4"])
    upload_options(sp, setup=True)
    sp.add_argument("--deploy", action="store_true", help="also publish the upload survey (network, API key)")
    sp = add("import-survey", cmd_import_survey)
    sp.add_argument("--paper-options", help="JSON keyed by EDSL name for paper formats including matching, digits, point, line and work_lines.")
    sp.add_argument("--diagrams", help="JSON of paper drawing templates keyed by diagram question name.")
    sp.add_argument("--lines", help="JSON mapping free_text and list names to line counts.")
    sp.add_argument("--rulers", help="JSON mapping numerical, demand, budget or distribution names to ruler settings.")
    sp.add_argument("--survey", help="EDSL Survey .ep file or JSON from Survey.to_dict().")
    sp.add_argument("--coop")
    sp.add_argument("--title")
    add("import-roster", cmd_import_roster).add_argument("--roster", required=True)
    add("import-key", cmd_import_key).add_argument("--key", required=True)
    sp = add("build-sheets", cmd_build_sheets)
    question_options(sp)
    sp.add_argument("--submit-qr", action="store_true",
                    help="After deploy, write a separate PDF with each student's private upload QR.")
    sp.add_argument("--paper", choices=["letter", "a4"])
    upload_options(add("build-upload-survey", cmd_build_upload_survey))
    sp = add("deploy", cmd_deploy)
    sp.add_argument("--name")
    sp.add_argument("--uuid", help="adopt an existing human survey instead of creating one")
    sp.add_argument("--force", action="store_true")
    add("fetch", cmd_fetch)
    add("check-photo", cmd_check_photo).add_argument("photo")
    sp = add("read", cmd_read)
    sp.add_argument("inputs", nargs="*", help="PDFs, images or folders (default: the project's uploads/)")
    sp.add_argument("--overlays", action="store_true", help="also save each page with the detected marks drawn on it")
    sp = add("preflight", cmd_preflight)
    sp.add_argument("--model", action="append", default=[], help="Repeat for model comparisons. Sends a paid pilot unless --plan.")
    sp.add_argument("--respondents", type=int, help="Synthetic students per model. Default one per profile.")
    sp.add_argument("--profiles", help="JSON array of fictional trait objects. Never supply a real roster.")
    sp.add_argument("--plan", action="store_true", help="Preview request counts locally without running any model.")
    sp.add_argument("--reuse", action="store_true", help="Rescore saved pilot answers locally against the current key.")
    sp.add_argument("--compare", action="store_true", help="Include aggregate paper results by assigned question.")
    add("export-edsl", cmd_export_edsl)
    add("grade", cmd_grade)
    for command in ("transcribe", "grade-written"):
        sp = add(command, cmd_written)
        sp.add_argument("--student", help="Select a student or group ID. Shared work is processed once per group.")
        sp.add_argument("--question", help="Only process this original question name.")
        sp.add_argument("--force", action="store_true", help="Repeat completed model calls.")
        if command == "transcribe":
            source = sp.add_mutually_exclusive_group(required=True)
            source.add_argument("--model", help="EDSL vision model. Sends writing crops via Expected Parrot.")
            source.add_argument("--text-file", help="Local UTF-8 transcript for --student and --question.")
            sp.add_argument("--source", choices=("instructor", "agent"), default="instructor",
                            help="Who reviewed an imported --text-file transcript.")
            sp.add_argument("--note", help="Evidence for a transcript edit; required with --text-file --source agent.")
        else:
            sp.add_argument("--model", required=True, help="EDSL model. Sends prompt, rubric and transcript or diagram crop via Expected Parrot.")
            sp.add_argument("--rubric", required=True, help="JSON of criteria and max_points per written question name.")
    sp = add("review", cmd_review)
    sp.add_argument("--student", help="Filter by student or group ID.")
    sp.add_argument("--limit", type=int, default=50)
    sp = add("correct", cmd_correct)
    sp.add_argument("--student", required=True, help="Student or group ID. A shared correction affects every member.")
    sp.add_argument("--question", required=True, help="question number or question_name")
    sp.add_argument("--answer", required=True, help="B, A+C, ruler value, JSON for grids, plots or linked rulers, or - for blank")
    sp.add_argument("--source", choices=("instructor", "agent"), default="instructor",
                    help="Who resolved the mark; recorded in correction history.")
    sp.add_argument("--note", help="Evidence for the correction; required for agent reviews.")
    sp = add("simulate", cmd_simulate)
    sp.add_argument("--phone", action="store_true")
    sp.add_argument("--skip", type=int, default=1)
    sp.add_argument("--seed", type=int, default=1)
    return p


def main(argv=None):
    real_stdout = sys.stdout
    code = 0
    try:
        # libraries (EDSL in particular) may print; keep stdout for the envelope alone
        with contextlib.redirect_stdout(sys.stderr):
            parser = build_parser()
            args = parser.parse_args(argv)
            if not getattr(args, "fn", None):
                data, warnings = cmd_commands(args, None)
            else:
                project = Project(args.project)
                if project.path("feedback.json").exists() and args.command not in {"feedback", "status", "guide", "commands"}:
                    groups.invalid("This is a guest feedback folder. Use feedback --read PATH or feedback --fetch.")
                if project.path("course.json").exists() and args.command in {
                        "setup", "import-roster", "import-survey", "build-sheets"}:
                    groups.invalid("This is a course folder. Use course --roster to update enrollment or setup "
                                   "--course DIR --project NEW_FOLDER to create an assignment.")
                data, warnings = args.fn(args, project)
        emit_ok(data, warnings, real_stdout)
    except _Help as h:
        emit_ok({"help": str(h)}, [], real_stdout)
    except BubbleError as e:
        emit_error(e, real_stdout)
        code = e.exit_code
    except SystemExit as e:              # a library called sys.exit
        emit_error(BubbleError("ERROR", f"exited with {e.code}"), real_stdout)
        code = 1
    except Exception as e:               # never a bare traceback on stdout
        emit_error(BubbleError("INTERNAL_ERROR", f"{type(e).__name__}: {e}",
                               suggestion="This is a bug in bubblesheet; report the command and this message."),
                   real_stdout)
        code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
