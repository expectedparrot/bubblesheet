"""Regenerate the README samples with an installed BubbleSheet and Poppler's pdftocairo.

Run python example/build_gallery.py from the checkout. Uses only fictional data.
"""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import pymupdf
from edsl import QuestionCheckBox, QuestionDropdown, QuestionFreeText, QuestionMultipleChoice, QuestionNumerical, Survey

from bubblesheet import grids, series
from bubblesheet.sheets import SUPPORTED

HERE = Path(__file__).resolve().parent
DEMO = HERE / "quickstart"
OUT = HERE.parent / "docs" / "gallery"
MM = 72 / 25.4
INK = (0.03, 0.22, 0.57)
GROUPS = {
    "choices": {"sales": "Multiple choice\nor dropdown", "size": None, "shortage": "Yes or no",
                "extras": "Checkboxes", "fixed": "Top K"},
    "grids": {"shifts": "Matrix", "values": "Ranking", "view": "Likert scale", "confidence": "Linear scale"},
    "numbers": {"share": "Numerical", "spend": "Budget", "forecast": "Distribution", "cups": "Demand"},
    "fields": {"substitutes": "List", "trade": "Dictionary", "drink": "One + Other", "factors": "Many + Other"},
    "drawing": {"graph": "Diagram", "explain": "Free text"},
}


def make_inputs(folder):
    survey = Survey.from_dict(json.loads((DEMO / "types-survey.json").read_text()))
    questions = {q.question_name: q for q in survey.questions}
    for q in [
        QuestionMultipleChoice(question_name="sales", question_text="A cafe sells 40 cups at $3 each. What is its revenue?",
                               question_options=["$40", "$80", "$120", "$160"]),
        QuestionDropdown(question_name="size", question_text="Which cup size do you usually order?",
                         question_options=["Small", "Medium", "Large"]),
        QuestionCheckBox(question_name="extras", question_text="Which extras would you pay for?",
                         question_options=["Oat milk", "Extra shot", "Syrup", "Whipped cream"]),
        QuestionNumerical(question_name="share", question_text="Three of eight customers order tea. What percentage is that?",
                          min_value=0, max_value=100),
        QuestionFreeText(question_name="explain", question_text="Why does the price of coffee change in your graph?"),
    ]:
        questions[q.question_name] = q
    ordered = [questions[n] for group in GROUPS.values() for n in group]
    assert {q.question_type for q in ordered} == SUPPORTED and len(ordered) == len(SUPPORTED)
    key = json.loads((DEMO / "types-key.json").read_text())
    key.update(sales="$120", share={"value": 37.5, "tolerance": 1})
    for name, data in {
        "survey": Survey(ordered).to_dict(), "roster": [{"id": "D01", "name": "Example student"}],
        "rulers": {"share": {"ruler_ticks": False, "ruler_decimals": 1}}, "lines": {"explain": 2}, "key": key,
    }.items():
        (folder / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")
    return key


def xy(x, y):
    return (x * MM, y * MM)


def write(page, x, y, text):
    page.insert_text(xy(x, y), text, fontname="heit", fontsize=14, color=INK)


def mark_x(page, x, y):
    for d in (-2, 2):
        page.draw_line(xy(x-2, y-d), xy(x+2, y+d), width=1.8, color=INK)


def fill(page, q, answers):
    n = q["name"]
    if n == "graph":
        x, y = q["boxes"][0]["left"], q["boxes"][0]["start"]
        for a, b, c, d, label in [(26, 12, 148, 66, "Demand"), (28, 69, 146, 24, "Supply before"),
                                   (28, 55, 146, 10, "Supply after")]:
            page.draw_line(xy(x+a, y+b), xy(x+c, y+d), width=1.8, color=INK)
            write(page, x+c+2, y+d+1, label)
    elif n == "explain":
        y = q["regions"][0]["start"]
        write(page, 21, y+7, "Roasting costs more, so firms supply fewer cups at each price.")
        write(page, 21, y+16, "With demand unchanged, the new equilibrium price is higher.")
    elif n == "share":
        (x, y), (end, _) = q["bubbles"][0], q["bubbles"][-1]
        mark_x(page, x + (end-x)*.375, y)
    elif q["type"] in series.TYPES:
        for i, v in enumerate(series.encode(q, answers[n])):
            scale = series.ruler(q, i)
            mark_x(page, *scale["bubbles"][scale["options"].index(v)])
    else:
        if q["type"] in grids.TYPES:
            indexes = grids.encode(q, answers[n])
        else:
            indexes = [q["options"].index(v) for v in answers.get(n, [])]
        for i in indexes:
            x, y = q["bubbles"][i]
            if q["multi"]:
                page.draw_rect((*xy(x-2.2, y-2.2), *xy(x+2.2, y+2.2)), color=INK, fill=INK)
            else:
                page.draw_circle(xy(x, y), 2.2 * MM, color=INK, fill=INK)
        text = {"drink": ["Hot chocolate"], "factors": ["Quiet seating"],
                "substitutes": ["Black tea", "Hot cocoa"], "trade": ["3", "3"]}
        for box, value in zip(q.get("boxes", []), text.get(n, [])):
            write(page, box["left"]+4, box["start"]+7.5, value)


def render_group(folder, doc, questions, name, labels):
    # Keep every EDSL type in the exam, but show shared paper formats only once.
    labels = {n: label for n, label in labels.items() if label}
    rows = [questions[n].get("regions", [questions[n]])[0] for n in labels]
    height = sum(r["bottom"]-r["top"] for r in rows)
    with pymupdf.open() as excerpt:
        page = excerpt.new_page(width=231*MM, height=height*MM)
        page.draw_rect((0, 0, 42*MM, height*MM), color=None, fill=(.91, .96, .94))
        y = 0
        for label, row in zip(labels.values(), rows):
            h = row["bottom"]-row["top"]
            clip = pymupdf.Rect(14*MM, (row["top"]+1.7)*MM, 202*MM, row["bottom"]*MM)
            area = pymupdf.Rect(43*MM, (y+1.7)*MM, 231*MM, (y+h)*MM)
            page.show_pdf_page(area, doc, row["page"]-1, clip=clip)
            page.insert_text(xy(3.5, y+7), label, fontname="hebo", fontsize=12, color=(.03, .32, .27))
            page.draw_line(xy(0, y), xy(231, y), width=.9, color=(.68, .79, .76))
            y += h
        excerpt.save(folder / "excerpt.pdf")
    subprocess.run(["pdftocairo", "-png", "-singlefile", "-scale-to", "1680",
                    folder / "excerpt.pdf", OUT / name], check=True)


def build(folder):
    OUT.mkdir(exist_ok=True, parents=True)

    def cli(*args):
        out = subprocess.check_output([sys.executable, "-m", "bubblesheet.cli", *args, "--project", folder])
        return json.loads(out)["data"]

    key = make_inputs(folder)
    cli("setup", "--no-upload-survey", "--no-handout", "--title", "Coffee markets and consumer choice",
        "--survey", folder / "survey.json", "--roster", folder / "roster.json", "--key", folder / "key.json",
        "--lines", folder / "lines.json", "--rulers", folder / "rulers.json", "--diagrams", DEMO / "types-diagrams.json")
    layout = json.loads((folder / "sheets/layout.json").read_text())
    items = {q["name"]: q for q in layout["questions"]}
    answers = dict(key, sales=["$120"], size=["Medium"], shortage=["Yes"], extras=["Oat milk", "Extra shot"],
                   view=["Agree"], confidence=[4], drink=["Other"], factors=["Price", "Other"], values=key["values"]["order"])
    with pymupdf.open(folder / "sheets/sheets.pdf") as doc:
        for q in items.values():
            fill(doc[q["page"]-1], q, answers)
        doc.save(OUT / "completed.pdf", garbage=4, deflate=True)
        for name, labels in GROUPS.items():
            render_group(folder, doc, items, name, labels)
    cli("read", OUT / "completed.pdf")
    result, = json.loads((folder / "results/results.json").read_text())
    assert result["score"] == result["out_of"] == len(key), result["wrong"]
    assert set(result["needs_review"]) <= {"drink", "factors"}, result["needs_review"]
    print(f"Verified {len(items)} types and {len(key)} keyed answers.")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        build(Path(tmp))
