"""Re-evaluate a previous Paper Lab run on saved, SHA-checked accepted JPEGs."""

import argparse
from functools import lru_cache
import hashlib
import json
import multiprocessing
from pathlib import Path

import cv2 as cv
import pymupdf as pdf
from guard import reference
import forms
from label_check import evidence, label_zones
from inspect_pdf import page_items
from app.helpers.human_surveys.paper_scanner import images, align

cv.setNumThreads(1)


@lru_cache(None)
def printed(size):
    layout, mask = reference(size)
    _, _, survey, schema = forms.form(size)
    raw, layout2 = forms.render_paper(
        survey,
        "Talk feedback",
        code=forms.CODE,
        phone_upload=True,
        humanize_schema={
            "survey": {"paper": {"page_size": size}},
            "questions": {"topics": {"optional": True}, "rating": {"optional": True}},
        },
    )
    assert layout2["fields"] == layout["fields"]
    with pdf.open(stream=raw, filetype="pdf") as doc:
        page = doc[0]
        _, runs = page_items(page)
        zones = label_zones(layout, runs, page.rect.width, page.rect.height)
    return layout, mask, zones


def test(task):
    src, row, low = task
    layout, mask, zones = printed(row["size"])
    data = (src / "images" / f'{row["id"]:05d}.jpg').read_bytes()
    if hashlib.sha256(data).hexdigest() != row["sha256"]:
        raise ValueError("Image changed")
    aligned, _ = align(next(images(data, True)), layout, forms.CODE)
    sectors, extra = evidence(aligned, layout, mask, zones)
    return dict(
        id=row["id"],
        group=row["group"],
        style=row["style"],
        outcome=row["outcome"],
        extra=extra,
        sectors=sectors,
        review=low or sectors < 23 or extra >= 32,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    a = parser.parse_args()
    with multiprocessing.get_context("spawn").Pool(a.jobs) as pool:
        for name, src in [("primary", a.source), ("secondary", a.source / "holdout")]:
            previous = {
                r["id"]: "outline" in r["reasons"]
                for r in map(json.loads, (src / "guard.jsonl").read_text().splitlines())
            }
            with (
                (src / "cases.jsonl").open() as f,
                (a.out / (name + ".jsonl")).open("w") as target,
            ):
                tasks = (
                    (src, r, previous[r["id"]])
                    for r in map(json.loads, f)
                    if r["id"] in previous
                )
                for r in pool.imap(test, tasks, chunksize=8):
                    print(json.dumps(r), file=target)
