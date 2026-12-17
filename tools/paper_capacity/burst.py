"""Test a class submitting at the same time using actual registered PDFs.

In-process ASGI and a disposable PostgreSQL database only. This is a correctness
and queueing experiment, not a measure of deployed or physical phone capacity.
"""

import argparse
import asyncio
import base64
import json
import random
import re
import statistics
import time
from collections import Counter
from pathlib import Path
from uuid import uuid4
import cv2
import numpy as np
import pymupdf as pdf
import zxingcpp

from survey_fixture import Study, verify
from inspect_pdf import page_items
from edsl import QuestionLinearScale, Survey


def survey():
    return Survey(
        [
            QuestionLinearScale(
                question_name=f"item{i+1}",
                question_text=f"Answer {i+1}",
                question_options=[1, 2, 3, 4, 5],
            )
            for i in range(4)
        ]
    )


def prepare(data, n, numbered, seed):
    rng = random.Random(seed)
    values = rng.sample(range(625), n)
    rows = []
    with pdf.open(stream=data, filetype="pdf") as doc:
        assert len(doc) == (n if numbered else 1)
        for i, value in enumerate(values):
            page = doc[i if numbered else 0]
            circles, _ = page_items(page)
            assert len(circles) == 20
            pix = page.get_pixmap(matrix=pdf.Matrix(3, 3), colorspace=pdf.csGRAY)
            img = (
                np.frombuffer(pix.samples, np.uint8)
                .reshape(pix.height, pix.width)
                .copy()
            )
            qr = zxingcpp.read_barcode(img, formats=zxingcpp.BarcodeFormat.QRCode)
            assert qr
            key = {}
            for q in range(4):
                option = value // (5**q) % 5
                key[f"item{q+1}"] = option + 1
                x, y, r = circles[q * 5 + option]
                cv2.circle(
                    img,
                    (round(x * 3), round(y * 3)),
                    round(r * 2.45),
                    28,
                    -1,
                    cv2.LINE_AA,
                )
            jpg = cv2.imencode(
                ".jpg", np.rot90(img, i % 4), [cv2.IMWRITE_JPEG_QUALITY, 88]
            )[1].tobytes()
            token = qr.text.split("#")[1].split(".")[0] if numbered else ""
            rows.append(
                dict(
                    key=key,
                    packet=i + 1,
                    image=jpg,
                    token=token,
                    upload_id=str(uuid4()),
                )
            )
    if numbered:
        assert len({r["token"] for r in rows}) == len(rows)
    rng.shuffle(rows)
    return rows


def distribution(seq):
    if not seq:
        return None
    vals = sorted(seq)
    return {
        k: round(v, 3)
        for k, v in [
            ("p50", statistics.median(vals)),
            ("p95", vals[int(0.95 * (len(vals) - 1))]),
            ("max", vals[-1]),
        ]
    }


async def main(a):
    a.out.mkdir(parents=True, exist_ok=True)
    async with Study(survey(), {}) as s:
        urls = s.root + "/paper-forms"

        async def register(packets):
            return await s.client.post(
                urls,
                json=dict(page_size=a.size, packets=packets, collection_mode="either"),
            )

        start = time.monotonic()
        response = await register(0 if a.reusable else a.count)
        registration = dict(
            code=response.status_code, elapsed=round(time.monotonic() - start, 3)
        )
        numbered = not a.reusable
        if response.status_code == 422 and a.control:
            registration["detail"] = response.json()["detail"]
            response = await register(0)
            numbered = False
        info = verify(response)
        assert info["page_count"] == 1
        s.fid = info["uuid"]
        s.path = f"{urls}/{s.fid}/batches"
        path = f"/paper/{s.fid}"
        data = base64.b64decode(info["pdf_base64"])
        print("Registration", registration, "bytes", len(data), flush=True)
        rows = prepare(data, a.count, numbered, a.seed)
        print("Prepared", len(rows), "photos", flush=True)
        clock = time.monotonic()
        sem = asyncio.Semaphore(a.jobs)

        async def send(r):
            async with sem:
                t = time.monotonic()
                resp = await s.client.post(
                    path,
                    data=dict(upload_id=r["upload_id"], packet_token=r["token"]),
                    files={"file": ("card.jpg", r["image"], "image/jpeg")},
                )
                r["start"] = round(t - clock, 4)
                r["elapsed"] = time.monotonic() - t
                r["code"] = resp.status_code
                if resp.status_code == 202:
                    r["receipt"] = re.search(
                        r'const endpoint="/api([^"]+)"', resp.text
                    )[1]
                elif resp.status_code == 429:
                    r["retry"] = resp.headers.get("Retry-After")
                    r["mobile"] = "text/html" in resp.headers.get("content-type", "")
                else:
                    raise RuntimeError((r["packet"], resp.status_code, resp.text[:120]))

        await asyncio.gather(*(send(r) for r in rows))
        seconds = time.monotonic() - clock
        print("HTTP", Counter(r["code"] for r in rows), round(seconds, 3), flush=True)
        batches = await s.batches()
        by_id = {b["upload_id"]: b for b in batches}
        assert len(by_id) == len(batches) == sum(r["code"] == 202 for r in rows)
        assert all(not x["queued"] for x in batches)
        results = await s.results()
        for r in rows:
            if "receipt" not in r:
                assert r["upload_id"] not in by_id
                continue
            state = verify(await s.client.get(r["receipt"]))["state"]
            r["state"] = state
            page = by_id[r["upload_id"]]["pages"][0]
            if state == "accepted":
                if numbered:
                    assert page["packet"] == r["packet"]
                result = results[page["response_uuid"]]
                r["read"] = result["answers"]
                assert r["read"] == r["key"] and result["interface"] == "paper"
            elif state == "retake":
                r["reason"] = page["reason"]
        assert len(results) == sum(r.get("state") == "accepted" for r in rows)
        assert sorted(results) == sorted(s.events())
        owner = verify(await s.client.get(urls))[0]
        assert owner["response_count"] == len(results)
        metrics = dict(
            seed=a.seed,
            n=a.count,
            jobs=a.jobs,
            size=a.size,
            numbered=numbered,
            registration=registration,
            pdf_bytes=len(data),
            http=Counter(r["code"] for r in rows),
            states=Counter(r.get("state", "no receipt") for r in rows),
            results=len(results),
            elapsed=round(seconds, 3),
            seconds_to_receipt=distribution(
                [r["elapsed"] for r in rows if r["code"] == 202]
            ),
        )
        (a.out / "metrics.json").write_text(json.dumps(metrics, indent=2))
        (a.out / "ledger.json").write_text(
            json.dumps(
                [
                    {
                        k: v
                        for k, v in r.items()
                        if k not in ("receipt", "upload_id", "image", "token")
                    }
                    for r in rows
                ],
                indent=2,
            )
        )
        print(metrics, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=24)
    parser.add_argument("--count", type=int, default=300)
    parser.add_argument("--size", default="4x6")
    parser.add_argument("--seed", type=int, default=729125)
    parser.add_argument("--control", action="store_true")
    parser.add_argument("--reusable", action="store_true")
    asyncio.run(main(parser.parse_args()))
