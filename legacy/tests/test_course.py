"""Semester workflows using local scans and stable student IDs."""
import csv
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

import pymupdf

from bubblesheet import cli
from bubblesheet.project import Project


class CourseTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Project(temp.name)
        self.course = Project(self.root.path("econ"))
        self.students = [dict(id=f"0{i}", name=name) for i, name in enumerate(
            ["Bo", "Ada", "Dee", "Cal", "Eli", "Flo"], 1)]
        self.roster = self.root.save(self.students, "students.json")
        self.survey = self.root.save([dict(question_name="q", question_options=["Yes", "No"],
                                           question_text="Ready?")], "input.json")
        self.key = self.root.save({"q": "Yes"}, "answers.json")
        self.command("course", "--roster", self.roster, "--title", "Economics")

    def command(self, *args, pr=None, code=0):
        buf = StringIO()
        with redirect_stdout(buf):
            result = cli.main([*args, "--project", str((pr or self.course).root)])
        self.assertEqual(result, code, buf.getvalue())
        return json.loads(buf.getvalue()).get("data")

    def setup_exam(self, name, *args):
        exam = Project(self.course.path(name))
        self.command("setup", "--course", str(self.course.root), "--survey", self.survey,
                     "--key", self.key, "--no-upload-survey", *args, pr=exam)
        return exam

    def scan(self, pr, marks, pdf=None):
        layout = pr.layout()
        scan = pr.path("marked.pdf")
        with pymupdf.open(pdf or pr.path("sheets", "sheets.pdf")) as doc:
            packet = "attendance" in layout or "cold_call" in layout
            for i, choice in enumerate(marks):
                if choice is not None:
                    q = layout["questions"][i if packet else 0]
                    x, y = q["bubbles"][choice]
                    doc[0 if packet else i].draw_circle((x*72/25.4, y*72/25.4), 6.5, fill=(0, 0, 0))
            if not packet:
                doc.select(list(range(len(marks))))
            doc.save(scan)
        return self.command("read", str(scan), pr=pr)

    def test_weighted_overview_group_grades_and_corrections(self):
        q1 = self.setup_exam("quiz")
        self.scan(q1, [0, 1, None, 0])
        teams = self.root.save([["01", "02", "03"], ["04", "05", "06"]], "teams.json")
        q2 = self.setup_exam("lab", "--weight", "3", "--groups", teams)
        self.scan(q2, [1, 0])
        data = self.command("course-report", "--below", "50")
        self.assertEqual([s["objective_percent"] for s in data["students"]], [25, 0, 0, 100, 100, 100])
        self.assertEqual(data["below_threshold"], ["01", "02", "03"])
        self.assertEqual(data["students"][2]["pending"], {"quiz": "needs review"})
        self.assertEqual(data["students"][4]["pending"], {"quiz": "missing"})
        selected = self.command("course-report", "--assignment", "quiz", "--below", "50")
        self.assertEqual(selected["below_threshold"], ["02"])
        self.assertNotEqual(selected["files"]["overview"], data["files"]["overview"])
        self.assertEqual(selected["students"][0]["objective_percent"], 100)
        self.command("course-report", "--assignment", "unknown", code=5)
        self.command("correct", "--student", "02", "--question", "1", "--answer", "Y", pr=q2)
        self.command("course", "--add-project", str(q2.root), "--weight", "1")
        data = self.command("course-report", "--below", "60")
        self.assertEqual(len(data["assignments"]), 2)
        self.assertEqual([s["objective_percent"] for s in data["students"][:3]], [100, 50, 100])
        self.assertEqual(data["below_threshold"], ["02"])
        with Path(data["files"]["gradebook"]).open(encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([r["student_id"] for r in rows], [s["id"] for s in self.students])
        self.assertEqual(rows[2]["percent quiz"], "")
        self.assertEqual(rows[1]["percent quiz"], "0.0")
        self.command("import-key", "--key", self.root.save({"q": "No"}, "new.json"), pr=q1)
        self.assertEqual(self.command("course-report")["students"][0]["pending"], {"quiz": "stale"})
        self.command("grade", pr=q1)
        self.assertEqual(self.command("course-report")["students"][0]["objective_percent"], 50)
        self.command("course", "--remove-project", str(q1.root))
        self.assertTrue(q1.path("results", "results.json").exists())
        self.assertEqual(len(self.command("status")["assignments"]), 1)

    def test_attendance_and_least_called(self):
        att = self.command("attendance", "--date", "2027-09-01")
        attend = Project(att["project"])
        self.assertEqual([s["name"] for s in att["order"]], sorted(s["name"] for s in self.students))
        data = self.scan(attend, [0, 1, 2, 3, None, 0], att["pdf"])
        self.assertEqual(data["attendance"]["counts"], {"Present": 2, "Absent": 1, "Late": 1, "Excused": 1,
                                                       "Needs review": 1})
        self.assertEqual(self.command("status", pr=attend)["answers_needing_review"], 1)
        self.command("correct", "--student", "instructor", "--question", "5", "--answer", "C", pr=attend)
        self.assertEqual(self.command("course-report")["students"][4]["activity"], {"Late": 1})
        args = ["cold-call", "--seed", "23"]
        first = self.command(*args, "--date", "2027-09-01")
        self.scan(Project(first["project"]), [0, 2, 3, None, None, None], first["pdf"])
        second = self.command(*args, "--date", "2027-09-03")
        self.scan(Project(second["project"]), [1, None, 0, None, None, None], second["pdf"])
        # Future meetings are invisible when regenerating an earlier order.
        middle = self.command(*args, "--date", "2027-09-02", "--least-called")
        self.assertEqual(middle["order"], first["order"][2:] + first["order"][:2])
        last = self.command(*args, "--date", "2027-09-04", "--least-called")
        self.assertEqual(last["order"], first["order"][3:] + [first["order"][i] for i in (1, 2, 0)])
        self.command("correct", "--student", "instructor", "--question", "1", "--answer", "-", pr=Project(second["project"]))
        data = self.command("course-report")
        self.assertEqual(data["meetings"], {"cold_call": 2, "attendance": 1})
        self.assertEqual(sum(s["calls"] for s in data["students"]), 3)
        self.assertTrue(all(s["objective_percent"] is None for s in data["students"]))
        with Path(data["files"]["activity"]).open(encoding="utf-8-sig") as f:
            self.assertEqual(len(list(csv.DictReader(f))), 18)

    def test_rotated_groups_and_snapshot(self):
        options = ["--group-size", "2", "--group-seed", "11"]
        first = self.setup_exam("lab1", *options)
        preview = self.command("groups", "--rotate", *options)
        self.assertEqual(preview["grouping"]["repeated_pairs"], 0)
        self.assertEqual(len(self.command("status")["assignments"]), 1)
        second = self.setup_exam("lab2", "--rotate", *options)
        self.assertEqual(second.layout()["students"], preview["groups"])
        self.assertEqual(self.command("groups", pr=second)["groups"], preview["groups"])
        self.assertNotEqual(first.layout()["students"], second.layout()["students"])
        self.command("course", "--roster", self.root.save(self.students[1:] + [dict(id="07", name="Gus")], "new.json"))
        self.assertEqual(first.load("roster.json"), self.students)
        data = self.command("course-report")
        self.assertEqual(data["students"][-1]["pending"], {})
        self.assertEqual(self.command("attendance")["students"], 6)
        self.command("course", "--roster", self.root.save([dict(id="01", name="Other")], "bad.json"), code=5)
        self.assertEqual(self.command("status")["students"], 6)

    def test_private_overview_embeds_text_safely(self):
        name = "Pat </script><b>Student</b>"
        path = self.root.save([dict(id="07", name=name)], "new.json")
        self.command("course", "--roster", path)
        overview = Path(self.command("course-report")["files"]["overview"]).read_text(encoding="utf-8")
        self.assertNotIn(name, overview)
        payload = overview.split('<script id="data" type="application/json">')[1].split("</script>")[0]
        self.assertEqual(json.loads(payload)["students"][0]["name"], name)
        self.assertNotIn(str(self.root.root), payload)

    def test_course_validation(self):
        self.command("setup", "--course", str(self.course.root), "--survey", self.survey, code=5)
        self.command("course-report", "--below", "110", code=5)
        self.command("course", "--weight", "5", code=5)
        self.command("groups", "--rotate", code=5)
        self.command("cold-call", "--least-called", pr=self.root, code=3)
        self.command("setup", "--course", str(self.course.root), "--survey", self.survey,
                     "--weight", "-2", pr=self.root, code=5)
        self.assertFalse(self.root.path("survey.json").exists())
        self.command("course", "--add-project", self.command("attendance")["project"], code=5)
