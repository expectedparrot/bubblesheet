"""Prepare fixed EDSL versions and a local, immutable roster-to-packet map."""

import csv
import hashlib
import random
import re
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory

from . import groups
from .grading import validate_key
from .storage import csv_report, digest, load, save


def roster_rows(source):
    if isinstance(source, (str, Path)):
        if Path(source).suffix.lower() == ".csv":
            with open(source, newline="", encoding="utf-8-sig") as f:
                source = list(csv.DictReader(f))
        else:
            source = load(source)
    if not isinstance(source, list) or not source:
        raise ValueError("Expected a nonempty roster with id and name.")
    students = {}
    for row in source:
        sid = str(row["id"]).strip() if type(row["id"]) in (int, str) else ""
        name = row["name"]
        if not sid or sid in students or not isinstance(name, str) or not name.strip():
            raise ValueError(f"Invalid roster row or duplicate student ID: {sid!r}")
        students[sid] = {"id": sid, "name": name.strip()}
    return [students[sid] for sid in sorted(students)]


def question_pool(source, sample, shuffle_questions):
    from edsl import Survey

    if not hasattr(Survey, "draw_question_plan"):
        raise ValueError(
            "This version of EDSL lacks exam plans. Install BubbleSheet with its pinned EDSL dependency."
        )
    if isinstance(source, (str, Path)):
        source = load(source) if Path(source).suffix == ".json" else Survey.load(str(source))
    if isinstance(source, Survey):
        source = source.to_dict()
    if isinstance(source, list):
        source = {"questions": source}
    questions = source["questions"]
    rules = source.get("rule_collection", {}).get("rules", [])
    if (
        source.get("question_groups")
        or source.get("memory_plan", {}).get("data")
        or any(
            r.get("priority") != -1
            or r.get("expression") != "True"
            or r.get("next_q") != r.get("current_q") + 1
            for r in rules
        )
        or any("question_name" not in q for q in questions)
    ):
        raise ValueError(
            "Exam variants require independent questions without instructions, groups, memory or routing."
        )
    if not questions or len({q["question_name"] for q in questions}) != len(questions):
        raise ValueError("Provide at least one question and use unique question names.")
    from edsl.questions.question_base import QuestionBase

    if source.get("scale_direction_randomization"):
        raise ValueError("Freeze scale direction before preparing an exam.")
    design = Survey(
        [QuestionBase.from_dict({"question_type": "multiple_choice", **spec}) for spec in questions]
    )
    data = design.to_dict()
    for field in (
        "questions_to_randomize",
        "options_to_pin",
        "question_order",
        "question_sampling",
    ):
        if field in source:
            data[field] = source[field]
    design = Survey.from_dict(data)
    if sample is not None:
        if design.question_sampling:
            raise ValueError("Sampling is already specified in the EDSL survey.")
        design.sample_questions(design.question_names, sample)
    if shuffle_questions:
        if design.question_order["blocks"]:
            raise ValueError("Question order is already specified in the EDSL survey.")
        design.randomize_question_order("exam", design.question_names)
    return design


_FIELD = re.compile(r"{{\s*scenario\.([A-Za-z_]\w*)\s*}}")


def resolve(value, scenario):
    """Check fields before EDSL rendering. Standalone key values retain their type."""
    if isinstance(value, dict):
        return {k: resolve(v, scenario) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, scenario) for v in value]
    if not isinstance(value, str):
        return value

    def field(m):
        if m[1] not in scenario:
            raise ValueError(f"Missing exam parameter: {m[1]}")
        return scenario[m[1]]

    match = _FIELD.fullmatch(value)
    result = field(match) if match else _FIELD.sub(lambda m: str(field(m)), value)
    if isinstance(result, str) and ("{{" in result or "{%" in result):
        raise ValueError("Use simple {{ scenario.field }} placeholders.")
    return result


def scenario_map(rows, owners):
    from edsl import ScenarioList

    if rows is None:
        return {}
    if isinstance(rows, (str, Path)):
        rows = load(rows) if Path(rows).suffix == ".json" else ScenarioList.load(str(rows))
    values = {}
    for row in rows:
        params = dict(row)
        sid = str(params.pop("owner_id")).strip()
        if sid in values:
            raise ValueError(f"Duplicate scenario for {sid}")
        values[sid] = params
    if set(values) != {o["id"] for o in owners}:
        raise ValueError("Supply one scenario per packet owner, matched by owner_id.")
    return values


def variant(design, key, scenario, seed, slot, shuffle_options):
    from edsl import Survey
    from edsl.questions.question_base import QuestionBase
    from edsl.surveys.option_draw import replay_option_draw

    def draw_seed(scope):
        return int(digest([seed, slot, scope])[:16], 16)

    plan = design.draw_question_plan(
        sampling_seed=draw_seed("sample"), order_seed=draw_seed("order")
    )
    plan["option_draws"] = {}
    questions, rules = [], {}
    for name in plan["order"]:
        q = design.get(name)
        if getattr(q, "option_sample_size", None) or getattr(q, "randomize_items", False):
            raise ValueError(f"Freeze option samples and matrix rows for {name} before printing.")
        if q.parameters:
            resolve(q.to_dict(), scenario)
            q = q.render({"scenario": scenario})
        if name in design.questions_to_randomize or (
            shuffle_options and q.question_type in {"multiple_choice", "checkbox", "top_k"}
        ):
            spec = q.to_dict()
            draw = {
                "seed": draw_seed(["options", name]),
                "pin_options": (design.options_to_pin or {}).get(name, []),
            }
            spec["question_options"] = replay_option_draw(name, spec["question_options"], draw)
            q = QuestionBase.from_dict(spec)
            plan["option_draws"][name] = draw
        questions.append(q)
        rules[name] = validate_key(q, resolve(key[name], scenario))
    return Survey(questions), rules, plan


def prepare(
    project,
    survey,
    roster,
    key,
    *,
    title="Exam",
    seed=None,
    versions=None,
    sample=None,
    shuffle_questions=False,
    shuffle_options=False,
    scenarios=None,
    group_size=None,
    teams=None,
    schema=None,
    proofs=True,
    unique=False,
):
    """Create a new assignment. Identical surveys share one numbered print run."""
    root = Path(project)
    if root.exists():
        raise ValueError(f"Use a new project folder to preserve issued exams: {root}")
    if not title.strip():
        raise ValueError("Choose an exam title.")
    design = question_pool(survey, sample, shuffle_questions)
    names = set(design.question_names)
    if set(key) != names:
        raise ValueError(f"Check missing or extra key entries: {sorted(set(key) ^ names)}")
    if group_size is not None and teams is not None:
        raise ValueError("Choose named groups or a group size.")
    seed = secrets.randbits(52) if seed is None else seed
    students = roster_rows(roster)
    owners, grouping = groups.plan(
        students, size=group_size, seed=seed if group_size else None, named=teams
    )
    if versions is not None and not 1 <= versions <= len(owners):
        raise ValueError("Version count must be between one and the number of packets.")
    parameters = scenario_map(scenarios, owners)
    if unique and versions:
        raise ValueError("Choose shared versions or unique exams.")
    if versions and parameters:
        raise ValueError("Use either shared versions or individual parameter sets.")
    if versions:
        random.Random(seed).shuffle(owners)
    schema = schema or {}
    if set(schema) - {"questions", "survey"} or set(schema.get("survey", {})) - {"paper"}:
        raise ValueError("Use only survey.paper and question settings in an exam schema.")
    if set(schema.get("questions", {})) - names:
        raise ValueError("Unknown question in exam schema.")
    exam = dict(title=title, seed=seed, grouping=grouping, versions={}, assignments=[])
    root.parent.mkdir(parents=True, exist_ok=True)
    by_content = {}
    with TemporaryDirectory(dir=root.parent) as tmp:
        work = Path(tmp)
        for i, owner in enumerate(owners):
            sid = owner["id"]
            slot = i % versions if versions else sid
            paper, rules, plan = variant(
                design, key, parameters.get(sid, {}), seed, slot, shuffle_options
            )
            # Keep only scalar parameters used in the printed text or choices.
            # In particular, a solution referenced only by the key stays local.
            values = parameters.get(sid, {})
            visible = {}
            for name in paper.question_names:
                original = design.get(name)
                for text in (original.question_text, getattr(original, "question_options", [])):
                    for field in _FIELD.findall(str(text)):
                        if type(values[field]) in (str, int, float, bool):
                            visible[field] = values[field]
            fingerprint = digest(paper.to_dict())
            if unique and fingerprint in by_content:
                raise ValueError(
                    "Two exams are identical. Change the seed or vary more questions or parameters."
                )
            if fingerprint not in by_content:
                vid = f"V{len(by_content) + 1:03d}"
                by_content[fingerprint] = vid
                folder = work / vid
                folder.mkdir()
                layout = {
                    "survey": schema.get("survey", {}),
                    "questions": {
                        name: opts
                        for name, opts in schema.get("questions", {}).items()
                        if name in rules
                    },
                }
                if hasattr(paper, "to_pdf"):
                    from edsl.surveys.paper import paper_split

                    if paper_split(paper, layout):
                        raise ValueError(
                            "Use a fully printable exam. Online continuations cannot be matched to students."
                        )
                if proofs:
                    if not hasattr(paper, "to_pdf"):
                        raise ValueError(
                            "Use EDSL with paper support for proofs or choose --no-proof."
                        )
                    paper.to_pdf(
                        str(folder / "proof.pdf"), title=f"{vid} · {title}", humanize_schema=layout
                    )
                path = folder / "survey.ep"
                paper.save(str(path))
                exam["versions"][vid] = dict(
                    packets=0,
                    schema=layout,
                    parameters=visible,
                    sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                )
            vid = by_content[fingerprint]
            version = exam["versions"][vid]
            version["packets"] += 1
            exam["assignments"].append(
                dict(owner=owner, version=vid, packet=version["packets"], key=rules, plan=plan)
            )
        if versions and len(by_content) != versions:
            raise ValueError(
                "Some requested versions are identical. Change the seed or increase variation."
            )
        exam["id"] = digest(exam)
        save(work / "exam.json", exam)
        csv_report(
            work / "distribution.csv",
            ["version", "packet", "owner_id", "id", "name"],
            (
                dict(version=a["version"], packet=a["packet"], owner_id=a["owner"]["id"], **member)
                for a in exam["assignments"]
                for member in groups.members(a["owner"])
            ),
        )
        csv_report(
            work / "answer-keys.csv",
            ["version", "packet", "number", "question", "key", "points"],
            (
                dict(
                    version=a["version"],
                    packet=a["packet"],
                    number=n,
                    question=name,
                    key=rule.get("answer", rule.get("criteria")),
                    points=rule["points"],
                )
                for a in exam["assignments"]
                for n, (name, rule) in enumerate(a["key"].items(), 1)
            ),
        )
        work.rename(root)
    return {
        "project": str(root),
        "students": len(students),
        "packets": len(owners),
        "versions": len(by_content),
        "seed": seed,
        "id": exam["id"],
    }
