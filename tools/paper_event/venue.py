"""Local simulated participants. No live credentials or external requests."""

import base64
import os
import random
import re
from types import SimpleNamespace
from uuid import UUID, uuid4
from unittest.mock import AsyncMock
import cv2 as cv
import numpy as np
import pymupdf as pdf
import zxingcpp
from fastapi import BackgroundTasks
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from survey_fixture import Study, verify, session, HumanSurveyModel, AttemptService
from inspect_pdf import page_items
from edsl import Survey, QuestionFreeText, QuestionLinearScale

NAMES = ("Clarity", "Pace", "Relevance", "Examples", "Structure", "Discussion")
LETTERS = ("A", "B", "C", "D")
N_PHONE = dict(A=68, B=24, C=36, D=40)
OVERLAP = dict(A=12, B=8, C=12, D=12)
AMBIGUOUS = dict(A=(11, 73), B=(2, 51), C=(8, 56), D=(16, 64))


def make_plan(letter, n, seed):
    rng = random.Random(seed + ord(letter))
    deck = rng.sample(range(125), n)
    rows = []
    for i, number in enumerate(deck, 1):
        values = {f"s{j}": 1 + number // (5**j) % 5 for j in range(3)}
        if letter == "B":
            values.update(
                {f"s{j+3}": 6 - v for j, v in enumerate(list(values.values()))}
            )
        marks = values.copy()
        if letter in "CD":
            values["followup"] = f"Question from seat {letter}{i:03}"
        if i in AMBIGUOUS[letter]:
            marks["s0"] = [values["s0"], values["s0"] % 5 + 1]
        partial = letter == "C" and i % 5 == 0
        if partial:
            del marks["s2"]
        phone = i <= N_PHONE[letter]
        staff = i > N_PHONE[letter] - OVERLAP[letter]
        rows.append(
            dict(
                seat=f"{letter}{i:03}",
                packet=i,
                expected=values,
                marks=marks,
                route="both" if phone and staff else "phone" if phone else "staff",
                review=i in AMBIGUOUS[letter],
                partial=partial,
            )
        )
    return rows


class Room(Study):
    def __init__(self, letter, n, seed):
        self.name = letter
        self.rows = make_plan(letter, n, seed)
        self.n = n
        self.hybrid = letter in "CD"
        qs = [
            QuestionLinearScale(
                question_name=f"s{j}",
                question_text=label + "?",
                question_options=[1, 2, 3, 4, 5],
            )
            for j, label in enumerate(NAMES[: 6 if letter == "B" else 3])
        ]
        config = {}
        if self.hybrid:
            qs.append(
                QuestionFreeText(
                    question_name="followup",
                    question_text=(
                        "You rated clarity {{ s0.answer }}. Why?"
                        if letter == "C"
                        else "What would you change?"
                    ),
                )
            )
            config = {
                "survey": {
                    "paper": {
                        "allow_online_first": letter == "D",
                        "modes": {"followup": "online"},
                    }
                }
            }
        super().__init__(Survey(qs), config)
        self.photos = {}
        self.tokens = {}
        self.receipts = {}
        self.resume = {}
        self.receipt_history = []

    async def prepare(self):
        opts = dict(
            collection_mode="either",
            packets=self.n,
            page_size="letter" if self.name == "B" else "4x6",
        )
        f = verify(await self.client.post(self.root + "/paper-forms", json=opts))
        self.fid = f["uuid"]
        self.path = f"{self.root}/paper-forms/{self.fid}/batches"
        self.mobile = f"/paper/{self.fid}"
        self.pages = f["page_count"]
        assert self.pages == (2 if self.name == "B" else 1)
        assert f["online"] == (["followup"] if self.hybrid else [])
        self.doc = pdf.open(stream=base64.b64decode(f["pdf_base64"]), filetype="pdf")
        assert len(self.doc) == self.n * self.pages
        for index, page in enumerate(self.doc):
            packet = index // self.pages + 1
            sheet = index % self.pages + 1
            circles, _ = page_items(page)
            if sheet == 1:
                offset = 0
            assert len(circles) % 5 == 0 and circles
            pen = page.new_shape()
            for j, (x, y, r) in enumerate(circles):
                m = self.rows[packet - 1]["marks"].get(f"s{offset+j//5}")
                if j % 5 + 1 in (m if isinstance(m, list) else [m]):
                    pen.draw_circle((x, y), r * 0.82)
                    pen.finish(color=None, fill=(0.08, 0.11, 0.14))
            pen.commit()
            offset += len(circles) // 5
            if sheet == self.pages:
                assert offset == (6 if self.name == "B" else 3)
            if packet <= N_PHONE[self.name] or self.hybrid:
                pix = page.get_pixmap(
                    matrix=pdf.Matrix(2.8, 2.8), colorspace=pdf.csGRAY
                )
                image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                    pix.height, pix.width
                )
                qr = zxingcpp.read_barcode(image, formats=zxingcpp.BarcodeFormat.QRCode)
                assert qr and qr.text.split("#")[0].endswith(self.mobile)
                token, number = qr.text.split("#")[1].split(".")
                assert (
                    int(number) == sheet
                    and self.tokens.setdefault(packet, token) == token
                )
                self.photos[(packet, sheet)] = cv.imencode(
                    ".jpg",
                    np.rot90(image, (packet + sheet) % 4),
                    [cv.IMWRITE_JPEG_QUALITY, 89],
                )[1].tobytes()
        assert len(set(self.tokens.values())) == len(self.tokens)
        return self

    def stack(self, items):
        with pdf.open() as target:
            for packet, sheet in items:
                i = (packet - 1) * self.pages + sheet - 1
                target.insert_pdf(self.doc, from_page=i, to_page=i)
            return target.tobytes(garbage=3, deflate=True)

    async def phone(self, p, s, uid=None, data=None):
        resp = await self.client.post(
            self.mobile,
            data=dict(upload_id=str(uid or uuid4()), packet_token=self.tokens[p]),
            files={
                "file": (
                    "card.jpg",
                    data if data is not None else self.photos[p, s],
                    "image/jpeg",
                )
            },
        )
        if resp.status_code == 429 and os.getenv("EVENT_CANDIDATE"):
            assert resp.headers["Retry-After"] == "60"
            assert resp.headers["content-type"].startswith("text/html")
            assert "Return to upload" in resp.text
            assert f"{self.mobile}#{self.tokens[p]}.1" in resp.text
        if resp.status_code == 202:
            receipt = re.search(r'const endpoint="/api([^"]+)"', resp.text)[1]
            assert self.receipts.setdefault(receipt, (p, s)) == (p, s)
            return 202, receipt
        return resp.status_code, None

    async def read_receipt(self, url):
        result = verify(await self.client.get(url))
        assert set(result) == {"state", "title", "detail"}
        return result["state"]

    async def begin(self, p):
        return await self.client.post(
            self.mobile + "/online", data=dict(packet_token=self.tokens[p])
        )

    async def finish(self, p, repeat=False):
        first = await self.begin(p)
        assert first.status_code == 303, (self.name, p, first.status_code)
        if repeat:
            again = await self.begin(p)
            assert (
                again.status_code == 303
                and again.headers["location"] == first.headers["location"]
            )
        uid = UUID(first.headers["location"].split("attempt_uuid=")[1])
        row = self.rows[p - 1]
        opts = dict(attempt_uuid=uid, distribution_channel="link", respondent=None)
        async with session() as db:
            human = await db.scalar(
                select(HumanSurveyModel)
                .where(HumanSurveyModel.id == self.id)
                .options(
                    *[
                        selectinload(getattr(HumanSurveyModel, k))
                        for k in (
                            "owner",
                            "survey",
                            "agent_list_config",
                            "scenario_list",
                        )
                    ]
                )
            )
            tasks = BackgroundTasks()
            svc = AttemptService(db, AsyncMock(), tasks)
            opened = await svc.open(human, user_id=None, query_params={}, **opts)
            assert opened.status == "active" and opened.resumed
            page = opened.page
            served = []
            for _ in range(4):
                if not page.questions:
                    break
                names = [q["question_name"] for q in page.questions]
                served += names
                if "followup" in names and self.name == "C":
                    assert f'You rated clarity {row["expected"]["s0"]}.' in str(
                        page.questions
                    )
                vals = {
                    k: SimpleNamespace(answer=row["expected"][k], comment=None)
                    for k in names
                }
                advanced = await svc.advance(human, answers=vals, **opts)
                page = advanced.page
                if not page.has_more_questions:
                    break
            assert served == (["s2", "followup"] if row["partial"] else ["followup"]), (
                self.name,
                p,
                served,
            )
            await tasks()
            self.resume[p] = str(opened.response.uuid)
            row["served"] = served
