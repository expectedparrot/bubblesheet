"""Paper fields for EDSL lists, dictionaries and choices with a write-in."""
import json
import math

STRUCTURED = {"list", "dict"}
OTHER = {"multiple_choice_with_other", "checkbox_with_other"}
TYPES = STRUCTURED | OTHER
WRITTEN = STRUCTURED | {"free_text", "diagram"}
CAPTURE = WRITTEN | OTHER


def captures(q):
    return q["type"] in CAPTURE or "work_lines" in q


def setup(src, count):
    if src["question_type"] == "list":
        minimum = src.get("min_list_items") or 0
        maximum = src.get("max_list_items")
        count = count if count is not None else maximum if maximum is not None else max(5, minimum)
        if (type(count) is not int or count < 1 or type(minimum) is not int or not 0 <= minimum <= count
                or (maximum is not None and (type(maximum) is not int or count > maximum))):
            raise ValueError("line count must be positive and within the list bounds")
        return dict(fields=[str(i+1) for i in range(count)], minimum=minimum)
    keys = src.get("answer_keys")
    if (not isinstance(keys, list) or not keys or not all(isinstance(k, str) and k.strip() for k in keys)
            or len(set(keys)) != len(keys)):
        raise ValueError("supply distinct answer_keys")
    types = src.get("value_types") or ["str"]*len(keys)
    descriptions = src.get("value_descriptions") or [""]*len(keys)
    if len(types) != len(keys) or len(descriptions) != len(keys):
        raise ValueError("each answer key needs a matching type and description")
    basic = {"str", "int", "float", "bool"}
    for kind in types:
        if not isinstance(kind, str) or kind.lower() not in basic | {"list"} | {f"list[{t}]" for t in basic}:
            raise ValueError(f"unsupported field type {kind}")
    return dict(fields=keys, field_types=types, descriptions=descriptions)


def labels(q):
    if q["type"] != "dict":
        return q["fields"]
    return [f"{k} ({t})" + (f" - {d}" if d else "") for k, t, d in
            zip(q["fields"], q["field_types"], q["descriptions"])]


def convert(text, kind):
    kind = kind.strip().lower()
    if kind == "str":
        return text
    if kind == "int":
        return int(text)
    if kind == "float":
        value = float(text)
        if math.isfinite(value):
            return value
    if kind == "bool" and text.lower() in ("true", "false", "yes", "no"):
        return text.lower() in ("true", "yes")
    if kind == "list" or kind.startswith("list["):
        values = json.loads(text) if text.startswith("[") else text.split(",")
        if isinstance(values, list):
            return [convert(str(v).strip(), kind[5:-1] or "str") for v in values]
    raise ValueError("invalid field")


def assemble(q, texts):
    values = [text.strip() for text in texts]
    issues = []
    if any("[illegible]" in v.lower() for v in values):
        issues.append("illegible handwriting")
    if q["type"] == "list":
        items = [v for v in values if v]
        if len(items) < q["minimum"]:
            issues.append("too few list items")
        return items, issues
    result = {}
    for k, kind, text in zip(q["fields"], q["field_types"], values):
        try:
            if not text:
                raise ValueError
            result[k] = convert(text, kind)
        except (ValueError, OverflowError):
            result[k] = None
            issues.append(f"{k} needs {kind}")
    return result, issues


def instructor_text(q, text):
    """Map a local JSON transcript to one string per printed field."""
    obj = json.loads(text)
    if q["type"] == "list":
        if not isinstance(obj, list) or len(obj) > len(q["fields"]):
            raise ValueError("supply a JSON array that fits the printed list")
        values = obj + [""]*(len(q["fields"]) - len(obj))
    else:
        if not isinstance(obj, dict) or set(obj) != set(q["fields"]):
            raise ValueError("supply a JSON object with every printed key")
        values = [obj[k] for k in q["fields"]]
    return [v if isinstance(v, str) else json.dumps(v) if v is not None else "" for v in values]


def with_other(q, picked, text, has_ink):
    """Other is pinned last. Preserve the original EDSL option prefix."""
    if picked is None:
        return None, None
    other = q["fields"][0]
    marked = len(q["options"]) - 1 in picked
    value = (text or "").strip()
    issue = None
    if marked and not value:
        issue = "write-in needs transcription" if text is None and has_ink else "missing write-in"
    elif marked and "[illegible]" in value.lower():
        issue = "illegible write-in"
    elif not marked and (value or (text is None and has_ink)):
        issue = "write-in without Other selected"
    choices = [q["options"][i] for i in picked if q["options"][i] != other]
    if marked and value:
        choices.append(f"{other}: {value}")
    return (choices if q["multi"] else next(iter(choices), None)), issue
