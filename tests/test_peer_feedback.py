"""Paper feedback for shared packets, with one mocked class upload link."""
import csv
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pymupdf

from bubblesheet import cli, humanize
from bubblesheet.project import Project


class PeerFeedbackTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pr = Project(tmp.name)
        self.roster = [{"id": str(i), "name": name} for i, name in enumerate(
            ["Ada", "Bo", "Cal", "Dee", "Eli", "Flo"], 1)]
        self.pr.save(self.roster, "roster.json")
        self.pr.save([dict(question_name="q", question_text="Pick a color.", question_options=["Red", "Blue"])],
                     "survey.json")
        self.teams = self.pr.save({"A": ["Ada", "Bo", "Cal"], "B": ["Dee", "Eli"], "C": ["Flo"]}, "teams.json")
        self.command("build-sheets", "--groups", self.teams)
        self.url = "https://www.expectedparrot.com/respond/human-surveys/demo"

    def command(self, *args, code=0, project=None):
        out = StringIO()
        with redirect_stdout(out):
            result = cli.main([*args, "--project", str((project or self.pr).root)])
        self.assertEqual(result, code, out.getvalue())
        self.assertNotIn("token=", out.getvalue())
        return json.loads(out.getvalue())

    def feedback(self, *args, code=0):
        return self.command("peer-feedback", *args, code=code)

    def test_one_class_link_and_individual_paper_ratings(self):
        from edsl import Survey
        upload = self.command("build-upload-survey")["data"]
        shared = Path(upload["files"]["upload_survey_ep"])
        before = shared.read_bytes()
        self.pr.save([{"score": 88}], "results", "results.json")
        with patch.object(humanize, "deploy", return_value=("demo", {"respondent_url": self.url})) as deploy, \
                patch.object(humanize, "export_links") as export:
            preview = self.feedback()
            deploy.assert_not_called()
            self.assertIn("G003", preview["warnings"][0])
            self.assertEqual(preview["data"]["reviewers"], 5)
            self.assertEqual(preview["data"]["ratings_expected"], 8)
            upload = Survey.load(preview["data"]["upload_survey"])
            self.assertEqual([q.question_type for q in upload.questions], ["file_upload"])
            with pymupdf.open(preview["data"]["draft"]) as doc:
                self.assertTrue(all("DRAFT" in p.get_text() and not p.get_links() for p in doc))
            receipt = self.feedback("--deploy")["data"]
            self.feedback("--deploy")
            deploy.assert_called_once()
            self.assertIsNone(deploy.call_args.args[1])
            self.assertEqual(Survey.from_dict(deploy.call_args.args[0]), upload)
            export.assert_not_called()
        self.assertEqual(shared.read_bytes(), before)
        self.assertNotIn("humanize", self.pr.meta)
        self.assertFalse(self.pr.path("upload", "links.csv").exists())
        self.assertEqual(receipt["upload_url"], self.url)
        folder = Project(receipt["project"])
        expected = {"Ada": ["Bo", "Cal"], "Bo": ["Ada", "Cal"], "Cal": ["Ada", "Bo"],
                    "Dee": ["Eli"], "Eli": ["Dee"]}
        replies = {"Ada": [5, 2], "Bo": [4, 5], "Cal": [1, None], "Dee": [3]}
        rows = []
        with pymupdf.open(receipt["printable"]) as doc:
            self.assertEqual(len(doc), 5)
            for page, (name, targets) in zip(doc, expected.items()):
                self.assertEqual([link["uri"] for link in page.get_links()], [self.url])
                text = page.get_text().splitlines()
                self.assertIn(f"Reviewer: {name}", text)
                self.assertEqual([t for t in text if t in expected], targets)
                self.assertNotIn("DRAFT", text)
                if name not in replies:
                    continue
                # Fill the bubbles using the printed number positions, independently of the saved map.
                for i, value in enumerate(replies[name]):
                    if value is None:
                        continue
                    labels = [w for w in page.get_text("words") if w[4] == str(value) and w[1] > 140
                              and w[2] - w[0] < 4]
                    x, y, right, bottom = labels[i][:4]
                    page.draw_circle(((x+right)/2, (y+bottom)/2), 6.5, fill=(0, 0, 0))
                photo = self.pr.path(f"{name}.png")
                page.get_pixmap(dpi=200).save(photo)
                rows.append({"answer": {"page_1": SimpleNamespace(path=photo, suffix="png")}})
        with patch.object(humanize, "fetch", return_value=rows[::-1]) as fetch:
            report = self.feedback("--fetch")["data"]
            fetch.assert_called_once_with("demo")
        self.assertEqual((report["ratings_received"], report["reviewers_complete"]), (6, 3))
        self.assertEqual(report["answers_needing_review"], 1)
        self.assertEqual([s["name"] for s in report["students_missing_or_incomplete"]], ["Eli"])
        with Path(report["summary"]).open(encoding="utf-8-sig") as f:
            students = {r["name"]: r for r in csv.DictReader(f)}
        self.assertEqual({name: r["mean_rating"] for name, r in students.items()},
                         {"Ada": "2.5", "Bo": "5.0", "Cal": "3.5", "Dee": "", "Eli": "3.0"})
        with Path(report["ratings"]).open(encoding="utf-8-sig") as f:
            pairs = list(csv.DictReader(f))
        self.assertCountEqual([(r["reviewer_name"], r["peer_name"]) for r in pairs],
                              [(name, peer) for name in expected for peer in expected[name]])
        self.command("correct", "--student", "3", "--question", "2", "--answer", "3", project=folder)
        with Path(report["summary"]).open(encoding="utf-8-sig") as f:
            bo = next(r for r in csv.DictReader(f) if r["name"] == "Bo")
        self.assertEqual(bo["mean_rating"], "4.0")
        self.assertEqual(self.pr.load("results", "results.json"), [{"score": 88}])
        self.assertTrue(self.command("status")["data"]["peer_feedback"]["ratings_fetched"])

    def test_custom_questions_print_scan_and_report_separately(self):
        prompts = ["How well did this person meet deadlines?", "How well did they support others?"]
        options = ["--question", prompts[0], "--question", prompts[1]]
        self.feedback("--question", "  ", code=5)
        self.feedback("--question", "One", "--question", "one", code=5)
        self.feedback(*options)
        self.assertEqual(self.feedback("--default-questions")["data"]["ratings_expected"], 8)
        preview = self.feedback(*options)["data"]
        self.assertEqual(preview["ratings_expected"], 16)
        self.feedback("--question", "oversize" * 30, code=5)
        self.assertEqual(self.feedback()["data"]["questions"], prompts)
        with patch.object(humanize, "deploy", return_value=("demo", {"respondent_url": self.url})):
            data = self.feedback("--deploy")["data"]
        self.feedback("--question", "Different question", code=5)
        self.feedback("--default-questions", code=5)
        folder = Project(data["project"])
        with pymupdf.open(data["printable"]) as doc:
            page = doc[0]
            text = page.get_text().splitlines()
            self.assertEqual([t for t in text if t in prompts or t in ("Bo", "Cal")],
                             ["Bo", prompts[0], "Bo", prompts[1], "Cal", prompts[0], "Cal", prompts[1]])
            for q, score in zip(folder.layout()["questions"], [5, 1, 3, 4]):
                x, y = q["bubbles"][score-1]
                page.draw_circle((x*72/25.4, y*72/25.4), 6.5, fill=(0, 0, 0))
            photo = self.pr.path("ada.png")
            page.get_pixmap(dpi=200).save(photo)
        rows = [{"answer": {"page_1": SimpleNamespace(path=photo, suffix="png")}}]
        with patch.object(humanize, "fetch", return_value=rows):
            report = self.feedback("--fetch")["data"]
        self.assertEqual((report["ratings_received"], report["reviewers_complete"]), (4, 1))
        with Path(report["summary"]).open(encoding="utf-8-sig") as f:
            scores = {(r["name"], r["question"]): r["mean_rating"] for r in csv.DictReader(f)}
        self.assertEqual([scores[name, prompt] for name in ("Bo", "Cal") for prompt in prompts],
                         ["5.0", "1.0", "3.0", "4.0"])

    def test_shared_deployment_and_regrouping(self):
        self.feedback("--fetch", code=3)
        with patch.object(humanize, "deploy", return_value=("demo", {"respondent_url": self.url + "?token=secret"})):
            self.feedback("--deploy", code=5)
        self.command("build-sheets", "--group-size", "3", "--group-seed", "42")
        self.assertEqual(self.feedback()["data"]["ratings_expected"], 12)
        self.feedback("--fetch", code=3)

    def test_singletons_individual_packets_and_duplicate_names(self):
        self.command("build-sheets", "--groups", self.pr.save([[s["id"]] for s in self.roster], "solo.json"))
        self.feedback(code=5)
        self.command("build-sheets", "--individual")
        self.feedback(code=5)
        roster = [dict(s, name="Sam") for s in self.roster[:3]]
        self.pr.save(roster, "roster.json")
        self.command("build-sheets", "--groups", self.pr.save([["1", "2", "3"]], "same.json"))
        with pymupdf.open(self.feedback()["data"]["draft"]) as doc:
            self.assertIn("member 1", doc[1].get_text())
            self.assertIn("member 3", doc[1].get_text())
            self.assertNotIn("member 2", doc[1].get_text())

    def test_mixed_sizes_and_duplex(self):
        from edsl import Survey
        roster = [{"name": f"Member {i}", "id": str(i)} for i in range(13)]
        self.pr.save(roster, "roster.json")
        groups = self.pr.save([list(range(11)), [11, 12]], "long.json")
        self.command("build-sheets", "--groups", groups, "--duplex")
        data = self.feedback()["data"]
        layout = Project(data["project"]).layout()
        self.assertGreater(layout["student_pages"]["0"], 1)
        self.assertEqual(layout["student_pages"]["12"], 1)
        upload = Survey.load(data["upload_survey"])
        self.assertEqual(upload.question_names[0], "answer_pages")
        self.assertEqual(len(upload.questions), layout["n_pages"] + 1)
        with pymupdf.open(data["draft"]) as doc:
            for index, page in enumerate(doc):
                if "page 1 of" in page.get_text():
                    self.assertEqual(index % 2, 0)
