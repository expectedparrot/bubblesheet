# Pilot an exam and compare results across versions

A teacher can ask their coding agent to do this in two steps.

> Before I print, show me how many model calls it would take to try every question. Wait for my go-ahead. Then show me any wording concerns, popular wrong answers and questions where models disagree with my key.

> After we read the scans, compare the pilot with the class. For each question, show how many students received it, how many answered and how many earned full credit.

## Before printing

Start with a project from `setup` or `demo`. To work without a roster, import the survey and optional answer key first.

```sh
bubblesheet import-survey --project exams/unit3 --survey survey.ep
bubblesheet import-key --project exams/unit3 --key key.json
bubblesheet preflight --project exams/unit3 --model gpt-4.1-mini --respondents 3 --plan
```

A plan is free and local. With no model selected, the command also returns a plan. For a live pilot, configure `EXPECTED_PARROT_API_KEY` and remove `--plan`. Model charges may apply. Repeat `--model` to compare models.

```sh
bubblesheet preflight --project exams/unit3 --model gpt-4.1-mini --model gpt-4o-mini --respondents 3
```

BubbleSheet sends the prompts, active instructions, choices, response requirements and synthetic traits through Expected Parrot. It keeps the key, roster, scans, grades and paper responses local. Check your prompts and profiles for sensitive information. By default the three profiles have introductory, intermediate and advanced preparation. Use `--profiles profiles.json` for a JSON array of fictional traits such as `[{"background":"First economics course"},{"background":"Economics major"}]`. The default count is one respondent per profile. Larger counts cycle through the profiles.

Every simulated respondent attempts the whole pool in its original order, in batches of up to five. Ten questions, three profiles and two models plan twelve model calls. A pilot checks the content. It cannot test the physical layout, the effect of option order or handwriting recognition. Models describe drawings in words. Items requiring an annotation background are left for visual review.

Open **`preflight/report.html`**. Each keyed item shows mean credit by model, including partial credit where applicable. Choice counts use the original option values. The report flags mean credit below 50%, a majority missing full credit within a model, a difference of at least 30 percentage points between models, and possible wording problems. A small pilot can flag a sound question. Verify the key and wording yourself. The pilot never edits either.

- `preflight/report.json` holds the counts, flags and all wording concerns.
- `preflight/responses.ep` holds native EDSL Results for the synthetic respondents.
- `preflight/pilot.json` saves model replies for rescoring. After correcting the key, run `bubblesheet preflight --project exams/unit3 --reuse`. Changes to the question pool require a fresh pilot.

Keep the pilot files private. The reports contain answer keys.

## After scanning

Run `read` and resolve flagged marks. Run `grade` if you changed the key. Compare the latest report with the saved pilot without new model calls.

```sh
bubblesheet preflight --project exams/unit3 --compare
```

**One question can be number 1 on one paper, number 7 on another and absent from a third.** The comparison joins on the original EDSL question name and converts shuffled letters back to option values.

Suppose 30 students were on the roster and 12 received a particular question. Ten gave readable answers, one left it blank and one never submitted. If eight of the ten earned full credit on a binary item, the report shows **10 / 12 answered** and **80% mean credit**. The other 18 students were never assigned that question. A question assigned to nobody gets a dash for its score.

This comparison uses valid answers only. The gradebook applies the exam's grading rules to assigned, keyed items, including confirmed blanks. Treat grades as provisional while scans or decisions are outstanding. Different subsets can have different difficulty. BubbleSheet does not equate scores across versions or predict class grades from model scores.

## Use the paper data in EDSL

`read`, `grade` and corrections refresh both files below. To regenerate them from the last scan, use `bubblesheet export-edsl --project exams/unit3`.

| File | One row represents | Use it for |
|---|---|---|
| `results/assignments.csv` | One assigned question for one roster member, even with no submission | Participation, printed order, review decisions and item scores |
| `results/responses.ep` | One student with at least one readable page | EDSL analysis by original question name |

Inspect a few columns through the installed EDSL CLI.

```sh
ep results select --file exams/unit3/results/responses.ep --column agent.student_id --column scenario.version_id --column scenario.printed_order --csv
```

The EDSL survey represents the pool. Shared instructions appear in the relevant question texts. Each row stores the student's printed order and choices, including `scenario.printed_options` and the zero-based `scenario.option_order` maps for randomized exams. `form_id` identifies the print run's layout. Within a run, `version_id` identifies the ordered questions and choices. The printed order describes assignment. A scan cannot tell us which question the student read first.

A missing answer alone cannot tell you why it is missing. Check `scenario.answer_status` by original question name.

| Status | Meaning |
|---|---|
| `not_assigned` | This question was absent from the student's version. It has no assignment row. |
| `no_submission` | No readable pages from this student. Only the CSV has these rows. |
| `missing_page` | A required page is missing from a partial submission. |
| `pending_transcription` | Handwriting still needs transcription. |
| `needs_review` | An unresolved mark or transcription issue needs attention. |
| `blank` | An empty response, including confirmed blanks. Check `needs_review` and `corrected` for review decisions. |
| `answered` | A response is available. Unkeyed answers may still need grading. |

For example, count readable answers to the practice quiz's `rate` question in Python.

```python
from edsl import Results

rows = Results.load("exams/first-run/results/responses.ep")
answers = [r.answer["rate"] for r in rows if r.scenario["answer_status"]["rate"] == "answered"]
print(len(answers))
```

You can also call `from bubblesheet import from_paper` and then `from_paper("exams/first-run")` to build the same Results from the latest report. Paper rows have `scenario.source` set to `paper`. EDSL's placeholder model is named `test`. Export runs no inference. When a key is present, `scenario.points`, `score` and `out_of` describe assigned objective items. Draft rubric grades stay separate in `scenario.draft_grades`. Keep these files private because they include student identifiers and can include writing and drawing responses.
