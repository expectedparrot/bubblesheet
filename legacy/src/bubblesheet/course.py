"""A course references independent exam projects and keeps dated instructor sheets."""
from collections import Counter, defaultdict
from importlib import resources
from itertools import combinations
import json
from math import isfinite
import os

from . import cold_call, groups, reader, sheets
from .forms import page_count
from .project import Project
from .writing import cell


def load(course):
    return course.load("course.json", required="Create a course with bubblesheet course --project DIR --roster FILE.")


def configure(course, roster=None, title=None):
    if course.path("survey.json").exists() or course.path("sheets", "layout.json").exists():
        sheets.die("Use a separate course folder. Link an existing exam with --add-project.")
    config = course.load("course.json")
    if config is None:
        if roster is None:
            return load(course)
        config = {"assignments": [], "known_students": {}, "title": course.root.resolve().name}
    if title is not None:
        if not title.strip():
            sheets.die("Enter a course title.")
        config["title"] = title.strip()
    if roster is not None:
        # A dropped student's ID must not silently pass to another person.
        known = config["known_students"]
        for student in roster:
            sid = student["id"]
            if sid in known and known[sid] != student["name"]:
                sheets.die(f"Course ID {sid!r} already belongs to another name. Check stable roster IDs.")
            known[sid] = student["name"]
        course.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        course.save(roster, "roster.json")
    if title is not None or roster is not None:
        course.save(config, "course.json")
    return config


def _path(course, project):
    return os.path.relpath(project.root.resolve(), course.root.resolve())


def validate_link(course, project, weight):
    load(course)
    if project.root.resolve() == course.root.resolve() or project.path("course.json").exists():
        sheets.die("Use a separate project folder for each assignment.")
    if weight is not None and (not isfinite(weight) or weight <= 0):
        sheets.die("An assignment weight must be a positive number.")


def check_students(config, students):
    if any(config["known_students"].get(s["id"]) != s["name"] for s in students):
        sheets.die("Student IDs or names do not match the course. Check the roster with course --roster FILE.")


def _assignment(project, config):
    layout = project.layout()
    if any(k in layout for k in ("peer_feedback", "cold_call", "attendance")):
        sheets.die("Only link the main exam or group assignment to a course.")
    students = [m for owner in layout["students"] for m in groups.members(owner)]
    check_students(config, students)
    if project.status()["sheets_out_of_date"]:
        sheets.die(f"Stale assignment in {project.root}. Check its survey, roster and printed layout.")
    return layout


def link(course, project, weight=None, remove=False):
    config = load(course)
    path = _path(course, project)
    assignments = config["assignments"]
    entry = next((a for a in assignments if a["path"] == path), None)
    if remove:
        if not entry:
            sheets.die("That assignment is not linked to this course.")
        assignments.remove(entry)
    else:
        validate_link(course, project, weight)
        _assignment(project, config)
        if not entry:
            entry = {"path": path, "weight": 1}
            assignments.append(entry)
        if weight is not None:
            entry["weight"] = weight
    course.save(config, "course.json")
    return entry


def status(course):
    config = load(course)
    return {"project": str(course.root), "title": config["title"],
            "students": len(course.load("roster.json")), "assignments": config["assignments"],
            "next_steps": [f"Use setup --course {course.root} --project NEW_FOLDER --survey FILE for a new assignment.",
                           f"bubblesheet course-report --project {course.root}"]}


def pair_counts(course, exclude=None):
    config = load(course)
    counts = Counter()
    for entry in config["assignments"]:
        if exclude and entry["path"] == _path(course, exclude):
            continue
        layout = _assignment(Project(course.path(entry["path"])), config)
        if layout.get("grouping"):
            for team in layout["students"]:
                counts.update(combinations(sorted(s["id"] for s in team["members"]), 2))
    return counts


def _current(project, layout, raw):
    results = project.path("results", "results.json")
    if not results.exists() or raw["form_id"] != layout["survey_id"]:
        return False
    inputs = [project.path("results", "raw.json"), project.path("sheets", "layout.json"),
              project.path("key.json"), project.path(project.corrections_file(layout))]
    return all(not p.exists() or p.stat().st_mtime_ns <= results.stat().st_mtime_ns for p in inputs)


def meetings(course, kind, warnings, before=None):
    """Only scanned instructor packets count. Re-reading a packet replaces its results."""
    root = course.path("cold_calls" if kind == "cold_call" else "attendance")
    for path in sorted(root.glob("*/results/raw.json")):
        project = Project(path.parents[1])
        layout = project.layout()
        session = layout[kind]
        day = session["date"]
        if before and day >= before:
            continue
        raw = project.load("results", "raw.json")
        if not _current(project, layout, raw):
            warnings.append(f"Skipped stale {kind} results for {project.root}. Check the form and rerun read.")
            continue
        yield day, layout["survey_id"], cold_call.entries(project, layout, raw)


def priority(course, day, warnings):
    known = load(course)["known_students"]
    calls = defaultdict(list)
    for date, _, entries in meetings(course, "cold_call", warnings, before=day):
        for student, _, mark in entries:
            if mark in cold_call.CALLED and known.get(student["id"]) == student["name"]:
                calls[student["id"]].append(date)
    return {sid: (len(days), max(days)) for sid, days in calls.items()}


def _scores(project, config, warnings):
    """Return an objective percentage only for complete, reviewed packets."""
    layout = _assignment(project, config)
    raw = project.load("results", "raw.json")
    status = "unread"
    records = {}
    if raw:
        if _current(project, layout, raw):
            status = "missing"
            records = {r["student_id"]: r for r in project.load("results", "results.json")}
        else:
            status = "stale"
            warnings.append(f"Excluded stale scores in {project.root}. Check the form and rerun grade or read.")
    scores = {}
    for owner in layout["students"]:
        packet = owner["id"]
        for member in groups.members(owner):
            sid = member["id"]
            record = records.get(sid)
            if not record:
                scores[sid] = (status, None)
            elif len(raw["pages_seen"][packet]) < page_count(layout, packet):
                scores[sid] = ("missing page", None)
            elif record["needs_review"]:
                scores[sid] = ("needs review", None)
            elif not record.get("out_of"):
                scores[sid] = ("ungraded", None)
            else:
                scores[sid] = ("scored", 100 * record["score"] / record["out_of"])
    return scores


def report(course, below=None, selected=None):
    if below is not None and not 0 <= below <= 100:
        sheets.die("--below must be a percentage from 0 to 100.")
    config = load(course)
    roster = course.load("roster.json")
    check_students(config, roster)
    history = {s["id"]: {"scores": [], "meetings": []} for s in roster}
    warnings, assignments, activity = [], [], []
    links = config["assignments"]
    if selected:
        unknown = set(selected) - {entry["path"] for entry in links}
        if unknown:
            sheets.die("Use linked assignment paths from status. Unknown paths: " + ", ".join(sorted(unknown)))
        links = [entry for entry in links if entry["path"] in selected]
    for entry in links:
        project = Project(course.path(entry["path"]))
        assignments.append((entry, _scores(project, config, warnings)))
    counts, last, sessions = defaultdict(Counter), {}, Counter()
    for kind in ("cold_call", "attendance"):
        for day, form, entries in meetings(course, kind, warnings):
            sessions[kind] += 1
            for student, _, mark in entries:
                sid = student["id"]
                if config["known_students"].get(sid) != student["name"]:
                    sheets.die(f"Student {sid} on {day} does not match the course. Check the roster.")
                counts[sid][mark] += 1
                if mark in cold_call.CALLED:
                    last[sid] = max(day, last.get(sid, day))
                if sid in history:
                    label = "Attendance" if kind == "attendance" else "Cold calling"
                    history[sid]["meetings"].append([day, label, mark])
                activity.append([day, kind, form, cell(sid), cell(student["name"]), mark])

    fields = [*cold_call.OPTIONS, *cold_call.ATTENDANCE, "Uncalled", "Unmarked", "Missing page", "Needs review"]
    gradebook, detail, students = [], [], []
    for student in roster:
        sid = student["id"]
        history[sid]["meetings"].sort(reverse=True)
        identity = [cell(sid), cell(student["name"])]
        total = weight = 0
        percentages, pending = [], {}
        for entry, scores in assignments:
            state, percent = scores.get(sid, ("not assigned", None))
            if percent is not None:
                total += percent * entry["weight"]
                weight += entry["weight"]
            elif state not in ("not assigned", "ungraded"):
                pending[entry["path"]] = state
            percentages.append(round(percent, 2) if percent is not None else None)
            detail.append([*identity, cell(entry["path"]), entry["weight"], state, percentages[-1]])
            history[sid]["scores"].append([entry["path"], entry["weight"], state, percentages[-1]])
        mean = round(total / weight, 2) if weight else None
        scored = sum(p is not None for p in percentages)
        calls = sum(counts[sid][option] for option in cold_call.CALLED)
        students.append(dict(student, objective_percent=mean, scored=scored, pending=pending,
                             calls=calls, last_called=last.get(sid), activity=dict(counts[sid])))
        gradebook.append([*identity, *percentages, mean, scored, len(pending), calls, last.get(sid),
                          *[counts[sid][key] for key in fields]])
    out = course.path("reports", "selection") if selected else course.path("reports")
    out.mkdir(mode=0o700, exist_ok=True)
    files = {}

    def write(name, header, rows):
        files[name] = str(out / f"{name}.csv")
        reader.write_csv(files[name], header, rows)

    ids = ["student_id", "name"]
    write("gradebook", [*ids, *["percent " + a["path"] for a, _ in assignments],
                        "objective_percent", "scored", "pending", "calls", "last_called", *fields], gradebook)
    write("assignments", [*ids, "assignment", "weight", "status", "objective_percent"], detail)
    write("activity", ["date", "type", "form_id", *ids, "status"], sorted(activity))
    data = dict(title=config["title"], assignments=links, selected=bool(selected), meetings=dict(sessions),
                students=students, files=files, next_steps=["Check pending assignments and activity marks before sharing totals."])
    if below is not None:
        data.update(below=below, below_threshold=[s["id"] for s in students
                                                 if s["objective_percent"] is not None and s["objective_percent"] < below])
    template = resources.files("bubblesheet").joinpath("assets", "course.html").read_text(encoding="utf-8")
    # Names and assignment paths are untrusted text, including inside a script data block.
    payload = json.dumps(dict(data, history=history, warnings=warnings, files={})).replace("<", "\\u003c")
    page = out / "overview.html"
    page.write_text(template.replace("COURSE_DATA", payload), encoding="utf-8")
    files["overview"] = str(page)
    return data, warnings
