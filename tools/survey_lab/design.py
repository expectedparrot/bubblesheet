"""Seeded EDSL instruments and answer keys. No renderer or navigator calls here."""

import random
from edsl import (
    Survey,
    QuestionCheckBox,
    QuestionLinearScale,
    QuestionYesNo,
    QuestionMultipleChoice,
    QuestionLikertFive,
)

SEED = 121612
SIZES = ("4x6", "5x7", "half-letter", "a5", "letter", "a4")
TOPICS = [
    "data privacy",
    "creative work",
    "local transport",
    "climate risk",
    "housing supply",
    "credit access",
    "labor markets",
    "teaching",
    "arts funding",
    "energy prices",
    "food security",
    "public health",
]
LABELS = [
    "Survey",
    "Interview",
    "Archive",
    "Experiment",
    "Case study",
    "Fieldwork",
    "Diary",
    "Workshop",
    "Panel",
    "Follow-up",
    "Census",
    "Observation",
]
CONTEXT = " Consider evidence from everyone who participated, including people who took part remotely."
LONG = " with a separate discussion of costs, time commitments and data quality"
KINDS = {
    "binary": QuestionYesNo,
    "pick": QuestionMultipleChoice,
    "check": QuestionCheckBox,
    "scale": QuestionLinearScale,
    "agree": QuestionLikertFive,
}


def design(i, seed=SEED):
    rng = random.Random(seed * 10000 + i)
    boundary = i >= 360
    card = i < 120 or 360 <= i < 380
    size = SIZES[i % 4 if card else 4 + i % 2]
    seq = i // (4 if card else 2)
    n = 3 + seq % 2 if card else [3, 5, 7, 10, 14, 18, 8, 11][seq % 8]
    if boundary:
        n = 3
    route = ("skip", "jump", "stop", "linear")[(seq + i % (4 if card else 2)) % 4]
    mode = ("proctor", "either", "self_upload")[(i + seq // 3) % 3]
    kinds = ["binary"]
    questions = [
        QuestionYesNo(question_name="q0", question_text="Did you attend the seminar?")
    ]
    for j in range(1, n):
        kind = rng.choice(["check", "pick", "scale", "agree", "binary"])
        if card:
            kind = (
                "scale"
                if j == 1
                else (
                    "binary"
                    if j > 2
                    else ["pick", "check", "scale", "binary", "agree"][seq % 5]
                )
            )
        if boundary and j == 1:
            kind = "pick"
        topic = rng.choice(TOPICS)
        prompt = {
            "binary": "Should we repeat this session?",
            "scale": "Was it clear?",
            "pick": "Which method would you try?",
            "agree": "The examples were useful.",
            "check": "Which methods helped?",
        }[kind]
        if not card:
            prompt = f"Thinking of {topic}, " + prompt[0].lower() + prompt[1:]
            prompt += CONTEXT * rng.choice([0, 0, 1, 2, 3])
            if j == 2 and seq % 11 == 0:
                prompt += " Appendix_" + "x" * 154
        elif j == 1 and seq % 6 == 3:
            prompt = (
                "How clearly did the speaker explain the main finding about "
                + topic
                + "?"
            )
        if boundary and j == 1:
            prompt = (
                "Which method?"
                if card
                else "Read the following material." + CONTEXT * 28
            )
        kwargs = {}
        if kind in ("check", "pick"):
            count = rng.randint(2, 4) if card else rng.randint(2, 11)
            options = rng.sample(LABELS, count)
            if not card:
                options = [
                    v + (LONG if len(options) <= 7 and rng.random() < 0.38 else "")
                    for v in options
                ]
            if boundary and j == 1 and card:
                options[0] = "VeryLongLabel" * 12
            kwargs["question_options"] = options
        if kind == "scale":
            count = rng.choice([3, 4, 5] if card else [3, 5, 7, 10])
            kwargs.update(
                question_options=list(range(1, count + 1)),
                option_labels={1: "Low", count: "High"},
            )
        questions.append(
            KINDS[kind](question_name=f"q{j}", question_text=prompt, **kwargs)
        )
        kinds.append(kind)
    survey = Survey(questions)
    jump = rng.randrange(2, n)
    expr = "{{ q0.answer }} == 'No'"
    if route == "jump":
        survey.add_rule("q0", expr, f"q{jump}")
    if route == "stop":
        survey.add_stop_rule("q0", expr)
    if route == "skip":
        survey.add_skip_rule("q1", expr)
    skipped = {"jump": range(1, jump), "skip": [1], "stop": range(1, n), "linear": []}[
        route
    ]
    # Determine which questions should appear without calling EDSL's rule engine.
    optional = [q.question_name for q in questions[1:] if rng.random() < 0.35]
    schema = {"questions": {name: {"optional": True} for name in optional}}
    keys = []
    conflict = bool(skipped) and i % 5 == 0
    for packet in range(1, 4 if conflict else 3):
        values = {}
        seen = {}
        for j, q in enumerate(questions):
            name = q.question_name
            seen[name] = packet == 1 or j not in skipped
            opts = list(q.question_options)
            if j == 0:
                val = "Yes" if packet == 1 else "No"
            elif not seen[name]:
                val = None
            elif name in optional and rng.random() < 0.45:
                val = [] if kinds[j] == "check" else ""
            elif kinds[j] == "check":
                val = [v for v in opts if rng.random() < 0.45] or [opts[-1]]
            else:
                val = rng.choice(opts)
            values[name] = val
        marks = values.copy()
        if packet == 3:
            v = questions[1].question_options[0]
            marks["q1"] = [v] if kinds[1] == "check" else v
        keys.append(
            dict(answers=values, presented=seen, marks=marks, conflict=packet == 3)
        )
    hint = {
        "skip": "go to question 3",
        "jump": f"go to question {jump+1}",
        "stop": "stop here and return the form",
        "linear": "",
    }[route]
    spec = dict(
        id=i,
        seed=seed,
        size=size,
        mode=mode,
        route=route,
        boundary=boundary,
        n=n,
        hint=hint,
        kinds=kinds,
        optional=optional,
        keys=keys,
        questions=[
            {
                "name": q.question_name,
                "text": q.question_text,
                "options": list(q.question_options),
            }
            for q in questions
        ],
    )
    return survey, schema, spec
