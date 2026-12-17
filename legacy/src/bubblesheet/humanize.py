"""EDSL photo collection with optional follow-up questions and shared or personal links.

Everything that talks to Expected Parrot is in deploy(), export_links() and fetch().
Those need the `edsl` package and an EXPECTED_PARROT_API_KEY.
"""
import re
import shutil
from pathlib import Path

from .envelope import BubbleError, EXIT_AUTH, EXIT_REMOTE, EXIT_VALIDATION
from .forms import page_count


def _edsl():
    try:
        import edsl
        return edsl
    except ImportError:
        raise BubbleError("DEPENDENCY_ERROR", "the edsl package is not installed",
                          suggestion="pip install edsl", exit_code=EXIT_VALIDATION)


def _remote(fn, what):
    try:
        return fn()
    except BubbleError:
        raise
    except Exception as e:  # network, auth, server-side validation
        text = str(e)
        auth = any(w in text.lower() for w in ("api key", "unauthorized", "401", "403", "forbidden"))
        raise BubbleError("AUTH_ERROR" if auth else "REMOTE_ERROR", f"{what} failed: {text}",
                          suggestion="Check EXPECTED_PARROT_API_KEY and the network connection, then retry. "
                                     "Nothing was changed locally.",
                          exit_code=EXIT_AUTH if auth else EXIT_REMOTE)


# ------------------------------------------------------------------ local
PAGE_FIELD = re.compile(r"page_\d+")


def followups(survey):
    """Recover the configured question definitions when rebuilding the upload form."""
    return [q for q in survey.get("questions", [])
            if q["question_name"] != "answer_pages" and not PAGE_FIELD.fullmatch(q["question_name"])]


def parse_followups(source):
    """Validate EDSL questions independently of the paper renderer."""
    from edsl.questions.question_base import QuestionBase

    specs = source.get("questions") if isinstance(source, dict) else source
    if isinstance(source, dict) and "question_type" in source:
        specs = [source]
    if not isinstance(specs, list) or not specs:
        raise BubbleError("VALIDATION_ERROR", "Expected a nonempty list of post-upload questions.",
                          suggestion="Supply an EDSL Survey .ep file, Survey JSON or a JSON list of questions.",
                          exit_code=EXIT_VALIDATION)
    if isinstance(source, dict) and "rule_collection" in source:
        try:
            survey = _edsl().Survey.from_dict(source)
        except Exception as exc:
            raise BubbleError("VALIDATION_ERROR", "Invalid EDSL post-upload survey.",
                              exit_code=EXIT_VALIDATION) from exc
        if (survey.rule_collection.non_default_rules or survey.question_groups or
                survey.questions_to_randomize or survey.memory_plan.data):
            raise BubbleError("VALIDATION_ERROR", "Post-upload imports support individual questions in order.",
                              suggestion="Supply just the questions, without routing, groups, randomization or memory.",
                              exit_code=EXIT_VALIDATION)
    questions, names = [], set()
    for i, spec in enumerate(specs, 1):
        try:
            question = QuestionBase.from_dict(spec)
        except Exception as exc:
            reason = str(exc).partition("\n")[0] or type(exc).__name__
            raise BubbleError("VALIDATION_ERROR", f"Invalid post-upload question {i}: {reason}",
                              suggestion="Check the EDSL question type, name, text and options.",
                              exit_code=EXIT_VALIDATION) from exc
        name = question.question_name
        if name in names or name == "answer_pages" or PAGE_FIELD.fullmatch(name):
            raise BubbleError("VALIDATION_ERROR", f"Duplicate or reserved post-upload question name: {name}",
                              suggestion="Use unique names. answer_pages and page_N are reserved for uploads.",
                              exit_code=EXIT_VALIDATION)
        names.add(name)
        questions.append(question)
    return questions


def build_upload_survey(layout, post_upload_questions=()):
    """Return the survey and optional agent list. Peer feedback uses an open class link."""
    edsl = _edsl()
    n = layout["n_pages"]
    questions = []
    excluded = "covers, duplex spacers or question-only handouts" if layout.get("cover_instructions") else (
        "duplex spacers or question-only handouts")
    variable = len(set(layout.get("student_pages", {}).values())) > 1
    if variable:
        questions.append(edsl.QuestionNumerical(
            question_name="answer_pages",
            question_text="How many numbered answer pages are in your exam? Use the 'page X of N' footer. "
                          f"Do not count {excluded}.",
            min_value=1, max_value=n,
        ))
    finish = ("then answer the follow-up questions and submit once." if post_upload_questions else
              "then submit once after all pages are attached.")
    intro = "One member submits for the whole group. " if layout.get("grouping") else ""
    if "peer_feedback" in layout:
        intro = "Everyone uses this link. Upload only your own completed peer feedback pages. "
    for page in range(1, n + 1):
        which = f"page {page} of {n}" if n > 1 else "your answer sheet"
        if variable:
            which = f"page {page} (skip this upload if your exam has fewer pages)"
        questions.append(edsl.QuestionFileUpload(
            question_name=f"page_{page}",
            question_text=(f"{intro}Upload a photo of {which} for \"{layout['title']}\". Lay the sheet flat, "
                           "keep all four black corner squares and both codes in the picture, and avoid "
                           "glare and deep shadows. Upload each numbered answer page to its matching field "
                           f"in this same survey, {finish} "
                           f"Do not upload {excluded}. Photograph both sides "
                           "separately when both have answers. Then hand in the paper sheets as well."),
        ))
    # Add follow-ups before creating skip rules so shorter packets also reach them.
    questions.extend(post_upload_questions)
    survey = edsl.Survey(questions)
    if variable:
        for page in range(2, n + 1):
            survey.add_skip_rule(f"page_{page}", "{{ answer_pages.answer }} < " + str(page))
    if "peer_feedback" in layout:
        return survey.to_dict(), None
    agents = edsl.AgentList([edsl.Agent(name=s["name"], traits={"student_id": s["id"], "student_name": s["name"],
                                                            "answer_pages": page_count(layout, s["id"])})
                             for s in layout["students"]])
    return survey.to_dict(), agents.to_dict()


# ------------------------------------------------------------------ remote
def deploy(survey_dict, agent_list_dict, name, *, schema=None):
    edsl = _edsl()
    from edsl.coop import Coop
    survey = edsl.Survey.from_dict(survey_dict)
    agents = edsl.AgentList.from_dict(agent_list_dict) if agent_list_dict is not None else None
    details = _remote(lambda: Coop().create_human_survey(survey=survey, agent_list=agents, human_survey_name=name,
                                                       **({'humanize_schema': schema} if schema else {})),
                      "creating the Humanize survey on Expected Parrot")
    details = dict(details) if isinstance(details, dict) else {"raw": str(details)}
    uuid = details.get("uuid") or details.get("human_survey_uuid")
    if not uuid:
        raise BubbleError("REMOTE_ERROR", "the upload survey was created but no uuid came back",
                          details=[details], suggestion="Run: edsl humanize list   and pass the uuid to "
                                                        "bubblesheet deploy --uuid", exit_code=EXIT_REMOTE)
    return uuid, details


def export_links(uuid, csv_path):
    """Writes one personal link per student to csv_path. The links are credentials: never print them."""
    from edsl.coop import Coop
    Path(csv_path).parent.mkdir(parents=True, exist_ok=True)
    _remote(lambda: Coop().get_human_survey_respondent_links(uuid, save_path=str(csv_path)),
            "exporting the personal survey links")
    return str(csv_path)


def fetch(uuid):
    from edsl.coop import Coop
    rows = _remote(lambda: Coop().get_human_survey_responses(uuid), "fetching Humanize responses")
    return rows or []


def _responses(rows):
    """Use the same response numbers for photo manifests and follow-up answers."""
    for i, row in enumerate(rows, 1):
        try:
            answers = dict(row["answer"])
        except Exception:
            answers = dict(row) if hasattr(row, "keys") else {}
        try:
            traits = dict(row["agent"].traits)
        except Exception:
            agent = row.get("agent", {}) if hasattr(row, "get") else {}
            traits = agent.get("traits", agent) if isinstance(agent, dict) else {}
        yield i, str(traits.get("student_id", "")) or None, answers


def post_upload_answers(rows, names):
    return [{"response": i, "student_id": sid, "answer": {name: answers.get(name) for name in names}}
            for i, sid, answers in _responses(rows)]


def save_uploads(rows, uploads_dir):
    """Save answer page photos and return the file manifest and download warnings."""
    uploads = Path(uploads_dir)
    uploads.mkdir(parents=True, exist_ok=True)
    manifest, warnings = {}, []
    for i, sid, answers in _responses(rows):
        for qname, value in answers.items():
            if not re.fullmatch(r"page_[1-9]\d*", str(qname)) or value is None:
                continue
            files = value if isinstance(value, list) else [value]
            for j, file in enumerate(files, 1):
                try:
                    if isinstance(file, dict) and file.get("gcs_path"):
                        file = _edsl().FileStore.from_file_upload_answer(file)
                    suffix = str(getattr(file, "suffix", "") or "jpg").lstrip(".").lower()
                    if not re.fullmatch("[a-z0-9]+", suffix):
                        raise ValueError("invalid extension")
                    label = re.sub(r"[^\w.-]", "_", sid or "unknown")
                    part = f"_{j:03d}" if len(files) > 1 else ""
                    name = f"{i:04d}_{label}_{qname}{part}.{suffix}"
                    dest = uploads / name
                    if hasattr(file, "write"):
                        file.write(str(dest))
                    elif hasattr(file, "path"):
                        shutil.copy(file.path, dest)
                    else:
                        raise TypeError("unexpected upload type")
                except Exception as e:
                    # Download exceptions can include signed URLs.
                    warnings.append(f"response {i} {qname} file {j}: could not save the upload ({type(e).__name__})")
                    continue
                manifest[name] = {"student_id": sid, "slot_page": int(str(qname).split("_")[1]), "response": i}
    return manifest, warnings
