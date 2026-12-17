"""Restaurant cards from print through local or shared-link collection."""
from contextlib import redirect_stdout
import csv
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cv2
import numpy as np
import pymupdf
import zxingcpp

from bubblesheet import cli, humanize, writing
from bubblesheet.project import Project


class FeedbackTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pr = Project(Path(tmp.name)/"restaurant")
        self.url = "https://www.expectedparrot.com/respond/human-surveys/shared"

    def command(self, *args, code=0, command="feedback"):
        output = StringIO()
        with redirect_stdout(output):
            result = cli.main([command, "--project", str(self.pr.root), *map(str, args)])
        self.assertEqual(result, code, output.getvalue())
        return json.loads(output.getvalue()).get("data")

    def marked(self, path, cards):
        with pymupdf.open(self.pr.path("card.pdf")) as template, pymupdf.open() as doc:
            for marks in cards:
                doc.insert_pdf(template)
                page = doc[-1]
                circles = [item["rect"] for item in page.get_drawings() if item["items"][0][0] == "c"
                           and 12 < item["rect"].width < 13 and 12 < item["rect"].height < 13]
                self.assertEqual(len(circles), 20)
                for i, ratings in enumerate(marks):
                    for rating in ratings:
                        box = circles[5*i + int(rating)-1]
                        page.draw_circle((box.tl+box.br)/2, 5, fill=(0,), color=(0,))
                page.insert_text((30, 268), "Great bread!", fontsize=12)
            doc.save(path)

    def test_local_batch_and_report(self):
        from edsl import Survey
        info = self.command()
        self.assertEqual(len(Survey.load(info["survey"]).questions), 5)
        self.assertEqual([q.question_type for q in Survey.load(info["upload_survey"]).questions], ["file_upload"])
        path = self.pr.path("batch.pdf")
        self.marked(path, [["5", "4", "", "23"], ["3", "4", "1", "5"], ["3", "4", "1", "5"]])
        result = self.command("--read", path, info["letter"], "--shift", "Dinner", "--date", "2026-11-03")
        self.assertEqual((result["cards"], result["needs_review"]), (3, 1))
        self.assertEqual(len(result["unusable_inputs"]), 1)
        with open(result["summary"], encoding="utf-8-sig") as f:
            totals = list(csv.reader(f))
        self.assertEqual(totals[1], ["Food", "3", "3.67", "0", "0", "2", "0", "1"])
        self.assertEqual(totals[3][:3], ["Atmosphere", "2", "1.0"])
        self.assertEqual(totals[4][:3], ["Value", "2", "5.0"])
        self.assertIn("Dinner", Path(result["trends"]).read_text())
        self.assertEqual(self.command("--read", path)["already_read"], 3)
        self.assertEqual(self.command(command="status")["cards"], 3)
        self.command("--question", "Drinks", code=5)
        self.command(command="deploy", code=5)
        with patch.object(writing, "ask", side_effect=[{"text": "=<b>bread</b>"}, {"text": ""},
                                                       {"text": "Loved it."}, {"summary": "Good bread."}]) as ask:
            report = self.command("--model", "vision")
            self.assertEqual(ask.call_count, 4)
        html = Path(report["report"]).read_text()
        self.assertIn("Good bread.", html)
        self.assertIn("&lt;b&gt;bread", html)
        self.assertIn("'=<b>", Path(report["responses"]).read_text())

    def test_shared_link_phone_photos(self):
        with patch.object(humanize, "deploy", return_value=("shared", {"respondent_url": self.url})) as deploy:
            info = self.command("--deploy")
            self.command("--deploy")
            deploy.assert_called_once()
            self.assertIsNone(deploy.call_args.args[1])
        with pymupdf.open(info["letter"]) as doc:
            self.assertEqual([link["uri"] for link in doc[0].get_links()], [self.url]*2)
        path = self.pr.path("marked.pdf")
        self.marked(path, [["5", "2", "4", "1"]])
        with pymupdf.open(path) as doc:
            self.assertEqual(tuple(doc[0].rect), (0, 0, 288, 432))
            pix = doc[0].get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
            image = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)
        transform = cv2.getPerspectiveTransform(np.float32([[0,0],[800,0],[800,1200],[0,1200]]),
                                               np.float32([[90,125],[850,72],[945,1280],[55,1340]]))
        photo = cv2.warpPerspective(image, transform, (1000, 1400), borderValue=80)
        photo = cv2.rotate(cv2.GaussianBlur(photo, (3, 3), .8), cv2.ROTATE_90_CLOCKWISE)
        self.assertEqual([b.text for b in zxingcpp.read_barcodes(photo)], [self.url])
        filename = self.pr.path("image.jpg")
        cv2.imwrite(str(filename), photo)
        file = SimpleNamespace(path=filename, suffix="jpg")
        rows = [dict(agent=SimpleNamespace(name=uid), answer={"page_1": file}) for uid in ("one", "two")]
        with patch.object(humanize, "fetch", side_effect=[rows, rows[::-1]]):
            self.assertEqual(self.command("--fetch")["added"], 2)
            self.assertEqual(self.command("--fetch")["added"], 0)
        for row in self.pr.load("results", "cards.json"):
            self.assertEqual(list(row["ratings"].values()), [5, 2, 4, 1])

    def test_counter_service_press_file(self):
        with patch.object(humanize, "deploy", return_value=("shared", {"respondent_url": self.url})):
            info = self.command("--counter", "Campus / E62", "--title", "Campus Marketplace", "--deploy")
        self.assertEqual(self.command()["press"], info["press"])
        with pymupdf.open(info["press"]) as doc:
            page = doc[0]
            self.assertEqual(tuple(page.trimbox), (9, 9, 297, 441))
            self.assertEqual(tuple(page.bleedbox), (0, 0, 306, 450))
            self.assertIn("CAMPUS / E62", page.get_text())
            self.assertNotIn("server", page.get_text())
            self.assertEqual(page.get_links()[0]["uri"], self.url)
        path = self.pr.path("proof.pdf")
        self.marked(path, [["4", "1", "2", "5"]])
        self.assertEqual(self.command("--read", path)["cards"], 1)
        self.assertEqual(list(self.pr.load("results", "cards.json")[0]["ratings"].values()), [4, 1, 2, 5])

    def test_validation_and_custom_cards(self):
        self.command("--question", "Food", "--question", "FOOD", code=5)
        self.command("--title", "Café Alba", "--question", "Brunch")
        self.command("--fetch", code=5)
        with patch.object(humanize, "deploy", return_value=("shared", {"respondent_url": self.url+"?token=secret"})):
            self.command("--deploy", code=5)
        with pymupdf.open(self.pr.path("card.pdf")) as doc:
            self.assertIn("Brunch", doc[0].get_text())
            self.assertFalse(doc[0].get_links())
