"""Pre-print item review. All scoring and paper comparisons happen locally."""
from collections import Counter
from html import escape
import json

from . import fields, native, pilot, reader, sheets
from .envelope import BubbleError, EXIT_VALIDATION, EXIT_REMOTE
from .forms import printed_questions

LIMITS = ("Simulated respondents are model outputs. Their scores may differ from student "
          "performance. Review flagged wording and keys yourself. No question or key has been changed.")


def invalid(message):
    raise BubbleError("VALIDATION_ERROR", message, exit_code=EXIT_VALIDATION)


def score_row(q, value, key):
    try:
        answer, idx = pilot.marks(q, value)
    except (ValueError, TypeError, KeyError, ArithmeticError):
        return None, None
    points = None if key is None else float(reader.credit(q, idx, key))
    return answer, points


def aggregate(q, rows, key):
    """Keep missing responses out of the denominator and report their count."""
    n = q["name"]
    answers = [r["answer"][n] for r in rows if r["answer"].get(n) is not None]
    scores = [r["points"][n] for r in rows if r["points"].get(n) is not None]
    stats = dict(assigned=len(rows), answered=len(answers), missing_or_invalid=len(rows)-len(answers),
                 mean_credit=round(sum(scores)/len(scores), 4) if scores else None,
                 fully_correct=sum(p == 1 for p in scores) if scores else None)
    if q["type"] in sheets.CHOICES | fields.OTHER:
        selected = Counter()
        for a in answers:
            for v in (a if q["multi"] else [a]):
                if q["type"] in fields.OTHER and str(v).startswith(q["fields"][0]+":"):
                    v = q["fields"][0]
                selected[str(v)] += 1
        stats["choices"] = [dict(option=v, count=selected[str(v)], keyed=i in key if key is not None else None)
                            for i, v in enumerate(q["options"])]
        if key is not None:
            distractors = [c for c in stats["choices"] if not c["keyed"] and c["count"]]
            stats["popular_distractors"] = sorted(distractors, key=lambda c: -c["count"])
    return stats


def paper_counts(pr, pool, keys):
    """Compare original items only. Exclude unresolved or unreturned responses."""
    results = native.from_paper(pr)
    layout = pr.layout()
    if layout.get("grouping"):
        results = list({r.scenario["group_id"]: r for r in results}.values())
    if [q["name"] for q in pool] != [q["name"] for q in layout["questions"]]:
        invalid("Paper forms differ from the preflight question pool.")
    counts = Counter(item["name"] for student in layout["students"]
                     for item in printed_questions(layout, student["id"]))
    out = {}
    for q in pool:
        n = q["name"]
        rows, states = [], Counter()
        for r in results:
            state = r.scenario["answer_status"][n]
            states[state] += 1
            if state != "answered":
                continue
            answer, points = r.answer[n], None
            if n in keys:
                answer, points = score_row(q, answer, keys[n])
            rows.append({"answer": {n: answer}, "points": {n: points}})
        stats = aggregate(q, rows, keys.get(n))
        assigned = counts[n]
        states["no_submission"] = assigned - (len(results)-states["not_assigned"])
        states["not_assigned"] = len(layout["students"])-assigned
        stats.update(assigned=assigned, status_counts=dict(states), missing_or_invalid=assigned-stats["answered"])
        out[n] = stats
    return out


def analyze(pool, responses, keys, paper=None):
    normalized = []
    for raw in responses:
        row = dict(model=raw["model"], traits=raw["traits"], answer={}, points={}, concerns={})
        for q in pool:
            n = q["name"]
            reply = raw["replies"].get(f"i{q['number']}", {})
            value, points = score_row(q, reply.get("answer"), keys.get(n))
            row["answer"][n], row["points"][n] = value, points
            concern = reply.get("concern")
            if isinstance(concern, str) and concern.strip():
                row["concerns"][n] = concern.strip()
        normalized.append(row)
    models = sorted({r["model"] for r in normalized})
    items = []
    for q in pool:
        n = q["name"]
        key = keys.get(n)
        stats = aggregate(q, normalized, key)
        per_model = {m: aggregate(q, [r for r in normalized if r["model"] == m], key) for m in models}
        concerns = [dict(model=r["model"], text=r["concerns"][n]) for r in normalized if n in r["concerns"]]
        flags = []
        if q.get("template") == "annotation":
            flags.append("Visual review required")
        elif stats["missing_or_invalid"]:
            flags.append("Missing or invalid responses")
        if concerns:
            flags.append("Wording concern")
        if key is None and q["type"] not in fields.WRITTEN:
            flags.append("Unkeyed")
        if stats["mean_credit"] is not None and stats["mean_credit"] < .5:
            flags.append("Low pilot credit")
        for model, summary in per_model.items():
            if summary["fully_correct"] is not None and 2*summary["fully_correct"] < summary["answered"]:
                flags.append(f"Majority missed key ({model})")
        rates = [summary["mean_credit"] for summary in per_model.values() if summary["mean_credit"] is not None]
        if rates and max(rates)-min(rates) >= .3:
            flags.append("Model credit gap")
        key_text = reader.display_key(q, key) if key is not None else None
        if key is not None and q["type"] in sheets.CHOICES | fields.OTHER:
            key_text = ", ".join(str(q["options"][i]) for i in key)
        detail = dict(name=n, number=q["number"], text=q["text"], context=list(q.get("instructions", {}).values()),
                      key=key_text,
                      simulated=stats, models=per_model, concerns=concerns, flags=flags)
        if paper is not None:
            detail["paper"] = paper[n]
        items.append(detail)
    return dict(interviews=len(normalized), models=models, items=items, limitations=LIMITS), normalized


def pct(value):
    return "—" if value is None else f"{100*value:.1f}%"


def html(report):
    """A local, script-free report. All survey and model text is untrusted."""
    def e(s):
        return escape(str(s))
    body = ['''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Exam preflight · BubbleSheet</title><style>
body{font:16px/1.5 system-ui;color:#172c34;max-width:920px;margin:3em auto;padding:0 5%}
small,th{color:#38675c}h1{font: bold 2.5rem Georgia;margin:8px 0}
h2{font-size:1.12rem}article{padding:1em 0;border-top:2px solid #c4d8d2;break-inside:avoid}
table{width:100%;text-align:left;border-collapse:collapse}td,th{padding:.4em;border-bottom:1px solid #ddd}
strong{color:#993710}meter{width:40%;accent-color:#136b55}li{margin:.5em 0}
</style><body><small>EXPECTED PARROT &nbsp; / &nbsp; BUBBLESHEET</small><h1>Exam preflight</h1>''',
            f'<p>{len(report["items"])} questions · {report["interviews"]} simulated interviews</p>',
            f'<p>{e(LIMITS)}</p>']
    if any("paper" in i for i in report["items"]):
        body.append("<p>Paper counts use each student's assigned questions. Mean credit uses valid answers only. "
                    "A dash means there is no score to compare. Different versions can vary in difficulty.</p>")
    for item in report["items"]:
        body.append(f'<article><small>{e(item["name"])}</small>')
        body.extend(f'<p>{e(t)}</p>' for t in item["context"])
        body.append(f'<h2>{item["number"]}. {e(item["text"])}</h2>')
        if item["flags"]:
            body.append('<strong>' + e(" · ".join(item["flags"])) + '</strong>')
        if item["key"] is not None:
            body.append(f'<p>Key &nbsp; {e(item["key"])}</p>')
        body.append('<table><tr><th>Group</th><th>Answered / assigned</th><th>Full credit</th><th>Mean credit</th></tr>')
        groups = list(item["models"].items())
        if "paper" in item:
            groups.append(("Paper", item["paper"]))
        for group, stats in groups:
            body.append(f'<tr><td>{e(group)}</td><td>{stats["answered"]} / {stats["assigned"]}</td>'
                        f'<td>{stats["fully_correct"] if stats["fully_correct"] is not None else "—"}</td>'
                        f'<td>{pct(stats["mean_credit"])}</td></tr>')
        body.append('</table>')
        if "paper" in item:
            counts = item["paper"]["status_counts"]
            reasons = [f'{v} {k.replace("_", " ")}' for k, v in counts.items() if v and k != "answered"]
            if reasons:
                body.append(f'<p><small>Paper &nbsp; {e(" · ".join(reasons))}</small></p>')
        sim = item["simulated"]
        if "choices" in sim:
            groups = [("Pilot", sim)]
            if "paper" in item:
                groups.append(("Paper", item["paper"]))
            body.append('<table><tr><th>Choice</th>' + ''.join(
                f'<th>{name} selections</th>' for name, _ in groups) + '</tr>')
            for j, choice in enumerate(sim["choices"]):
                body.append(f'<tr><td>{e(choice["option"])} {" ✓" if choice["keyed"] else ""}</td>')
                for _, stats in groups:
                    count = stats["choices"][j]["count"]
                    if stats["answered"]:
                        body.append(f'<td><meter min="0" max="{stats["answered"]}" value="{count}"></meter>'
                                    f' &nbsp; {count}</td>')
                    else:
                        body.append('<td>—</td>')
                body.append('</tr>')
            body.append('</table>')
        for concern in item["concerns"][:5]:
            body.append(f'<p><small>{e(concern["model"])}</small> &nbsp; {e(concern["text"])}</p>')
        body.append('</article>')
    return "".join(body) + "</body></html>"


def save_pilot(path, source, pool, normalized):
    from edsl import Agent, Model, Result, Results, Scenario
    survey = native.survey_for(pool, source)
    models, rows = {}, []
    for r in normalized:
        if r["model"] not in models:
            models[r["model"]] = Model(r["model"])
        rows.append(Result(agent=Agent(traits=r["traits"]), model=models[r["model"]], survey=survey,
                           answer=r["answer"], iteration=0, scenario=Scenario(source="pilot",
                           points=r["points"], concerns=r["concerns"])))
    native.save_verified(Results(survey=survey, data=rows), path)


def run(pr, models, count=None, profiles=None, plan_only=False, reuse=False, compare=False):
    source = pr.load("survey.json", required="Import an EDSL survey before preflight.")
    pool, _, _ = sheets.load_questions(source)
    original_key = pr.load("key.json", default={})
    keys = {q["name"]: reader.grading_key(q, original_key[q["name"]]) for q in pool if q["name"] in original_key}
    stamp = pilot.fingerprint(pool)
    if compare and plan_only:
        invalid("Choose --plan to preview model calls or --compare to analyze paper responses.")
    if compare and not models:
        reuse = True
    if reuse:
        if models or count is not None or profiles is not None or plan_only:
            invalid("--reuse takes no model, respondent or plan options.")
        saved = pr.load("preflight", "pilot.json", required="Run preflight with a model first.")
        if saved["fingerprint"] != stamp:
            invalid("The exam changed. Run a new preflight before comparing it.")
        responses = saved["responses"]
    else:
        plan = pilot.design(pool, models, count, profiles)
        if plan_only or not models:
            return {"questions": len(pool), "keyed": len(keys), "models": models,
                    "respondents_per_model": len(plan["agents"]), "batches": len(plan["batches"]),
                    "planned_model_calls": len(models)*len(plan["agents"])*len(plan["batches"]),
                    "sent": False, "next_steps": ["Specify --model NAME to send exam items and synthetic traits "
                                                    "through Expected Parrot. Model charges may apply."]}, []
    paper = paper_counts(pr, pool, keys) if compare else None
    if not reuse:
        # Check that the native export is possible before paying for a pilot.
        native.survey_for(pool, source)
        responses = pilot.unpack(plan, pilot.interviews(plan))
    report, normalized = analyze(pool, responses, keys, paper)
    if not any(item["simulated"]["answered"] for item in report["items"]):
        pr.save(dict(fingerprint=stamp, responses=responses), "preflight", "failed-pilot.json")
        raise BubbleError("MODEL_ERROR", "No valid pilot answers. Inspect preflight/failed-pilot.json before retrying.",
                          exit_code=EXIT_REMOTE)
    if not reuse:
        pr.save(dict(fingerprint=stamp, responses=responses), "preflight", "pilot.json")
    ep = pr.path("preflight", "responses.ep")
    save_pilot(ep, source, pool, normalized)
    data = pr.save(report, "preflight", "report.json")
    page = pr.path("preflight", "report.html")
    page.write_text(html(report), encoding="utf-8")
    return {"interviews": report["interviews"], "models": report["models"], "questions": len(pool),
            "paper_comparison": compare, "reused": reuse,
            "flags": {i["name"]: i["flags"] for i in report["items"] if i["flags"]},
            "files": dict(report=str(page), json=data, edsl_results=str(ep))}, [LIMITS]
