"""A burst of retries should not lock out the next packet."""

import asyncio
import base64
from collections import Counter
import json
from pathlib import Path
import re
import sys
from uuid import uuid4

from burst import survey, prepare
from survey_fixture import Study, verify


async def run():
    async with Study(survey(), {}) as s:
        urls = s.root + "/paper-forms"
        info = verify(
            await s.client.post(
                urls, json=dict(page_size="4x6", packets=3, collection_mode="either")
            )
        )
        a, b, c = prepare(base64.b64decode(info["pdf_base64"]), 3, True, 424)
        camera = f"/paper/{info['uuid']}"
        path = f"{urls}/{info['uuid']}/batches"

        async def submit(r, uid=None, link=None):
            token = r["token"] if link is None else link
            return await s.client.post(
                camera,
                data={"upload_id": uid or str(uuid4()), "packet_token": token},
                files={"file": ("photo.jpg", r["image"], "image/jpeg")},
            )

        async def receipt(response):
            assert response.status_code == 202, response.text[:100]
            uri = re.search(r'const endpoint="/api([^"]+)"', response.text)[1]
            return verify(await s.client.get(uri))["state"]

        # No form, packet or result mutation on a mismatched link.
        mismatch = await submit(c, link=a["token"])
        assert await receipt(mismatch) == "retake"
        assert not await s.results()
        assert (await submit(a, link="unknown")).status_code == 404
        initial = await submit(a, uid=a["upload_id"])
        assert await receipt(initial) == "accepted"
        # 2 attempts so far, then 59 of 70 have capacity with this token.
        sem = asyncio.Semaphore(12)

        async def resend():
            async with sem:
                return await submit(a)

        replies = await asyncio.gather(*(resend() for _ in range(70)))
        counts = Counter(x.status_code for x in replies)
        assert counts == {202: 59, 429: 11}, counts
        for response in replies:
            if response.status_code == 429:
                assert response.headers["Retry-After"] == "60"
                assert (
                    "Keep your photo" in response.text and a["token"] in response.text
                )
            else:
                assert await receipt(response) == "duplicate"
        assert (await submit(c, link="")).status_code == 429
        assert (await submit(a, uid=a["upload_id"])).text == initial.text
        assert (await submit(a, uid=a["upload_id"], link=b["token"])).status_code == 409
        assert await receipt(await submit(b)) == "accepted"
        assert await receipt(await submit(c)) == "accepted"
        assert len(verify(await s.client.get(path))) == 63
        assert len(await s.results()) == len(s.events()) == 3
        report = dict(
            retries=counts,
            distinct_results=3,
            callbacks=3,
            stored_attempts=63,
            mismatch="retake",
            idempotent=True,
            other_packets_accepted=2,
        )
        print(report)
        Path(sys.argv[1]).write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(run())
