"""Score logical EDSL answers. An absent submission never becomes a zero."""

from collections import defaultdict
from decimal import Decimal
from itertools import combinations
from math import isfinite
from pathlib import Path
from statistics import mean

from .groups import members
from .storage import csv_report, digest, load, read_exam, save


def number(value):
    return type(value) in (int, float) and isfinite(value)


def validate_key(question, entry):
    name = question.question_name
    kind = question.question_type
    spec = entry if isinstance(entry, dict) else {}
    if "criteria" in spec:
        if (
            set(spec) - {"criteria", "max_points"}
            or not isinstance(spec["criteria"], str)
            or not spec["criteria"].strip()
        ):
            raise ValueError(f"Invalid rubric for {name}")
        rule = dict(method="manual", points=spec.get("max_points", 1), criteria=spec["criteria"])
    else:
        if "answer" in spec:
            if set(spec) - {"answer", "points", "tolerance", "scoring"}:
                raise ValueError(f"Unknown key settings for {name}")
            answer = spec["answer"]
        elif kind == "numerical" and "value" in spec:
            if set(spec) - {"value", "points", "tolerance"}:
                raise ValueError(f"Unknown numerical key settings for {name}")
            answer = spec["value"]
        elif kind == "rank" and "order" in spec:
            if set(spec) - {"order", "points", "scoring"}:
                raise ValueError(f"Unknown ranking key settings for {name}")
            answer = spec["order"]
        else:
            answer, spec = entry, {}
        if answer is None:
            raise ValueError(f"Missing answer for {name}")
        try:
            question._validate_answer({"answer": answer})
        except Exception as exc:
            raise ValueError(f"Key does not match the EDSL question {name}: {exc}") from exc
        method = {"checkbox": "set", "top_k": "set", "matrix": "rows", "numerical": "numeric"}.get(
            kind, "exact"
        )
        if "scoring" in spec:
            if kind != "rank" or spec["scoring"] != "pairs" or len(answer) < 2:
                raise ValueError(f"Pair scoring requires a ranking for {name}")
            method = "pairs"
        rule = dict(method=method, answer=answer, points=spec.get("points", 1))
        if method == "numeric":
            tolerance = spec.get("tolerance", 0)
            if not number(answer) or not number(tolerance) or tolerance < 0:
                raise ValueError(f"Use a numerical answer and nonnegative tolerance for {name}")
            rule["tolerance"] = tolerance
        elif "tolerance" in spec:
            raise ValueError(f"Only numerical answers accept a tolerance: {name}")
    if not number(rule["points"]) or rule["points"] <= 0:
        raise ValueError(f"Choose positive points for {name}")
    return rule


def credit(rule, value):
    if value is None or value == "":
        return 0
    method, target = rule["method"], rule["answer"]
    if method == "numeric":
        if not number(value):
            raise ValueError("Expected a numerical answer.")
        # Grade decimal inputs at their printed boundary (e.g. 1.1 vs 1 ± 0.1).
        difference = abs(Decimal(str(value)) - Decimal(str(target)))
        return int(difference <= Decimal(str(rule["tolerance"])))
    if method in ("set", "pairs"):
        if not isinstance(value, list) or len(set(value)) != len(value):
            raise ValueError("Expected a list of distinct answers.")
        if method == "set":
            return int(set(value) == set(target))
        positions = {item: i for i, item in enumerate(value)}
        return mean(
            a in positions and b in positions and positions[a] < positions[b]
            for a, b in combinations(target, 2)
        )
    if method == "rows":
        if not isinstance(value, dict) or set(value) - set(target):
            raise ValueError("Expected answers keyed by matrix row.")
        return mean(value.get(k) == v for k, v in target.items())
    return int(value == target and isinstance(value, bool) == isinstance(target, bool))


def grade(project, answers=None, *, marks=None):
    """Grade a full snapshot keyed by packet owner ID. Missing fields are input errors."""
    root = Path(project)
    exam = read_exam(root)
    waiting, source = set(), None
    if answers is None:
        synced = load(root / "submissions.json")
        if synced["exam_id"] != exam["id"]:
            raise ValueError("Submissions belong to a different exam.")
        answers = synced["answers"]
        waiting = set(synced["pending"])
        source = digest(synced)
    if not isinstance(answers, dict) or set(answers) - {
        a["owner"]["id"] for a in exam["assignments"]
    }:
        raise ValueError("Provide an answer map keyed by known student or group IDs.")
    marks = {} if marks is None else dict(marks)
    results, queue, items = [], [], defaultdict(list)
    for a in exam["assignments"]:
        owner = a["owner"]
        sid = owner["id"]
        key = a["key"]
        details = {}
        state = "pending" if sid in waiting else "missing"
        if sid in answers:
            submitted = answers[sid]
            if not isinstance(submitted, dict) or set(submitted) != set(key):
                raise ValueError(
                    f"Check question names for {sid} against {a['version']}. Use null for a blank."
                )
            state = "graded"
            for name, rule in key.items():
                answer = submitted[name]
                maximum = rule["points"]
                if rule["method"] == "manual":
                    ref = digest([exam["id"], sid, name, answer])[:24]
                    if ref in marks:
                        points = marks.pop(ref)
                        if not number(points) or not 0 <= points <= maximum:
                            raise ValueError(f"Mark for {ref} must be between zero and {maximum}.")
                    else:
                        state = "pending"
                        points = None
                        queue.append(
                            dict(
                                ref=ref,
                                question=name,
                                version=a["version"],
                                answer=answer,
                                criteria=rule["criteria"],
                                max_points=maximum,
                            )
                        )
                else:
                    points = maximum * credit(rule, answer)
                if points is not None:
                    items[name].append(points / maximum)
                details[name] = dict(
                    answer=answer, earned=points, possible=maximum, method=rule["method"]
                )
        possible = sum(rule["points"] for rule in key.values())
        score = sum(d["earned"] for d in details.values()) if state == "graded" else None
        for member in members(owner):
            results.append(
                dict(
                    id=member["id"],
                    name=member["name"],
                    version=a["version"],
                    packet=a["packet"],
                    status=state,
                    earned=score,
                    possible=possible,
                    percent=round(100 * score / possible, 6) if score is not None else None,
                    details=details,
                )
            )
    if marks:
        raise ValueError("Unmatched or stale rubric marks. Check the current review references.")
    out = root / "reports"
    out.mkdir(mode=0o700, exist_ok=True)
    queue.sort(key=lambda entry: entry["ref"])
    save(out / "review.json", queue)
    csv_report(
        out / "grades.csv",
        ["id", "name", "version", "packet", "status", "earned", "possible", "percent"],
        results,
    )
    csv_report(
        out / "items.csv",
        ["question", "packets", "mean_credit"],
        (
            dict(question=q, packets=len(scores), mean_credit=mean(scores))
            for q, scores in sorted(items.items())
        ),
    )
    save(
        out / "scores.json",
        dict(exam_id=exam["id"], title=exam["title"], source=source, students=results),
    )
    return dict(
        report=str(out),
        review=len(queue),
        **{k: sum(r["status"] == k for r in results) for k in ("graded", "missing", "pending")},
    )


def gradebook(projects, output, weights=None):
    """Aggregate by stable ID. Report incomplete work separately from earned scores."""
    weights = weights if weights is not None else [1] * len(projects)
    if (
        not projects
        or len(weights) != len(projects)
        or any(not number(w) or w <= 0 for w in weights)
    ):
        raise ValueError("Provide one positive weight per assignment.")
    students, seen = {}, set()
    for project, weight in zip(projects, weights):
        exam = read_exam(Path(project))
        scores = load(Path(project) / "reports/scores.json")
        if exam["id"] in seen or scores["exam_id"] != exam["id"]:
            raise ValueError("Duplicate assignment or stale report.")
        if scores["source"] and scores["source"] != digest(
            load(Path(project) / "submissions.json")
        ):
            raise ValueError(
                "Submissions changed. Grade this exam again before building the gradebook."
            )
        seen.add(exam["id"])
        for s in scores["students"]:
            row = students.setdefault(
                s["id"],
                dict(
                    id=s["id"], name=s["name"], earned=0, weight=0, graded=0, pending=0, missing=0
                ),
            )
            if s["name"] != row["name"]:
                raise ValueError(f"Conflicting names for student ID {s['id']}")
            row[s["status"]] += 1
            if s["status"] == "graded":
                row["weight"] += weight
                row["earned"] += weight * s["percent"]
    for row in students.values():
        row["average"] = round(row["earned"] / row["weight"], 6) if row["weight"] else None
    csv_report(
        Path(output), ["id", "name", "graded", "missing", "pending", "average"], students.values()
    )
    return {"students": len(students), "output": str(output)}
