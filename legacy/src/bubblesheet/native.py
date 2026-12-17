"""Bridge saved paper reports to EDSL, without running any interviews."""
from collections import defaultdict
import csv
from hashlib import sha256
import inspect
import json
from pathlib import Path
import tempfile

from .envelope import BubbleError, EXIT_NOT_FOUND, EXIT_VALIDATION
from .forms import printed_questions, page_count
from .groups import members
from .project import Project


def save_survey(source, path):
    """Save a native survey before rendering paper; accept legacy question-only JSON."""
    from edsl import Survey
    from edsl.questions.question_base import QuestionBase
    from edsl.instructions import Instruction, ChangeInstruction

    data = dict(source) if isinstance(source, dict) else {"questions": source}
    items = []
    for entry in data["questions"]:
        spec = dict(entry)
        kind = spec.get("edsl_class_name")
        if kind == "Instruction":
            items.append(Instruction.from_dict(spec))
        elif kind == "ChangeInstruction" or spec.keys() == {"keep", "drop"}:
            items.append(ChangeInstruction.from_dict(spec))
        else:
            spec.setdefault("question_type", "multiple_choice")
            spec.setdefault("question_text", spec["question_name"])
            for field in ("lines", "ruler_step", "ruler_decimals", "ruler_ticks", "ruler_mode"):
                spec.pop(field, None)
            if spec["question_type"] == "top_k" and "k" in spec:
                spec.update(min_selections=spec["k"], max_selections=spec.pop("k"))
            items.append(QuestionBase.from_dict(spec))
    complete = Survey(items).to_dict()
    complete.update({k: v for k, v in data.items() if k != "questions" and not k.startswith("bubblesheet_")})
    survey = Survey.from_dict(complete)
    # EDSL 1.0.9 omits ChangeInstruction's class tag in version-free .ep
    # storage, then cannot reopen it. Preserve the tag without changing scope.
    original_to_dict = survey.to_dict

    def serialize(*args, **kwargs):
        result = original_to_dict(*args, **kwargs)
        for item in result["questions"]:
            if item.keys() == {"keep", "drop"}:
                item["edsl_class_name"] = "ChangeInstruction"
        return result

    survey.to_dict = serialize
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        candidate = Path(tmp) / path.name
        survey.save(str(candidate))
        reopened = Survey.load(str(candidate))
        if reopened.to_dict() != survey.to_dict():
            raise ValueError("EDSL changed the survey during serialization")
        candidate.chmod(0o600)
        candidate.replace(path)
    return str(path)


def survey_for(pool, source):
    """Reconstruct the student-facing questions. Keep scoped instructions in the text.

    EDSL 1.0.9 drops ChangeInstruction class tags in nested Results serialization.
    Flattening the active instructions also preserves the paper scope on sampled forms.
    """
    from edsl import Survey
    from edsl.questions.question_base import QuestionBase

    entries = source["questions"] if isinstance(source, dict) else source
    raw = {q["question_name"]: q for q in entries if "question_name" in q}
    questions = []
    for item in pool:
        name = item["name"]
        spec = dict(raw[name])
        spec.setdefault("question_type", "multiple_choice")
        spec["question_text"] = "\n".join([*item.get("instructions", {}).values(), item["text"]]) or name
        for field in ("lines", "ruler_step", "ruler_decimals", "ruler_ticks", "ruler_mode"):
            spec.pop(field, None)
        if item["type"] == "top_k":
            spec.pop("k", None)
            spec.update(min_selections=item["min_selections"], max_selections=item["max_selections"])
        try:
            questions.append(QuestionBase.from_dict(spec))
        except Exception as exc:
            raise BubbleError("VALIDATION_ERROR", f"EDSL could not reconstruct {name} ({type(exc).__name__}). "
                              "Check the EDSL question definition.", exit_code=EXIT_VALIDATION) from exc
    return Survey(questions)


def version_id(printed):
    """Identify an ordered set of items and alternatives within a project."""
    order = [(q["name"], q["options"]) for q in printed]
    return sha256(json.dumps(order, sort_keys=True).encode()).hexdigest()[:16]


def assignment_status(q, record, pages, pending):
    """Never infer assignment, or a student's reading order, from an answer value."""
    name = q["name"]
    required = {p["page"] for p in q.get("regions", [q])}
    if not required.issubset(pages):
        return "missing_page"
    issue = record["needs_review"].get(name)
    if issue:
        return "blank" if issue == "blank" else "needs_review"
    if name in pending and "work_lines" not in q:
        return "pending_transcription"
    answer = record["answer"][name]
    return "blank" if answer is None or answer == "" or answer == [] else "answered"


def from_paper(project):
    """Return an EDSL Results snapshot of a project's latest local report."""
    from edsl import Agent, FileStore, Model, Result, Results, Scenario

    pr = project if isinstance(project, Project) else Project(project)
    layout = pr.layout()
    raw = pr.load("results", "raw.json", required="Read the scanned sheets first.")
    records = pr.load("results", "results.json", required="Generate a report with grade first.")
    if raw["form_id"] != layout["survey_id"] or pr.status()["sheets_out_of_date"]:
        raise BubbleError("VALIDATION_ERROR", "The report does not match the current survey and layout.",
                          exit_code=EXIT_VALIDATION)
    survey = survey_for(layout["questions"], pr.load("survey.json"))
    names = [q["name"] for q in layout["questions"]]
    grades, pending = defaultdict(dict), defaultdict(list)
    for entry in pr.load("results", "written.json", default=[]):
        if entry["form_id"] != raw["form_id"]:
            continue
        sid, n = entry["student_id"], entry["question_name"]
        if "grade" in entry:
            grades[sid][n] = entry["grade"]
        if entry["missing_pages"] or entry.get("issues") or (
                entry["text"] is None and not entry.get("unused") and entry.get("type") != "diagram"):
            pending[sid].append(n)
    # Same placeholder model as EDSL's Humanize importer. It never runs.
    model = Model("test")
    rows = []
    supports_trace = "randomization" in inspect.signature(Result.__init__).parameters
    attributes = survey.question_to_attributes()
    for record in records:
        sid = record.get("group_id", record["student_id"])
        printed = printed_questions(layout, sid)
        assigned = [q["name"] for q in printed]
        if set(assigned) != set(record["answer"]):
            raise BubbleError("VALIDATION_ERROR", "Student assignments differ from this report. Rerun grade.",
                              exit_code=EXIT_VALIDATION)
        pages = sorted(raw["pages_seen"][sid])
        metadata = {k: v for k, v in record.items() if k not in {"name", "student_id", "answer"}}
        status = dict.fromkeys(names, "not_assigned")
        answers = {n: record["answer"].get(n) for n in names}
        menus = {}
        for q in printed:
            n = q["name"]
            status[n] = assignment_status(q, record, pages, pending[sid])
            if q["type"] == "diagram" and answers[n] is not None:
                answers[n] = FileStore.from_dict(answers[n])
            if q["options"] and q["type"] != "numerical":
                menus[n] = q["options"]
        attrs = {n: dict(attributes[n], question_options=menus.get(n)) for n in names}
        # Recent EDSL builds expose an assignment trace. A printed page does not
        # prove exposure time, so leave completion times and exposure events out.
        trace = {"assignment_unit": "paper", "planned_question_order": assigned, "option_orders": menus}
        extra = {"randomization": trace} if supports_trace else {}
        metadata.update(source="paper", answer_status=status, printed_options=menus, form_id=layout["survey_id"],
                        version_id=version_id(printed), printed_order=assigned,
                        option_order={q["name"]: q["option_order"] for q in printed if "option_order" in q},
                        pages_seen=pages, missing_pages=sorted(set(range(1, page_count(layout, sid)+1))-set(pages)),
                        pending_writing=pending[sid], draft_grades=grades[sid])
        traits = {"student_id": record["student_id"], "student_name": record["name"]}
        rows.append(Result(agent=Agent(traits=traits, instruction=""),
                           scenario=Scenario(**metadata), model=model, iteration=0, survey=survey,
                           question_to_attributes=attrs, answer=answers, **extra))
    return Results(survey=survey, data=rows)


def save_verified(results, path):
    """Replace only after a native round trip. Avoid .ep history retaining old responses."""
    from edsl import Results
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        candidate = Path(tmp) / path.name
        results.save(str(candidate))
        reopened = Results.load(str(candidate))
        if len(results) != len(reopened) or any(
                (before.answer, before.agent.traits, dict(before.scenario)) !=
                (after.answer, after.agent.traits, dict(after.scenario))
                for before, after in zip(results, reopened)):
            raise ValueError("EDSL changed answers or metadata during serialization")
        candidate.chmod(0o600)
        candidate.replace(path)


def assignments(pr, results):
    """One row per assigned item, including students with no returned pages."""
    from .writing import cell
    layout = pr.layout()
    path = pr.path("results", "assignments.csv")
    students = {r.agent.traits["student_id"]: r for r in results}
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        grouped = bool(layout.get("grouping"))
        writer.writerow(["student_id", "form_id", "version_id", "question_name", "printed_number", "page",
                         "printed_options", "status", "review", "corrected", "answer_json", "points"]
                        + (["group_id"] if grouped else []))
        for owner in layout["students"]:
            sid = owner["id"]
            row = students.get(members(owner)[0]["id"])
            meta = row.scenario if row is not None else {}
            printed = printed_questions(layout, sid)
            version = version_id(printed)
            for q in printed:
                name = q["name"]
                answer = row.answer[name] if row is not None else None
                if q["type"] == "diagram" and answer is not None:
                    answer = "see responses.ep"
                values = [layout["survey_id"], version, name, q["number"], q["page"],
                          json.dumps(q["options"] if q["type"] != "numerical" else [], ensure_ascii=False),
                          meta.get("answer_status", {}).get(name, "no_submission"),
                          meta.get("needs_review", {}).get(name, ""), name in meta.get("corrected", []),
                          json.dumps(answer, ensure_ascii=False), meta.get("points", {}).get(name, "")]
                for member in members(owner):
                    writer.writerow([cell(member["id"]), *values] + ([sid] if grouped else []))
    return str(path)


def export(pr):
    path = pr.path("results", "responses.ep")
    results = from_paper(pr)
    if not len(results):
        path.unlink(missing_ok=True)
        raise BubbleError("NOT_READY", "No students with readable pages to export.", exit_code=EXIT_NOT_FOUND)
    save_verified(results, path)
    return {"edsl_results": str(path), "assignments": assignments(pr, results)}
