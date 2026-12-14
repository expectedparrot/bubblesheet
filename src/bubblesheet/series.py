"""Multiple linked rulers. Internal values use printed units, including percent."""
from .rulers import continuous, label, number, read_x, reported, settings, ticks

TYPES = {"budget", "distribution", "demand"}


def setup(src, config):
    kind = src["question_type"]
    allowed = {"ruler_step", "ruler_mode", "ruler_ticks", "ruler_decimals"}
    if kind == "demand":
        allowed.add("max_value")
    if not isinstance(config, dict) or set(config) - allowed:
        raise ValueError("invalid series ruler settings")
    rule = dict(src, **config)
    if kind == "distribution":
        from edsl import QuestionDistribution
        keys = ("question_options", "bins", "min_value", "max_value", "bucket_size")
        try:
            dist = QuestionDistribution("outcome", "Allocate probabilities", **{k: src[k] for k in keys if k in src})
        except Exception as exc:
            raise ValueError(f"invalid distribution categories or bins: {exc}") from exc
        names = list(dist.answer_keys)
        maximum = 100
    elif kind == "budget":
        names = src.get("question_options")
        maximum = src.get("budget_sum")
    else:
        prices = src.get("prices")
        if not isinstance(prices, list) or any(number(v) != number(v).quantize(number(".01")) for v in prices):
            raise ValueError("supply prices in whole cents")
        names = [f"${number(v):.2f}" for v in prices]
        maximum = rule.get("max_value", 20)
    if (not isinstance(names, list) or not names or not all(isinstance(k, str) and k.strip() for k in names)
            or len(set(names)) != len(names)):
        raise ValueError("supply distinct categories or prices")
    rule.update(min_value=0, max_value=maximum)
    rule.setdefault("ruler_mode", "snap")
    if rule["ruler_mode"] == "continuous":
        rule.setdefault("ruler_decimals", 0)
    values, labels, step = ticks(rule)
    scale = dict(type="numerical", options=values, labels=labels, ruler_step=step, **settings(rule))
    return dict(series=names, scale=scale)


def hint(q):
    scale = q["scale"]
    instruction = {"distribution": "Allocate 100% across outcomes.",
                   "budget": f"Allocate {scale['labels'][-1]} in total.",
                   "demand": "Give the quantity at each price."}[q["type"]]
    mode = "anywhere on each line" if continuous(scale) else f"on each ruler at a tick (step {scale['ruler_step']})"
    return f"{instruction} Mark one X {mode}, including zeros."


def ruler(q, i):
    n = len(q["scale"]["options"])
    return dict(q["scale"], bubbles=q["bubbles"][i*n:(i+1)*n])


def validate(q, values):
    scale = q["scale"]
    if len(values) != len(q["series"]):
        raise ValueError("one value required per ruler")
    maximum = number(scale["options"][-1])
    decimals = [number(v) for v in values]
    for v in decimals:
        if not 0 <= v <= maximum:
            raise ValueError("value outside ruler")
        if not continuous(scale) and label(v) not in scale["labels"]:
            raise ValueError("value must match a printed tick")
        if continuous(scale) and number(reported(scale, v)) != v:
            raise ValueError("too many decimal places for ruler")
    if q["type"] != "demand" and sum(decimals) != maximum:
        raise ValueError(f"total {label(sum(decimals))}, expected {label(maximum)}")


def encode(q, answer):
    if isinstance(answer, list) and all(isinstance(v, dict) and len(v) == 1 for v in answer):
        if len(answer) != len(q["series"]):
            raise ValueError("wrong number of categories")
        answer = {k: v for pair in answer for k, v in pair.items()}
    if not isinstance(answer, dict) or set(answer) != set(q["series"]):
        raise ValueError("supply an object keyed by " + ", ".join(q["series"]))
    factor = 100 if q["type"] == "distribution" else 1
    values = [number(answer[k])*factor for k in q["series"]]
    validate(q, values)
    return [int(v) if v == int(v) else float(v) for v in values]


def decode(q, values):
    if not values or None in values:
        return None
    try:
        validate(q, values)
    except ValueError:
        return None
    if q["type"] == "distribution":
        return {k: float(number(v)/100) for k, v in zip(q["series"], values)}
    return [{k: v} for k, v in zip(q["series"], values)]


def read(dark, q, px):
    values, issues, raw = [], [], []
    for i, k in enumerate(q["series"]):
        scale = ruler(q, i)
        picked, issue, seen = read_x(dark, scale, px)
        raw.append(seen[0] if seen else None)
        if issue:
            issues.append(f"{k}: {issue}")
            values.append(None)
        else:
            values.append(reported(scale, picked[0]) if continuous(scale) else scale["options"][picked[0]])
    if not issues:
        try:
            validate(q, values)
        except ValueError as exc:
            issues.append(str(exc))
    return values, ", ".join(issues) or None, raw
