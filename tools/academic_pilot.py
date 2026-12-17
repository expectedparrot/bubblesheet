"""Run against a disposable Coopr development database. See docs/cli.md.

The adapter seeds private Humanize objects locally, exercises real registration,
upload and scan routes, and reads back EDSL Results. No EP account is used.
"""

import asyncio
import base64
import json
import random
from pathlib import Path
from uuid import uuid4
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker
from edsl import Survey
from edsl.surveys.paper_fill import fill_pdf
from PyPDF2 import PdfReader, PdfWriter
from app.crud import human_surveys as crud
from app.database.database import database
from app.helpers.human_surveys.human_survey_response_processor import (
    HumanSurveyResponseProcessor as RP,
)
from app.models.orm import HumanSurveyModel, ObjectsModel, UserModel
from app.routers.human_surveys_paper import owner_routes
from bubblesheet import prepare, register, sync, grade
from bubblesheet.storage import load

pytest_plugins = ["tests.db.conftest"]


@pytest.mark.anyio
async def test_class(tmp_path, async_session, monkeypatch):
    ex = Path(__file__).resolve().parents[1] / "example/quickstart"
    root = tmp_path / "assignment"
    students = [dict(id=f"{i:03d}", name=f"Student {i}") for i in range(6)]
    key = load(ex / "key.json")
    prepare(
        root,
        ex / "survey.json",
        students,
        key,
        title="Economics quiz",
        versions=2,
        seed=33,
        shuffle_questions=True,
        shuffle_options=True,
        sample=4,
    )
    exam = load(root / "exam.json")
    assert len(exam["versions"]) == 2
    monkeypatch.setattr(crud, "fire_callbacks", AsyncMock())
    loop = asyncio.get_running_loop()
    async with async_session() as outer, outer.begin() as tx:
        sessions = async_sessionmaker(
            await outer.connection(),
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        monkeypatch.setattr(database, "get_db_context", sessions)
        async with sessions() as db:
            user = UserModel(hashed_password="x", username="u" + uuid4().hex[:10])
            db.add(user)
            await db.commit()

        async def local_db():
            async with sessions() as db:
                yield db

        app = FastAPI()
        app.dependency_overrides[database.get_db] = local_db
        app.include_router(owner_routes(lambda: user.id), prefix="/pilot/{human_survey_uuid}")
        live = {}
        async with AsyncClient(transport=ASGITransport(app), base_url="http://local") as http:

            def call(coro):
                return asyncio.run_coroutine_threadsafe(coro, loop).result(30)

            async def create(survey, kw):
                async with sessions() as db:
                    obj = ObjectsModel(
                        owner_id=user.id,
                        object_type="survey",
                        json_string=json.dumps(survey.to_dict()),
                    )
                    db.add(obj)
                    await db.flush()
                    human = HumanSurveyModel(
                        owner_id=user.id,
                        survey_id=obj.id,
                        name=kw["human_survey_name"],
                        humanize_schema=kw["humanize_schema"],
                    )
                    db.add(human)
                    await db.commit()
                    live[str(human.uuid)] = (survey, human.id)
                    return dict(
                        uuid=str(human.uuid),
                        admin_url="http://local/home/human-surveys/" + str(human.uuid),
                    )

            async def results(uid):
                survey, hid = live[uid]
                async with sessions() as db:
                    rows = await crud.get_human_survey_responses(db, hid)
                    return RP.compile_results(survey, RP.to_result_dicts(rows))

            class Local:
                def create_human_survey(self, survey, **kw):
                    return call(create(survey, kw))

                def create_paper_form(self, uid, filename, **kw):
                    r = call(http.post(f"/pilot/{uid}/paper-forms/variants", json=kw))
                    assert r.status_code == 200, r.text[:400]
                    form = r.json()
                    Path(filename).write_bytes(base64.b64decode(form.pop("pdf_base64")))
                    return form

                def get_paper_batches(self, uid, fid):
                    return call(http.get(f"/pilot/{uid}/paper-forms/{fid}/batches")).json()

                def get_human_survey_responses(self, uid):
                    return call(results(uid))

            client = Local()
            state = await asyncio.to_thread(register, root, client=client)
            assert len(live) == 1
            uid = state["survey_uuid"]
            assert state["packets"] == 6
            marks = []
            for vid in state["versions"]:
                survey = Survey.load(str(root / vid / "survey.ep"))
                for i in range(3):
                    row = {q.question_name: key[q.question_name] for q in survey.questions}
                    for q in survey.questions[:i]:
                        row[q.question_name] = next(
                            opt for opt in q.question_options if opt != key[q.question_name]
                        )
                    marks.append(row)
            stack = root / "submitted.pdf"
            fill_pdf(root / "registered.pdf", marks, stack)
            pages = PdfReader(stack).pages
            mixed = PdfWriter()
            assert len(pages) == state["sheets"]
            order = list(range(len(pages)))
            random.Random(53).shuffle(order)
            for index in order:
                mixed.add_page(pages[index])
            with stack.open("wb") as f:
                mixed.write(f)
            r = await http.post(
                f"/pilot/{uid}/paper-scans",
                data=dict(form_uuid=state["form_uuid"], upload_id=str(uuid4())),
                files={"file": ("stack.pdf", stack.read_bytes())},
            )
            assert r.status_code == 202, r.text[:300]
            got = await asyncio.to_thread(sync, root, client=client)
            assert got["accepted"] == 6, got
            rows = await results(uid)
            assert len(rows) == 6
            assert {r.scenario["paper_version"] for r in rows} == {"V001", "V002"}
            for row in rows:
                order = row.scenario["paper_question_order"]
                assert len(order) == 4
                assert {k for k, v in row.answer.items() if v is not None} == set(order)
            assert grade(root)["graded"] == 6
            scores = load(root / "reports/scores.json")["students"]
            for s in scores:
                assert s["earned"] == 5 - s["packet"], s
            print([(x["id"], x["version"], x["packet"], x["earned"]) for x in scores])
            # One run with per-student numbers, different packet lengths and
            # handwritten fields. The answer-only gain must never be registered.
            root = tmp_path / "personal"
            prompts = load(ex / "personalized.json")
            prompts[-1]["question_text"] += " {{ scenario.context }}"
            scenarios = load(ex / "scenarios.json")
            for i, row in enumerate(scenarios):
                row["context"] = "Explain your assumptions. " * (55 if i == 1 else 1)
            prepare(
                root,
                prompts,
                ex / "roster.json",
                load(ex / "personalized-key.json"),
                title="Personal quiz",
                scenarios=scenarios,
                unique=True,
                seed=42,
                shuffle_options=True,
            )
            personal = await asyncio.to_thread(register, root, client=client)
            assert len(live) == 2 and personal["packets"] == 3
            assert personal["sheets"] > 3, personal
            uid = personal["survey_uuid"]
            rows = [
                dict(surplus=gain, price="It stays the same", explain="Both sides")
                for gain in (80, 60, 90)
            ]
            filled = root / "completed.pdf"
            fill_pdf(root / "registered.pdf", rows, filled)
            pages = PdfReader(filled).pages
            assert len(pages) == personal["sheets"]

            # Start with only the last page of the longer packet.
            async def send(indices):
                pdf = PdfWriter()
                for index in indices:
                    pdf.add_page(pages[index])
                out = root / "stack.pdf"
                with out.open("wb") as f:
                    pdf.write(f)
                r = await http.post(
                    f"/pilot/{uid}/paper-scans",
                    data=dict(form_uuid=personal["form_uuid"], upload_id=str(uuid4())),
                    files={"file": ("stack.pdf", out.read_bytes())},
                )
                assert r.status_code == 202, r.text[:300]

            await send([-1])
            batches_url = f"/pilot/{uid}/paper-forms/{personal['form_uuid']}/batches"
            receipt = (await http.get(batches_url)).json()[0]["pages"][0]
            assert receipt["version"] == "V003" and receipt["missing"] == list(
                range(1, len(pages) - 2)
            ), receipt
            await send(list(reversed(range(len(pages) - 1))))
            check = await asyncio.to_thread(sync, root, client=client)
            assert check["pending"] == 3 and check["accepted"] == 0, check
            batches = (await http.get(batches_url)).json()
            for batch in batches:
                for i, page in enumerate(batch["pages"]):
                    if page["status"] != "review":
                        continue
                    version = page["version"]
                    packet = int(version[1:]) - 1
                    assert page["version_packet"] == 1
                    assert {field["name"] for field in page["fields"]} == set(rows[packet])
                    reviewed = await http.post(
                        f"{batches_url}/{batch['uuid']}/{i}", json={"answers": rows[packet]}
                    )
                    assert reviewed.status_code == 200, reviewed.text[:300]
            assert (await asyncio.to_thread(sync, root, client=client))["accepted"] == 3
            for result in await results(uid):
                n = int(result.scenario["paper_version"][1:]) - 1
                params = result.scenario["paper_parameters"]
                assert "gain" not in params and "owner_id" not in params
                assert (
                    params["value"] - params["cost"]
                    == result.answer["surplus"]
                    == rows[n]["surplus"]
                )
                assert (
                    str(params["value"])
                    in result["question_to_attributes"]["surplus"]["question_text"]
                )
            assert grade(root)["pending"] == 3
            marks = {r["ref"]: 2 for r in load(root / "reports/review.json")}
            assert grade(root, marks=marks)["graded"] == 3
            assert all(r["earned"] == 7 for r in load(root / "reports/scores.json")["students"])
        await tx.rollback()
