"""Serve the paper routes on loopback for a temporary local browser test."""

import asyncio
import sys
import os
from pathlib import Path
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, FileResponse
from survey_fixture import Study, owner_routes, router
from edsl import Survey, QuestionYesNo, QuestionFreeText, QuestionCheckBox


async def main():
    assert os.environ["APP_DOMAIN"] == "http://127.0.0.1:59591"
    out = Path(sys.argv[1])
    survey = Survey(
        [
            QuestionYesNo(
                question_name="stay", question_text="Were the examples useful?"
            ),
            QuestionCheckBox(
                question_name="topics",
                question_text="What should we cover next?",
                question_options=["Data", "Policy", "Methods"],
            ),
            QuestionFreeText(
                question_name="suggestion", question_text="One suggestion?"
            ),
        ]
    )
    cfg = {
        "questions": {"suggestion": {"optional": True}, "topics": {"optional": True}},
        "survey": {"paper": {"page_size": "4x6", "collection_mode": "self_upload"}},
    }
    async with Study(survey, cfg) as study:
        app = FastAPI()
        uid = study.root.split("/")[-1]
        app.include_router(
            owner_routes(lambda: study.uid),
            prefix="/api/human-surveys/{human_survey_uuid}",
        )
        app.include_router(router, prefix="/api")

        @app.get("/collect")
        @app.get("/responses")
        def html():
            return HTMLResponse(
                f"""<!doctype html><html lang=en><meta charset=utf-8>
                <meta name="viewport" content="width=device-width,initial-scale=1">
                <link rel="stylesheet" href="/panel.css"><body data-id="{uid}" style="max-width:960px;margin:auto;padding:12px">
                <main id="root"></main><script src="/panel.js"></script></html>"""
            )

        @app.get("/panel.js")
        def js():
            return FileResponse(out / "panel.js")

        @app.get("/panel.css")
        def css():
            return FileResponse(out / "panel.css")

        @app.get("/checks")
        async def checks():
            return {
                "answers": [x["answers"] for x in (await study.results()).values()],
                "callbacks": len(study.events()),
            }

        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=59591, log_level="warning")
        )

        @app.post("/finish")
        async def finish():
            server.should_exit = True
            return {}

        async def stop():
            await asyncio.sleep(1200)
            server.should_exit = True

        stopper = asyncio.create_task(stop())
        await server.serve()
        stopper.cancel()


if __name__ == "__main__":
    asyncio.run(main())
