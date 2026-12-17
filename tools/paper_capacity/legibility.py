"""Independent PDF text and glyph checks at the legibility boundaries."""

from pathlib import Path
import json
import sys
import unicodedata
from collections import Counter
import pymupdf as fitz
from edsl import Survey, QuestionMultipleChoice
from edsl.surveys.paper import render_paper

cases = {
    "accent": ("¿Más café?", ["Sí", "No"], True),
    "decomposed": ("Cafe\u0301?", ["Tea", "Coffee"], True),
    "math": ("Is x ≥ 4?", ["Yes", "No"], True),
    "narrow": ("Good\u202fservice?", ["Yes", "No"], True),
    "emoji": ("Rating?", ["😃", "😞"], False),
    "chinese": ("服务如何？", ["好", "差"], False),
    "arabic": ("هل أعجبك؟", ["نعم", "لا"], False),
    "russian": ("Хорошо?", ["Да", "Нет"], False),
    "same": ("Pick", ["Bus", "  Bus"], False),
    "canonical": ("Pick", ["Café", "Cafe\u0301"], False),
}


def normal(s):
    return " ".join(unicodedata.normalize("NFC", s).split())


def audit(out):
    records = []
    out.mkdir(exist_ok=True, parents=True)
    for size in ("4x6", "5x7", "half-letter", "a5", "a4", "letter"):
        for name, (text, opts, ok) in cases.items():
            survey = Survey(
                [
                    QuestionMultipleChoice(
                        question_name="q", question_text=text, question_options=opts
                    )
                ]
            )
            try:
                raw, layout = render_paper(
                    survey,
                    "Menu",
                    code="EP1:demo",
                    humanize_schema={"survey": {"paper": {"page_size": size}}},
                )
                with fitz.open(stream=raw, filetype="pdf") as document:
                    visible = normal(document[0].get_text())
                    complete = all(normal(x) in visible for x in [text, *opts])
                    unambiguous = len(set(map(normal, opts))) == len(opts)
                state = "printed" if complete and unambiguous else "loss"
                detail = visible[:190]
                if size == "4x6":
                    (out / (name + ".pdf")).write_bytes(raw)
            except ValueError as e:
                state = "blocked"
                detail = str(e)
            records.append(
                dict(
                    size=size,
                    case=name,
                    state=state,
                    expected="printed" if ok else "blocked",
                    detail=detail,
                )
            )
    (out / "metrics.json").write_text(json.dumps(records, ensure_ascii=False, indent=2))
    print(Counter((x["case"], x["state"]) for x in records))


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
