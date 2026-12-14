"""Round trips through CLI setup, printed PDFs, local scan, review and grading."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from edsl import Question, Survey
import pymupdf

from bubblesheet import cli, grids, sheets
from bubblesheet.envelope import BubbleError
from bubblesheet.forms import printed_questions, page_count
from bubblesheet.project import Project

MM = 72 / 25.4


class TypesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pr = Project(tmp.name)

    def command(self, *args, code=0):
        output = StringIO()
        with redirect_stdout(output):
            result = cli.main([*map(str, args), "--project", str(self.pr.root)])
        self.assertEqual(result, code, output.getvalue())
        return json.loads(output.getvalue()).get("data")

    def setup_exam(self, survey, key=None, students=1, extra=()):
        roster = [{"id": str(i), "name": f"Student {i}"} for i in range(students)]
        args = ["setup", "--survey", self.pr.save(survey, "input.json"),
                "--roster", self.pr.save(roster, "people.json"), "--no-upload-survey",
                "--shuffle-questions", "--shuffle-options", "--seed", "93", *extra]
        if key:
            args.extend(["--key", self.pr.save(key, "answers.json")])
        self.command(*args)
        return self.pr.layout()

    def scan(self, fill):
        layout = self.pr.layout()
        path = self.pr.path("scan.pdf")
        offset = 0
        with pymupdf.open(self.pr.path("sheets", "sheets.pdf")) as pdf:
            for student in layout["students"]:
                sid = student["id"]
                for q in printed_questions(layout, sid):
                    page = pdf[offset + q["page"] - 1]
                    for j in fill(sid, q, page) or []:
                        x, y = q["bubbles"][j]
                        page.draw_circle((x*MM, y*MM), 2.2*MM, fill=(0,))
                offset += page_count(layout, sid)
            pdf.save(path)
        return self.command("read", path, "--overlays")

    def results(self):
        return self.pr.load("results", "results.json")

    def test_unsupported(self):
        with self.assertRaisesRegex(BubbleError, r"bad \(custom\)"):
            sheets.load_questions([dict(question_name="bad", question_type="custom", question_options=["A", "B"])])

    def test_grids_scales(self):
        survey = Survey([Question.example(t) for t in
                         "matrix rank yes_no likert_five linear_scale top_k".split()]).to_dict()
        key = {"child_happiness": {"No children": 1, "1 child": 2, "2 children": 3, "3 or more children": 4},
               "rank_foods": ["Soup", "Pizza"], "is_it_equal": "No", "happy_raining": "Agree",
               "ice_cream": 5, "two_fruits": ["banana", "durian"]}
        layout = self.setup_exam(survey, key, students=2)
        with pymupdf.open(self.pr.path("sheets", "sheets.pdf")) as pdf:
            text = " ".join(" ".join(p.get_text() for p in pdf).split())
            for label in ["I love it", "Extremely happy", "choose exactly 2", "Strongly disagree"]:
                self.assertIn(label, text)

        def fill(sid, q, page):
            value = key[q["name"]]
            if q["type"] in grids.TYPES:
                return grids.encode(q, value)
            if q["type"] != "top_k":
                self.assertEqual(q["option_order"], list(range(len(q["options"]))))
            return [q["options"].index(v) for v in (value if q["multi"] else [value])]

        self.assertEqual(self.scan(fill)["answers_needing_review"], 0)
        for r in self.results():
            self.assertEqual(r["answer"], key)
            self.assertEqual(r["score"], 6)
        self.assertNotEqual(printed_questions(layout, "0")[0]["name"], printed_questions(layout, "1")[0]["name"])
        self.assertEqual(self.scan(lambda *_: [])["answers_needing_review"], 12)
        self.assertEqual(self.scan(lambda _, q, p: range(len(q["bubbles"])))["answers_needing_review"], 12)
        for name in ("rank_foods", "child_happiness"):
            self.command("correct", "--student", "0", "--question", name, "--answer", json.dumps(key[name]))
        self.command("correct", "--student", "0", "--question", "two_fruits", "--answer", "A", code=5)
        self.assertEqual(self.results()[0]["score"], 2)

    def test_rank_pairs_matrix_partial(self):
        survey = [dict(question_name="r", question_type="rank", question_options=["red", "green", "blue"]),
                  dict(question_name="m", question_type="matrix", question_items=["x", "y"], question_options=[1, 2])]
        self.setup_exam(survey, {"r": {"order": ["blue", "red", "green"], "scoring": "pairs"}, "m": {"x": 1, "y": 2}})
        self.scan(lambda _, q, p: grids.encode(q, ["red", "blue", "green"] if q["name"] == "r" else {"x": 2, "y": 2}))
        self.assertAlmostEqual(self.results()[0]["score"], 2/3 + .5)
        self.scan(lambda _, q, p: [0, 1, 3] if q["name"] == "r" else [0, 1])
        review = self.results()[0]["needs_review"]
        for issue in ("repeated item", "repeated", "missing"):
            self.assertIn(issue, review["r"])
        self.assertIn("blank", review["m"])
        self.assertIn("multiple", review["m"])

    def transcript(self, name, value, code=0):
        path = self.pr.path("transcript.txt")
        path.write_text(value if isinstance(value, str) else json.dumps(value))
        return self.command("transcribe", "--student", "0", "--question", name, "--text-file", path, code=code)

    def test_structured_and_other(self):
        survey = Survey([Question.example(t) for t in
                         "list dict multiple_choice_with_other checkbox_with_other".split()]).to_dict()
        self.setup_exam(survey, {"foods": ["Pizza", "Other"]})

        def fill(sid, q, page):
            for i, box in enumerate(q["boxes"]):
                page.insert_text(((box["left"]+4)*MM, (box["start"]+7)*MM), f"Field {i}")
            if q["options"]:
                self.assertEqual(q["options"][-1], q["fields"][0])
                return [len(q["options"])-1] + ([q["options"].index("Pizza")] if q["multi"] else [])

        data = self.scan(fill)
        self.assertEqual(data["written"]["awaiting_transcription"], 4)
        self.assertEqual(data["answers_needing_review"], 2)
        for r in self.pr.load("results", "written.json"):
            for part in r["parts"]:
                self.assertTrue(self.pr.path("results", part["image"]).is_file())
        self.transcript("list_of_foods", ["pie", "", "cake"])
        self.transcript("list_of_foods", ["a"]*6, code=5)
        recipe = dict(title="Cocoa", ingredients=["milk", "cocoa"], num_ingredients=2, instructions="Heat.")
        self.transcript("example", dict(recipe, num_ingredients="two"))
        self.assertIn("needs int", self.results()[0]["needs_review"]["example"])
        self.transcript("example", recipe)
        self.transcript("how_feeling_with_other", "Great!")
        self.transcript("foods", "Cake")
        r = self.results()[0]
        self.assertEqual(r["answer"]["example"], recipe)
        self.assertEqual(r["answer"]["list_of_foods"], ["pie", "cake"])
        self.assertEqual(r["answer"]["foods"], ["Pizza", "Other: Cake"])
        self.assertEqual(r["answer"]["how_feeling_with_other"], "Other (please specify): Great!")
        self.assertEqual(r["score"], 1)
        self.assertFalse(r["needs_review"])
        self.command("correct", "--student", "0", "--question", "foods", "--answer", "A")
        self.assertIn("without Other", self.results()[0]["needs_review"]["foods"])
        self.scan(lambda _, q, page: [len(q["options"])-1] if q["options"] else [])
        self.assertIn("missing write-in", self.results()[0]["needs_review"]["how_feeling_with_other"])
        self.scan(lambda _, q, page: range(len(q["options"])))
        self.assertIn("multiple", self.results()[0]["needs_review"]["how_feeling_with_other"])

    def test_linked_rulers(self):
        from edsl import QuestionDistribution
        from bubblesheet import series
        survey = Survey([Question.example(t) for t in ("budget", "distribution", "demand")] + [
            QuestionDistribution("intervals", "Allocate probability", min_value=0, max_value=20, bucket_size=5)
        ]).to_dict()
        survey["bubblesheet_rulers"] = {"coffee_demand": {"max_value": 40, "ruler_mode": "continuous"}}
        answers = {"food_budget": [{"Pizza": 20}, {"Ice Cream": 10}, {"Burgers": 70}, {"Salad": 0}],
                   "outcome": {"a": .35, "b": .2, "c": .45},
                   "intervals": {"[0,5)": .1, "[5,10)": .15, "[10,15)": .25, "[15,20]": .5},
                   "coffee_demand": [{"$1.00": 33}, {"$2.00": 21}, {"$3.00": 19}, {"$4.00": 8}]}
        self.setup_exam(survey, answers)

        def fill(_, q, page, error=None):
            for i, value in enumerate(series.encode(q, answers[q["name"]])):
                row = series.ruler(q, i)
                x, y = row["bubbles"][0]
                x += 160 * value / row["options"][-1]
                if i == 0 and error == "total":
                    x += 8
                for center in ([x, x+16] if i == 0 and error == "double" else [x]):
                    for d in [-2, 2]:
                        page.draw_line(((center-2)*MM, (y+d)*MM), ((center+2)*MM, (y-d)*MM), width=1.2)

        self.assertEqual(self.scan(fill)["answers_needing_review"], 0)
        result = self.results()[0]
        self.assertEqual(result["answer"], answers)
        self.assertEqual(result["score"], 4)
        self.assertEqual(len(result["raw_measurements"]["coffee_demand"]), 4)
        self.assertEqual(self.scan(lambda *_: [])["answers_needing_review"], 4)
        self.assertEqual(self.scan(lambda *args: fill(*args, "double"))["answers_needing_review"], 4)
        self.assertEqual(self.scan(lambda *args: fill(*args, "total"))["answers_needing_review"], 3)
        self.assertIn("total", self.results()[0]["needs_review"]["outcome"])
        self.assertIsNone(self.results()[0]["answer"]["outcome"])
        fix = ["correct", "--student", "0", "--question", "outcome", "--answer"]
        self.command(*fix, '{"a":0.3,"b":0,"c":0}', code=5)
        self.command(*fix, json.dumps(answers["outcome"]))
        self.assertEqual(self.results()[0]["answer"]["outcome"], answers["outcome"])

    def test_diagrams(self):
        from unittest.mock import patch
        from edsl import FileStore, QuestionDiagram
        from PIL import Image, ImageDraw
        templates = ["blank", "cartesian", "supply_demand", "grid", "annotation"]
        quiz = Survey([QuestionDiagram(k, "Draw the missing curve.") for k in templates]).to_dict()
        image = Image.new("RGB", (320, 200), "white")
        ImageDraw.Draw(image).line((30, 35, 240, 140), "black", width=4)
        image.save(self.pr.path("background.png"))
        config = {k: dict(template=k, height_mm=63) for k in templates}
        config["annotation"].update(image="background.png", prompt="Label this line.")
        spec = self.pr.save(config, "templates.json")
        self.setup_exam(quiz, extra=["--diagrams", spec])
        self.pr.path("background.png").unlink()
        self.command("build-sheets")
        self.assertEqual(self.scan(lambda *_: [])["written"]["possibly_blank_diagrams"], 5)

        def fill(sid, q, page):
            box = q["boxes"][0]
            page.draw_line((44*MM, (box["start"]+10)*MM), (135*MM, (box["start"]+37)*MM), width=2)

        data = self.scan(fill)
        self.assertEqual(data["written"]["possibly_blank_diagrams"], 0)
        self.assertEqual(data["written"]["awaiting_transcription"], 0)
        for name, answer in self.results()[0]["answer"].items():
            file = FileStore.from_dict(answer)
            self.assertEqual(file.mime_type, "image/png")
            QuestionDiagram(name, "Draw.")._validate_answer({"answer": file})
        rubric = self.pr.save({"annotation": {"max_points": 4, "criteria": "Reward an accurate label."}}, "rubric.json")
        with patch("bubblesheet.writing.ask", return_value=dict(points=3, feedback="Reasonable.")) as ask:
            self.command("transcribe", "--model", "vision")
            ask.assert_not_called()
            cmd = ("grade-written", "--rubric", rubric, "--model", "vision")
            self.assertEqual(self.command(*cmd)["updated"], 1)
            self.assertEqual(self.command(*cmd)["updated"], 0)
            self.assertEqual(ask.call_count, 1)
            _, _, payload, path = ask.call_args.args
            self.assertEqual(set(payload), {"template", "prompt", "rubric"})
            self.assertEqual(payload["prompt"], "Label this line.")
            self.assertTrue(path.is_file())
            with Image.open(path) as crop:
                self.assertLess(crop.height, 550)
            records = self.pr.load("results", "written.json")
            self.assertTrue(next(r for r in records if r["question_name"] == "annotation")["grade"]["draft"])
            self.scan(lambda *_: [])
            self.assertFalse(any("grade" in r for r in self.pr.load("results", "written.json")))

    def test_mixed_sampled_forms_and_local_simulation(self):
        root = Path(__file__).resolve().parents[1] / "example" / "quickstart"
        survey = json.loads((root / "types-survey.json").read_text())
        self.assertEqual(len(Survey.from_dict(survey).questions), 14)
        key = json.loads((root / "types-key.json").read_text())
        layout = self.setup_exam(survey, key, students=3, extra=[
            "--sample", 13, "--paper", "a4", "--diagrams", root / "types-diagrams.json"])
        sets = {frozenset(q["name"] for q in printed_questions(layout, sid)) for sid in layout["forms"]}
        self.assertEqual(len(sets), 3)
        self.assertEqual(len(set.union(*map(set, sets))), 14)
        for sid in layout["forms"]:
            printed = printed_questions(layout, sid)
            self.assertEqual(len(printed), 13)
            for q in printed:
                if q["type"] in grids.FIXED:
                    self.assertEqual(q["option_order"], list(range(len(q["options"]))))
                if "series" in q:
                    self.assertEqual(q["series"], next(x["series"] for x in layout["questions"]
                                                        if x["name"] == q["name"]))
        with pymupdf.open(self.pr.path("sheets", "sheets.pdf")) as doc:
            self.assertEqual(len(doc), sum(page_count(layout, sid) for sid in layout["forms"]))
        sim = self.command("simulate", "--skip", "0", "--seed", "42")
        self.assertEqual(sim["silent_errors"], 0)
        self.assertEqual(sim["of_those_read_correctly"], sim["clearly_marked_answers"])
        read = self.command("read", self.pr.path("simulation", "scan.pdf"))
        self.assertFalse(read["students_missing_or_incomplete"])
        from edsl import FileStore, Results
        native = Results.load(read["files"]["edsl_results"])
        self.assertTrue(any(isinstance(row.answer["graph"], FileStore) for row in native))
        self.assertEqual(read["answers_needing_review"], self.command("status")["answers_needing_review"])
        for r in self.results():
            self.assertEqual(set(r["answer"]), set(r["printed_order"]))
            self.assertEqual(r["out_of"], len(set(r["answer"]) & key.keys()))

    def test_structured_transcription_and_grading(self):
        from unittest.mock import patch
        survey = [dict(question_name="items", question_type="list", min_list_items=2, max_list_items=2),
                  dict(question_name="count", question_type="dict", answer_keys=["qty"], value_types=["int"])]
        self.setup_exam(survey)
        self.scan(lambda *_: [])
        self.transcript("items", [])
        self.transcript("count", {"qty": ""})
        self.assertEqual(self.command("review")["pending"], 2)
        self.transcript("items", ["[illegible]", "pear"])
        self.assertIn("illegible", self.results()[0]["needs_review"]["items"])
        self.transcript("count", {"qty": 2})
        with patch("bubblesheet.writing.ask", side_effect=[{"text": "apple"}, {"text": "pear"}]) as ask:
            self.command("transcribe", "--model", "vision", "--force", "--question", "items")
            self.assertEqual(ask.call_count, 2)
            for call in ask.call_args_list:
                self.assertEqual(set(call.args[2]), {"part"})
                self.assertTrue(call.args[3].is_file())
        self.assertEqual(self.command("status")["answers_needing_review"], 0)
        self.assertEqual(self.results()[0]["answer"], {"items": ["apple", "pear"], "count": {"qty": 2}})
        rule = {"criteria": "Two distinct fruits.", "max_points": 1}
        spec = self.pr.save({"items": rule}, "rubric.json")
        with patch("bubblesheet.writing.ask", return_value=dict(points=1, feedback="Correct.")) as ask:
            self.command("grade-written", "--model", "test", "--rubric", spec)
            self.assertEqual(ask.call_args.args[2]["student_answer"], ["apple", "pear"])

    def test_validation_and_review(self):
        from bubblesheet import reader
        survey = Survey([Question.example(t) for t in
                         "rank matrix linear_scale likert_five yes_no top_k checkbox_with_other".split()]).to_dict()
        questions = sheets.load_questions(survey)[0]
        for q in questions:
            scores = [0.0] * (len(q["options"]) if q["type"] not in grids.TYPES
                              else len(grids.rows(q)) * q["columns"])
            scores[0] = .18
            _, issue, _ = reader.classify_page({q["name"]: scores}, [q])[q["name"]]
            self.assertIsNotNone(issue, q["name"])
        for q, value in [(questions[0], ["Pizza", "Pizza"]), (questions[1], {}),
                         (questions[-2], ["apple"]), (questions[-1], [])]:
            with self.assertRaises(BubbleError):
                reader.grading_key(q, value)
        self.setup_exam(survey)
        self.scan(lambda _, q, p: range(len(q["bubbles"])))
        review = self.results()[0]["needs_review"]
        self.assertIn("too many", review["foods"])
        self.scan(lambda *_: [])
        self.assertIn("too few", self.results()[0]["needs_review"]["foods"])
        self.command("correct", "--student", "0", "--question", "foods", "--answer", "A+B+C+D", code=5)

    def test_unused_other_and_compact_bins(self):
        from edsl import QuestionDistribution
        from unittest.mock import patch
        survey = Survey([Question.example("multiple_choice_with_other"),
                         QuestionDistribution("bins", "Assign probabilities.", min_value=0, max_value=10,
                                              bucket_size=1)]).to_dict()
        self.setup_exam(survey)
        data = self.scan(lambda _, q, p: [0] if q["type"] == "multiple_choice_with_other" else [])
        self.assertEqual(data["written"]["awaiting_transcription"], 0)
        with patch("bubblesheet.writing.ask") as ask:
            self.command("transcribe", "--model", "vision")
            ask.assert_not_called()
        sim = self.command("simulate", "--skip", "0", "--seed", "42")
        self.assertEqual(sim["silent_errors"], 0)
        self.assertEqual(sim["of_those_read_correctly"], sim["clearly_marked_answers"])

    def test_matching(self):
        from edsl import QuestionMatrix
        q = QuestionMatrix(question_name="match", question_text="Match capitals.",
                           question_items=["Japan", "France"], question_options=["Paris", "Tokyo", "Rome"])
        key = {"match": {"Japan": "Tokyo", "France": "Paris"}}
        spec = self.pr.save({"match": {"format": "matching"}}, "paper.json")
        self.setup_exam(Survey([q]).to_dict(), key, extra=["--paper-options", spec])
        self.scan(lambda *_: [1, 3])
        self.assertEqual(self.results()[0]["answer"], key)
        self.assertEqual(self.results()[0]["score"], 1)
        self.scan(lambda *_: [1, 4])
        self.assertEqual(self.results()[0]["score"], 0)
        self.assertIn("repeated match", self.results()[0]["needs_review"]["match"])
        fix = ("correct", "--student", "0", "--question", "match", "--answer")
        self.command(*fix, '{"Japan":"Tokyo","France":"Tokyo"}', code=5)
        self.command(*fix, json.dumps(key["match"]))
        self.assertEqual(self.results()[0]["score"], 1)

    def test_exact_digits(self):
        from edsl import QuestionNumerical
        q = QuestionNumerical(question_name="price", question_text="Find the change.", min_value=-100, max_value=100)
        spec = self.pr.save({"price": {"format": "digits", "digits": 5, "decimals": 2}}, "paper.json")
        self.setup_exam(Survey([q]).to_dict(), {"price": -7.50}, extra=["--paper-options", spec])
        marks = [1, 2, 12, 29, 37, 42]
        self.scan(lambda *_: marks)
        self.assertEqual(self.results()[0]["answer"]["price"], -7.5)
        self.assertEqual(self.results()[0]["score"], 1)
        for bad in [marks[1:], marks+[3], [1, 5, 12, 29, 37, 42], []]:
            self.assertEqual(self.scan(lambda *_: bad)["answers_needing_review"], 1)
        fix = ("correct", "--student", "0", "--question", "price", "--answer")
        self.command(*fix, "1.234", code=5)
        self.command(*fix, "-7.50")
        self.assertEqual(self.results()[0]["score"], 1)

    def test_edsl_instruction_scope_and_sampling(self):
        from edsl import Instruction, QuestionYesNo
        from edsl.instructions.change_instruction import ChangeInstruction
        def item(name):
            return QuestionYesNo(question_name=name, question_text=f"Part {name}?")
        survey = Survey([item("one"), Instruction("case", "A shared passage."), item("two"), item("three"),
                         ChangeInstruction(drop=["case"]), item("four")]).to_dict()
        layout = self.setup_exam(survey, students=2, extra=["--sample", "2"])
        with pymupdf.open(self.pr.path("sheets", "sheets.pdf")) as pdf:
            for i in range(2):
                names = [q["name"] for q in printed_questions(layout, str(i))]
                if "two" in names:
                    self.assertEqual(names, ["two", "three"])
                    self.assertEqual(pdf[i].get_text().count("A shared passage."), 1)
                    self.assertIn("(b) Part three", pdf[i].get_text())
                else:
                    self.assertNotIn("A shared passage.", pdf[i].get_text())
        self.assertEqual(self.scan(lambda *_: [0])["answers_needing_review"], 0)
        self.command("build-sheets", "--sample", "1", "--no-questions")
        self.command("build-sheets", "--sample", "4", code=5)

    def test_graph_measurements(self):
        from edsl import QuestionDiagram
        qs = [QuestionDiagram(name, "Draw the answer.") for name in ["dot", "curve", "vertical"]]
        spec = self.pr.save({"dot": {"format": "point", "x": [-5, 5]}, "curve": {"format": "line"},
                             "vertical": {"format": "line"}}, "paper.json")
        key = {"dot": {"x": -2, "y": 4, "tolerance": .1},
               "curve": {"slope": -.5, "intercept": 6, "tolerance": {"slope": .03, "intercept": .1}},
               "vertical": {"x": 3}}
        self.setup_exam(Survey(qs).to_dict(), key, extra=["--paper-options", spec])

        def fill(sid, q, page, multiple=False):
            box = q["boxes"][0]
            left, top = (box["right"]+box["left"])/2-60, box["start"]+7
            def draw(x, y, u, v):
                page.draw_line(((left+x)*MM, (top+y)*MM), ((left+u)*MM, (top+v)*MM), width=1.3)
            if q["name"] == "dot":
                draw(34, 46, 38, 50)
                draw(34, 50, 38, 46)
            elif q["name"] == "curve":
                draw(0, 32, 120, 72)
            else:
                draw(36, 0, 36, 80)
            if multiple:
                draw(50, 4, 115, 4)

        self.assertEqual(self.scan(fill)["answers_needing_review"], 0)
        r = self.results()[0]
        self.assertEqual(r["score"], 3, r["answer"])
        self.assertEqual(len(r["graph_images"]), 3)
        self.assertEqual(self.scan(lambda *_: [])["answers_needing_review"], 3)
        self.assertEqual(self.scan(lambda *args: fill(*args, multiple=True))["answers_needing_review"], 3)
        fix = ("correct", "--student", "0", "--question", "dot", "--answer")
        self.command(*fix, '{"x":10,"y":10}', code=5)
        self.command(*fix, '{"x":-2,"y":4}')
        self.assertEqual(self.results()[0]["score"], 1)
        sim = self.command("simulate", "--skip", "0", "--seed", "42")
        self.assertEqual(sim["of_those_read_correctly"], 3, sim)

    def test_show_work_continuations(self):
        from unittest.mock import patch
        from edsl import QuestionNumerical, Instruction
        q = QuestionNumerical(question_name="cost", question_text="Find total cost.")
        survey = Survey([Instruction("data", "Buy two items at $25 each."), q]).to_dict()
        spec = self.pr.save({"cost": {"format": "digits", "digits": 2, "work_lines": 31}}, "paper.json")
        key = {"cost": 50}
        layout = self.setup_exam(survey, key, extra=["--paper-options", spec])
        work = printed_questions(layout, "0")[0]["work_regions"]
        self.assertEqual(sum(r["count"] for r in work), 31)
        self.assertGreater(len(work), 1)
        self.scan(lambda *_: [4, 10])
        self.assertEqual(self.results()[0]["answer"]["cost"], 40)
        self.assertEqual(self.results()[0]["score"], 0)
        self.transcript("cost", "2 x 25 = 40")
        r = self.results()[0]
        self.assertEqual(r["work"]["cost"], "2 x 25 = 40")
        rubric = self.pr.save({"cost": {"criteria": "Credit for setup.", "max_points": 2}}, "rubric.json")
        with patch("bubblesheet.writing.ask", return_value=dict(points=1, feedback="Good setup.")) as ask:
            self.command("grade-written", "--model", "test", "--rubric", rubric)
            self.assertIn("Buy two items", ask.call_args.args[2]["prompt"])
            self.assertIn("method", ask.call_args.args[1])
        self.assertEqual(self.pr.load("results", "written.json")[0]["grade"]["points"], 1)
        self.assertEqual(self.results()[0]["score"], 0)
        self.command("correct", "--student", "0", "--question", "cost", "--answer", "50")
        self.assertEqual(self.results()[0]["score"], 1)
        self.assertEqual(self.results()[0]["work"]["cost"], "2 x 25 = 40")
        with pymupdf.open(self.pr.path("scan.pdf")) as pdf:
            self.assertIn("Show your work", pdf[0].get_text())
            pdf.select([0])
            pdf.save(self.pr.path("partial.pdf"))
        self.assertEqual(self.command("read", self.pr.path("partial.pdf"))["written"]["incomplete"], 1)
        self.transcript("cost", "incomplete", code=5)

    def test_problem_set_demo(self):
        self.pr = Project(self.pr.path("demo"))
        data = self.command("demo", "--problem-set")
        self.assertEqual(data["steps"]["build-sheets"]["work_lines"], {"change": 5})
        self.assertEqual(data["steps"]["import-survey"]["sections"]["change"]["parts"], 4)
        with pymupdf.open(self.pr.path("sheets", "sheets.pdf")) as doc:
            self.assertEqual(len(doc), 9)
            for page in doc:
                self.assertEqual(page.get_text().count("Mia has $20."), 1)
        def correct(sid, q, page):
            if q["name"] == "terms":
                return [2, 4, 6]
            if q["name"] == "change":
                y = q["work_regions"][0]["start"]
                page.insert_text((25*MM, (y+7)*MM), "20 - 3*2 - 2*4 = 6")
                return [0, 16, 20, 30]
            box = q["boxes"][0]
            x = (box["left"]+box["right"])/2-60
            y = box["start"]+7
            if q["name"] == "basket":
                for d in (-2, 2):
                    page.draw_line(((x+34)*MM, (y+64-d)*MM), ((x+38)*MM, (y+64+d)*MM), width=1.5)
            else:
                page.draw_line((x*MM, (y+40)*MM), ((x+120)*MM, (y+80)*MM), width=1.5)

        summary = self.scan(correct)
        self.assertEqual(summary["answers_needing_review"], 0)
        self.assertEqual(summary["written"]["awaiting_transcription"], 3)
        for record in self.results():
            self.assertEqual(record["score"], 4, record)
            self.assertEqual(record["answer"]["change"], 6)
            self.assertEqual(record["work"], {"change": None})
            self.assertEqual(len(record["graph_images"]), 2)

    def test_edsl_results_regrade_and_sampling(self):
        from edsl import Results
        from bubblesheet import from_paper
        survey = [dict(question_name=f"q{i}", question_text="Choose one.", question_options=["Alpha", "Beta"])
                  for i in range(4)]
        key = {q["question_name"]: "Beta" for q in survey}
        layout = self.setup_exam(survey, key, students=3, extra=["--sample", "2"])
        summary = self.scan(lambda sid, q, page: [] if sid == "0" else [q["options"].index("Beta")])
        path = summary["files"]["edsl_results"]
        results = Results.load(path)
        self.assertEqual(len(results), 3)
        self.assertEqual(len({r.scenario["version_id"] for r in results}), 3)
        self.assertEqual(results.select("scenario.score").to_list(), [0, 2, 2])
        for r in results:
            sid = r.agent.traits["student_id"]
            assigned = [q["name"] for q in printed_questions(layout, sid)]
            self.assertEqual(r.scenario["printed_order"], assigned)
            self.assertEqual(r.scenario["source"], "paper")
            self.assertEqual(set(r.answer), set(key))
            for name in key.keys() - set(assigned):
                self.assertIsNone(r.answer[name])
                self.assertEqual(r.scenario["answer_status"][name], "not_assigned")
            for q in printed_questions(layout, sid):
                n = q["name"]
                self.assertEqual(r.scenario["printed_options"][n], q["options"])
                self.assertEqual(r.scenario["answer_status"][n], "blank" if sid == "0" else "answered")
                self.assertEqual(r.scenario["points"][n], float(sid != "0"))
        first = printed_questions(layout, "0")[0]
        self.command("correct", "--student", "0", "--question", "1", "--answer",
                     first["labels"][first["options"].index("Beta")])
        refreshed = Results.load(path)
        self.assertEqual(refreshed[0].scenario["score"], 1)
        self.assertEqual(refreshed[0].scenario["corrected"], [first["name"]])
        self.assertEqual(len(refreshed[0].scenario["needs_review"]), 1)
        self.assertEqual(from_paper(self.pr.root)[0].answer, refreshed[0].answer)
        self.assertEqual(self.command("export-edsl")["rows"], 3)
        self.assertEqual(refreshed[0].scenario["answer_status"][first["name"]], "answered")

    def test_pilot_and_sampled_paper_comparison(self):
        import csv
        from types import SimpleNamespace
        from unittest.mock import patch
        from edsl import Model, Results
        survey = [dict(question_name=f"secret{i}", question_text=f"Choose one for {i}.",
                       question_options=["Alpha", "Beta"]) for i in range(6)]
        key = {q["question_name"]: "Beta" for q in survey}
        layout = self.setup_exam(survey, key, students=3, extra=["--sample", "2"])
        with patch("bubblesheet.pilot.interviews") as run:
            plan = self.command("preflight", "--model", "test", "--plan")
            self.assertEqual(plan["planned_model_calls"], 6)
            self.assertFalse(plan["sent"])
            self.command("preflight", "--model", "test", "--compare", code=3)
            run.assert_not_called()

            def interviews(spec):
                payload = json.dumps(spec)
                self.assertNotIn("secret", payload)
                self.assertNotIn("Student 0", payload)
                self.assertNotIn("key", payload)
                rows = []
                for i, batch in enumerate(spec["batches"]):
                    data = {item["id"]: {"answer": "Alpha", "concern": "<script>"} for item in batch}
                    for traits in spec["agents"]:
                        rows.append(SimpleNamespace(model=Model("test"), agent=SimpleNamespace(traits=traits),
                                                    scenario={"batch_id": i}, answer={"response": json.dumps(data)}))
                return rows[::-1]

            run.side_effect = interviews
            run_data = self.command("preflight", "--model", "test")
            files = run_data["files"]
            self.assertEqual(len(Results.load(files["edsl_results"])), 3)
            self.assertIn("&lt;script&gt;", Path(files["report"]).read_text())
            item = json.loads(Path(files["json"]).read_text())["items"][0]
            self.assertEqual(item["key"], "Beta")
            self.assertIn("Majority missed key (test)", item["flags"])
            self.assertEqual(item["simulated"]["popular_distractors"][0]["count"], 3)
            self.scan(lambda sid, q, page: [] if sid == "0" else [q["options"].index("Alpha")])
            # Submit two out of the three papers. One is entirely blank.
            with pymupdf.open(self.pr.path("scan.pdf")) as pdf:
                pdf.select([0, 1])
                pdf.save(self.pr.path("two.pdf"))
            read = self.command("read", self.pr.path("two.pdf"))
            with open(read["files"]["assignments"], encoding="utf-8-sig") as f:
                assignments = list(csv.DictReader(f))
            self.assertEqual(len(assignments), 6)
            self.assertEqual(sum(a["status"] == "no_submission" for a in assignments), 2)
            self.assertEqual(len(Results.load(read["files"]["edsl_results"])), 2)
            self.command("import-key", "--key", self.pr.save(dict.fromkeys(key, "Alpha"), "new-key.json"))
            self.assertTrue(self.command("preflight", "--compare")["reused"])
            items = json.loads(Path(files["json"]).read_text())["items"]
            self.assertEqual(sum(i["paper"]["assigned"] for i in items), 6)
            self.assertEqual(sum(i["paper"]["answered"] for i in items), 2)
            assigned = [q["name"] for q in printed_questions(layout, "1")]
            for i in items:
                self.assertEqual(sum(i["paper"]["status_counts"].values()), 3)
                self.assertEqual(i["simulated"]["mean_credit"], 1)
                self.assertEqual(i["paper"]["mean_credit"], 1 if i["name"] in assigned else None)
            run.assert_called_once()
            run.side_effect = None
            run.return_value = []
            self.command("preflight", "--model", "test", code=6)
            self.assertTrue(self.command("preflight", "--reuse")["reused"])
            survey[0]["question_text"] = "Changed."
            self.command("import-survey", "--survey", self.pr.save(survey, "changed.json"))
            self.command("preflight", "--reuse", code=5)

    def test_preflight_from_native_survey_without_roster(self):
        from unittest.mock import patch
        from edsl import Jobs, Model, Results
        path = self.pr.path("input.ep")
        Survey([Question.example("yes_no")]).save(str(path))
        self.command("import-survey", "--survey", path)
        model = Model("test", canned_response=json.dumps({"i1": {"answer": "Yes"}}))
        run = Jobs.run

        def offline(job, **kwargs):
            self.assertEqual(kwargs["remote_inference_results_visibility"], "private")
            return run(job, disable_remote_inference=True, cache=False,
                       disable_remote_cache=True, stop_on_exception=True)

        with patch.object(Jobs, "run", offline), patch("edsl.Model", return_value=model):
            data = self.command("preflight", "--model", "test", "--respondents", "1")
        self.assertEqual(Results.load(data["files"]["edsl_results"])[0].answer["is_it_equal"], "Yes")

    def test_partial_written_submission(self):
        from edsl import Results
        self.pr = Project(self.pr.path("demo"))
        self.command("demo", "--written")
        with pymupdf.open(self.pr.path("sheets", "sheets.pdf")) as doc:
            doc.select([0])
            doc.save(self.pr.path("one.pdf"))
        read = self.command("read", self.pr.path("one.pdf"))
        results = Results.load(read["files"]["edsl_results"])
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].scenario["answer_status"], dict(
            cost="blank", term="pending_transcription", example="pending_transcription", essay="missing_page"))
        self.assertTrue(results[0].scenario["missing_pages"])
