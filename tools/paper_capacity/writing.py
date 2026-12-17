"""Test optional write-ins on independently rasterized printed forms.

All words, line fragments and checks on writing lines require review. The light
test is deliberately very low contrast. A paper shadow or blank needs none.
"""

import argparse
from collections import Counter
from functools import lru_cache
import json
import multiprocessing as mp
from pathlib import Path
import random

import cv2 as cv
import numpy as np
import pymupdf as pdf
import forms
from edsl import QuestionYesNo, QuestionFreeText, Survey
from app.helpers.human_surveys.paper_scanner import read_batch
from inspect_pdf import page_items

STYLES = (
    "blank",
    "blank_shade",
    "blank_photo",
    "blank_copy",
    "blank_fold",
    "blank_curve",
    "pen",
    "pencil",
    "light",
    "faint",
    "short",
    "one",
    "dash",
    "low",
    "near_rule",
    "check",
)
cv.setNumThreads(1)


@lru_cache(None)
def template(size):
    survey = Survey(
        [
            QuestionYesNo(
                question_name="visit", question_text="Was this your first visit?"
            ),
            QuestionFreeText(question_name="number", question_text="How many?"),
            QuestionFreeText(question_name="tip", question_text="One suggestion?"),
        ]
    )
    schema = {
        "survey": {"paper": {"page_size": size}},
        "questions": {
            "number": {"optional": True, "paper": {"writing_lines": 1}},
            "tip": {"optional": True, "paper": {"writing_lines": 2}},
        },
    }
    doc, layout = forms.render_paper(
        survey, "A note", code=forms.CODE, phone_upload=True, humanize_schema=schema
    )
    with pdf.open(stream=doc, filetype="pdf") as pages:
        p = pages[0]
        bubbles, _ = page_items(p)
        assert len(pages) == 1 and len(bubbles) == 2
        scale = 1750 / p.rect.height
        pix = p.get_pixmap(matrix=pdf.Matrix(scale, scale), colorspace=pdf.csGRAY)
        img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width).copy()
        leads = [
            i["rect"]
            for i in p.get_drawings()
            if i["type"] == "s"
            and i["rect"].width > 0.7 * p.rect.width
            and i["rect"].height < 1
        ]
        # Identify the writing rules by stroke color and geometry, independent of metadata.
        lines = [
            i["rect"]
            for i in p.get_drawings()
            if i["type"] == "s"
            and i["rect"].width > 0.7 * p.rect.width
            and i["rect"].height < 1
            and abs(i["color"][0] - 0.68) < 0.06
            and abs(i["color"][1] - 0.73) < 0.07
        ]
        if len(lines) != 3:
            raise ValueError(
                (
                    size,
                    [
                        (
                            tuple(round(x, 2) for x in i["color"]),
                            i["width"],
                            round(i["rect"].x0),
                            round(i["rect"].y0),
                        )
                        for i in p.get_drawings()
                        if i["rect"] in leads
                    ],
                )
            )
        assert layout["fields"][0]["options"] == ["No", "Yes"]
        x, y, r = bubbles[1]
        cv.circle(
            img,
            (round(x * scale), round(y * scale)),
            round(r * scale * 0.78),
            22,
            -1,
            cv.LINE_AA,
        )
        return (
            img,
            layout,
            [
                (round(q.x0 * scale), round(q.y0 * scale), round(q.x1 * scale))
                for q in lines
            ],
            r * scale / 6,
        )


def sample(args):
    size, style, i, seed, out = args
    idx = forms.SIZES.index(size)
    rng = random.Random(seed + idx * 1000 + i)
    raw, layout, lines, pt = template(size)
    img = raw.copy()
    h, w = img.shape
    j = i % 3
    a, b, c = lines[j]
    x = rng.randint(a + round(10 * pt), c - round(80 * pt))
    y = b - round(2.3 * pt)
    value = {
        "pen": 28,
        "pencil": 160,
        "light": 210,
        "faint": 234,
        "dash": 80,
        "check": 95,
        "one": 68,
        "short": 180,
        "low": 130,
        "near_rule": 30,
    }.get(style, 0)
    if style in ("dash", "near_rule"):
        y = b if style == "near_rule" else y - round(3 * pt)
        cv.line(
            img,
            (x, y),
            (x + round(9 * pt), y),
            value,
            max(1, round(0.6 * pt)),
            cv.LINE_AA,
        )
    elif style == "check":
        pts = np.int32(
            [
                (x, y - round(3 * pt)),
                (x + round(3 * pt), y),
                (x + round(10 * pt), y - round(8 * pt)),
            ]
        )
        cv.polylines(img, [pts], False, value, max(1, round(0.45 * pt)), cv.LINE_AA)
    elif not style.startswith("blank"):
        word = "1" if style in ("short", "one") else "12" if j == 0 else "More time"
        if style == "low":
            y += round(4 * pt)
        cv.putText(
            img,
            word,
            (x, y),
            cv.FONT_HERSHEY_SIMPLEX,
            pt * rng.uniform(0.29, 0.42),
            value,
            max(1, round(pt * rng.uniform(0.36, 0.65))),
            cv.LINE_AA,
        )
    variant = (
        style
        if style.startswith("blank")
        else ("blank", "blank_shade", "blank_photo", "blank_copy")[i % 4]
    )
    if variant == "blank_shade":
        img = (img * (0.53 + 0.41 * np.arange(w) / w)).astype(np.uint8)
    elif variant == "blank_fold":
        mid = rng.randint(w // 3, 2 * w // 3)
        img = (
            img * (1 - 0.21 * np.exp(-(((np.arange(w) - mid) / (2 * pt)) ** 2)))
        ).astype(np.uint8)
    elif variant == "blank_curve":
        img = cv.remap(img, *curve(h, w), cv.INTER_LINEAR, borderValue=255)
    elif variant == "blank_copy":
        img = cv.resize(
            img, (round(w * 0.56), round(h * 0.56)), interpolation=cv.INTER_AREA
        )
        img = cv.GaussianBlur(img, (3, 3), 0.5)
    elif variant in ("blank_photo", "blank_grain", "blank_dark", "blank_paper"):
        exposure, noise_level = {
            "blank_photo": (0.88, 6),
            "blank_grain": (0.86, 12),
            "blank_dark": (0.58, 9),
            "blank_paper": (0.94, 2),
        }[variant]
        noise = np.random.default_rng(seed + i + idx * 1000).normal(
            0, noise_level, img.shape
        )
        if variant == "blank_paper":
            fine = np.random.default_rng(seed + i).normal(0, 4, (h // 4, w // 4))
            noise += cv.resize(fine, (w, h))
        img = np.clip(img * exposure + noise, 0, 255).astype(np.uint8)
    jpg = cv.imencode(
        ".jpg", np.rot90(img, i % 4), [cv.IMWRITE_JPEG_QUALITY, rng.randint(60, 95)]
    )[1].tobytes()
    read = read_batch(jpg, layout, forms.CODE, True)[0]
    expected = None if style.startswith("blank") else ("number" if j == 0 else "tip")
    issues = read.get("issues", {})
    if read.get("status") == "rejected":
        state = "retake"
    elif expected is not None and expected not in issues:
        state = "miss"
    elif set(issues) - {expected}:
        state = "extra"
    elif read["answers"]["visit"] != "Yes":
        state = "wrong"
    else:
        state = "correct"
    if i == 0 or (i < 4 and state in ("extra", "miss")):
        (out / f"{size}-{style}-{i}.jpg").write_bytes(jpg)
    return dict(
        size=size,
        style=style,
        variant=variant,
        i=i,
        expected=expected,
        issues=issues,
        outcome=state,
    )


@lru_cache(3)
def curve(h, w):
    y, x = np.indices((h, w), np.float32)
    return x, y + np.sin(np.pi * x / w) * 5


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--n", type=int, default=16)
    p.add_argument("--seed", type=int, default=92873)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--noise", action="store_true")
    a = p.parse_args()
    if a.noise:
        STYLES = ("blank_photo", "blank_dark", "blank_grain", "blank_paper")
    a.out.mkdir(parents=True, exist_ok=True)
    with mp.get_context("spawn").Pool(a.jobs) as pool, (a.out / "scores.jsonl").open(
        "w"
    ) as f:
        for st in STYLES:
            rows = pool.map(
                sample,
                [(s, st, i, a.seed, a.out) for s in forms.SIZES for i in range(a.n)],
                chunksize=4,
            )
            print(st, Counter(r["outcome"] for r in rows), flush=True)
            for r in rows:
                print(json.dumps(r), file=f)
            f.flush()
