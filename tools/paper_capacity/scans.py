"""Rescore all saved scans or regenerate either independent label test suite."""

import argparse
import json
import hashlib
import multiprocessing as mp
from pathlib import Path
from collections import Counter


def register():
    import forms
    import transfer
    from app.helpers.human_surveys.paper_scanner import register_labels

    render = forms.render_paper

    def registered(*args, **kwargs):
        doc, layout = render(*args, **kwargs)
        register_labels(doc, layout)
        return doc, layout

    forms.render_paper = transfer.render_paper = registered


def rescore(item):
    import forms
    from run import classify

    source, r = item
    data = (source / "images" / f'{r["id"]:05d}.jpg').read_bytes()
    assert hashlib.sha256(data).hexdigest() == r["sha256"]
    read, issues = forms.recognize(data, r["size"])
    outcome = classify(r, read, issues)
    return dict(
        id=r["id"],
        size=r["size"],
        group=r["group"],
        style=r["style"],
        before=r["outcome"],
        after=outcome,
        issues=issues,
        read=read,
    )


def transfer_case(item):
    import transfer

    return transfer.run(item)


def run(a):
    a.out.mkdir(exist_ok=True, parents=True)
    with mp.get_context("spawn").Pool(a.jobs, initializer=register) as pool:
        for name in a.groups:
            rows = []
            with (a.out / (name + ".jsonl")).open("w") as f:
                if name in ("transfer", "challenge"):
                    hard = name == "challenge"
                    seed = 192701 if hard else 93595
                    d = a.out / name
                    d.mkdir(exist_ok=True)
                    batches = pool.imap(
                        transfer_case, [(i, d, seed, hard) for i in range(144)]
                    )
                    stream = (
                        dict(r, after=r["baseline"]) for batch in batches for r in batch
                    )
                else:
                    source = a.source if name == "main" else a.source / name
                    cases = (
                        json.loads(l)
                        for l in (source / "cases.jsonl").read_text().splitlines()
                    )
                    stream = pool.imap(
                        rescore, ((source, r) for r in cases), chunksize=8
                    )
                for r in stream:
                    rows.append(r)
                    print(json.dumps(r), file=f)
                    if len(rows) % 1000 == 0:
                        print(
                            name,
                            len(rows),
                            Counter(v["after"] for v in rows),
                            flush=True,
                        )
                        f.flush()
            print(
                name,
                len(rows),
                Counter((r.get("group", r["style"]), r["after"]) for r in rows),
                flush=True,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("groups", nargs="+")
    run(parser.parse_args())
