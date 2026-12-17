"""Anonymous restaurant feedback, one independent response per photographed card."""
from collections import Counter
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from . import comment_card, humanize, reader, sheets, writing
from .native import save_survey


def _prepare(pr, card):
    from edsl import QuestionFileUpload, QuestionFreeText, QuestionLinearScale, Survey

    ratings = [QuestionLinearScale(question_name=q["name"], question_text=q["text"],
                                   question_options=[1, 2, 3, 4, 5], option_labels={1: "Poor", 5: "Excellent"})
               for q in card["questions"]]
    paper = Survey([*ratings, QuestionFreeText(question_name="comment", question_text=card.get("prompt", comment_card.PROMPT))])
    greeting = ("Thanks for visiting " + card["title"] + "! " if card.get("counter") else "Thank you for dining with us! ")
    upload = Survey([QuestionFileUpload(
        question_name="page_1",
        question_text=greeting + "Lay your card flat and upload one photo showing all four "
                      "corner squares. Please keep receipts, payment details and people out of the picture.")])
    pr.root.mkdir(parents=True, exist_ok=True, mode=0o700)
    save_survey(paper.to_dict(), pr.path("survey.ep"))
    save_survey(upload.to_dict(), pr.path("upload", "upload_survey.ep"))
    pr.save(upload.to_dict(), "upload", "upload_survey.json")
    style = ("color: #242424; font: 1.1rem/1.5 system-ui, sans-serif;" if card.get("counter") else
             "color: #183e33; font: 1.2rem/1.45 Georgia, serif;")
    pr.save({"survey": {"custom_css": ".edsl-question-text { " + style + " }"}}, "upload", "humanize.json")
    pr.save(card, "feedback.json")


def _deploy(pr, card):
    if "humanize" not in card:
        uid, details = humanize.deploy(pr.load("upload", "upload_survey.json"), None,
                                       card["title"] + " | Guest comment card",
                                       schema=pr.load("upload", "humanize.json"))
        card["humanize"] = {"uuid": uid, "url": details.get("respondent_url")}
        _shared_url(card)
        pr.save(card, "feedback.json")


def _shared_url(card):
    link = card["humanize"]
    url = urlsplit(link.get("url") or "")
    if (url.scheme != "https" or url.netloc not in ("expectedparrot.com", "www.expectedparrot.com")
            or url.path != f"/respond/human-surveys/{link['uuid']}" or url.query or url.fragment):
        sheets.die("Expected a shared Humanize respondent URL for this card.")
    return link["url"]


def status(pr):
    card = pr.load("feedback.json")
    data = dict(project=str(pr.root), title=card["title"], questions=[q["text"] for q in card["questions"]],
                survey=str(pr.path("survey.ep")), upload_survey=str(pr.path("upload", "upload_survey.ep")),
                printable=str(pr.path("card.pdf")), letter=str(pr.path("letter.pdf")))
    if pr.path("press.pdf").exists():
        data["press"] = str(pr.path("press.pdf"))
    if pr.path("results", "cards.json").exists():
        data["cards"] = len(pr.load("results", "cards.json"))
        data["report"] = str(pr.path("results", "report.html"))
    if card.get("humanize"):
        data["upload_url"] = _shared_url(card)
    data["next_steps"] = ["Print at actual size. Read one card per image or PDF page with feedback --read PATH."]
    if data.get("upload_url"):
        data["next_steps"].append("Download submitted cards with feedback --fetch.")
    else:
        data["next_steps"].append("Use feedback --deploy to create a shared upload link and print its QR.")
    return data


def run(args, pr):
    card = pr.load("feedback.json")
    if any(pr.path(f).exists() for f in ("course.json", "project.json", "roster.json", "survey.json")):
        sheets.die("Use a separate project for guest comment cards.")
    if not (args.read or args.fetch) and any([args.location, args.date, args.shift, args.server]):
        sheets.die("Use batch details with --read or --fetch.")
    if args.fetch or args.read or args.model:
        if card is None:
            sheets.die("Prepare the card first with feedback --title NAME.")
        if args.title or args.question or args.deploy or args.counter is not None:
            sheets.die("Prepare or deploy a card separately from reading or summarizing it.")
        return collect(args, pr, card)
    title = args.title if args.title is not None else (card or {}).get("title", "Olive & Fig")
    labels = args.question or ([q["text"] for q in card["questions"]] if card else comment_card.DEFAULT)
    counter = args.counter if args.counter is not None else (card or {}).get("counter")
    draft = comment_card.layout(" ".join(title.split()), [" ".join(s.split()) for s in labels], counter)
    if not card:
        if pr.root.exists() and any(pr.root.iterdir()):
            sheets.die("Choose a new or empty --project folder for guest feedback.")
    elif any(draft[k] != card.get(k) for k in draft):
        if card.get("humanize") or pr.path("results", "cards.json").exists():
            sheets.die("Start a new project to change a card after deployment or scanning.")
        card = None
    if not card:
        _prepare(pr, draft)
        card = draft
    if args.deploy:
        _deploy(pr, card)
    url = _shared_url(card) if card.get("humanize") else None
    comment_card.render(card, pr.path("card.pdf"), url)
    comment_card.render(card, pr.path("letter.pdf"), url, two_up=True)
    comment_card.render(card, pr.path("press.pdf"), url, press=True)
    return status(pr), []


BATCH = ("date", "location", "shift", "server")


def _scan(image, card, out):
    if image is None:
        return None, "unreadable image"
    page, problem = reader.straighten(image, card, single_card=True)
    if problem:
        return None, problem
    questions = card["questions"]
    scores = reader.bubble_scores(reader.darkness_map(page, card), card, questions)
    decisions = reader.classify_page(scores, questions)
    ratings, review = {}, {}
    for name, (selected, issue, candidates) in decisions.items():
        if len(candidates) > 1:
            issue = "multiple marks"
        ratings[name] = selected[0]+1 if selected and not issue else None
        if issue:
            review[name] = issue
    record = dict(ratings=ratings, review=review, text=None,
                  image=writing.crop(page, card["comment"], reader.PX, out))
    if review:
        region = dict(left=6, right=96, start=38, bottom=questions[-1]["bubbles"][0][1]+4)
        record["marks"] = writing.crop(page, region, reader.PX, out)
    return record, None


def _photos(args, pr, card, warnings):
    """Keep different physical copies distinct. Re-importing the same batch is idempotent."""
    if args.read:
        for item in args.read:
            path = Path(item).resolve()
            folder = path if path.is_dir() else path.parent
            for source, image in reader.iter_pages([item]):
                yield source, f"local:{folder/source}", image
    if args.fetch:
        if not card.get("humanize"):
            sheets.die("Deploy the shared upload form before fetching guest cards.")
        rows = list(humanize.fetch(card["humanize"]["uuid"]))
        with TemporaryDirectory(dir=pr.root) as tmp:
            manifest, failed = humanize.save_uploads(rows, tmp)
            warnings.extend(failed)
            seen, occurrences = set(), Counter()
            for name, meta in manifest.items():
                index = meta["response"]
                if index in seen:
                    warnings.append(f"Response {index} has multiple uploads. Only the first photo was used.")
                    continue
                seen.add(index)
                row = rows[index-1]
                agent = row.get("agent") if hasattr(row, "get") else getattr(row, "agent", None)
                uid = getattr(agent, "name", None)
                image = reader.load_image(Path(tmp)/name)
                if not uid and image is not None:
                    # ScenarioList fallbacks can lack response IDs and change order.
                    fingerprint = sha256(image.tobytes()).digest()
                    occurrences[fingerprint] += 1
                    uid = f"copy-{occurrences[fingerprint]}"
                yield f"Upload {index}", f"humanize:{uid}", image
            if len(seen) < len(rows):
                warnings.append(f"{len(rows)-len(seen)} submissions had no downloadable photo.")


def _analyze(pr, records, model):
    out = pr.path("results")
    for row in records:
        if row["text"] is None:
            response = writing.ask(model, "Transcribe this guest comment verbatim in its original language. "
                                   "Use [illegible] for uncertain words and an empty string for a blank card. "
                                   "Return only JSON with a string field text.", {}, writing.verified(out, row["image"]))
            if not isinstance(response.get("text"), str):
                sheets.die("Expected a guest comment transcript.")
            row.update(text=response["text"].strip(), model=model)
            pr.save(records, "results", "cards.json")
    texts = [r["text"] for r in records if r["text"]]
    if not texts:
        return ""
    response = writing.ask(model, "Briefly summarize compliments and concerns for the restaurant manager. "
                           "Distinguish repeated themes from individual remarks, omit names and never invent quotes. "
                           "Return only JSON with a string field summary.", texts)
    if not isinstance(response.get("summary"), str):
        sheets.die("Expected a summary of guest comments.")
    return response["summary"]


def collect(args, pr, card):
    if args.date:
        try:
            date.fromisoformat(args.date)
        except ValueError:
            sheets.die("Use YYYY-MM-DD for the service date.")
    records = pr.load("results", "cards.json", default=[])
    previous = len(records)
    known = {r["id"] for r in records}
    out = pr.path("results")
    out.mkdir(exist_ok=True, mode=0o700)
    warnings, rejected = [], []
    skipped = 0
    for source, channel, image in _photos(args, pr, card, warnings):
        digest = sha256(channel.encode())
        if image is not None:
            digest.update(image.tobytes())
        key = digest.hexdigest()
        if key in known:
            skipped += 1
            continue
        result, why = _scan(image, card, out)
        if why:
            rejected.append({"source": source, "problem": why})
            continue
        known.add(key)
        records.append(dict(result, id=key, source=source, **{k: getattr(args, k) for k in BATCH}))
    added = len(records) - previous
    if rejected:
        warnings.append(f"{len(rejected)} unreadable cards. Check unusable_inputs and retake each photo separately.")
    if not records:
        return dict(cards=0, added=0, unusable_inputs=rejected), warnings
    pr.save(records, "results", "cards.json")
    recap = pr.load("results", "recap.json", default={})
    if args.model:
        recap = dict(summary=_analyze(pr, records, args.model), count=len(records), model=args.model)
        pr.save(recap, "results", "recap.json")
    summary = recap.get("summary") if recap.get("count") == len(records) else None
    data = _report(pr, card, records, summary)
    if data["needs_review"]:
        warnings.append("Unclear marks are excluded from averages. Inspect the flagged rows in the report.")
    return dict(data, added=added, already_read=skipped, unusable_inputs=rejected), warnings


def _report(pr, card, records, summary):
    from html import escape

    out = pr.path("results")
    questions = {q["name"]: q["text"] for q in card["questions"]}
    review = []
    responses = []
    comments = []
    for index, r in enumerate(records, 1):
        responses.append([index, writing.cell(r["source"]), *(writing.cell(r[k]) for k in BATCH),
                          *(r["ratings"][k] for k in questions), writing.cell(r["text"]), r["image"]])
        scores = []
        for k, label in questions.items():
            if k in r["review"]:
                review.append([index, writing.cell(label), r["review"][k], r["marks"]])
            value = r["ratings"][k] or r["review"].get(k, "–")
            scores.append(f"{escape(label)} <b>{value}</b>")
        details = " · ".join(escape(r[k]) for k in BATCH if r[k])
        flag = (f'<strong>Check these marks</strong><img src="{r["marks"]}" alt="Flagged ratings">' if r["review"] else "")
        comments.append(f'<article><small>CARD {index:03} &nbsp; {details}</small><p>{" &nbsp; ".join(scores)}</p>'
                        f'{flag}<img loading="lazy" src="{r["image"]}" alt="Handwritten comment">'
                        f'<div>{escape(r["text"] or "")}</div></article>')
    reader.write_csv(out/"responses.csv", ["card", "source", *BATCH, *map(writing.cell, questions.values()),
                                          "comment", "image"], responses)
    reader.write_csv(out/"review.csv", ["card", "question", "issue", "image"], review)

    def stats(rows):
        for k, label in questions.items():
            counts = Counter(r["ratings"][k] for r in rows if r["ratings"][k])
            total = sum(counts.values())
            mean = round(sum(v*n for v, n in counts.items()) / total, 2) if total else None
            yield [writing.cell(label), total, mean, *(counts[i] for i in range(1, 6))]

    header = ["question", "ratings", "mean", "1", "2", "3", "4", "5"]
    totals = list(stats(records))
    reader.write_csv(out/"summary.csv", header, totals)
    trends = []
    for axis in BATCH:
        for value in sorted({r[axis] for r in records if r[axis]}):
            group = [r for r in records if r[axis] == value]
            trends.extend([axis, writing.cell(value), *s] for s in stats(group))
    reader.write_csv(out/"trends.csv", ["group", "value", *header], trends)
    charts = []
    for name, n, mean, *counts in totals:
        bars = "".join(f'<div class="bar">{i}<span><i style="width:{100*v/(n or 1):.1f}%"></i></span>{v}</div>'
                       for i, v in enumerate(counts, 1))
        charts.append(f'<section><h3>{escape(name)}</h3><b class="mean">{mean or "–"}</b> / 5 · {n} ratings{bars}</section>')
    title = escape(card["title"])
    recap = f'<h2>Guest comments · AI draft</h2><div>{escape(summary)}</div>' if summary else ""
    html = f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} | Guest feedback</title>
<style>
body{{background:#fffdf6;color:#183e33;font:15px/1.55 system-ui;margin:4% auto;padding:0 5%;max-width:1100px}}
h1,h2,h3,.mean{{font:normal 2rem Georgia,serif;margin:.4em 0}} h1{{font-size:3.2rem}}h3{{font-size:1.3rem}}
small,strong{{color:#9f4029;font-weight:bold;letter-spacing:.09em}}main,aside{{display:grid;gap:14px;margin:24px 0}}
main{{grid-template-columns:repeat(auto-fit,minmax(min(220px,100%),1fr))}}aside{{grid-template-columns:repeat(auto-fit,minmax(min(390px,100%),1fr))}}
section,article{{border:1px solid #cfcebf;padding:16px;background:white;break-inside:avoid}}
.bar{{display:grid;grid-template-columns:1.3em 1fr 2em;align-items:center;gap:8px;font-size:13px}}
.bar span,i{{background:#eeefe7;height:7px;display:block}} i{{background:#536646}}
img{{width:100%;display:block}}article div{{white-space:pre-wrap}} a{{color:inherit}}
</style><small>GUEST FEEDBACK</small><h1>{title}</h1>
{len(records)} cards &nbsp; · &nbsp; {len(review)} marks to review &nbsp; · &nbsp; <a href="responses.csv">Responses</a>
 &nbsp; <a href="trends.csv">Trends</a><main>{''.join(charts)}</main>
{recap}<h2>From the table</h2><aside>{''.join(comments)}</aside></html>"""
    (out/"report.html").write_text(html, encoding="utf-8")
    return dict(cards=len(records), needs_review=len(review), report=str(out/"report.html"),
                summary=str(out/"summary.csv"), responses=str(out/"responses.csv"),
                trends=str(out/"trends.csv"), review=str(out/"review.csv"))
