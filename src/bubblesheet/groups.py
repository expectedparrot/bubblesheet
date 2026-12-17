"""Resolve a roster into shared packets. Scans use packet IDs, grades use member IDs."""

import random
import secrets
from itertools import combinations

from .envelope import BubbleError, EXIT_VALIDATION


def invalid(message):
    raise BubbleError("VALIDATION_ERROR", message, exit_code=EXIT_VALIDATION)


def _rotate(teams, history, rng):
    """Improve a seeded balanced draw by swapping members across teams."""

    def cost(sid, team, skip):
        return sum(history.get(tuple(sorted((sid, other))), 0) for other in team if other != skip)

    # A bounded search keeps previews fast. Only accept swaps that strictly
    # reduce the total number of past meetings across all pairs.
    slots = [(team, i) for team in teams for i in range(len(team))]
    if history and len(teams) > 1:
        for _ in range(8):
            changed = False
            rng.shuffle(slots)
            for left, i in slots:
                a = left[i]
                before = cost(a, left, a)
                if not before:
                    continue
                for right, j in rng.sample(slots, min(40, len(slots))):
                    if left is right:
                        continue
                    b = right[j]
                    if cost(a, right, b) + cost(b, left, a) < before + cost(b, right, b):
                        left[i], right[j] = b, a
                        changed = True
                        break
            if not changed:
                break
    return sum(pair in history for team in teams for pair in combinations(sorted(team), 2))


def plan(
    roster, previous=None, *, size=None, seed=None, named=None, individual=False, history=None
):
    """Return packet owners and the settings used to create them."""
    if seed is not None and size is None:
        invalid("--group-seed requires --group-size.")
    if history is not None and size is None:
        invalid("--rotate requires --group-size.")
    if individual:
        return roster, None
    by_id = {s["id"]: s for s in roster}
    if size is not None:
        if size < 2:
            invalid("--group-size must be at least 2.")
        seed = secrets.randbits(52) if seed is None else seed
        shuffled = sorted(by_id)
        rng = random.Random(seed)
        rng.shuffle(shuffled)
        count = (len(roster) + size - 1) // size
        # Deal round-robin to keep the group sizes within one of each other.
        teams = [shuffled[i::count] for i in range(count)]
        settings = {"mode": "random", "size": size, "seed": seed}
        if history is not None:
            settings.update(rotate=True, repeated_pairs=_rotate(teams, history, rng))
        batches = [(f"Group {i + 1}", team) for i, team in enumerate(teams)]
    elif named is not None:
        if isinstance(named, dict):
            batches = list(named.items())
        elif isinstance(named, list):
            batches = [(f"Group {i}", members) for i, members in enumerate(named, 1)]
        else:
            invalid("--groups expects a JSON list of groups or a map from group names to members.")
        settings = {"mode": "named"}
    elif previous and previous.get("grouping"):
        settings = previous["grouping"]
        batches = [(g["name"], [m["id"] for m in g["members"]]) for g in previous["students"]]
        saved = {m["id"]: m["name"] for g in previous["students"] for m in g["members"]}
        if saved != {s["id"]: s["name"] for s in roster}:
            invalid(
                "The roster changed. Supply --groups FILE, --group-size N or --individual to rebuild."
            )
    else:
        return roster, None

    by_name = {}
    for student in roster:
        if not student["name"].strip():
            invalid(f"Student {student['id']} needs a name to print on the shared sheet.")
        by_name.setdefault(student["name"].casefold(), []).append(student["id"])
    packets, assigned, labels = [], set(), set()
    number = 0
    for label, refs in batches:
        if not label.strip() or not isinstance(refs, list) or not refs:
            invalid("Each group needs a label and a nonempty list of names or student IDs.")
        if label.strip() in labels:
            invalid(f"Duplicate group label: {label.strip()}")
        labels.add(label.strip())
        members = []
        for ref in refs:
            if not isinstance(ref, (str, int)) or isinstance(ref, bool) or not str(ref).strip():
                invalid(f"Expected names or student IDs in {label}.")
            sid = str(ref).strip()
            if sid not in by_id:
                matches = by_name.get(sid.casefold(), [])
                if not matches:
                    invalid(f"Unknown group member {sid!r} in {label}. Check the roster.")
                if len(matches) > 1:
                    invalid(f"Ambiguous group member {sid!r}. Use the student ID instead.")
                sid = matches[0]
            if sid in assigned:
                invalid(f"Student {sid} occurs more than once in the groups.")
            assigned.add(sid)
            members.append(by_id[sid])
        number += 1
        while f"G{number:03d}" in by_id:
            number += 1
        packets.append({"id": f"G{number:03d}", "name": label.strip(), "members": members})
    if missing := set(by_id) - assigned:
        invalid("Students missing from groups: " + ", ".join(sorted(missing)))
    return packets, settings


def members(owner):
    return owner.get("members", [owner])


def packet_id(layout, student_id):
    """Allow a group ID or any member's ID to address a shared correction."""
    if student_id and layout.get("grouping"):
        for owner in layout["students"]:
            if any(m["id"] == student_id for m in owner["members"]):
                return owner["id"]
    return student_id
