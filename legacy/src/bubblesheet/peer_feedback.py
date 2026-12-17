"""Individual paper peer reviews, collected with one class-wide photo upload link."""
from collections import Counter, defaultdict
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from . import humanize, reader, sheets
from .envelope import BubbleError, EXIT_NOT_FOUND
from .native import save_survey
from .project import Project
from .writing import cell


DEFAULT_QUESTION = "Rate this teammate's contribution to the group project."


def _assignments(layout, questions):
    """Bind each printed row to a teammate ID before any photos arrive."""
    students, assignments, solo = [], {}, []
    for group in layout["students"]:
        members = group["members"]
        if len(members) == 1:
            solo.append(group["id"])
            continue
        counts = Counter(m["name"].casefold() for m in members)
        peers = []
        for index, member in enumerate(members, 1):
            label = member["name"]
            if counts[label.casefold()] > 1:
                label += f" (member {index} on the group sheet)"
            peers.append({"id": member["id"], "label": label})
        for member in members:
            students.append(dict(member, group_id=group["id"]))
            targets = [p for p in peers if p["id"] != member["id"]]
            assignments[member["id"]] = ([dict(p, question=text) for p in targets for text in questions]
                                         if questions else targets)
    if not assignments:
        sheets.die("Peer feedback needs at least one group with two or more members.")
    return students, assignments, solo


def _build(folder, parent, students, assignments, criteria):
    from edsl import QuestionLinearScale, Survey

    longest = max(assignments.values(), key=len)
    questions = [QuestionLinearScale(
        question_name=f"rating_{i}", question_text=peer.get("question", f"Rate teammate {i}'s contribution to the group project."),
        question_options=[1, 2, 3, 4, 5],
        option_labels={1: "Very limited", 2: "Below target", 3: "Met target",
                       4: "Above target", 5: "Exceptional"},
    ) for i, peer in enumerate(longest, 1)]
    survey = Survey(questions).to_dict()
    title = f"Peer feedback - {parent['title']}"
    save_survey(survey, folder.path("survey.ep"))
    folder.save(survey, "survey.json")
    folder.save(students, "roster.json")
    sheets.build(survey, students, folder.path("sheets"), title, paper=parent["paper"],
                 handout=False, inline_bubbles=True, duplex=parent.get("duplex", False), peer_feedback=assignments)
    layout = folder.layout()
    upload, _ = humanize.build_upload_survey(layout)
    save_survey(upload, folder.path("upload", "upload_survey.ep"))
    folder.save(upload, "upload", "upload_survey.json")
    folder.update_meta(title=title, parent_form_id=parent["survey_id"], upload_form_id=layout["survey_id"],
                       handout=False, questions_on_sheet=True, feedback_questions=criteria)


def prepare(project, fetch=False, questions=None):
    parent = project.layout()
    if not parent.get("grouping"):
        sheets.die("Peer feedback requires shared packets. Use --group-size N or --groups FILE when building sheets.")
    if project.status()["sheets_out_of_date"]:
        sheets.die("Rebuild sheets with the current roster before preparing peer feedback.")
    folder = Project(project.path("peer_feedback", parent["survey_id"]))
    saved = folder.meta.get("feedback_questions", [])
    if questions is None:
        questions = saved
    else:
        questions = [" ".join(q.split()) for q in questions]
        if any(not q for q in questions) or len(set(q.casefold() for q in questions)) != len(questions):
            sheets.die("Use a distinct, nonempty prompt for each --question.")
        if questions != saved and (fetch or folder.meta.get("humanize") or folder.path("results", "raw.json").exists()):
            sheets.die("Feedback questions cannot change during fetch or after deployment or scanning.")
    students, assignments, solo = _assignments(parent, questions)
    warnings = ["No teammates to rate in solo groups: " + ", ".join(solo)] if solo else []
    if fetch and not folder.meta.get("humanize"):
        raise BubbleError("NOT_READY", "This form has no peer feedback upload survey.",
                          suggestion="Run bubblesheet peer-feedback --deploy when authorized.", exit_code=EXIT_NOT_FOUND)
    if not folder.meta or questions != saved or (not fetch and not folder.meta.get("humanize") and
                           folder.layout().get("duplex", False) != parent.get("duplex", False)):
        # A prompt that cannot fit on paper must leave the previous draft usable.
        folder.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with TemporaryDirectory(dir=folder.root) as tmp:
            draft = Project(tmp)
            _build(draft, parent, students, assignments, questions)
            for path in draft.root.rglob("*"):
                if path.is_file():
                    dest = folder.path(path.relative_to(draft.root))
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    path.replace(dest)
    layout = folder.layout()
    if (folder.meta.get("parent_form_id") != parent["survey_id"] or layout.get("peer_feedback") != assignments
            or layout["students"] != students or folder.status()["sheets_out_of_date"]):
        sheets.die("Restore the saved peer feedback layout and roster for this group assignment.")
    data = {"project": str(folder.root), "reviewers": len(students),
            "questions": questions or [DEFAULT_QUESTION],
            "ratings_expected": sum(map(len, assignments.values())),
            "draft": str(folder.path("sheets", "sheets.pdf")),
            "upload_survey": str(folder.path("upload", "upload_survey.ep")),
            "next_steps": ["Review the individual paper sheets. When authorized, run bubblesheet peer-feedback --deploy."]}
    return folder, data, warnings


def deploy(folder):
    layout = folder.layout()
    deployment = folder.meta.get("humanize")
    if not deployment:
        upload = folder.load("upload", "upload_survey.json", required="Prepare the feedback survey first.")
        uuid, details = humanize.deploy(upload, None, layout["title"] + " - photo upload")
        deployment = {"uuid": uuid, "form_id": layout["survey_id"], "url": details.get("respondent_url")}
        folder.update_meta(humanize=deployment)
    url = deployment.get("url")
    parsed = urlsplit(url or "")
    if (deployment["form_id"] != layout["survey_id"] or parsed.scheme != "https" or
            parsed.netloc not in ("expectedparrot.com", "www.expectedparrot.com") or
            parsed.path != f"/respond/human-surveys/{deployment['uuid']}" or parsed.query or parsed.fragment):
        sheets.die("Expected a shared Humanize respondent URL for this feedback form.")
    pdf = folder.path("sheets", "feedback-submit.pdf")
    sheets.write_sheets(layout, pdf, links={s["id"]: url for s in layout["students"]})
    return {"printable": str(pdf), "upload_url": url, **sheets.print_counts(layout, layout.get("duplex", False)),
            "next_steps": ["Give everyone their own named feedback sheet. Each person uploads their own pages once.",
                           "After submissions: bubblesheet peer-feedback --fetch"]}


def report(folder, layout):
    """Exclude unresolved marks from means. Recompute on review and correction too."""
    records = {r["student_id"]: r for r in folder.load("results", "results.json")}
    received, given = defaultdict(list), Counter()
    pairs, summary = [], []
    students = layout["students"]
    questions = folder.meta.get("feedback_questions") or [DEFAULT_QUESTION]
    names = {s["id"]: s["name"] for s in students}
    for reviewer in students:
        sid = reviewer["id"]
        record = records.get(sid, {})
        for i, peer in enumerate(layout["peer_feedback"][sid], 1):
            target = peer["id"]
            prompt = peer.get("question", DEFAULT_QUESTION)
            key = f"rating_{i}"
            issue = record.get("needs_review", {}).get(key)
            score = record.get("answer", {}).get(key) if not issue else None
            if score is not None:
                received[target, prompt].append(score)
                given[sid, prompt] += 1
            status = issue or ("rated" if score is not None else "missing")
            pairs.append([reviewer["group_id"], cell(sid), cell(names[sid]), i, cell(target),
                          cell(names[target]), score, status, cell(prompt)])
    complete = 0
    for student in students:
        sid = student["id"]
        expected = len(layout["peer_feedback"][sid]) // len(questions)
        complete += all(given[sid, prompt] == expected for prompt in questions)
        for prompt in questions:
            scores = received[sid, prompt]
            summary.append([student["group_id"], cell(sid), cell(student["name"]), expected, given[sid, prompt],
                            len(scores), round(sum(scores) / len(scores), 2) if scores else None, cell(prompt)])
    ratings_path = folder.path("results", "ratings.csv")
    summary_path = folder.path("results", "summary.csv")
    reader.write_csv(ratings_path, ["group_id", "reviewer_id", "reviewer_name", "row", "peer_id",
                                    "peer_name", "rating", "status", "question"], pairs)
    reader.write_csv(summary_path, ["group_id", "student_id", "name", "teammates", "ratings_given",
                                    "ratings_received", "mean_rating", "question"], summary)
    return {"reviewers_complete": complete, "ratings_received": sum(given.values()),
            "ratings": str(ratings_path), "summary": str(summary_path)}
