"""In-process Coopr test fixture. Real PostgreSQL sessions and real scans. No provider."""

import os, json
from uuid import uuid4
from types import SimpleNamespace
from unittest.mock import AsyncMock
from dotenv import load_dotenv

os.environ["OPENAI_API_KEY"] = ""
os.environ["HUMAN_SURVEY_BACKGROUND_INLINE"] = "true"
load_dotenv(".env.example")
if (
    os.environ["APP_DATABASE_PATH"]
    != "postgresql+asyncpg://johnhorton@/paper_lab_1216?host=/private/tmp/paper-postgres&port=59471"
) or os.getenv("APP_DATABASE_PATH_READ_ONLY"):
    raise RuntimeError("Use the isolated paper survey test database")
from fastapi import FastAPI, BackgroundTasks
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select, text
from sqlalchemy.orm import selectinload
from app.database.database import database
from app.crud import human_surveys as crud
from app.helpers.human_surveys.human_survey_response_processor import (
    HumanSurveyResponseProcessor as RP,
)
from app.helpers.human_surveys.attempt_service import AttemptService
from app.routers.human_surveys_paper import router, owner_routes
from app.models.orm import (
    UserModel,
    ObjectsModel,
    HumanSurveyModel,
)
import cv2

cv2.setNumThreads(2)
crud.fire_callbacks = AsyncMock()
session = database.get_db_context


def verify(resp, code=200):
    assert resp.status_code == code, (resp.status_code, resp.text[:280])
    return resp.json()


class Study:
    def __init__(self, survey, schema):
        self.survey = survey
        self.schema = schema or {}

    async def __aenter__(self):
        async with session() as db:
            assert (
                await db.scalar(text("select current_database()")) == "paper_lab_1216"
            )
            user = UserModel(hashed_password="x", username="test" + uuid4().hex[:10])
            db.add(user)
            await db.flush()
            obj = ObjectsModel(
                owner_id=user.id,
                object_type="survey",
                json_string=json.dumps(self.survey.to_dict()),
            )
            db.add(obj)
            await db.flush()
            live = HumanSurveyModel(
                owner_id=user.id,
                survey_id=obj.id,
                name="Seminar",
                humanize_schema=self.schema,
            )
            db.add(live)
            await db.commit()
            self.uid = user.id
            self.id = live.id
            self.root = f"/pilot/{live.uuid}"
        app = FastAPI()
        app.include_router(
            owner_routes(lambda: self.uid), prefix="/pilot/{human_survey_uuid}"
        )
        app.include_router(router)
        self.client = AsyncClient(
            transport=ASGITransport(app), base_url="http://127.0.0.1:59525", timeout=90
        )
        return self

    async def __aexit__(self, *args):
        await self.client.aclose()

    async def send(self, data, uid=None, phone=False):
        f = (
            ("photo.jpg", data, "image/jpeg")
            if data.startswith(b"\xff\xd8")
            else ("stack.pdf", data, "application/pdf")
        )
        args = {"upload_id": str(uid or uuid4())}
        if not phone:
            args["form_uuid"] = self.fid
        return await self.client.post(
            "/paper/" + self.fid if phone else self.root + "/paper-scans",
            data=args,
            files={"file": f},
        )

    async def batches(self):
        return verify(await self.client.get(self.path))

    async def online(self, answers):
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
            service = AttemptService(db, AsyncMock(), tasks)
            opts = dict(
                attempt_uuid=uuid4(), distribution_channel="link", respondent=None
            )
            opened = await service.open(human, user_id=None, query_params={}, **opts)
            assert opened.status == "active", opened.status
            key = str(opened.response.uuid)
            page = opened.page
            seen = []
            for _ in range(len(answers) + 2):
                if not page.questions:
                    break
                names = [q["question_name"] for q in page.questions]
                seen += names
                values = {
                    k: SimpleNamespace(answer=answers[k], comment=None) for k in names
                }
                advanced = await service.advance(human, answers=values, **opts)
                page = advanced.page
                if not page.has_more_questions:
                    break
            else:
                raise AssertionError("online loop")
            await tasks()
            return key, seen

    async def results(self, source="all"):
        async with session() as db:
            rows = await crud.get_human_survey_responses(db, self.id, source=source)
            if not rows:
                return {}
            compiled = RP.compile_results(self.survey, RP.to_result_dicts(rows))
            raw = {
                str(r.uuid): {
                    v["question_name"]: v.get("question_presented")
                    for v in json.loads(r.json_string)
                }
                for r in rows
            }
            return {
                str(r.agent.traits["response_uuid"]): dict(
                    answers=dict(r.answer),
                    presented=raw[str(r.agent.traits["response_uuid"])],
                    interface=r.agent.traits.get("collection_interface"),
                )
                for r in compiled
            }

    def events(self):
        return [
            str(c.args[1])
            for c in crud.fire_callbacks.await_args_list
            if c.args and c.args[0] == self.id
        ]
