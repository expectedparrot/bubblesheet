"""Verify invariants and build the offline scan explorer and tabular results."""

import argparse
import base64
import csv
import hashlib
import io
import json
from collections import Counter, defaultdict
from pathlib import Path
from run import classify

GROUPS = ("ordinary", "writer", "capture", "combined")
OUTCOMES = ("exact", "review", "retake", "wrong", "ambiguous")


def load(out, check_images=False):
    rows = [json.loads(s) for s in (out / "cases.jsonl").read_text().splitlines()]
    guards = [json.loads(s) for s in (out / "guard.jsonl").read_text().splitlines()]
    assert rows and [r["id"] for r in rows] == list(range(len(rows)))
    assert len({r["seed"] for r in rows}) == 1
    assert len({r["sha256"] for r in rows}) == len(rows), "Repeated synthetic image"
    assert [r["id"] for r in guards] == [
        r["id"] for r in rows if r["outcome"] not in ("review", "retake")
    ]
    pairs = defaultdict(list)
    guard_map = {g["id"]: g for g in guards}
    for r in rows:
        assert classify(r, r["read"], r["issues"]) == r["outcome"]
        g = guard_map.get(r["id"], {})
        r["guard"] = g.get("reasons", [])
        r["proposed"] = "review" if r["guard"] else r["outcome"]
        if r["group"] == "capture":
            pairs[r["pair"]].append(r)
        if check_images:
            data = (out / "images" / f"{r['id']:05d}.jpg").read_bytes()
            if hashlib.sha256(data).hexdigest() != r["sha256"]:
                raise ValueError(f"Corrupt image for {r['id']}")
    for family in pairs.values():
        assert [list(r["effects"].values())[0] for r in family] == [
            i / 10 for i in range(1, len(family) + 1)
        ]
        for r in family:
            assert all(
                r[k] == family[0][k]
                for k in (
                    "size",
                    "style",
                    "expected",
                    "device",
                    "stock",
                    "ink",
                    "bias",
                    "rotation",
                )
            )
            assert list(r["effects"]) == list(family[0]["effects"])
    return rows


def summarize(rows, out):
    summary = []
    for dimension in ("group", "style", "effect", "size", "device", "stock"):

        def label(r):
            return next(iter(r["effects"])) if dimension == "effect" else r[dimension]

        relevant = [r for r in rows if dimension != "effect" or r["group"] == "capture"]
        for key in sorted(set(map(label, relevant))):
            sample = [r for r in relevant if label(r) == key]
            for mode in ("outcome", "proposed"):
                counts = Counter(r[mode] for r in sample)
                summary.append(
                    [dimension, key, mode, len(sample), *[counts[o] for o in OUTCOMES]]
                )
    with (out / "summary.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["dimension", "value", "mode", "total", *OUTCOMES])
        w.writerows(summary)
    for mode in ("outcome", "proposed"):
        print(mode, Counter(r[mode] for r in rows))
    with (out / "misses.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "id",
                "group",
                "size",
                "style",
                "effects",
                "expected",
                "read",
                "outcome",
                "proposal",
                "guard",
            ]
        )
        for r in rows:
            if r["outcome"] in ("wrong", "ambiguous"):
                w.writerow(
                    [
                        r["id"],
                        r["group"],
                        r["size"],
                        r["style"],
                        *[json.dumps(r[k]) for k in ("effects", "expected", "read")],
                        r["outcome"],
                        r["proposed"],
                        ", ".join(r["guard"]),
                    ]
                )


def pages(rows, out, portable):
    from PIL import Image

    gallery = {}
    template = Path(__file__).with_name("gallery.html").read_text()
    if portable:
        # Keep a range of sizes, writers, failure modes and matched exposures.
        ids = {
            0,
            43,
            2665,
            42,
            1007,
            3192,
            1853,
            5994,
            5,
            *range(40, 50),
            *range(2660, 2670),
        }
        for group in GROUPS:
            for o in OUTCOMES:
                ids.update(
                    [
                        r["id"]
                        for r in rows
                        if r["group"] == group and r["outcome"] == o
                    ][:3]
                )
        for pair in range(12):
            ids.update(
                [
                    r["id"]
                    for r in rows
                    if r["group"] == "capture" and r["pair"] == pair
                ][::4]
            )
        for i in sorted(ids):
            if i >= len(rows):
                continue
            with Image.open(out / "images" / f"{i:05d}.jpg") as im:
                im.thumbnail((940, 940))
                stream = io.BytesIO()
                im.save(stream, "JPEG", quality=85, optimize=True)
                gallery[i] = (
                    "data:image/jpeg;base64,"
                    + base64.b64encode(stream.getvalue()).decode()
                )
    display = [
        {k: v for k, v in r.items() if k not in ("sha256", "bias", "scale", "seed")}
        for r in rows
    ]
    payload = json.dumps(
        dict(seed=rows[0]["seed"], images=gallery, rows=display), separators=(",", ":")
    ).replace("</", "<\\/")
    (out / ("sample.html" if portable else "index.html")).write_text(
        template.replace("/*DATA*/null", payload)
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--check-images", action="store_true")
    parser.add_argument("--gallery", action="store_true")
    args = parser.parse_args()
    rows = load(args.out, args.check_images)
    summarize(rows, args.out)
    if args.gallery:
        pages(rows, args.out, False)
        pages(rows, args.out, True)
