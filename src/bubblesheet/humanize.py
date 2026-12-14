"""The upload side: an EDSL survey with one file-upload question per sheet page, run for
human respondents through Expected Parrot ("humanize"), one personal link per student.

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
def build_upload_survey(layout):
    """Returns (survey_dict, agent_list_dict). No network."""
    edsl = _edsl()
    n = layout["n_pages"]
    questions = []
    variable = len(set(layout.get("student_pages", {}).values())) > 1
    if variable:
        questions.append(edsl.QuestionNumerical(
            question_name="answer_pages",
            question_text="How many numbered answer pages are in your exam? Use the 'page X of N' footer. "
                          "Do not count duplex spacers or question-only handouts.",
            min_value=1, max_value=n,
        ))
    for page in range(1, n + 1):
        which = f"page {page} of {n}" if n > 1 else "your answer sheet"
        if variable:
            which = f"page {page} (skip this upload if your exam has fewer pages)"
        questions.append(edsl.QuestionFileUpload(
            question_name=f"page_{page}",
            question_text=(f"Upload a photo of {which} for \"{layout['title']}\". Lay the sheet flat, "
                           "keep all four black corner squares and both codes in the picture, and avoid "
                           "glare and deep shadows. Upload each numbered answer page to its matching field "
                           "in this same survey, then submit once after all pages are attached. "
                           "Do not upload duplex spacers or question-only handouts. Photograph both sides "
                           "separately when both have answers. Then hand in the paper sheets as well."),
        ))
    survey = edsl.Survey(questions)
    if variable:
        for page in range(2, n + 1):
            survey.add_skip_rule(f"page_{page}", "answer_pages < " + str(page))
    agents = edsl.AgentList([edsl.Agent(name=s["name"], traits={"student_id": s["id"], "student_name": s["name"],
                                                            "answer_pages": page_count(layout, s["id"])})
                             for s in layout["students"]])
    return survey.to_dict(), agents.to_dict()


# ------------------------------------------------------------------ remote
def deploy(survey_dict, agent_list_dict, name):
    edsl = _edsl()
    from edsl.coop import Coop
    survey = edsl.Survey.from_dict(survey_dict)
    agents = edsl.AgentList.from_dict(agent_list_dict)
    details = _remote(lambda: Coop().create_human_survey(survey=survey, agent_list=agents, human_survey_name=name),
                      "creating the upload survey on Expected Parrot")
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
            "exporting the personal upload links")
    return str(csv_path)


def fetch(uuid, uploads_dir):
    from edsl.coop import Coop
    rows = _remote(lambda: Coop().get_human_survey_responses(uuid), "fetching the uploaded photos")
    return save_uploads(rows or [], uploads_dir)


def save_uploads(rows, uploads_dir):
    """Write every uploaded file in `rows` (EDSL Results, or anything shaped like it) into uploads_dir.
    Returns (manifest, warnings); manifest maps file name -> who uploaded it and into which slot."""
    uploads = Path(uploads_dir)
    uploads.mkdir(parents=True, exist_ok=True)
    manifest, warnings = {}, []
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
        sid = str(traits.get("student_id", "")) or None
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
