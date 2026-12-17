"""Generate, print and read a roster without an exam or an upload survey."""
import csv
from contextlib import redirect_stdout
from datetime import date
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

import pymupdf

from bubblesheet import cli
from bubblesheet.project import Project


class ColdCallTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pr = Project(tmp.name)

    def command(self, *args, project=None, code=0):
        buf = StringIO()
        with redirect_stdout(buf):
            result = cli.main([*args, "--project", str(project or self.pr.root)])
        self.assertEqual(result, code, buf.getvalue())
        return json.loads(buf.getvalue()).get("data")

    def test_shuffled_csv_print_and_reprint(self):
        roster = self.pr.path("names.csv")
        roster.write_text("id,name\n1,Ada\n2,Sam\n3,Sam\n4,Jo\n5,Ben\n")
        args = ["cold-call", "--roster", str(roster), "--seed", "9"]
        pdf = self.pr.path("my-list.pdf")
        data = self.command(*args, "--output", str(pdf))
        self.assertEqual(data["date"], date.today().isoformat())
        self.assertEqual(data["pdf"], str(pdf))
        self.assertEqual(data["pages"], 1)
        self.assertEqual(self.command(*args)["project"], data["project"])
        ids = [s["id"] for s in data["order"]]
        self.assertCountEqual(ids, list("12345"))
        self.assertNotEqual(ids, list("12345"))
        self.assertNotEqual(ids, [s["id"] for s in self.command(*args, "--seed", "42")["order"]])
        with pymupdf.open(pdf) as doc:
            text = doc[0].get_text().splitlines()
            labels = {1: "Ada", 2: "Sam (2)", 3: "Sam (3)", 4: "Jo", 5: "Ben"}
            self.assertEqual([line for line in text if line in labels.values()], [labels[int(i)] for i in ids])
            self.assertIn(data["date"], text)
            for value in ("Answered", "Answered well", "Pass", "Not present"):
                self.assertIn(value, text)
            self.assertNotIn("DRAFT", text)
        self.assertFalse(self.pr.path("roster.json").exists())
        self.command(*args, "--date", "2026-02-30", code=5)
        self.command(*args, "--output", str(roster), code=5)

    def test_marked_multipage_and_corrections(self):
        students = [{"id": str(i), "name": f"Student {i}"} for i in range(31)]
        self.pr.save(students, "roster.json")
        self.pr.save({"course": "unchanged"}, "project.json")
        args = ["cold-call", "--date", "2027-02-09", "--paper", "a4"]
        data = self.command(*args)
        project = data["project"]
        self.assertEqual(self.pr.meta, {"course": "unchanged"})
        self.assertEqual(self.pr.load("roster.json"), students)
        self.assertEqual(self.command(*args, "--seed", str(data["seed"]))["order"], data["order"])
        self.assertEqual(data["pages"], 2)
        scan = self.pr.path("scan.pdf")
        with pymupdf.open(data["pdf"]) as doc:
            for page in doc:
                self.assertIn("2027-02-09", page.get_text())
                for column, letter in enumerate("ABCD"):
                    labels = [word for word in page.get_text("words") if word[4] == letter]
                    for row in [column] + ([4] if page.number == 0 and column < 2 else []):
                        x, y, x2, y2 = labels[row][:4]
                        page.draw_circle(((x+x2)/2, (y+y2)/2), 6.5, fill=(0, 0, 0))
            doc[0].get_pixmap(dpi=200).save(self.pr.path("partial.png"))
            doc.select([1, 0])
            doc.save(scan)
        partial = self.command("read", str(self.pr.path("partial.png")), project=project)
        self.assertEqual(partial["cold_call"]["missing_pages"], [2])
        self.assertEqual(partial["cold_call"]["counts"]["Missing page"], 9)
        with Path(partial["files"]["missing"]).open(encoding="utf-8-sig") as handle:
            self.assertEqual([r["student_id"] for r in csv.DictReader(handle)], [s["id"] for s in data["order"][22:]])
        read = self.command("read", str(scan), project=project)
        self.assertEqual(read["answers_needing_review"], 1)
        self.assertEqual(read["students_read"], 31)
        self.assertEqual(read["cold_call"]["counts"], {"Answered": 2, "Answered well": 2, "Pass": 2,
                                                        "Not present": 2, "Needs review": 1, "Uncalled": 22})
        self.command("correct", "--student", "instructor", "--question", "5", "--answer", "B", project=project)
        with Path(read["cold_call"]["csv"]).open(encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([r["student_id"] for r in rows], [s["id"] for s in data["order"]])
        self.assertEqual([r["status"] for r in rows[:6]], data["options"] + ["Answered well", "Uncalled"])
        self.assertEqual({r["date"] for r in rows}, {"2027-02-09"})
        self.assertEqual(self.command("status", project=project)["students_read"], 31)
        self.assertEqual(self.command("export-edsl", project=project)["rows"], 1)
        other = self.command("cold-call", "--date", "2027-02-10", "--paper", "a4", "--seed", str(data["seed"]))
        self.assertNotEqual(other["project"], project)
        mismatch = self.command("read", str(scan), project=other["project"])
        self.assertEqual(mismatch["students_read"], 0)
        self.assertEqual(mismatch["cold_call"]["counts"], {"Missing page": 31})
