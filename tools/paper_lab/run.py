"""Run a reproducible trial matrix and retain hashes for exact image replay."""

import argparse
import hashlib
import json
import multiprocessing as mp
from pathlib import Path
from time import perf_counter


def classify(p, answers, issues):
    if answers is None:
        return "retake"
    if issues:
        return "review"
    if p["needs_review"]:
        return "ambiguous"
    return "exact" if answers == p["expected"] else "wrong"


def trial(args):
    from simulate import generate
    from forms import recognize

    seed, i, directory = args
    data, p = generate(seed, i)
    answers, issues = recognize(data, p["size"])
    p.update(
        read=answers,
        issues=issues,
        outcome=classify(p, answers, issues),
        sha256=hashlib.sha256(data).hexdigest(),
    )
    if directory:
        (Path(directory) / f"{i:05d}.jpg").write_bytes(data)
    return p


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20261216)
    parser.add_argument("--count", type=int, default=10000)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--save-all", action="store_true")
    parser.add_argument(
        "--ids", type=int, nargs="+", help="Replay these IDs and save JPEGs"
    )
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    directory = args.out / "images" if args.ids or args.save_all else None
    if directory:
        directory.mkdir(exist_ok=True)
    ids = args.ids or range(args.count)
    output = args.out / ("replay.jsonl" if args.ids else "cases.jsonl")
    start = perf_counter()
    from collections import Counter

    counts = Counter()
    with output.open("w") as f, mp.get_context("spawn").Pool(args.jobs) as pool:
        for j, p in enumerate(
            pool.imap(trial, ((args.seed, i, directory) for i in ids), chunksize=5), 1
        ):
            counts[p["outcome"]] += 1
            print(json.dumps(p, separators=(",", ":")), file=f)
            if j % 200 == 0 or j == len(ids):
                f.flush()
                print(j, round(perf_counter() - start, 1), dict(counts), flush=True)


if __name__ == "__main__":
    main()
