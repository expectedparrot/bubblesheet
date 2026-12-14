"""Matrix and rank answers. A cell index is row * columns + column."""
import json
from itertools import combinations

TYPES = {"matrix", "rank"}
FIXED = {"matrix", "likert_five", "linear_scale", "yes_no"}


def setup(q, src):
    if q["type"] == "matrix":
        items = src.get("question_items")
        if not isinstance(items, list) or not items or not all(isinstance(i, str) and i.strip() for i in items):
            raise ValueError("supply nonempty question_items")
        if len(set(items)) != len(items):
            raise ValueError("duplicate matrix items")
        q.update(items=items, columns=len(q["options"]))
    else:
        n = src.get("num_selections")
        if n is None:
            n = len(q["options"])
        if type(n) is not int or not 1 <= n <= len(q["options"]):
            raise ValueError("invalid num_selections")
        q.update(columns=n)
    if q["columns"] > 14:
        raise ValueError("at most 14 grid columns fit on paper")


def rows(q):
    return q.get("items", q["options"])


def hint(q):
    if q.get("matching"):
        return "Match each row to one column. Use a column at most once."
    if q["type"] == "matrix":
        return "Fill one bubble per row."
    return f"Rank {q['columns']} items. Use each rank once and each item at most once."


def decide(q, marked, faint):
    n = q["columns"]
    problems = []
    if faint:
        problems.append("faint mark")
    if q["type"] == "matrix":
        if q.get("matching") and len({j % n for j in marked}) < len(marked):
            problems.append("repeated match")
        for i in range(len(rows(q))):
            count = sum(j // n == i for j in marked)
            if count != 1:
                problems.append(f"row {i+1}: " + ("multiple marks" if count else "blank"))
    else:
        if len({j // n for j in marked}) != len(marked):
            problems.append("repeated item")
        for col in range(n):
            count = sum(j % n == col for j in marked)
            if count != 1:
                problems.append(f"rank {col+1}: " + ("repeated" if count else "missing"))
    return marked, ", ".join(problems) or None, marked + faint


def decode(q, picked):
    if not picked:
        return None
    n = q["columns"]
    if q["type"] == "matrix":
        result = {}
        for i, item in enumerate(rows(q)):
            values = [q["options"][j % n] for j in picked if j // n == i]
            result[item] = values[0] if len(values) == 1 else None
        if q.get("matching"):
            columns = [j % n for j in picked]
            for j in picked:
                if columns.count(j % n) > 1:
                    result[rows(q)[j // n]] = None
        return result
    if decide(q, picked, [])[1]:
        return None
    return [q["options"][j // n] for j in sorted(picked, key=lambda j: j % n)]


def encode(q, value):
    n = q["columns"]
    opts = q["options"]
    if q["type"] == "matrix":
        if not isinstance(value, dict) or set(value) != set(rows(q)):
            raise ValueError("provide a JSON object with one answer per matrix item")
        if q.get("matching") and len(set(map(str, value.values()))) != len(value):
            raise ValueError("matching requires distinct columns")
        return [i * n + opts.index(value[item]) for i, item in enumerate(rows(q))]
    if not isinstance(value, list) or len(value) != n or len(set(map(str, value))) != n:
        raise ValueError(f"provide a JSON list of {n} distinct options in rank order")
    return sorted(opts.index(v) * n + i for i, v in enumerate(value))


def key(q, value):
    pairs = False
    if q["type"] == "rank" and isinstance(value, dict):
        if set(value) != {"order", "scoring"} or value["scoring"] != "pairs" or q["columns"] < 2:
            raise ValueError("pair scoring needs order and scoring='pairs' with at least two ranks")
        pairs, value = True, value["order"]
    encode(q, value)
    return {"answer": value, "pairs": pairs}


def credit(q, picked, key):
    actual, expected = decode(q, picked), key["answer"]
    if not actual:
        return 0
    if q["type"] == "matrix":
        return sum(actual[k] == v for k, v in expected.items()) / len(expected)
    if key["pairs"]:
        pairs = list(combinations(expected, 2))
        return sum(a in actual and b in actual and actual.index(a) < actual.index(b)
                   for a, b in pairs) / len(pairs)
    return int(actual == expected)


def display(value):
    return json.dumps(value, ensure_ascii=False) if value is not None else "?"
