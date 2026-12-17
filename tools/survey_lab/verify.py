"""Verify saved outcomes without Coopr, a database or image dependencies."""

from collections import Counter
from pathlib import Path
import csv, json, sys


def load_rows(p):
    return list(map(json.loads, p.read_text().splitlines()))


def verify(out):
    primary = [
        json.loads(f.read_text()) for f in sorted((out / "cases").glob("*/case.json"))
    ]
    retry = [
        json.loads(f.read_text()) for f in sorted((out / "retry").glob("*/case.json"))
    ]
    assert [r["id"] for r in primary] == list(range(400))
    assert all(
        r["status"] == "blocked"
        and ("must fit" in r["reason"] or "Shorten" in r["reason"])
        for r in primary[360:]
    )
    assert [r["id"] for r in retry] == [
        r["id"] for r in primary[:360] if r["status"] == "blocked"
    ]
    for r in retry:
        old = primary[r["id"]]
        assert r["size"] == "letter" and old["size"] == r["original_size"]
        for k in ("questions", "optional", "mode", "route", "hint"):
            assert old[k] == r[k]
        for key, prev in zip(r["keys"], old["keys"], strict=True):
            assert all(key[k] == v for k, v in prev.items())
    success = [r for r in primary if r["status"] == "complete"] + retry
    assert len(success) == 360
    counts = Counter()
    for d in success:
        assert d["status"] == "complete" and not d["audit"] and not d["packet_faults"]
        assert d["events_match"]
        total = d["pages"] * len(d["keys"])
        assert sorted(d["order"]) == list(range(total))
        assert d["order"] != sorted(d["order"])
        assert d["page_states"].count("received") == total - len(d["keys"])
        assert set(d["question_pages"]) == set(d["keys"][0]["answers"])
        assert d["bubbles"] == sum(len(q["options"]) for q in d["questions"]) * len(
            d["keys"]
        )
        assert d["compiled"] == 2 + sum("web" in k for k in d["keys"])
        counts.update(
            surveys=1, images=total, circles=d["bubbles"], multi=int(d["pages"] > 1)
        )
        for k in d["keys"]:
            if k["conflict"]:
                assert (
                    k["state"] == "review" and "q1" in k["issues"] and "actual" not in k
                )
                counts["conflicts"] += 1
            else:
                assert k["state"] == "accepted" and k["match"]
                counts.update(paper=1, questions=d["n"])
                for label, channel in [("actual", "paper"), ("web", "browser")]:
                    if label == "web":
                        if "web" not in k:
                            continue
                        assert k["web_match"]
                        counts["web"] += 1
                    actual = k[label]
                    assert actual["interface"] == channel
                    for key in ("answers", "presented"):
                        assert json.dumps(actual[key], sort_keys=True) == json.dumps(
                            k[key], sort_keys=True
                        )
    print("Survey checks", dict(counts))
    for name in ("transfer", "challenge"):
        records = load_rows(out / name / "checks.jsonl")
        assert (
            len(records) == 1008
            and len({(r["id"], r["style"]) for r in records}) == 1008
        )
        for r in records:
            if r["baseline"] in ("wrong", "exact"):
                assert (r["read"] == r["asked"] and r["style"] != "write_in") == (
                    r["baseline"] == "exact"
                )
            assert r["updated"] == ("review" if r["new_reasons"] else r["baseline"])
            assert r["proposal"] == ("review" if r["guard"] else r["baseline"])
            assert r["updated"] != "wrong"
        print(
            name,
            [
                dict(Counter(r[key] for r in records))
                for key in ("baseline", "proposal", "updated")
            ],
        )
    for filename in ["primary", "secondary"]:
        p = out / (filename + ".jsonl")
        if p.exists():
            a = load_rows(p)
            print(
                filename,
                Counter((r["outcome"], r["review"]) for r in a),
                Counter(r["review"] for r in a if r["group"] == "ordinary"),
            )
    return primary, retry, counts


def export(path, primary, retry):
    with (path / "surveys.csv").open("w", newline="") as f:
        keys = [
            "id",
            "size",
            "mode",
            "route",
            "n",
            "pages",
            "bubbles",
            "status",
            "reason",
            "compiled",
        ]
        w = csv.writer(f)
        w.writerow(["pass", *keys, "accepted", "review", "browser"])
        for label, rows in (("first", primary), ("retry", retry)):
            for r in rows:
                states = Counter(k.get("state") for k in r["keys"])
                w.writerow(
                    [
                        label,
                        *[r.get(k, "") for k in keys],
                        states["accepted"],
                        states["review"],
                        sum("web" in k for k in r["keys"]),
                    ]
                )


if __name__ == "__main__":
    path = Path(sys.argv[1])
    first, again, _ = verify(path)
    export(path, first, again)
