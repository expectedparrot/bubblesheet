"""Offline checks for print variants and EDSL uploads. Run with unittest discover."""
import csv
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import pymupdf

from bubblesheet import cli, humanize
from bubblesheet.project import Project


class PrintUploadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Project(tmp.name)
        self.students = [{"name": "First", "id": "01"}, {"name": "Second", "id": "02"}]
        self.project.save(self.students, "roster.json")
        self.survey(5)

    def survey(self, count):
        self.project.save({"questions": [
            {"question_name": f"q{i}", "question_text": f"Prompt {i}",
             "question_options": ["One", "Two", "Three", "Four"]}
            for i in range(count)
        ]}, "survey.json")

    def command(self, *args, code=0):
        out = StringIO()
        with redirect_stdout(out):
            result = cli.main([*args, "--project", str(self.project.root)])
        self.assertEqual(result, code, out.getvalue())
        self.assertNotIn("token=", out.getvalue())
        return json.loads(out.getvalue()).get("data")

    def test_question_placement(self):
        pr = self.project
        self.command("setup", "--survey", str(pr.path("survey.json")), "--roster",
                     str(pr.path("roster.json")), "--no-upload-survey", "--include-questions", "--no-handout")
        self.assertFalse(pr.path("sheets", "questions.pdf").exists())
        path = pr.path("sheets", "sheets.pdf")
        with pymupdf.open(path) as doc:
            self.assertIn("Prompt 4", doc[0].get_text())
            self.assertFalse(doc[0].get_links())
        self.survey(150)
        self.command("build-sheets", "--no-questions")
        with pymupdf.open(path) as doc:
            self.assertGreater(len(doc), 2)
            self.assertTrue(all("Prompt" not in page.get_text() for page in doc))
        with pymupdf.open(pr.path("sheets", "questions.pdf")) as doc:
            self.assertIn("Prompt 149", doc[-1].get_text())
        original = path.read_bytes()
        self.command("build-sheets", "--include-questions", code=5)
        self.assertEqual(path.read_bytes(), original)

    def test_native_exam_and_distinct_upload_survey(self):
        from edsl import Survey
        from bubblesheet import sheets
        pr = self.project
        build = sheets.build

        def verify_source(*args, **kwargs):
            self.assertEqual(len(Survey.load(str(pr.path("survey.ep"))).questions), 5)
            return build(*args, **kwargs)

        with patch.object(sheets, "build", side_effect=verify_source):
            data = self.command("setup", "--survey", str(pr.path("survey.json")),
                                "--roster", str(pr.path("roster.json")))
        upload = Survey.load(data["steps"]["build-upload-survey"]["files"]["upload_survey_ep"])
        self.assertEqual([q.question_type for q in upload.questions], ["file_upload"])
        self.assertIn("submit once", upload.questions[0].question_text)

    def test_duplex_student_boundaries(self):
        from bubblesheet import sheets
        pr = self.project
        # Check odd and even page counts, personalized handouts, and unchanged IDs.
        for count in (5, 60, 120):
            self.survey(count)
            single = self.command("build-sheets", "--simplex", "--shuffle-questions", "--seed", "42")
            data = self.command("build-sheets", "--duplex")
            self.assertEqual(single["form_id"], data["form_id"])
            with pymupdf.open(data["files"]["sheets"]) as doc:
                self.assertEqual(len(doc), data["pdf_pages"])
                n = data["pages_per_student"]
                stride = n + n % 2
                for i, student in enumerate(self.students):
                    self.assertEqual((i * stride) % 2, 0)
                    self.assertIn(student["name"], doc[i * stride].get_text())
                    if n % 2:
                        self.assertIn("Do not upload", doc[i * stride + n].get_text())
                        self.assertNotIn("Exam / page ID", doc[i * stride + n].get_text())
            with pymupdf.open(data["files"]["handout"]) as doc:
                starts = [page.number for page in doc if "Page 1\n" in page.get_text()]
                self.assertEqual(len(starts), 2)
                self.assertTrue(all(p % 2 == 0 for p in starts))
            self.assertEqual(self.command("build-sheets")["duplex"], True)
        self.assertFalse(self.command("build-sheets", "--simplex")["duplex"])

    def test_variable_page_upload_fields(self):
        from edsl import Survey, AgentList
        survey, agents = humanize.build_upload_survey({
            "n_pages": 3, "title": "Exam", "students": self.students,
            "student_pages": {"01": 1, "02": 3}, "duplex": True})
        restored = Survey.from_dict(survey)
        self.assertEqual([q.question_name for q in restored.questions], ["answer_pages", "page_1", "page_2", "page_3"])
        restored_agents = AgentList.from_dict(agents)
        self.assertEqual([a.traits["answer_pages"] for a in restored_agents], [1, 3])
        skip_rules = [r for r in restored.rule_collection if r.before_rule]
        self.assertEqual(len(skip_rules), 2)
        self.assertTrue(all(r.evaluate({"answer_pages": 1}) for r in skip_rules))
        self.assertTrue(all(not r.evaluate({"answer_pages": 3}) for r in skip_rules))

    def test_deploy_builds_submission_pdf(self):
        pr = self.project
        setup = self.command("setup", "--survey", str(pr.path("survey.json")),
                             "--roster", str(pr.path("roster.json")), "--duplex")
        draft = setup["steps"]["build-sheets"]
        self.assertFalse(draft["print_ready"])
        for filename in ("sheets", "handout"):
            with pymupdf.open(draft["files"][filename]) as doc:
                for page in doc:
                    self.assertIn("NOT READY TO PRINT", page.get_text())
                    draft_spans = [span for block in page.get_text("dict")["blocks"]
                                   for line in block.get("lines", []) for span in line["spans"]
                                   if span["text"] == "DRAFT"]
                    self.assertEqual(len(draft_spans), 1)
                    self.assertGreaterEqual(draft_spans[0]["size"], 90)

        def export(uuid, path):
            with path.open("w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=["student_id", "student_name", "url"])
                writer.writeheader()
                for s in self.students:
                    writer.writerow({"student_id": s["id"], "student_name": s["name"],
                                     "url": f"https://www.expectedparrot.com/respond/human-surveys/{uuid}?token={s['id']}"})
            return str(path)

        with patch.object(humanize, "deploy", return_value=("demo", {})), \
                patch.object(humanize, "export_links", side_effect=export):
            data = self.command("deploy")
        self.assertTrue(data["printable"]["print_ready"])
        for path in data["printable"]["files"].values():
            with pymupdf.open(path) as doc:
                self.assertTrue(all("DRAFT" not in p.get_text() for p in doc))
        with pymupdf.open(draft["files"]["sheets"]) as doc:
            self.assertIn("DRAFT", doc[0].get_text())
        with pymupdf.open(data["printable"]["files"]["sheets"]) as doc:
            self.assertEqual(len(doc), 4)
            for page in (doc[0], doc[2]):
                self.assertIn("Scan to complete", page.get_text())
                self.assertIn("Exam / page ID", page.get_text())
                self.assertIn("Do not scan", page.get_text())
                self.assertIn("submit once", page.get_text())
                self.assertIn("all four corners and both codes", page.get_text())
                self.assertIn("Duplex: flip on long edge; keep spacer pages.", page.get_text())
                self.assertEqual(len(page.get_links()), 1)
        data = self.command("read", data["printable"]["files"]["sheets"])
        self.assertEqual(data["students_read"], 2)
        self.assertFalse(data["students_missing_or_incomplete"])

    def test_local_collection_does_not_need_submission_link(self):
        pr = self.project
        data = self.command("setup", "--survey", str(pr.path("survey.json")),
                            "--roster", str(pr.path("roster.json")), "--no-upload-survey")
        built = data["steps"]["build-sheets"]
        self.assertTrue(built["print_ready"])
        for path in (built["files"]["sheets"], built["files"]["handout"]):
            with pymupdf.open(path) as doc:
                self.assertTrue(all("DRAFT" not in p.get_text() for p in doc))
        with pymupdf.open(built["files"]["sheets"]) as doc:
            self.assertIn("Return all numbered answer pages to your instructor", doc[0].get_text())

    def test_instructions_on_every_answer_page(self):
        from bubblesheet import sheets
        pr = self.project
        self.survey(90)
        for paper, placement in (("letter", "--no-questions"), ("a4", "--inline-bubbles")):
            data = self.command("build-sheets", "--paper", paper, placement)
            layout = pr.layout()
            self.assertGreater(layout["n_pages"], 1)
            output = pr.path("sheets", "instructions.pdf")
            sheets.write_sheets(layout, output, links={s["id"]: "https://example.com/upload" for s in self.students})
            with pymupdf.open(output) as doc:
                for page in doc:
                    text = page.get_text()
                    self.assertIn("One photo per page", text)
                    self.assertIn("page 1 to page_1, page 2 to page_2", text)
                    self.assertIn("photograph each side separately", text)
                    self.assertIn("Skip spacers and question-only handouts", text)
                    self.assertIn(f"Attach all {layout['n_pages']} answer pages, then submit once", text)
                    instructions = page.search_for("One photo per page")[0]
                    self.assertLess(instructions.y1 * 25.4 / 72, sheets.GRID_TOP)
                    for block in page.get_text("dict")["blocks"]:
                        for line in block.get("lines", []):
                            for span in line["spans"]:
                                if "One photo per page" in span["text"]:
                                    self.assertGreaterEqual(span["size"], 7)
                    self.assertTrue(all(0 <= word[0] < word[2] <= page.rect.width and
                                        0 <= word[1] < word[3] <= page.rect.height for word in page.get_text("words")))
            with pymupdf.open(data["files"]["handout"]) as doc:
                self.assertTrue(all("Do not upload this page" in page.get_text() for page in doc))

    def test_nondefault_format_warning(self):
        pr = self.project
        survey = pr.save({"questions": [{"question_name": "why", "question_text": "Why?",
                                         "question_type": "free_text"}]}, "writing.json")
        output = StringIO()
        with redirect_stdout(output):
            code = cli.main(["import-survey", "--project", str(pr.root), "--survey", survey])
        self.assertEqual(code, 0, output.getvalue())
        self.assertIn("why (free_text)", " ".join(json.loads(output.getvalue())["warnings"]))

    def test_branding_on_all_printed_pages(self):
        from bubblesheet import sheets
        pr = self.project
        for paper, placement in (("letter", "--no-questions"), ("a4", "--inline-bubbles")):
            data = self.command("build-sheets", "--paper", paper, placement, "--duplex",
                                "--shuffle-questions", "--seed", "42")
            submission = pr.path("sheets", "branded-submit.pdf")
            sheets.write_sheets(pr.layout(), submission,
                                links={s["id"]: "https://example.com/upload" for s in self.students})
            for path in (data["files"]["sheets"], data["files"]["handout"], submission):
                with pymupdf.open(path) as doc:
                    for page in doc:
                        self.assertEqual(page.get_text().count("expectedparrot.com"), 1)
                        images = page.get_images(full=True)
                        self.assertEqual(len(images), 1)
                        bounds = pymupdf.Rect(next(box for kind, box in page.get_bboxlog() if kind == "fill-image"))
                        self.assertGreater(bounds.y0, page.rect.height - 22 * 72 / 25.4)
                        self.assertGreater(bounds.x0, 19 * 72 / 25.4)
                        self.assertLess(bounds.x1, 37 * 72 / 25.4)
                        # Keep the supplied artwork black, with its bounds safely
                        # outside the response areas and scan markers.
                        pixels = page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
                        scale = 200 / 72
                        ink = min(pixels.pixel(x, y)[0]
                                  for y in range(int(bounds.y0 * scale), int(bounds.y1 * scale))
                                  for x in range(int(bounds.x0 * scale), int(bounds.x1 * scale)))
                        self.assertLess(ink, 40)
            reading = self.command("read", str(submission))
            self.assertEqual(reading["students_read"], len(self.students))
            self.assertFalse(reading["students_missing_or_incomplete"])

    def test_guide_starts_with_real_exam(self):
        guide = self.command("guide")["instructions"]
        self.assertEqual(guide, self.command("guide", "--exam")["instructions"])
        self.assertIn("Default: completed exams are uploaded", guide)
        self.assertIn("Do not propose or run rehearsals", guide)

    def test_correction_sources_preserve_review_history(self):
        pr = self.project
        self.command("build-sheets")
        self.command("read", str(pr.path("sheets", "sheets.pdf")))
        self.command("correct", "--student", "01", "--question", "1", "--answer", "B",
                     "--source", "agent", code=5)
        self.assertFalse(pr.path("grading", "correction-history.json").exists())
        data = self.command("correct", "--student", "01", "--question", "1", "--answer", "B",
                            "--source", "agent", "--note", "One clearly filled B; neighbors empty.")
        self.assertEqual(data["recorded"]["source"], "agent")
        history = pr.load("grading", "correction-history.json")
        self.assertEqual(history[0]["source"], "agent")
        self.assertEqual(history[0]["answer"], "B")
        self.assertIsNotNone(history[0]["reader_issue"])
        self.command("correct", "--student", "01", "--question", "1", "--answer", "A")
        history = pr.load("grading", "correction-history.json")
        self.assertEqual(len(history), 2)
        self.assertEqual(history[1]["source"], "instructor")
        self.assertEqual(history[1]["previous_answer"], "B")
        self.command("grade")
        self.assertEqual(pr.load("results", "results.json")[0]["answer"]["q0"], "One")
        self.assertEqual(pr.load("grading", "correction-history.json"), history)

    def test_missing_model_provider_has_actionable_error(self):
        from bubblesheet import writing
        from bubblesheet.envelope import BubbleError
        with patch("edsl.Model", side_effect=ModuleNotFoundError("No module named 'anthropic'")):
            with self.assertRaises(BubbleError) as caught:
                writing.ask("example-model", "Transcribe", {})
        self.assertEqual(caught.exception.code, "MODEL_DEPENDENCY_ERROR")
        self.assertIn("edsl[inference]==", caught.exception.suggestion)
        self.assertIn("without --force", caught.exception.suggestion)

    def test_written_guide_job_runs_offline_with_images_and_memory(self):
        from edsl import Jobs, Model
        from PIL import Image
        pr = self.project
        pr.path("results").mkdir()
        Image.new("RGB", (50, 30), "white").save(pr.path("results", "part.png"))
        pr.save([dict(student_id="JH", question_name="essay", prompt="Explain opportunity cost.",
                      missing_pages=[], parts=[dict(image="part.png"), dict(image="part.png")])],
                "results", "written.json")
        pr.save({"essay": {"max_points": 10, "criteria": "Concept 3; application 4; explanation 3."}}, "rubric.json")
        guide = self.command("guide", "--written")["instructions"]
        code = guide.split("```python\n", 1)[1].split("```", 1)[0]
        code = code.replace('project = Path("exams/unit4")', f"project = Path({str(pr.root)!r})")
        model = Model("test", canned_response={"transcript": "Our alternative is studying.",
                                               "points": "7", "feedback": "Concept 2/3; application 3/4; explanation 2/3."})
        run = Jobs.run

        def offline(job, **kwargs):
            self.assertEqual(kwargs["remote_inference_results_visibility"], "private")
            self.assertEqual(job.scenarios[0]["page_1"].suffix, "png")
            self.assertEqual(job.scenarios[0]["page_2"].suffix, "png")
            return run(job, disable_remote_inference=True, cache=False,
                       disable_remote_cache=True, stop_on_exception=True)

        namespace = {}
        with patch.object(Jobs, "run", offline), patch("edsl.Model", return_value=model), redirect_stdout(StringIO()):
            exec(compile(code, "WRITTEN_GRADING.md", "exec"), namespace)
        result = namespace["results"][0]
        self.assertEqual(result.answer["points"], 7)
        prompts = str(result["prompt"])
        self.assertIn("Our alternative is studying.", prompts)
        self.assertIn("Explain opportunity cost.", prompts)
        self.assertEqual(namespace["survey"].memory_plan["feedback"], ["transcript", "points"])
        self.assertTrue(pr.path("grading", "grading_results.ep").is_file())

    def test_personal_links(self):
        import numpy as np
        import zxingcpp
        pr = self.project
        self.command("build-sheets", "--sample", "4", "--shuffle-questions", "--shuffle-options", "--seed", "42")
        original = pr.layout()
        self.command("build-sheets", "--submit-qr", code=3)
        pr.update_meta(humanize={"uuid": "demo", "form_id": pr.layout()["survey_id"]})
        path = pr.path("upload", "links.csv")
        path.parent.mkdir()
        urls = ["https://www.expectedparrot.com/respond/human-surveys/demo?token=" + s["id"]
                for s in self.students]
        with path.open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["student_id", "student_name", "url"])
            for i in (1, 0):
                writer.writerow([self.students[i]["id"], self.students[i]["name"], urls[i]])
        for flag in ("--include-questions", "--no-questions"):
            data = self.command("build-sheets", "--submit-qr", flag)
            self.assertEqual(original, pr.layout())
            with pymupdf.open(data["files"]["sheets"]) as doc:
                self.assertEqual(len(doc), 2)
                for i, page in enumerate(doc):
                    self.assertEqual([link["uri"] for link in page.get_links()], [urls[i]])
                    link_box = page.get_links()[0]["from"]
                    self.assertLess(link_box.x1, original["qr_mm"][0] * 72 / 25.4 - 90 * 72 / 25.4)
                    pixels = page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
                    raster = np.frombuffer(pixels.samples, dtype=np.uint8).reshape(pixels.height, pixels.width)
                    x0, y0, x1, y1 = [int(v * 200 / 72) for v in link_box]
                    self.assertIn(urls[i], [code.text for code in zxingcpp.read_barcodes(raster[y0:y1, x0:x1])])
                    self.assertIn("Scan to complete", page.get_text())
                    self.assertIn("Exam / page ID", page.get_text())
                    self.assertEqual("Prompt" in page.get_text(), flag == "--include-questions")
                    if flag == "--include-questions":
                        form = original["forms"][self.students[i]["id"]]
                        self.assertEqual([line for line in page.get_text().splitlines() if line.startswith("Prompt")],
                                         [f"Prompt {entry['question_name'][1:]}" for entry in form])
        self.command("build-sheets", "--submit-qr", "--seed", "43", code=5)
        self.command("build-sheets", "--submit-qr", "--inline-bubbles", code=5)
        inline = self.command("build-sheets", "--inline-bubbles")
        self.assertNotEqual(inline["form_id"], original["survey_id"])
        self.command("build-sheets", "--submit-qr", code=5)
        pr.update_meta(humanize={"uuid": "demo", "form_id": inline["form_id"]})
        self.command("build-sheets", "--submit-qr", "--no-questions", code=5)
        copy = self.command("build-sheets", "--submit-qr")
        self.assertTrue(copy["inline_bubbles"])
        with pymupdf.open(copy["files"]["sheets"]) as doc:
            self.assertIn("Prompt", doc[0].get_text())
            self.assertEqual(doc[0].get_links()[0]["uri"], urls[0])
        self.assertEqual(self.command("read", copy["files"]["sheets"])["students_read"], 2)
        path.write_text(path.read_text().replace(urls[1], urls[0]))
        self.command("build-sheets", "--submit-qr", code=5)
        with pymupdf.open(pr.path("sheets", "sheets.pdf")) as doc:
            self.assertFalse(doc[0].get_links())

    def test_inline_grading(self):
        # Find target choices by their printed text and fill the letter immediately
        # to the left. No layout coordinates or generated answer keys are used.
        pr = self.project
        questions = []
        key = {}
        for i in range(12):
            name = f"q{i}"
            choices = ["correct", "wrong", "other", "extra"]
            if i % 3 == 0:
                choices[-1] = "This distractor spans multiple lines. " * 5
            multi = i % 2 == 1
            questions.append(dict(question_name=name, question_text=f"Prompt {i}",
                                  question_type="checkbox" if multi else "multiple_choice",
                                  question_options=choices))
            key[name] = ["correct", "other"] if multi else "correct"
        pr.save({"questions": questions}, "survey.json")
        pr.save(key, "key.json")
        data = self.command("setup", "--survey", str(pr.path("survey.json")), "--roster",
                            str(pr.path("roster.json")), "--no-upload-survey", "--inline-bubbles",
                            "--no-handout", "--shuffle-questions", "--shuffle-options", "--sample", "10",
                            "--seed", "23", "--paper", "a4")["steps"]["build-sheets"]
        self.assertTrue(data["inline_bubbles"] and data["questions_on_sheet"])
        self.assertGreater(data["pages_per_student"], 1)
        self.assertEqual(data["form_id"], self.command("build-sheets", "--no-handout")["form_id"])
        scan = pr.path("filled.pdf")
        with pymupdf.open(data["files"]["sheets"]) as doc:
            self.assertEqual(len(doc), 2 * data["pages_per_student"])
            for page in doc:
                words = page.get_text("words")
                self.assertIn("Prompt", page.get_text())
                for j, word in enumerate(words):
                    if word[4] == "Prompt":
                        multi = int(words[j+1][4]) % 2
                    if word[4] == "correct" or (word[4] == "other" and multi):
                        x0, y0, x1, y1, label, *_ = words[j-1]
                        self.assertIn(label, list("ABCD"))
                        self.assertLess(x1, word[0])
                        self.assertLess(abs(y0 - word[1]), 5)
                        page.draw_circle(((x0+x1)/2, (y0+y1)/2), 6.5, fill=(0, 0, 0))
            doc.select(list(reversed(range(len(doc)))))
            doc.save(scan)
        result = self.command("read", str(scan))
        self.assertEqual(result["students_read"], 2)
        self.assertEqual(result["answers_needing_review"], 0)
        self.assertEqual(result["score_summary"]["min_percent"], 100)
        grid = self.command("build-sheets", "--no-questions")
        self.assertFalse(grid["inline_bubbles"])
        self.assertEqual(self.command("read", str(scan))["students_read"], 0)

    def test_inline_review_and_validation(self):
        pr = self.project
        self.command("build-sheets", "--inline-bubbles", "--include-questions", code=2)
        data = self.command("build-sheets", "--inline-bubbles")
        path = Path(data["files"]["sheets"])
        self.command("read", str(path), "--overlays")
        items = self.command("review")["items"]
        self.assertEqual(len(items), 10)
        crop = pymupdf.Pixmap(items[0]["image"])
        self.assertGreater(crop.height, 200)  # Includes the prompt and both answer rows.
        self.assertGreater(crop.width, 1400)
        self.command("correct", "--student", "01", "--question", "1", "--answer", "D")
        self.assertEqual(len(self.command("review")["items"]), 9)
        original = path.read_bytes()
        survey = pr.load("survey.json")
        survey["questions"][0]["question_text"] = "Too long for one page. " * 400
        pr.save(survey, "survey.json")
        self.command("build-sheets", "--inline-bubbles", code=5)
        self.assertEqual(original, path.read_bytes())

    def test_numerical_rulers(self):
        pr = self.project
        q = dict(question_name="year", question_text="Mark a year.", question_type="numerical",
                 min_value=1770, max_value=1790, ruler_mode="snap")
        pr.save({"questions": [q]}, "survey.json")
        pr.save({"year": 1775}, "key.json")
        self.command("build-sheets", "--no-questions", code=5)
        marks = [(1775,), (1770,), (1790,), (1776,), (), (1775.5,), (1773, 1782), (1774,)]
        pr.save([{"id": str(i), "name": f"Test {i}"} for i in range(len(marks))], "roster.json")
        data = self.command("build-sheets", "--shuffle-options", "--seed", "11")
        self.assertEqual(data["ruler_steps"], {"year": "1"})
        self.assertTrue(data["inline_bubbles"])
        scan = pr.path("years.pdf")
        with pymupdf.open(data["files"]["sheets"]) as doc:
            for page, years in zip(doc, marks):
                # Find the 160 mm line in the printed PDF without consulting the layout.
                bars = [d["rect"] for d in page.get_drawings() if 450 < d["rect"].width < 455]
                self.assertEqual(len(bars), 1)
                bar = bars[0]
                self.assertTrue(page.search_for("1775"))
                for year in years:
                    x = bar.x0 + bar.width * (year - 1770) / 20
                    for slope in ([1] if page.number == 7 else [1, -1]):
                        page.draw_line((x-5, bar.y0-6*slope), (x+5, bar.y0+6*slope), width=1.3)
            doc.save(scan)
        result = self.command("read", str(scan), "--overlays")
        self.assertEqual(result["students_read"], 8)
        review = self.command("review")["items"]
        self.assertEqual({r["student_id"] for r in review}, {"4", "5", "6", "7"})
        self.assertTrue(all(Path(r["image"]).is_file() for r in review))
        self.assertEqual([r["answer"]["year"] for r in pr.load("results", "results.json")],
                         [1775, 1770, 1790, 1776, None, None, None, None])
        self.assertEqual(result["score_summary"]["mean_percent"], 12.5)
        self.command("correct", "--student", "5", "--question", "1", "--answer", "1775.5", code=5)
        self.command("correct", "--student", "5", "--question", "1", "--answer", "1775")
        self.command("correct", "--student", "4", "--question", "1", "--answer", "-")
        pr.save({"year": {"value": 1775, "tolerance": 1}}, "new.json")
        self.command("import-key", "--key", str(pr.path("new.json")))
        self.assertEqual(self.command("grade")["score_summary"]["mean_percent"], 37.5)
        self.assertEqual(len(self.command("review")["items"]), 2)

    def test_numerical_ranges_and_keys(self):
        pr = self.project
        q = dict(question_name="decimal", question_text="Mark a value.", question_type="numerical",
                 min_value=-1, max_value=1, ruler_step=.1, ruler_mode="snap")
        for change in ({"max_value": None}, {"min_value": 1}, {"ruler_step": .01}, {"ruler_step": .3}):
            pr.save({"questions": [dict(q, **change)]}, "survey.json")
            self.command("build-sheets", code=5)
        pr.save({"questions": [q]}, "survey.json")
        self.command("build-sheets")
        self.assertEqual(pr.layout()["questions"][0]["options"][7], -.3)
        for invalid in ("A", 2, .35, {"value": .3, "tolerance": -.1}):
            pr.save({"decimal": invalid}, "invalid.json")
            self.command("import-key", "--key", str(pr.path("invalid.json")), code=5)
        pr.save({"decimal": {"value": -.3, "tolerance": .1}}, "decimal.json")
        self.command("import-key", "--key", str(pr.path("decimal.json")))
        self.command("read", str(pr.path("sheets", "sheets.pdf")))
        self.command("correct", "--student", "01", "--question", "1", "--answer", "-0.4")
        self.assertEqual(self.command("grade")["score_summary"]["max_percent"], 100)

    def test_continuous_rulers(self):
        pr = self.project
        question = dict(question_type="numerical", min_value=0, max_value=100)
        questions = [dict(question, question_name="plain", question_text="Without ticks", ruler_ticks=False),
                     dict(question, question_name="rounded", question_text="Round", ruler_decimals=0),
                     dict(question, question_name="snap", question_text="Snap", ruler_mode="snap")]
        config = {q["question_name"]: {key: q.pop(key) for key in list(q) if key.startswith("ruler_")}
                  for q in questions}
        survey = pr.save({"questions": questions}, "input.json")
        rulers = pr.save(config, "rulers.json")
        self.command("import-survey", "--survey", survey, "--rulers", rulers)
        pr.save({"plain": {"value": 37.5, "tolerance": .25}, "rounded": 38, "snap": 40}, "key.json")
        receipt = self.command("build-sheets", "--shuffle-options", "--seed", "3")
        self.assertEqual(receipt["ruler_modes"], {"plain": "continuous", "rounded": "continuous", "snap": "snap"})
        scan = pr.path("positions.pdf")
        with pymupdf.open(receipt["files"]["sheets"]) as doc:
            for page in doc:
                bars = [d["rect"] for d in page.get_drawings() if 450 < d["rect"].width < 455]
                self.assertEqual(len(bars), 3)
                self.assertEqual(len(page.search_for("anywhere on the line")), 2)
                for bar, value in zip(bars, (37.5, 37.8, 38.5)):
                    if page.number == 1:
                        continue
                    x = bar.x0 + bar.width * value / 100
                    for slope in [1, -1]:
                        page.draw_line((x-5, bar.y0-6*slope), (x+5, bar.y0+6*slope), width=1.3)
            doc.save(scan)
        result = self.command("read", str(scan), "--overlays")
        self.assertEqual(result["answers_needing_review"], 3)
        first = pr.load("results", "results.json")[0]
        self.assertEqual(first["score"], 3)
        self.assertAlmostEqual(first["answer"]["plain"], 37.5, delta=.25)
        self.assertEqual(first["answer"]["rounded"], 38)
        self.assertEqual(first["answer"]["snap"], 40)
        self.assertAlmostEqual(first["raw_measurements"]["rounded"], 37.8, delta=.15)
        self.assertAlmostEqual(first["raw_measurements"]["snap"], 38.5, delta=.15)
        self.assertEqual(self.command("review")["items"][0]["valid_answers"], {"min": 0, "max": 100})
        self.command("correct", "--student", "01", "--question", "plain", "--answer", "100.1", code=5)
        self.command("correct", "--student", "01", "--question", "plain", "--answer", "37.75")
        self.command("correct", "--student", "02", "--question", "rounded", "--answer", "37.5")
        updated, other = pr.load("results", "results.json")
        self.assertEqual(updated["score"], 3)
        self.assertEqual(updated["answer"]["plain"], 37.75)
        self.assertEqual(updated["raw_measurements"], first["raw_measurements"])
        self.assertEqual(other["answer"]["rounded"], 38)
        pr.save({"plain": 37.5}, "changed.json")
        self.command("import-key", "--key", str(pr.path("changed.json")))
        self.assertEqual(self.command("grade")["score_summary"]["max_percent"], 0)

    def test_ruler_settings(self):
        q = dict(question_type="numerical", min_value=0, max_value=10, question_name="q1")
        for change in ({"ruler_mode": "invalid"}, {"ruler_decimals": -1}, {"ruler_ticks": "false"},
                       {"ruler_mode": "snap", "ruler_ticks": False}, {"ruler_mode": "snap", "ruler_decimals": 0}):
            self.project.save({"questions": [dict(q, **change)]}, "survey.json")
            self.command("build-sheets", code=5)

    def test_written_lifecycle(self):
        pr = self.project
        questions = [dict(question_type="free_text", question_name=n, question_text=f"Prompt {n}")
                     for n in ("one", "short", "long")]
        lines = {"one": 1, "short": 6, "long": 45}
        survey = pr.save({"questions": questions}, "input.json")
        roster = pr.save(self.students[:1], "roster.json")
        spec = pr.save(lines, "lines.json")
        sheet = self.command("setup", "--survey", survey, "--roster", roster, "--lines", spec,
                             "--no-upload-survey")["steps"]["build-sheets"]
        self.assertEqual(sheet["writing_lines"], lines)
        self.assertEqual(sheet["pages_per_student"], 3)
        with pymupdf.open(sheet["files"]["sheets"]) as pdf:
            self.assertIn("Part 2", pdf[1].get_text())
            rules = [d for page in pdf for d in page.get_drawings()
                     if abs(d["rect"].width - (215.9 - 36) * 72/25.4) < 1]
            self.assertEqual(len(rules), sum(lines.values()))
            frames = [(page.number + 1, d["rect"]) for page in pdf for d in page.get_drawings()
                      if d["type"] == "s" and d["items"][0][0] == "re" and d["rect"].width > 500]
            self.assertEqual(len(frames), 5)  # One line, short answer, three essay parts.
            for q in pr.layout()["questions"]:
                for region in q["regions"]:
                    pg = region["page"]
                    frame_pg, box = frames.pop(0)
                    self.assertEqual(frame_pg, pg)
                    self.assertAlmostEqual(box.y0 * 25.4/72, region["start"], places=2)
                    self.assertAlmostEqual(box.height * 25.4/72, region["count"] * 9 + 3, places=2)
                    # Probe the opposite corners of each writing area after scanning.
                    for point in (box.tl + (10, 10), box.br - (10, 10)):
                        pdf[pg-1].draw_circle(point, 3, fill=(0, 0, 0))
                    pdf[pg-1].insert_text((64, (region["start"]+7)*72/25.4), f"Answer {q['name']} page {pg}")
            pdf.select([2, 1, 0])
            pdf.save(pr.path("reverse.pdf"))
            pdf.select([0, 2])
            pdf.save(pr.path("missing.pdf"))
        self.command("read", str(pr.path("missing.pdf")))
        record = pr.load("results", "written.json")[-1]
        self.assertEqual(record["missing_pages"], [2])
        with patch("bubblesheet.writing.ask") as ask:
            self.command("transcribe", "--model", "vision", "--question", "long")
            ask.assert_not_called()
        data = self.command("read", str(pr.path("reverse.pdf")), "--overlays")
        self.assertFalse(data["graded"])
        self.assertEqual(data["written"]["awaiting_transcription"], 3)
        records = pr.load("results", "written.json")
        for record in records:
            for part in record["parts"]:
                image = pymupdf.Pixmap(str(pr.path("results", part["image"])))
                for x, y in ((0, 0), (image.width - 56, image.height - 56)):
                    self.assertTrue(any(image.pixel(x+i, y+j)[0] < 60
                                        for i in range(0, 56, 4) for j in range(0, 56, 4)))
        parts = records[-1]["parts"]
        self.assertEqual([p["page"] for p in parts], [1, 2, 3])
        def vision(model, task, payload, image):
            self.assertEqual(model, "vision")
            self.assertTrue(image.is_file())
            self.assertNotIn("student", str(payload))
            return {"text": f"Part {payload['part']}"}
        with patch("bubblesheet.writing.ask", side_effect=vision) as ask:
            self.assertEqual(self.command("transcribe", "--model", "vision")["updated"], 3)
            self.assertEqual(self.command("transcribe", "--model", "vision")["updated"], 0)
            self.assertEqual(ask.call_count, 5)
        answer = pr.load("results", "results.json")[0]["answer"]
        self.assertEqual(answer["long"], "Part 1\nPart 2\nPart 3")
        rubric = pr.save({"long": {"criteria": "Explain the tradeoff.", "max_points": 5}}, "rubric.json")
        grade = ("grade-written", "--rubric", rubric, "--model", "writer")
        with patch("bubblesheet.writing.ask", return_value={"points": 9, "feedback": "bad"}):
            self.command(*grade, code=5)
        with patch("bubblesheet.writing.ask", return_value={"points": 4, "feedback": "Good."}) as ask:
            self.assertEqual(self.command(*grade)["updated"], 1)
            self.assertEqual(ask.call_args.args[2]["student_answer"], answer["long"])
            self.assertEqual(self.command(*grade)["updated"], 0)
            self.command("read", str(pr.path("reverse.pdf")))
            self.assertEqual(pr.load("results", "written.json")[-1]["grade"]["points"], 4)
            edited = pr.path("correct.txt")
            edited.write_text("Instructor transcript")
            self.command("transcribe", "--student", "01", "--question", "long", "--text-file", str(edited))
            self.assertNotIn("grade", pr.load("results", "written.json")[-1])
            edited.write_text("Our revised transcript")
            self.command("transcribe", "--student", "01", "--question", "long", "--text-file", str(edited),
                         "--source", "agent", code=5)
            self.command("transcribe", "--student", "01", "--question", "long", "--text-file", str(edited),
                         "--source", "agent", "--note", "The crop clearly says our.")
            revised = pr.load("results", "written.json")[-1]
            self.assertEqual(revised["transcription_source"], "agent")
            self.assertEqual(revised["transcription_note"], "The crop clearly says our.")
            self.assertEqual(revised["text"], "Our revised transcript")
            self.assertEqual(ask.call_count, 1)
        self.command("read", sheet["files"]["sheets"])
        self.assertTrue(all(r["text"] is None for r in pr.load("results", "written.json")))

    def test_written_variants(self):
        pr = self.project
        pool = pr.load("survey.json")
        pool["questions"].append(dict(question_name="why", question_type="free_text", question_text="Explain."))
        survey = pr.save(pool, "mixed.json")
        for lines in ({"q0": 4}, {"why": 0}, {"why": 1.5}, {"why": True}):
            config = pr.save(lines, "invalid.json")
            self.command("import-survey", "--survey", survey, "--lines", config, code=5)
        spec = pr.save({"why": 48}, "essay.json")
        self.command("import-survey", "--survey", survey, "--lines", spec)
        self.command("build-sheets", "--no-questions", code=5)
        self.command("import-key", "--key", pr.save({"why": "A"}, "bad-key.json"), code=5)
        pr.save([{"name": f"Student {i}", "id": str(i)} for i in range(6)], "roster.json")
        pr.save({"q0": "A"}, "key.json")
        receipt = self.command("build-sheets", "--sample", "5", "--shuffle-options", "--shuffle-questions",
                               "--seed", "21", "--paper", "a4")
        self.assertGreater(len(set(receipt["student_pages"].values())), 1)
        with pymupdf.open(receipt["files"]["sheets"]) as doc:
            self.assertEqual(len(doc), sum(receipt["student_pages"].values()))
        read = self.command("read", receipt["files"]["sheets"])
        self.assertEqual(read["students_read"], 6)
        self.assertFalse(read["students_missing_or_incomplete"])
        self.assertEqual(read["written"]["awaiting_transcription"], 5)
        for row in pr.load("results", "written.json"):
            self.assertEqual(sum(p["lines"] for p in row["parts"]), 48)

    def test_multiple_uploads(self):
        class File:
            suffix = "jpeg"

            def write(self, path):
                Path(path).write_bytes(b"sample")

        rows = [{"answer": {"page_1": [{"gcs_path": "a"}, {"gcs_path": "b"}], "page_2": File()}}]
        with patch.object(humanize, "_edsl") as edsl:
            download = edsl.return_value.FileStore.from_file_upload_answer
            download.return_value = File()
            uploads = self.project.path("uploads")
            manifest, warnings = humanize.save_uploads(rows, uploads)
            self.assertFalse(warnings)
            self.assertEqual(download.call_count, 2)
            self.assertEqual(len(manifest), 3)
            self.assertEqual(sorted(row["slot_page"] for row in manifest.values()), [1, 1, 2])
            self.assertTrue(all((uploads / name).read_bytes() == b"sample" for name in manifest))

    def test_randomized_grading_from_printed_handouts(self):
        # Derive each mark from the visible booklet, independently of the stored permutations.
        pr = self.project
        questions = []
        for i in range(6):
            multi = i % 2 == 1
            questions.append({"question_name": f"q{i}", "question_text": f"Prompt {i}",
                              "question_type": "checkbox" if multi else "multiple_choice",
                              "question_options": ["red", "green", "blue"] if multi else ["red", "green"]})
        pr.save({"questions": questions}, "survey.json")
        pr.save({f"q{i}": ["A", "blue"] if i % 2 else "B" for i in range(6)}, "key.json")
        self.command("build-sheets", "--sample", "5", "--shuffle-questions", "--shuffle-options", "--seed", "3")
        layout = pr.layout()
        sets = {frozenset(entry["question_name"] for entry in form) for form in layout["forms"].values()}
        self.assertEqual(len(sets), 2)
        self.assertTrue(all(len(s) == 5 for s in sets))
        data = self.command("build-sheets", "--include-questions")
        with Path(data["files"]["form_keys"]).open(encoding="utf-8-sig") as f:
            keys = list(csv.DictReader(f))
        self.assertEqual(len(keys), 10)
        self.assertEqual(layout, pr.layout())
        scan = pr.path("filled.pdf")
        expected = {}
        with pymupdf.open(pr.path("sheets", "sheets.pdf")) as doc, pymupdf.open(pr.path("sheets", "questions.pdf")) as book:
            self.assertEqual(len(doc), len(book))
            for i, student in enumerate(self.students):
                sid = student["id"]
                sheet = doc[i]
                self.assertIn(student["name"], book[i].get_text())
                lines = [line for line in book[i].get_text().splitlines()
                         if "Question-only handout." not in line and
                         line not in {"expectedparrot.com", "DRAFT", "NOT READY TO PRINT"}][2:]
                expected[sid] = {}
                for j, slot in enumerate(layout["slots"]):
                    stem = lines.pop(0)
                    self.assertTrue(stem.startswith(f"{j+1}. Prompt "))
                    n = int(stem.split()[2])
                    self.assertIn(f"Prompt {n}", sheet.get_text())
                    target = ["red", "blue"] if n % 2 else "green"
                    expected[sid][f"q{n}"] = target
                    letters = []
                    for k in range(3 if n % 2 else 2):
                        label, option = lines.pop(0).split(") ")
                        if option in target:
                            letters.append(label)
                            if i == 0 and j == 0:
                                continue
                            x, y = slot["bubbles"][k]
                            sheet.draw_circle((x * 72/25.4, y * 72/25.4), 6.5, fill=(0, 0, 0))
                    row = keys[i * 5 + j]
                    self.assertEqual((row["student_id"], row["question_name"], row["printed_key"]),
                                     (sid, f"q{n}", "+".join(letters)))
                    if i == 0 and j == 0:
                        fix = "+".join(letters)
                        first = f"q{n}"
            doc.select([1, 0])
            doc.save(scan)
        data = self.command("read", str(scan))
        self.assertEqual(data["students_read"], 2)
        self.assertEqual(data["answers_needing_review"], 1)
        review = self.command("review")["items"][0]
        self.assertEqual((review["student_id"], review["question"], review["question_name"]), ("01", 1, first))
        self.command("correct", "--student", "01", "--question", "1", "--answer", fix)
        self.assertEqual(self.command("grade")["score_summary"]["mean_percent"], 100)
        for record in pr.load("results", "results.json"):
            self.assertEqual((record["score"], record["out_of"]), (5, 5))
            self.assertEqual(record["answer"], expected[record["student_id"]])
        with pr.path("results", "items.csv").open(encoding="utf-8-sig") as f:
            items = list(csv.DictReader(f))
            self.assertEqual(sum(int(r["responses"]) for r in items), 10)
            self.assertTrue(all(float(r["percent_correct"]) == 100 for r in items))
        self.command("correct", "--student", "01", "--question", first, "--answer", "-")
        self.assertEqual(self.command("grade")["score_summary"]["min_percent"], 80)
        pr.save({first: "A"}, "changed.json")
        receipt = self.command("import-key", "--key", str(pr.path("changed.json")))
        with Path(receipt["form_keys"]).open(encoding="utf-8-sig") as f:
            updated = list(csv.DictReader(f))
            self.assertEqual(updated[0]["original_key"], "A")
            self.assertEqual(updated[1]["printed_key"], "")
        self.command("build-sheets", "--seed", "4")
        self.assertNotEqual(pr.layout()["survey_id"], layout["survey_id"])
        self.command("grade", code=5)
        self.assertEqual(self.command("read", str(scan))["students_read"], 0)

    def test_assignment_controls(self):
        pr = self.project
        for k in ("0", "-1", "6", "5"):
            self.command("build-sheets", "--sample", k, code=5)
        self.command("build-sheets", "--shuffle-options", "--seed", "0")
        options = pr.layout()["forms"]
        for form in options.values():
            self.assertEqual([q["question_name"] for q in form], [f"q{i}" for i in range(5)])
            self.assertTrue(any(q["option_order"] != [0, 1, 2, 3] for q in form))
        self.command("build-sheets", "--shuffle-questions")
        for form in pr.layout()["forms"].values():
            self.assertTrue(all(q["option_order"] == [0, 1, 2, 3] for q in form))
        self.command("build-sheets", "--sample", "3")
        layout = pr.layout()
        for form in layout["forms"].values():
            names = [q["question_name"] for q in form]
            self.assertEqual(names, sorted(names))
        pr.save(self.students[::-1], "roster.json")
        self.command("build-sheets")
        self.assertEqual(layout["forms"], pr.layout()["forms"])
        self.assertEqual(layout["survey_id"], pr.layout()["survey_id"])
        self.command("build-sheets", "--no-randomization")
        self.assertNotIn("forms", pr.layout())
