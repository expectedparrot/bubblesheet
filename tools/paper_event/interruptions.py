"""Disconnect the local ASGI client mid-request or on its first response frame."""

import asyncio
from pathlib import Path
from uuid import uuid4
import sys
import json
from unittest.mock import patch
from fastapi import HTTPException
from venue import Room
from app.routers import human_surveys_paper as original


async def disconnect(r, p, uid, during_request):
    req = r.client.build_request(
        "POST",
        r.mobile,
        data={"upload_id": str(uid), "packet_token": r.tokens[p]},
        files={"file": ("form.jpg", r.photos[p, 1], "image/jpeg")},
    )
    body = await req.aread()
    scope = dict(
        type="http",
        asgi={"version": "3.0", "spec_version": "2.3"},
        method="POST",
        http_version="1.1",
        scheme="http",
        path=r.mobile,
        raw_path=r.mobile.encode(),
        root_path="",
        headers=req.headers.raw,
        query_string=b"",
        client=("127.0.0.1", 1111),
        server=("127.0.0.1", 59525),
    )
    scope["headers"] = [(k.lower(), v) for k, v in scope["headers"]]
    frames = []
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return dict(
            type="http.request",
            body=body[: len(body) // 2] if during_request else body,
            more_body=during_request,
        )

    async def send(message):
        if message["type"] == "http.response.start":
            frames.append(message["status"])
            if not during_request:
                raise BrokenPipeError("client closed before reading the receipt")

    app = r.client._transport.app
    try:
        await app(scope, receive, send)
    except BrokenPipeError:
        assert not during_request
    return frames


async def main(dest):
    events = []
    async with Room("A", 2, 88312) as r:
        await r.prepare()
        for p in (1, 2):
            uid = uuid4()
            frames = await disconnect(r, p, uid, p == 1)
            batches = await r.batches()
            assert len(batches) == (0 if p == 1 else 2), (p, frames, len(batches))
            if p == 2:
                assert batches[0]["queued"]
            assert len(await r.results()) == p - 1
            replies = await asyncio.gather(*(r.phone(p, 1, uid) for _ in range(3)))
            assert len(set(replies)) == 1 and replies[0][0] == 202
            assert await r.read_receipt(replies[0][1]) == "accepted"
            assert (
                len(await r.results()) == len(r.events()) == len(await r.batches()) == p
            )
            events.append(
                dict(
                    point="mid_body" if p == 1 else "before_receipt",
                    status=frames,
                    committed_batches=len(batches) - (p - 1),
                    queued=int(p == 2),
                    retries=3,
                    results_added=1,
                )
            )
        # Render a separate rate-limit response using a deterministic fault.
        module = sys.modules.get("app.routers.event_receipts", original)
        with patch.object(
            module,
            "upload",
            side_effect=HTTPException(429, "Please try again in a minute."),
        ):
            response = await r.client.post(
                r.mobile,
                data=dict(upload_id=str(uuid4()), packet_token=r.tokens[1]),
                files={"file": ("form.jpg", r.photos[1, 1], "image/jpeg")},
            )
        assert response.status_code == 429
        message = response.text.replace(r.fid, "example").replace(r.tokens[1], "demo")
        if "text/html" in response.headers["content-type"]:
            assert response.headers["Retry-After"] == "60"
            message = message.replace('href="/api/paper/example#demo.1"', 'href="#"')
            (dest / "retry.html").write_text(message)
        print(events, response.headers["content-type"])
        (dest / "interruptions.json").write_text(
            json.dumps(
                dict(
                    events=events,
                    rate_response=response.headers["content-type"],
                    retry_after=response.headers.get("Retry-After"),
                ),
                indent=2,
            )
        )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
