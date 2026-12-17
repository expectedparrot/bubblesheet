"""Render survey fixtures using the installed EDSL and validate via Coopr."""

import functools
import os
from pathlib import Path
import cv2
import pypdfium2 as pdfium
from dotenv import load_dotenv

load_dotenv(Path(os.getenv("COOPR_BACKEND", ".")) / ".env.example")
from edsl import Survey, QuestionYesNo, QuestionLinearScale, QuestionCheckBox
from edsl.surveys.paper import render_paper
from app.helpers.human_surveys.paper import evaluate
from app.helpers.human_surveys.paper_scanner import read_batch
from app.models.humanize_schema_models import HumanizeSchema

SIZES = ("4x6", "5x7", "half-letter", "a5", "letter", "a4")
TOPICS = ["Data", "AI", "Jobs"]
CODE = "https://example.org/api/paper/f53ed64c-3766-4904-8f49-f93ed616da9f"
cv2.setNumThreads(1)


@functools.lru_cache(None)
def form(size):
    survey = Survey(
        [
            QuestionYesNo(
                question_name="attend", question_text="Did you attend the talk?"
            ),
            QuestionLinearScale(
                question_name="rating",
                question_text="Was it clear?",
                question_options=[1, 2, 3, 4, 5],
                option_labels={1: "Not at all", 5: "Very"},
            ),
            QuestionCheckBox(
                question_name="topics",
                question_text="Topics for next time? (Optional)",
                question_options=TOPICS,
            ),
        ]
    )
    survey.add_skip_rule("rating", "{{ attend.answer }} == 'No'")
    schema = {
        "survey": {"paper": {"page_size": size}},
        "questions": {"topics": {"optional": True}, "rating": {"optional": True}},
    }
    pdf, layout = render_paper(
        survey, "Talk feedback", code=CODE, phone_upload=True, humanize_schema=schema
    )
    with pdfium.PdfDocument(pdf) as doc:
        assert len(doc) == 1
        page = doc[0]
        bitmap = page.render(scale=1480 / page.get_height(), grayscale=True)
        base = bitmap.to_numpy().reshape(bitmap.height, bitmap.width).copy()
        bitmap.close()
        page.close()
    return base, layout, survey, HumanizeSchema.model_validate(schema)


def recognize(data, size):
    _, layout, survey, schema = form(size)
    page = read_batch(data, layout, CODE, single=True)[0]
    if page.get("status") == "rejected":
        return None, {"page": page["reason"]}
    _, rules = evaluate(survey, schema, page["answers"])
    return page["answers"], {**page["issues"], **rules}
