import csv
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from edsl import QuestionMultipleChoice, Scenario, ScenarioList, Survey
from PyPDF2 import PdfReader

from bubblesheet import grade, gradebook, prepare, register, sync
from bubblesheet.cli import main
from bubblesheet.grading import credit
from bubblesheet.storage import load, read_exam


DATA = Path(__file__).parents[1] / "example" / "quickstart"
ROSTER = load(DATA / "roster.json")
POOL = DATA / "survey.json"
KEY = load(DATA / "key.json")


def study(path, **kwargs):
    return prepare(path, POOL, ROSTER, KEY, seed=11, proofs=False, **kwargs)


def test_personalized_scenario_list_and_review(tmp_path):
    rows = ScenarioList([Scenario(row) for row in load(DATA / "scenarios.json")])
    rows.save(str(tmp_path / "rows.ep"))
    root = tmp_path / "quiz"
    prepare(
        root,
        DATA / "personalized.json",
        ROSTER,
        load(DATA / "personalized-key.json"),
        scenarios=tmp_path / "rows.ep",
        unique=True,
        shuffle_options=True,
        seed=42,
    )
    exam = read_exam(root)
    assert len(exam["versions"]) == 3
    for assignment, gain in zip(exam["assignments"], [80, 60, 90]):
        assert assignment["key"]["surplus"]["answer"] == gain
        survey = Survey.load(str(root / assignment["version"] / "survey.ep"))
        assert not survey.questions_to_randomize
        content = str(survey.to_dict())
        assert "scenario." not in content and "criteria" not in content
        assert all(student["name"] not in content for student in ROSTER)
    text = PdfReader(root / "V001/proof.pdf").pages[0].extract_text()
    assert "$120" in text and "$40" in text and "$80" not in text
    answers = load(DATA / "submissions.json")
    assert grade(root, answers)["pending"] == 2
    queue = load(root / "reports/review.json")
    marks = {item["ref"]: 2 if "seller" in item["answer"] else 1 for item in queue}
    assert grade(root, answers, marks=marks)["graded"] == 2
    scores = load(root / "reports/scores.json")["students"]
    assert [s["earned"] for s in scores] == [7, 3, None]
    assert [s["status"] for s in scores] == ["graded", "graded", "missing"]
    with pytest.raises(ValueError, match="between zero"):
        grade(root, answers, marks={k: 3 for k in marks})
    answers["D01"]["explain"] = "Different response"
    with pytest.raises(ValueError, match="stale"):
        grade(root, answers, marks=marks)


def test_native_sampling_order_pins_and_replay(tmp_path):
    questions = [
        QuestionMultipleChoice(
            question_name=f"q{i}",
            question_text=f"Item {i}",
            question_options=["A", "B", "C", "Other"],
        )
        for i in range(7)
    ]
    survey = Survey(questions, questions_to_randomize=["q0"], options_to_pin={"q0": ["Other"]})
    survey.sample_questions(survey.question_names, 4, required_questions=["q0"])
    survey.randomize_question_order("quiz", survey.question_names)
    key = dict.fromkeys(survey.question_names, "A")
    for folder, roster in [("a", ROSTER), ("b", list(reversed(ROSTER)))]:
        prepare(tmp_path / folder, survey, roster, key, seed=173, proofs=False, unique=True)
    a, b = [read_exam(tmp_path / f)["assignments"] for f in ("a", "b")]
    assert a == b
    for entry in a:
        fixed = Survey.load(str(tmp_path / "a" / entry["version"] / "survey.ep"))
        plan = entry["plan"]
        replay = survey.draw_question_plan(plan["sampling_seed"], plan["question_order_root_seed"])
        assert fixed.question_names == replay["order"] == list(entry["key"])
        assert len(fixed.question_names) == 4
        assert fixed.get("q0").question_options[-1] == "Other"
        assert fixed.draw_question_plan()["order"] == fixed.question_names
    assert (
        grade(tmp_path / "a", {a[0]["owner"]["id"]: dict.fromkeys(a[0]["key"], "A")})["graded"] == 1
    )


def test_whole_blocks_stay_together(tmp_path):
    survey = Survey(
        [
            QuestionMultipleChoice(
                question_name=f"q{i}", question_text=str(i), question_options=["x", "y"]
            )
            for i in range(4)
        ]
    )
    survey.randomize_block_order("sections", {"left": ["q0", "q1"], "right": ["q2", "q3"]})
    prepare(
        tmp_path / "a",
        survey,
        ROSTER,
        dict.fromkeys(survey.question_names, "x"),
        proofs=False,
        seed=7,
    )
    for a in read_exam(tmp_path / "a")["assignments"]:
        assert a["plan"]["order"] in (["q0", "q1", "q2", "q3"], ["q2", "q3", "q0", "q1"])


def test_guardrails(tmp_path):
    root = tmp_path / "a"
    with pytest.raises(ValueError, match="identical"):
        study(root, unique=True)
    with pytest.raises(ValueError, match="duplicate student"):
        prepare(root, POOL, ROSTER + ROSTER, KEY)
    with pytest.raises(ValueError, match="does not match"):
        prepare(root, POOL, ROSTER, dict(KEY, surplus="unavailable"))
    with pytest.raises(ValueError, match="scenario"):
        study(root, scenarios=[{"owner_id": "D01"}])
    with pytest.raises(ValueError, match="Missing exam"):
        prepare(
            root,
            DATA / "personalized.json",
            ROSTER,
            load(DATA / "personalized-key.json"),
            scenarios=[{"owner_id": s["id"]} for s in ROSTER],
        )
    assert not root.exists()
    study(root)
    with pytest.raises(ValueError, match="new project"):
        study(root)
    with pytest.raises(ValueError, match="known"):
        grade(root, {"unknown": KEY})
    with pytest.raises(ValueError, match="question names"):
        grade(root, {"D01": {}})
    (root / "V001/survey.ep").write_bytes(b"bad")
    with pytest.raises(ValueError, match="changed"):
        register(root, client=object())


@pytest.mark.parametrize(
    ("rule", "value", "expected"),
    [
        (dict(method="numeric", answer=7, tolerance=0.5), 6.5, 1),
        (dict(method="numeric", answer=7, tolerance=0.5), 7.6, 0),
        (dict(method="numeric", answer=1, tolerance=0.1), 1.1, 1),
        (dict(method="set", answer=["x", "y"]), ["y", "x"], 1),
        (dict(method="pairs", answer=["x", "y", "z"]), ["x", "z", "y"], 2 / 3),
        (dict(method="rows", answer={"a": 1, "b": 2}), {"a": 2, "b": 2}, 0.5),
        (dict(method="exact", answer=0), None, 0),
    ],
)
def test_credit(rule, value, expected):
    assert credit(rule, value) == expected


def test_groups_and_weighted_course(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    study(a, teams={"Pair": ["D01", "D02"], "Solo": ["D03"]})
    assert grade(a, {"G001": KEY})["graded"] == 2
    study(b)
    grade(b, {"D01": dict.fromkeys(KEY, None)})
    gradebook([a, b], tmp_path / "scores.csv", weights=[1, 3])
    with (tmp_path / "scores.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert [r["average"] for r in rows] == ["25.0", "100.0", ""]
    assert [r["missing"] for r in rows] == ["0", "1", "2"]
    with pytest.raises(ValueError, match="Duplicate"):
        gradebook([a, a], tmp_path / "bad.csv")


class Coopr:
    def __init__(self):
        self.sent = []
        self.pages = [
            dict(status="accepted", packet=2, response_uuid="b"),
            dict(status="accepted", packet=1, response_uuid="a"),
            dict(status="review", packet=3),
        ]

    def create_human_survey(self, survey, **kwargs):
        self.sent.append(survey.to_dict())
        assert kwargs["survey_visibility"] == "private"
        return dict(uuid="uid", admin_url="https://local/admin")

    def create_paper_form(self, uid, path, **kwargs):
        assert kwargs == dict(packets=3, collection_mode="proctor")
        Path(path).write_bytes(b"example")
        return dict(uuid="fid", packets=3, online=[])

    def get_paper_batches(self, uid, fid):
        assert (uid, fid) == ("uid", "fid")
        return [dict(queued=False, pages=self.pages)]

    def get_human_survey_responses(self, uid):
        return [
            SimpleNamespace(agent=SimpleNamespace(traits={"response_uuid": rid}), answer=answers)
            for rid, answers in [("a", KEY), ("online", KEY), ("b", dict.fromkeys(KEY, None))]
        ]


def test_registration_and_response_identity(tmp_path):
    root = tmp_path / "quiz"
    study(root)
    client = Coopr()
    for _ in range(2):
        register(root, client=client)
    assert len(client.sent) == 1
    assert sync(root, client=client)["accepted"] == 2
    assert grade(root)["pending"] == 1
    scores = load(root / "reports/scores.json")["students"]
    assert [s["percent"] for s in scores] == [100, 0, None]
    client.pages.append(client.pages[0])
    with pytest.raises(ValueError, match="Duplicate"):
        sync(root, client=client)
    client.pages = client.pages[:1]
    sync(root, client=client)
    with pytest.raises(ValueError, match="Submissions changed"):
        gradebook([root], tmp_path / "bad.csv")


def test_cli(tmp_path, capsys):
    assert (
        main(
            [
                "prepare",
                "--project",
                str(tmp_path / "a"),
                "--roster",
                str(DATA / "roster.json"),
                "--survey",
                str(POOL),
                "--key",
                str(DATA / "key.json"),
                "--no-proof",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["data"]["students"] == 3


def test_one_deployment_and_resumable_mixed_registration(tmp_path):
    root = tmp_path / "quiz"
    prepare(
        root,
        DATA / "personalized.json",
        ROSTER,
        load(DATA / "personalized-key.json"),
        scenarios=DATA / "scenarios.json",
        unique=True,
        proofs=False,
        seed=8,
    )

    class Mixed(Coopr):
        attempts = 0

        def create_paper_form(self, uid, filename, *, variants, collection_mode):
            self.attempts += 1
            assert uid == "uid" and len(variants) == 3
            for variant in variants:
                assert set(variant["parameters"]) == {"value", "cost"}
                assert "owner_id" not in str(variant) and "criteria" not in str(variant)
            if self.attempts == 1:
                raise ValueError("registration unavailable")
            Path(filename).write_bytes(b"PDF")
            return dict(uuid="fid", versions=[v["label"] for v in variants], packets=3, online=[])

    client = Mixed()
    with pytest.raises(ValueError, match="unavailable"):
        register(root, client=client)
    state = register(root, client=client)
    assert register(root, client=client) == state
    assert len(client.sent) == 1 and client.attempts == 2
    with pytest.raises(ValueError, match="version disagrees"):
        sync(root, client=client)


def test_pinned_client_variant_endpoint(tmp_path):
    import base64
    from edsl import Coop
    from unittest.mock import Mock

    root = tmp_path / "two"
    prepare(root, POOL, ROSTER, KEY, seed=11, versions=2, shuffle_questions=True)
    pdf = (root / "V001" / "proof.pdf").read_bytes()
    client = Coop(api_key="test", url="http://localhost")
    client.create_human_survey = Mock(return_value=dict(uuid="uid", admin_url="admin"))
    response = Mock()
    response.json.return_value = dict(
        uuid="fid",
        packets=3,
        versions=["V001", "V002"],
        online=[],
        pdf_base64=base64.b64encode(pdf).decode(),
        warnings=[],
    )
    client._send_server_request = Mock(return_value=response)
    client._resolve_server_response = Mock()
    assert register(root, client=client)["form_uuid"] == "fid"
    assert (
        client._send_server_request.call_args.kwargs["uri"]
        == "api/v0/human-surveys/uid/paper-forms/variants"
    )
    assert (root / "registered.pdf").read_bytes() == pdf


def test_existing_separate_print_runs_remain_readable(tmp_path):
    import hashlib
    from bubblesheet.storage import save

    root = tmp_path / "old"
    info = study(root, versions=2, shuffle_questions=True)
    runs = {}
    for label in ("V001", "V002"):
        (root / label / "registered.pdf").write_bytes(b"old")
        runs[label] = dict(
            survey_uuid=label, form_uuid=label, pdf_sha256=hashlib.sha256(b"old").hexdigest()
        )
    save(root / "registrations.json", dict(exam_id=info["id"], mode="proctor", versions=runs))

    class Old(Coopr):
        def get_paper_batches(self, uid, fid):
            return [
                dict(queued=False, pages=[dict(status="accepted", packet=1, response_uuid=uid)])
            ]

        def get_human_survey_responses(self, uid):
            return [
                SimpleNamespace(agent=SimpleNamespace(traits={"response_uuid": uid}), answer=KEY)
            ]

    client = Old()
    assert register(root, client=client)["versions"] == runs
    assert sync(root, client=client)["accepted"] == 2
    assert grade(root)["graded"] == 2
    assert client.sent == []
