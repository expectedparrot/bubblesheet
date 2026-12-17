"""A new layout family to test the prior review proposal without changing it."""

import argparse
import json
import multiprocessing
from pathlib import Path
import random

import cv2 as cv
import numpy as np
import pymupdf as pdf
import forms
from edsl import Survey, QuestionYesNo, QuestionCheckBox, QuestionFreeText
from edsl.surveys.paper import render_paper
from app.helpers.human_surveys.paper_scanner import align, images
from inspect_pdf import page_items
from guard import inspect
from label_check import label_zones, evidence


def point(pt, s):
    return tuple(round(x * s) for x in pt)


def run(item):
    i, out, seed, challenge = item
    rng = random.Random(seed * 10000 + i)
    size = forms.SIZES[i % 6]
    card = i % 6 < 4
    length = ("short", "medium", "long", "wrapped")[i // 6 % 4]
    text = {
        "short": "Maps",
        "medium": "Public transit",
        "long": "Walking and cycling near train stations",
        "wrapped": "Public transport and walking routes around the stations, including safe crossings on the way to school and after-school activities",
    }[length]
    if card and length == "wrapped":
        length = "long"
        text = "Travel to nearby parks and shopping districts"
    if challenge:
        text = rng.choice(
            [
                "Trains",
                "Parks",
                "Access to jobs",
                "Sheltered bus stops",
                "Paths to the neighborhood library",
                "Community meetings about road design",
            ]
        )
        if not card:
            text += " with better access for everyone" * rng.randint(0, 4)
        length = "alternate"
    opts = ["Car", "Train", "Bike"]
    target = rng.randrange(3)
    opts[target] = text
    survey = Survey(
        [
            QuestionYesNo(
                question_name="attend", question_text="Did you visit the district?"
            ),
            QuestionCheckBox(
                question_name="travel",
                question_text="Travel priorities (optional)",
                question_options=opts,
            ),
            QuestionFreeText(question_name="comment", question_text="Other ideas?"),
        ]
    )
    config = {
        "survey": {"paper": {"page_size": size}},
        "questions": {
            "travel": {"optional": True},
            "comment": {"optional": True, "paper": {"writing_lines": 2}},
        },
    }
    schema = forms.HumanizeSchema.model_validate(config)
    raw, layout = render_paper(
        survey,
        "District visits",
        code=forms.CODE,
        phone_upload=True,
        humanize_schema=config,
    )
    assert layout["page_count"] == 1
    with pdf.open(stream=raw, filetype="pdf") as d:
        page = d[0]
        circles, runs = page_items(page)
        s = 2000 / page.rect.height
        assert len(circles) == 5
        # Work from glyph positions in the PDF. No field coordinates used to draw.
        x, y, r = circles[2 + target]
        text_run = next(
            z
            for z in runs
            if text.startswith(z[0]) and abs(z[2] - y) < r and 0 < z[1] - x < 3 * r
        )
        line, left, baseline, right, fontsize = text_run
        zones = label_zones(layout, runs, page.rect.width, page.rect.height)
        if challenge:
            printed = [
                z
                for z in runs
                if z[0] in text
                and abs(z[1] - left) < 1
                and z[2] >= baseline
                and z[2] <= baseline + 6 * fontsize
            ]
            line, left, baseline, right, fontsize = rng.choice(printed)
        word = line.split()[-1]
        last = next(
            rec
            for rec in page.get_text("words")
            if rec[4] == word
            and rec[1] < baseline <= rec[3]
            and abs(rec[2] - right) < 1
        )
    base = next(images(raw, False))
    ref, _ = align(base, layout, forms.CODE)
    mask = cv.dilate((ref < 190).astype(np.uint8), np.ones((9, 9), np.uint8))

    def fill(img, c):
        cv.circle(img, point(c[:2], s), round(c[2] * s * 0.79), 35, -1, cv.LINE_AA)

    fill(base, circles[1])
    trials = []
    for style in (
        "blank",
        "fill",
        "circle_line",
        "circle_word",
        "glare",
        "note",
        "write_in",
    ):
        img = base.copy()
        expect = {
            "attend": "Yes",
            "travel": [] if style in ("blank", "note", "write_in") else [text],
            "comment": None,
        }
        if style in ("fill", "glare"):
            fill(img, circles[2 + target])
        if style.startswith("circle"):
            start = left if style == "circle_line" else last[0]
            center = point(((start + right) / 2, baseline - fontsize * 0.32), s)
            axes = point(((right - start) / 2 + fontsize * 0.28, fontsize * 0.78), s)
            cv.ellipse(
                img, center, axes, 0, 0, 360, 40, max(1, round(0.9 * s)), cv.LINE_AA
            )
        if style == "glare":
            # Independent peak per experiment, off-center from the intended answer.
            u, v = point((x + r * rng.uniform(-1, 1), y + r * rng.uniform(-1, 1)), s)
            radius = round(s * r * rng.uniform(2, 6))
            x0, x1 = max(0, u - 3 * radius), min(img.shape[1], u + 3 * radius)
            y0, y1 = max(0, v - 3 * radius), min(img.shape[0], v + 3 * radius)
            yy, xx = np.ogrid[y0:y1, x0:x1]
            spot = (rng.randint(170, 255) if challenge else 255) * np.exp(
                -((xx - u) ** 2 + (yy - v) ** 2) / (2 * radius**2)
            )
            img[y0:y1, x0:x1] = cv.add(img[y0:y1, x0:x1], spot.astype(np.uint8))
        if style == "note":
            cv.putText(
                img,
                "ok",
                point((right + fontsize * 0.6, baseline), s),
                cv.FONT_HERSHEY_SCRIPT_SIMPLEX,
                s * 0.36,
                38,
                max(1, round(s * 0.62)),
                cv.LINE_AA,
            )
        if style == "write_in":
            prompt = next(z for z in runs if "Other ideas" in z[0])
            cv.putText(
                img,
                "more trees",
                point((prompt[1] + 6, prompt[2] + 18), s),
                cv.FONT_HERSHEY_SCRIPT_SIMPLEX,
                s * 0.55,
                38,
                max(1, round(s * 0.7)),
                cv.LINE_AA,
            )
        data = cv.imencode(".jpg", img, [cv.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()
        read = forms.read_batch(data, layout, forms.CODE, single=True)[0]
        reasons = []
        updated = []
        if read.get("status") == "rejected":
            state = "retake"
        else:
            _, invalid = forms.evaluate(survey, schema, read["answers"])
            if read["issues"] or invalid:
                state = "review"
            else:
                state = (
                    "exact"
                    if read["answers"] == expect and style != "write_in"
                    else "wrong"
                )
                aligned, _ = align(next(images(data, True)), layout, forms.CODE)
                contrast, extra = inspect(aligned, layout, mask)
                coverage, unprinted = evidence(aligned, layout, mask, zones)
                if coverage < 23 or contrast < 28:
                    updated.append("outline")
                if unprinted >= 32:
                    updated.append("label")
                if contrast < 28:
                    reasons.append("outline")
                if extra >= 32:
                    reasons.append("extra ink")
        trials.append(
            dict(
                id=i,
                style=style,
                size=size,
                length=length,
                label=text,
                target=target,
                line=line,
                asked=expect,
                new_reasons=updated,
                updated="review" if updated else state,
                read=read.get("answers"),
                baseline=state,
                guard=reasons,
                proposal="review" if reasons else state,
            )
        )
        if i < 24 or (state == "wrong" and not reasons):
            (out / f"{i:03d}-{style}.jpg").write_bytes(data)
    return trials


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--challenge", action="store_true")
    parser.add_argument("--count", type=int, default=144)
    parser.add_argument("--seed", type=int, default=93595)
    a = parser.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    with (
        (a.out / "checks.jsonl").open("w") as f,
        multiprocessing.get_context("spawn").Pool(a.jobs) as pool,
    ):
        for batch in pool.imap(
            run, [(i, a.out, a.seed, a.challenge) for i in range(a.count)]
        ):
            for row in batch:
                print(json.dumps(row), file=f)
