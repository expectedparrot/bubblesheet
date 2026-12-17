"""Offline experiment. Only request review, never infer or replace an answer."""

import argparse
from functools import lru_cache
import json
import multiprocessing as mp
from pathlib import Path
import hashlib
import cv2 as cv
import numpy as np

cv.setNumThreads(1)


@lru_cache(None)
def reference(size):
    from forms import form, CODE
    from app.helpers.human_surveys.paper_scanner import align

    base, layout, _, _ = form(size)
    template, _ = align(base, layout, CODE)
    # Leave a tolerance for resampling, font edges and slight misregistration.
    mask = cv.dilate((template < 190).astype(np.uint8), np.ones((9, 9), np.uint8))
    return layout, mask


def inspect(aligned, layout, mask):
    # A clean blank still has a printed outline. Sample contrast around it.
    weakest = 255
    extra = 0
    for field in layout["fields"]:
        for x, y in field["bubbles"]:
            x, y = round(3 * x), round(3 * y)
            patch = aligned[y - 23 : y + 24, x - 23 : x + 24]
            white, dark = np.percentile(patch, [80, 6])
            weakest = min(weakest, float(white - dark))
            if field["kind"] == "checkbox":
                # Examine the first part of the text to the right of a checkbox.
                # Exclude ink already in the blank PDF, including adjacent rows.
                zone = np.s_[y - 27 : y + 28, x + 35 : x + 133]
                area = aligned[zone]
                threshold = cv.GaussianBlur(area, (31, 31), 0)
                delta = cv.subtract(threshold, area)
                count = np.count_nonzero(
                    (delta > np.maximum(9, threshold * 0.08)) & (mask[zone] == 0)
                )
                extra = max(extra, int(count))
    return weakest, extra


def check(item):
    from forms import CODE
    from app.helpers.human_surveys.paper_scanner import images, align

    out, r = item
    data = (out / "images" / f'{r["id"]:05d}.jpg').read_bytes()
    if hashlib.sha256(data).hexdigest() != r["sha256"]:
        raise ValueError(f"Image mismatch for {r['id']}")
    if r["outcome"] in ("review", "retake"):
        return None
    layout, mask = reference(r["size"])
    aligned, _ = align(next(images(data, True)), layout, CODE)
    contrast, ink = inspect(aligned, layout, mask)
    reasons = []
    if contrast < 28:
        reasons.append("outline")
    if ink >= 32:
        reasons.append("extra ink")
    return dict(id=r["id"], contrast=round(contrast, 2), extra=ink, reasons=reasons)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    with (
        (args.out / "cases.jsonl").open() as src,
        (args.out / "guard.jsonl").open("w") as f,
        mp.get_context("spawn").Pool(args.jobs) as pool,
    ):
        for p in pool.imap(
            check, ((args.out, json.loads(line)) for line in src), chunksize=10
        ):
            if p:
                print(json.dumps(p), file=f)


if __name__ == "__main__":
    main()
