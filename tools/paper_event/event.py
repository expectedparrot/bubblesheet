"""Numbered-packet simulation against an isolated, local Coopr app."""

import argparse
import asyncio
from collections import Counter
from contextlib import AsyncExitStack
from datetime import timedelta
import json
from pathlib import Path
import random
from time import monotonic
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import cv2 as cv
import numpy as np
from venue import Room, LETTERS, AMBIGUOUS, session, verify, select
from app.helpers.human_surveys import paper
from app.models.orm import PaperBatchModel, get_current_datetime


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


async def interrupted_worker(room):
    # One locally queued upload. Fail after the second real insert and before commit.
    payload = room.stack([(i, 1) for i in range(77, 81)])
    with patch.object(paper, "process_batch", AsyncMock()):
        key = verify(await room.send(payload), 202)["uuid"]
    async with session() as db:
        row = await db.scalar(
            select(PaperBatchModel).where(PaperBatchModel.uuid == UUID(key))
        )
        bid = row.id
        row.created_ts = get_current_datetime() - timedelta(minutes=4)
        await db.commit()
    accepted = paper.accept
    progress = []

    class Interrupt(Exception):
        pass

    async def crash(*args):
        answer = await accepted(*args)
        progress.append(1)
        if len(progress) == 2:
            raise Interrupt()
        return answer

    with patch.object(paper, "accept", crash):
        try:
            await paper.process_batch(bid)
        except Interrupt:
            pass
        else:
            raise AssertionError("Expected worker interruption")
    assert not await room.results() and not room.events()
    async with session() as db:
        row = await db.get(PaperBatchModel, bid)
        assert row.source == payload and row.pages is None
        assert bid in await paper.recover_batches(db)
    await asyncio.gather(*(paper.process_batch(bid) for _ in range(4)))
    assert len(await room.results()) == len(room.events()) == 4
    return dict(
        writes_before_fault=len(progress),
        persisted_before_retry=0,
        workers=4,
        recovered=4,
    )


class Simulation:
    def __init__(self, out, seed):
        self.out = out
        self.seed = seed
        self.rng = random.Random(seed)
        self.limiter = asyncio.Semaphore(16)
        self.log = []
        self.metrics = {"seed": seed}
        self.limited = []
        self.active = 0
        self.peak = 0
        self.checkpoints = []

    def save(self, stage):
        self.metrics.update(
            stage=stage,
            peak_concurrent_jobs=self.peak,
            elapsed=round(monotonic() - self.start, 2),
        )
        write(self.out / "metrics.json", self.metrics)
        write(self.out / "timeline.json", self.log)
        print(stage, self.metrics["elapsed"], len(self.log), flush=True)

    async def run_jobs(self, jobs):
        async def handle(job):
            kind, letter, item, task = job
            async with self.limiter:
                self.active += 1
                self.peak = max(self.active, self.peak)
                start = monotonic()
                try:
                    status = await task()
                finally:
                    self.active -= 1
                self.log.append(
                    dict(
                        action=kind,
                        room=letter,
                        packets=item,
                        status=status,
                        start=round(start - self.start, 4),
                        end=round(monotonic() - self.start, 4),
                    )
                )

        self.rng.shuffle(jobs)
        results = await asyncio.gather(
            *(handle(x) for x in jobs), return_exceptions=True
        )
        errors = [x for x in results if isinstance(x, BaseException)]
        if errors:
            self.save("job_error")
            raise ExceptionGroup("event errors", errors)

    async def snapshot(self, label):
        counts = {}
        for name, room in self.rooms.items():
            form = verify(await room.client.get(room.root + "/paper-forms"))[0]
            counts[name] = dict(
                complete=form["response_count"], review=form["review_count"]
            )
        self.checkpoints.append(dict(stage=label, rooms=counts))
        self.metrics["checkpoints"] = self.checkpoints
        self.save(label)
        return counts

    async def failures(self):
        a, b, c, d = [self.rooms[k] for k in LETTERS]
        self.metrics["interruption"] = await interrupted_worker(a)
        # Lose a successful response and reuse the original id concurrently.
        uid = uuid4()
        code, receipt = await a.phone(1, 1, uid)
        assert code == 202
        replies = await asyncio.gather(*(a.phone(1, 1, uid) for _ in range(6)))
        assert all(r == (202, receipt) for r in replies)
        assert (await a.phone(1, 1, uid, data=a.photos[2, 1]))[0] == 409
        self.metrics["same_id"] = dict(
            requests=7, receipts=len(a.receipts), changed_file=409
        )
        assert (await c.begin(1)).status_code == 202
        # Wrong form, unreadable photo and incomplete request. Each valid upload
        # later uses a new request ID, just as a participant retaking a photo would.
        raw = cv.imdecode(np.frombuffer(b.photos[1, 1], np.uint8), cv.IMREAD_GRAYSCALE)
        bad = cv.imencode(".jpg", raw[raw.shape[0] // 3 :])[1].tobytes()
        for room, p, payload in [(b, 1, bad), (c, 1, a.photos[1, 1])]:
            code, path = await room.phone(p, 1, data=payload)
            assert code == 202 and await room.read_receipt(path) == "retake"
        assert (await b.phone(2, 1, data=b""))[0] == 413
        self.metrics["bad_uploads"] = dict(
            cropped="retake", foreign_form="retake", empty=413
        )
        # Mix one sheet from another form into an otherwise valid stack.
        foreign = verify(await b.send(a.stack([(2, 1)])), 202)
        assert foreign["queued"]
        self.metrics["foreign_staff"] = True

        async def early(p):
            await d.finish(p, repeat=p % 4 == 0)
            return "online saved"

        await self.run_jobs(
            [("early", "D", [p], lambda p=p: early(p)) for p in range(1, 41)]
        )
        assert not await d.results() and not d.events()
        self.metrics["online_before_scan"] = 40
        await self.snapshot("before_burst")

    def phone_job(self, room, p, s, retry=False):
        uid = uuid4()

        async def upload():
            code, path = await room.phone(p, s, uid)
            if code == 429:
                assert room.name == "A" and not retry
                self.limited.append((p, s, uid))
            else:
                assert code == 202, (room.name, p, code)
            return code

        return ("photo", room.name, [p], upload)

    def staff_job(self, room, items):
        data = room.stack(items)

        async def send():
            verify(await room.send(data), 202)
            return 202

        return ("stack", room.name, [p for p, s in items], send)

    def online_job(self, room, p):
        async def answer():
            await room.finish(p, repeat=p % 4 == 0)
            return "online saved"

        return ("online", room.name, [p], answer)

    async def burst(self):
        jobs = []
        for name, r in self.rooms.items():
            staff = []
            for row in r.rows:
                p = row["packet"]
                for s in range(1, r.pages + 1):
                    if row["route"] != "staff" and not (name == "A" and p == 1):
                        jobs.append(self.phone_job(r, p, s))
                    if (
                        row["route"] != "phone"
                        and not (name == "A" and p >= 77)
                        and not (name == "B" and s == 2 and p >= 75)
                    ):
                        staff.append((p, s))
            self.rng.shuffle(staff)
            jobs.extend(
                self.staff_job(r, staff[j : j + 16]) for j in range(0, len(staff), 16)
            )
        # The last group can submit online while their paper is being processed.
        jobs.extend(self.online_job(self.rooms["D"], p) for p in range(41, 81))
        await self.run_jobs(jobs)
        self.metrics["rate_limited"] = len(self.limited)
        self.metrics["dual_route"] = sum(
            x["route"] == "both" for room in self.rooms.values() for x in room.rows
        )
        b = self.rooms["B"]
        missing = {
            v["packet"]: v["missing"]
            for batch in await b.batches()
            for v in batch["pages"]
            if v["status"] == "received" and v.get("missing")
        }
        assert missing == {i: [2] for i in range(75, 81)}, missing
        self.metrics["missing_second_pages"] = sorted(missing)
        await self.snapshot("after_burst")
        assert not await self.rooms["C"].results()
        await self.run_jobs([self.staff_job(b, [(i, 2) for i in range(80, 74, -1)])])
        # Re-photograph identical packets with fresh request IDs.
        jobs = [self.phone_job(self.rooms[k], p, 1) for k in "BCD" for p in range(1, 5)]
        await self.run_jobs(jobs)
        self.metrics["fresh_id_replays"] = len(jobs)

    async def resolve(self):
        for name, room in self.rooms.items():
            for batch in await room.batches():
                for i, v in enumerate(batch["pages"]):
                    if v["status"] != "review":
                        continue
                    p = v["packet"]
                    assert p in AMBIGUOUS[name] and "s0" in v["issues"], (
                        name,
                        p,
                        v.get("issues"),
                    )
                    payload = room.rows[p - 1]["expected"].copy()
                    payload.pop("followup", None)
                    path = f"{room.path}/{batch['uuid']}/{i}"

                    async def submit():
                        return await room.client.post(path, json={"answers": payload})

                    replies = await asyncio.gather(submit(), submit())
                    assert sorted(r.status_code for r in replies) == [200, 409]
                    self.metrics["reviews_resolved"] = (
                        self.metrics.get("reviews_resolved", 0) + 1
                    )
                    self.save(f"review_{name}{p}")

    async def hybrid(self):
        c = self.rooms["C"]
        await self.resolve()
        before = Counter([await c.read_receipt(url) for url in c.receipts])
        assert before["continue"] > 0
        self.metrics["before_online_receipts"] = dict(before)
        await self.snapshot("before_followup")
        await self.run_jobs([self.online_job(c, p) for p in range(1, 81)])
        for name in "CD":
            r = self.rooms[name]
            assert len(r.resume) == len(set(r.resume.values())) == r.n
            assert (await r.begin(1)).status_code == 200
        self.metrics.update(
            online_finished=160,
            remaining_paper_items_answered_online=sum(row["partial"] for row in c.rows),
            repeat_open=40,
        )
        await self.snapshot("after_followup")

    async def retry(self):
        if self.limited:
            a = self.rooms["A"]
            self.save("waiting_for_rate_window")
            await asyncio.sleep(max(0, 61 + self.burst_end - monotonic()))
            for p, s, uid in self.limited:
                code, _ = await a.phone(p, s, uid)
                assert code == 202, (p, code)
            self.metrics["retried_after_window"] = len(self.limited)
            await self.resolve()

    async def reconcile(self):
        records = []
        for name, r in self.rooms.items():
            batches = await r.batches()
            assert all(not batch["queued"] for batch in batches)
            pages = [v for batch in batches for v in batch["pages"]]
            results = await r.results()
            counts = Counter(v["status"] for v in pages)
            rejects = Counter(
                "duplicate" if "already received" in v["reason"] else v["reason"]
                for v in pages
                if v["status"] == "rejected"
            )
            finals = [v for v in pages if v["status"] == "accepted"]
            assert len(finals) == len(results) == len(r.events()) == r.n, (
                name,
                counts,
                len(results),
                len(r.events()),
            )
            assert sorted(r.events()) == sorted(results)
            assert not await r.results("online")
            assert set(await r.results("paper")) == set(results)
            by_packet = {v["packet"]: v for v in finals}
            assert set(by_packet) == set(range(1, r.n + 1))
            for row in r.rows:
                p = row["packet"]
                key = by_packet[p].get("response_uuid", r.resume.get(p))
                if r.hybrid:
                    assert key == r.resume[p]
                result = results[key]
                assert (
                    result["answers"] == row["expected"]
                    and result["interface"] == "paper"
                ), (row["seat"], result)
                assert result["presented"] == {q: True for q in row["expected"]}
                records.append(dict(**row, result=result["answers"], response=key))

            async def receipt(url):
                async with self.limiter:
                    return await r.read_receipt(url)

            states = Counter(
                await asyncio.gather(*(receipt(url) for url in r.receipts))
            )
            self.metrics[name] = dict(
                batches=len(batches),
                pages=dict(counts),
                rejections=dict(rejects),
                receipts=dict(states),
                results=len(results),
                callbacks=len(r.events()),
            )
        assert len({x["response"] for x in records}) == len(records) == 320
        write(self.out / "ledger.json", records)
        last = await self.snapshot("reconciled")
        assert all(x == {"complete": 80, "review": 0} for x in last.values())

    async def main(self):
        async with AsyncExitStack() as stack:
            self.rooms = {}
            for name in LETTERS:
                room = await stack.enter_async_context(Room(name, 80, self.seed))
                await room.prepare()
                self.rooms[name] = room
                print("prepared", name, flush=True)
            self.start = monotonic()
            write(
                self.out / "roster.json",
                [x for r in self.rooms.values() for x in r.rows],
            )
            write(self.out / "local-ids.json", {k: r.id for k, r in self.rooms.items()})
            await self.failures()
            await self.burst()
            self.burst_end = monotonic()
            await self.hybrid()
            await self.retry()
            await self.reconcile()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=84627)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    asyncio.run(Simulation(args.out, args.seed).main())
