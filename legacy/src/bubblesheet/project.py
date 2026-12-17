"""One exam = one project folder. Every command reads and writes files here, so a
later session (or another agent) can pick up from whatever is on disk.

  project.json        title, paper, humanize details
  survey.ep           the native EDSL exam survey, saved before paper conversion
  survey.json         paper rendering source with paper-specific settings
  roster.json         [{"id", "name"}]
  key.json            optional answer key
  sheets/             sheets.pdf, layout.json, questions.pdf
  upload/             upload_survey.ep/json, agent_list.json, links.csv, optional post_upload_answers.json
  peer_feedback/      separate projects for individual feedback sheets, photos and ratings
  cold_calls/         dated instructor packets and class participation records
  uploads/            photos fetched from the upload survey (or copied in by hand), manifest.json
  results/            raw.json, responses.csv, results.json, review.csv, missing.csv, problems.csv, ...
  corrections.json    reviewed answers (instructor or agent)
  grading/correction-history.json    correction sources, evidence and prior answers
"""
import csv
import json
from pathlib import Path

from . import fields
from .envelope import BubbleError, EXIT_NOT_FOUND


class Project:
    def __init__(self, root):
        self.root = Path(root)

    def path(self, *parts):
        return self.root.joinpath(*parts)

    # ---- small json helpers
    def load(self, *parts, default=None, required=None):
        p = self.path(*parts)
        if not p.exists():
            if required:
                raise BubbleError("NOT_READY", f"{p} does not exist yet", suggestion=required, exit_code=EXIT_NOT_FOUND)
            return default
        return json.loads(p.read_text(encoding="utf-8"))

    def save(self, data, *parts):
        p = self.path(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
        return str(p)

    @property
    def meta(self):
        return self.load("project.json", default={})

    def update_meta(self, **kw):
        meta = self.meta
        meta.update(kw)
        self.save(meta, "project.json")
        return meta

    def layout(self):
        return self.load("sheets", "layout.json", required="Run: bubblesheet build-sheets")

    @staticmethod
    def corrections_file(layout):
        # Printed letters have meaning only within a particular permutation.
        if "forms" in layout or "inline_blocks" in layout or "grouping" in layout:
            return f"corrections-{layout['survey_id']}.json"
        return "corrections.json"

    # ---- where things stand, and what to do next
    def status(self):
        meta = self.meta
        layout = self.load("sheets", "layout.json")
        survey, roster = self.load("survey.json"), self.load("roster.json")
        raw = self.load("results", "raw.json")
        uploads = self.path("uploads")
        n_uploads = sum(1 for f in uploads.iterdir() if f.is_file() and f.name != "manifest.json") if uploads.exists() else 0
        stale = bool(layout and survey and roster) and (
            self.path("sheets", "layout.json").stat().st_mtime
            < max(self.path("survey.json").stat().st_mtime, self.path("roster.json").stat().st_mtime))
        meeting = next((k for k in ("cold_call", "attendance") if k in (layout or {})), None)
        s = {
            "project": str(self.root),
            "title": meta.get("title"),
            "survey_imported": survey is not None,
            "roster_imported": roster is not None,
            "students": len(roster) if roster else 0,
            "answer_key": self.path("key.json").exists(),
            "sheets_built": layout is not None,
            "sheets_out_of_date": stale,
            "form_id": layout["survey_id"] if layout else None,
            "randomization": layout.get("randomization") if layout else None,
            "grouping": layout.get("grouping") if layout else None,
            "packets": len(layout["students"]) if layout else None,
            "inline_bubbles": bool(layout and "inline_blocks" in layout),
            "pages_per_student": layout["n_pages"] if layout else None,
            "cover_page": bool((layout or {}).get("cover_instructions")),
            "student_pages": layout.get("student_pages") if layout else None,
            "writing_lines": {q["name"]: q["lines"] for q in (layout or {}).get("questions", [])
                              if q["type"] == "free_text"},
            "work_lines": {q["name"]: q["work_lines"] for q in (layout or {}).get("questions", [])
                           if "work_lines" in q},
            "has_objective_questions": "peer_feedback" not in (layout or {}) and not meeting and any(
                q["type"] not in fields.WRITTEN for q in (layout or {}).get("questions", [])),
            "upload_survey_built": self.path("upload", "upload_survey.json").exists() and
                                   (not layout or meta.get("upload_form_id", layout["survey_id"]) == layout["survey_id"]),
            "upload_survey_deployed": bool(meta.get("humanize", {}).get("uuid")),
            "humanize_uuid": meta.get("humanize", {}).get("uuid"),
            "photos_in_uploads": n_uploads,
            "read": raw is not None,
        }
        if s["grouping"]:
            folder = self.path("peer_feedback", s["form_id"])
            s["peer_feedback"] = {"prepared": (folder / "sheets/layout.json").is_file(),
                                  "printable": (folder / "sheets/feedback-submit.pdf").is_file(),
                                  "ratings_fetched": (folder / "results/ratings.csv").is_file()}
        if raw:
            if any(fields.captures(q) for q in (layout or {}).get("questions", [])) and raw["form_id"] == s["form_id"]:
                from .writing import counts
                s["written"] = counts(self.load("results", "written.json", default=[]))
            pending = sum(len(v) for v in raw["issues"].values()) - len(
                [k for k in self.load(self.corrections_file(layout), default={}) if _still_flagged(raw, k)])
            # Transcription can add or resolve flags after the optical reading.
            review = self.path("results", "review.csv")
            if review.is_file() and review.stat().st_mtime >= self.path("results", "raw.json").stat().st_mtime:
                with review.open(encoding="utf-8-sig", newline="") as f:
                    pending = sum(1 for _ in csv.DictReader(f))
            s.update(students_read=len([p for p in raw["pages_seen"].values() if p]), answers_needing_review=pending)
            if s["grouping"] and raw["form_id"] == s["form_id"]:
                s["groups_read"] = s["students_read"]
                s["students_read"] = sum(len(g["members"]) for g in layout["students"] if raw["pages_seen"][g["id"]])
        if meeting:
            s[meeting] = layout[meeting]["date"]
            if raw and raw["form_id"] == s["form_id"]:
                pages = raw["pages_seen"][layout["students"][0]["id"]]
                s["students_read"] = sum(q["page"] in pages for q in layout["questions"])
        s["next_steps"] = self._next(s)
        return s

    @staticmethod
    def _next(s):
        if s.get("cold_call") or s.get("attendance"):
            if not s["read"] or s["students_read"] != s["students"]:
                return ["bubblesheet read SCAN.pdf  (include every page of this class meeting)"]
            if s["answers_needing_review"]:
                return ["bubblesheet review"]
            filename = "attendance.csv" if s.get("attendance") else "cold-call.csv"
            return [f"Review the class record in results/{filename}."]
        if not s["survey_imported"]:
            return ["Create survey.ep with EDSL, then bubblesheet import-survey --survey survey.ep"]
        if not s["roster_imported"]:
            return ["bubblesheet import-roster --roster ROSTER.json|csv"]
        if not s["sheets_built"] or s["sheets_out_of_date"]:
            return ["bubblesheet build-sheets"]
        steps = []
        if not s["answer_key"] and s["has_objective_questions"]:
            steps.append("optional: bubblesheet import-key --key KEY.json")
        if not s["read"]:
            if not s["upload_survey_built"]:
                steps.append("bubblesheet build-upload-survey  (EP Humanize is the default collection route)")
            elif not s["upload_survey_deployed"]:
                steps.append("bubblesheet deploy  (needs an Expected Parrot API key; proceed when authorized)")
            elif not s["photos_in_uploads"]:
                steps.append("after students have uploaded: bubblesheet fetch")
            if s["photos_in_uploads"]:
                steps.append("bubblesheet read")
            else:
                steps.append("only if local collection was requested: bubblesheet read SCAN.pdf")
        elif s.get("answers_needing_review"):
            steps.append("bubblesheet review  (confirm marks with correct and text with transcribe --text-file)")
        elif not s.get("written"):
            steps.append("done: results are in results/responses.csv and results/results.json")
        if s.get("written"):
            from .writing import next_steps
            steps.extend(next_steps(s["written"]))
        return steps


def _still_flagged(raw, key):
    sid, _, name = key.partition("|")
    return name in raw["issues"].get(sid, {})
