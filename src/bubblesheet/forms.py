"""Student-specific question selection and printed-to-original option maps."""
import json
import math
import random
import secrets
import string

from . import fields, grids, sections, series
from .envelope import BubbleError, EXIT_VALIDATION


def settings(previous, shuffle_questions, shuffle_options, sample, seed, reset):
    """Reuse the last design for a reprint, including an automatically chosen seed."""
    if reset:
        if shuffle_questions or shuffle_options or sample is not None or seed is not None:
            raise BubbleError("VALIDATION_ERROR", "--no-randomization cannot be combined with randomization flags",
                              exit_code=EXIT_VALIDATION)
        return None
    if not (shuffle_questions or shuffle_options or sample is not None):
        if previous:
            return dict(previous, seed=previous["seed"] if seed is None else seed)
        if seed is not None:
            raise BubbleError("VALIDATION_ERROR", "--seed needs a shuffle or sampling option", exit_code=EXIT_VALIDATION)
        return None
    return {"shuffle_questions": shuffle_questions, "shuffle_options": shuffle_options, "sample": sample,
            "seed": seed if seed is not None else previous["seed"] if previous else secrets.randbits(52)}


def assign(pool, students, config):
    """Assign unique subsets without enumerating the pool's possible combinations."""
    n = len(pool)
    k = config["sample"] if config["sample"] is not None else n
    if not 1 <= k <= n:
        raise BubbleError("VALIDATION_ERROR", f"--sample must be between 1 and {n}", exit_code=EXIT_VALIDATION)
    if config["sample"] is not None and math.comb(n, k) < len(students):
        raise BubbleError("VALIDATION_ERROR", f"only {math.comb(n, k)} distinct sets of {k} from {n} questions "
                          f"for {len(students)} students", suggestion="Change --sample or enlarge the pool.",
                          exit_code=EXIT_VALIDATION)
    def rng_for(sid, *scope):
        return random.Random(json.dumps([config["seed"], sid, *scope]))

    grouped = sections.sample(pool, students, config, rng_for) if any("section" in q for q in pool) else None
    used, forms = set(), {}
    for sid in sorted(s["id"] for s in students):
        # Separate streams keep sampling independent of both shuffles and roster order.
        selected = grouped[sid] if grouped else list(range(n))
        if not grouped and k < n:
            sampler = rng_for(sid, "sample")
            while True:
                selected = sorted(sampler.sample(range(n), k))
                if tuple(selected) not in used:
                    used.add(tuple(selected))
                    break
        if not grouped and config["shuffle_questions"]:
            rng_for(sid, "questions").shuffle(selected)
        forms[sid] = []
        for index in selected:
            q = pool[index]
            order = list(range(len(q["options"])))
            if config["shuffle_options"] and q["type"] != "numerical" and q["type"] not in grids.FIXED:
                pinned = q["type"] in fields.OTHER
                if pinned:
                    order.pop()
                rng_for(sid, "options", q["name"]).shuffle(order)
                if pinned:
                    order.append(len(order))
            forms[sid].append({"question_name": q["name"], "option_order": order})
    return forms


def printed_questions(layout, sid):
    """Return the numbered questions seen by this student, with physical bubble positions."""
    if "peer_feedback" in layout:
        return [dict(q, text=peer["label"], peer_id=peer["id"])
                for q, peer in zip(layout["questions"], layout["peer_feedback"][sid])]
    if "forms" not in layout:
        return layout["questions"]
    pool = {q["name"]: q for q in layout["questions"]}
    printed = []
    for slot, entry in zip(layout["slots"], layout["forms"][sid]):
        q = pool[entry["question_name"]]
        order = entry["option_order"]
        shuffle = (layout["randomization"]["shuffle_options"] and q["type"] != "numerical"
                   and (q["type"] not in grids.FIXED or layout.get("version", 0) < 7))
        labels = list(string.ascii_uppercase[:len(order)]) if shuffle else q["labels"]
        # Inline coordinates depend on the assigned question and its choice order.
        position = entry.get("slot", slot).copy()
        position["bubbles"] = entry["bubbles"] if "bubbles" in entry else slot["bubbles"][:len(order)]
        if "boxes" in entry:
            position["boxes"] = entry["boxes"]
        printed.append(dict(q, **position,
                            labels=labels, options=[q["options"][i] for i in order], option_order=order))
    return printed


def on_page(questions, page):
    """Expand a written response only on pages that contain part of it."""
    for q in questions:
        if q["type"] == "free_text":
            for i, region in enumerate(q["regions"]):
                if region["page"] == page:
                    yield dict(q, **region, part=i + 1)
        elif q["page"] == page:
            yield q
        for i, region in enumerate(q.get("work_regions", [])):
            if region["page"] == page:
                yield dict(name=q["name"], number=q["number"], type="free_text", work=True,
                           bubbles=[], regions=q["work_regions"], part=i+1, **region)


def page_count(layout, sid):
    return layout.get("student_pages", {}).get(sid, layout["n_pages"])


def original_indexes(q, marked):
    """Convert printed marks to original survey indexes, preserving uncertain answers."""
    if marked is None or "option_order" not in q or q["type"] in series.TYPES | {"numerical", "digits", "plot"}:
        return marked
    if q["type"] == "matrix":
        return marked
    if q["type"] == "rank":
        n = q["columns"]
        return sorted(q["option_order"][j // n] * n + j % n for j in marked)
    return sorted(q["option_order"][i] for i in marked)
