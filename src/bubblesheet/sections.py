"""Resolve EDSL instruction scope and sample complete sets of related parts."""
from itertools import groupby

from .envelope import BubbleError, EXIT_VALIDATION


def invalid(message):
    raise BubbleError("VALIDATION_ERROR", message, exit_code=EXIT_VALIDATION)


def resolve(entries):
    """Follow EDSL's cumulative ChangeInstruction rules. Explicit keep wins over drop."""
    active, keep, drop = {}, set(), set()
    questions, scopes = [], {}
    for entry in entries:
        kind = entry.get("edsl_class_name")
        if kind == "Instruction":
            name, text = entry.get("name"), entry.get("text")
            if not name or name in active or not isinstance(text, str) or not text.strip():
                invalid(f"invalid or duplicate Instruction {name}")
            active[name] = text
        elif kind == "ChangeInstruction":
            for key, target in (("keep", keep), ("drop", drop)):
                names = entry.get(key) or []
                if not isinstance(names, list) or set(names) - active.keys():
                    invalid(f"unknown instruction in {key}: {names}")
                target.update(names)
        else:
            if not entry.get("question_name"):
                invalid(f"expected a named EDSL question or Instruction, received {kind}")
            questions.append(entry)
            scopes[entry["question_name"]] = {k: v for k, v in active.items() if k in keep or k not in drop}
    return questions, scopes


def attach(pool, scopes):
    """Every uninterrupted run of the same instructions is one multipart item."""
    for _, group in groupby(pool, key=lambda q: scopes[q["name"]]):
        parts = list(group)
        context = scopes[parts[0]["name"]]
        if not context:
            continue
        for i, q in enumerate(parts, 1):
            q.update(section=parts[0]["name"], instructions=context, part_number=i, part_count=len(parts))


def groups(pool):
    return [list(indexes) for _, indexes in groupby(range(len(pool)), key=lambda i: pool[i].get("section", pool[i]["name"]))]


def sample(pool, students, config, rng_for):
    """Count subsets by question count, then unrank distinct draws without splitting a section."""
    units = groups(pool)
    k = config["sample"] or len(pool)
    if k == len(pool):
        forms = {}
        for student in students:
            sid = student["id"]
            selected = units.copy()
            if config["shuffle_questions"]:
                rng_for(sid, "questions").shuffle(selected)
            forms[sid] = [i for unit in selected for i in unit]
        return forms
    counts = [[0]*(k+1) for _ in range(len(units)+1)]
    counts[-1][0] = 1
    for i in reversed(range(len(units))):
        size = len(units[i])
        for n in range(k+1):
            counts[i][n] = counts[i+1][n] + (counts[i+1][n-size] if n >= size else 0)
    total = counts[0][k]
    if config["sample"] is not None and total < len(students):
        invalid(f"only {total} distinct sets of {k} questions keep Instruction parts together. Change --sample.")
    forms, taken = {}, []
    for sid in sorted(s["id"] for s in students):
        selected = units.copy()
        if k < len(pool):
            # Draw among the remaining indexes, including when the count exceeds sys.maxsize.
            index = rng_for(sid, "sample").randrange(total-len(taken))
            for old in sorted(taken):
                if old <= index:
                    index += 1
            taken.append(index)
            remaining, selected = k, []
            for i, unit in enumerate(units):
                skip = counts[i+1][remaining]
                if index >= skip:
                    selected.append(unit)
                    remaining -= len(unit)
                    index -= skip
        if config["shuffle_questions"]:
            rng_for(sid, "questions").shuffle(selected)
        forms[sid] = [i for unit in selected for i in unit]
    return forms
