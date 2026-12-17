"""Local Redis Unix socket + dedicated Celery child process. No webhooks sent."""

import asyncio
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time


def worker():
    from dotenv import load_dotenv

    load_dotenv(".env.example")
    from app.crud import human_surveys as crud
    from app.notifications.celery_app import celery_app

    async def record(survey_id, response_uuid, *args, **kwargs):
        assert str(survey_id) == os.environ["PILOT_ID"]
        with open(os.environ["PILOT_EVENTS"], "a") as f:
            print(response_uuid, file=f)

    crud.fire_callbacks = record
    celery_app.worker_main(
        [
            "worker",
            "--loglevel=INFO",
            "-Q",
            "human_survey_background",
            "--pool=threads",
            "--concurrency=32",
        ]
    )


@contextmanager
def child(args, log):
    with log.open("w") as stream:
        p = subprocess.Popen(args, stdout=stream, stderr=subprocess.STDOUT)
        try:
            yield p
        finally:
            if p.poll() is None:
                p.terminate()
            p.wait(timeout=30)


async def submit(out, redis, n):
    from burst import survey, prepare
    from survey_fixture import Study, verify
    from app.human_surveys_background.tasks import read_paper_task

    os.environ["HUMAN_SURVEY_BACKGROUND_INLINE"] = "false"
    events = out / "callback-ids.txt"
    events.write_text("")
    os.environ["PILOT_EVENTS"] = str(events)
    async with Study(survey(), {}) as s:
        os.environ["PILOT_ID"] = str(s.id)
        urls = s.root + "/paper-forms"
        info = verify(
            await s.client.post(
                urls, json=dict(page_size="4x6", packets=n, collection_mode="either")
            )
        )
        s.fid = info["uuid"]
        s.path = f"{urls}/{s.fid}/batches"
        rows = prepare(base64.b64decode(info["pdf_base64"]), n, True, 42717)

        async def send(r):
            response = await s.client.post(
                "/paper/" + s.fid,
                data=dict(upload_id=r["upload_id"], packet_token=r["token"]),
                files={"file": ("photo.jpg", r["image"], "image/jpeg")},
            )
            assert response.status_code == 202, response.text[:150]

        for r in rows:
            await send(r)
        # Repeated delivery of a still-pending task must not duplicate the result.
        for r in rows[::5]:
            await send(r)
        before = await s.batches()
        assert len(before) == n and all(r["queued"] for r in before)
        q = "human_survey_background"
        request_depth = redis.llen(q)
        assert request_depth == n, request_depth
        # Independently simulate repeated delivery from a queue after a disconnect.
        from sqlalchemy import select
        from app.models.orm import PaperBatchModel as Batch, PaperFormModel as Form
        from survey_fixture import session
        from uuid import UUID

        async with session() as db:
            ids = list(
                await db.scalars(
                    select(Batch.id)
                    .join(Form)
                    .where(Form.uuid == UUID(s.fid))
                    .order_by(Batch.id)
                )
            )
        for bid in ids[::5]:
            await asyncio.to_thread(read_paper_task.delay, bid)
        depth = redis.llen(q)
        assert depth == n + len(rows[::5]), depth
        assert not await s.results()
        print("Waiting without workers", depth, n, flush=True)
        start = time.monotonic()
        with child([sys.executable, __file__, "worker"], out / "worker.log") as proc:
            async with asyncio.timeout(100):
                while True:
                    assert proc.poll() is None, "Worker quit"
                    await asyncio.sleep(0.4)
                    after = await s.batches()
                    if (
                        not any(r["queued"] for r in after)
                        and len(events.read_text().splitlines()) >= n
                        and not redis.llen(q)
                        and (out / "worker.log").read_text().count(" succeeded in ")
                        >= depth
                    ):
                        break
            elapsed = time.monotonic() - start
            assert redis.llen(q) == 0
        results = await s.results()
        assert len(results) == n
        assert sorted(events.read_text().splitlines()) == sorted(results)
        batch = {b["upload_id"]: b for b in after}
        for r in rows:
            page = batch[r["upload_id"]]["pages"][0]
            assert page["status"] == "accepted" and page["packet"] == r["packet"]
            assert results[page["response_uuid"]]["answers"] == r["key"]
        report = dict(
            client_posts=n + len(rows[::5]),
            enqueued=request_depth,
            injected_redeliveries=len(ids[::5]),
            tasks=depth,
            unique_uploads=n,
            queued_before_start=n,
            results=len(results),
            callbacks=n,
            mismatches=0,
            elapsed_with_startup=round(elapsed, 2),
        )
        print(report)
        (out / "metrics.json").write_text(json.dumps(report, indent=2))


def main():
    import redis

    out = Path(sys.argv[1]).resolve()
    out.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(prefix="paper-redis-", dir="/private/tmp") as directory:
        socket = Path(directory) / "redis.sock"
        os.environ.update(
            NOTIFICATION_QUEUE_REDIS_BROKER_URL=f"redis+socket://{socket}?virtual_host=0",
            NOTIFICATION_QUEUE_REDIS_RESULT_URL="cache+memory://",
            LOGFIRE_ENVIRONMENT="localhost",
            LOGFIRE_ENABLED_ON_LOCALHOST="False",
        )
        with child(
            [
                "redis-server",
                "--port",
                "0",
                "--unixsocket",
                str(socket),
                "--unixsocketperm",
                "700",
                "--dir",
                directory,
                "--save",
                "",
                "--appendonly",
                "no",
            ],
            out / "redis.log",
        ) as proc:
            for _ in range(100):
                if socket.exists():
                    break
                assert proc.poll() is None, "Local Redis could not start"
                time.sleep(0.05)
            r = redis.Redis(unix_socket_path=str(socket))
            assert r.ping()
            asyncio.run(submit(out, r, int(sys.argv[2])))


if __name__ == "__main__":
    if sys.argv[1] == "worker":
        worker()
    else:
        main()
