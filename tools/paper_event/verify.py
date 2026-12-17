"""Replay the assertions on the saved event records with standard Python."""

import csv
import json
from collections import Counter
from pathlib import Path
import sys


def check(out):
    def read(name):
        return json.loads((out / (name + ".json")).read_text())

    m = read("metrics")
    roster = read("roster")
    records = read("ledger")
    timeline = read("timeline")
    faults = read("interruptions")
    assert m["stage"] == "reconciled"
    assert len(roster) == len(records) == len({r["response"] for r in records}) == 320
    assert {r["seat"] for r in records} == {
        f"{k}{i:03d}" for k in "ABCD" for i in range(1, 81)
    }
    for orig, actual in zip(roster, records, strict=True):
        assert all(actual[k] == v for k, v in orig.items())
        assert actual["result"] == orig["expected"]
        if orig["seat"][0] in "CD":
            assert actual["served"] == (
                ["s2", "followup"] if orig["partial"] else ["followup"]
            )
    assert sum(r["partial"] for r in roster) == 16
    assert sum(r["review"] for r in roster) == m["reviews_resolved"] == 8
    assert Counter(r["route"] for r in roster) == {
        "phone": 124,
        "staff": 152,
        "both": 44,
    }
    assert m["same_id"] == dict(requests=7, receipts=1, changed_file=409)
    assert m["interruption"] == dict(
        writes_before_fault=2, persisted_before_retry=0, workers=4, recovered=4
    )
    assert m["missing_second_pages"] == list(range(75, 81))
    assert (
        sum(x["status"] == 429 for x in timeline)
        == m["rate_limited"]
        == m["retried_after_window"]
        == 8
    )
    assert sum(x["status"] == "online saved" for x in timeline) == 160
    assert any(
        a["start"] < b["end"] and a["end"] > b["start"]
        for a in timeline
        if a["action"] == "stack"
        for b in timeline
        if b["action"] == "photo"
    )
    for k in "ABCD":
        assert m[k]["results"] == m[k]["callbacks"] == m[k]["pages"]["accepted"] == 80
        assert m["checkpoints"][-1]["rooms"][k] == dict(complete=80, review=0)
    assert sum(m[k]["rejections"]["duplicate"] for k in "ABCD") == 64
    assert sum(m[k]["pages"]["rejected"] for k in "ABCD") == 67
    assert m["B"]["pages"]["received"] == 80
    assert [r["committed_batches"] for r in faults["events"]] == [0, 1]
    assert all(r["results_added"] == 1 and r["retries"] == 3 for r in faults["events"])
    stale = sum(m[k]["receipts"].get("continue", 0) for k in "CD")
    print(out.name, "320 seats matched,", stale, "continue receipts after completion")
    return m, roster, records, stale, faults


def verify(root):
    baseline, r, a, old, before = check(root / "first")
    candidate, r2, b, new, after = check(root / "preview")
    assert r == r2 and old > 0 and new == 0
    assert [x["result"] for x in a] == [x["result"] for x in b]
    assert candidate["before_online_receipts"]["continue"] > 0
    assert after["retry_after"] == "60" and after["rate_response"].startswith(
        "text/html"
    )
    assert before["rate_response"] == "application/json"
    with (root / "participants.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "seat",
                "route",
                "review",
                "questions finished online",
                "expected",
                "current",
                "proposed",
                "both matched",
            ]
        )
        for x, y in zip(a, b, strict=True):
            writer.writerow(
                [
                    x["seat"],
                    x["route"],
                    x["review"],
                    ", ".join(x.get("served", [])),
                    json.dumps(x["expected"]),
                    json.dumps(x["result"]),
                    json.dumps(y["result"]),
                    True,
                ]
            )
    return baseline, candidate


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
