# Instructor guide

## Design an assignment

`bubblesheet prepare` accepts a saved EDSL Survey (`.ep`), a JSON question list or a JSON object with a `questions` list. Supply `--roster` as JSON rows or a CSV with `id,name`. IDs stay strings, including leading zeros. Use a new project directory per assignment. The saved snapshot is immutable. Reprint a registered packet only to replace a lost original.

| Goal | Setting |
| --- | --- |
| Same exam, one numbered packet per student | Default |
| Two shared variants | `--versions 2 --shuffle-questions --shuffle-options --seed 17` |
| A different exam for everyone | `--unique` plus scenarios or sufficient random variation. Preparation stops if any two rendered surveys coincide. |
| Choose four questions | `--sample 4` |
| One submission per team | `--group-size 3` or `--groups groups.json` with a map of team labels to student IDs |
| Individual values and solutions | `--scenarios rows.ep` or JSON rows with one `owner_id` per student or group |
| Paper layout controls | `--schema paper.json` with Humanize `survey.paper` and `questions` settings |
| Generate surveys without local proofs | `--no-proof` |

A shared version count uses a seeded, balanced assignment and requires distinct draws. Omit it when supplying individual scenarios. With teams, use the generated group IDs shown in `distribution.csv` for responses. A group receives one score shared by its members. Item statistics count that submission once.

### Authoring in Python

```python
from edsl import QuestionNumerical, Scenario, ScenarioList, Survey
from bubblesheet import prepare, grade

survey = Survey([QuestionNumerical(
    question_name="revenue",
    question_text="Revenue from selling {{ scenario.units }} tickets at ${{ scenario.price }} each?"
)])
rows = ScenarioList([Scenario({"owner_id":"01", "units":3, "price":8, "total":24}),
                     Scenario({"owner_id":"02", "units":5, "price":9, "total":45})])
prepare("assignments/revenue", survey,
        [{"id":"01","name":"Ada"}, {"id":"02","name":"Lee"}],
        {"revenue":{"answer":"{{ scenario.total }}","points":3}},
        scenarios=rows, unique=True, seed=17)
grade("assignments/revenue", {"02":{"revenue":45}, "01":{"revenue":24}})
```

Precompute solutions in the ScenarioList. Use simple `{{ scenario.field }}` references. A standalone key placeholder retains its native type. The roster join uses `owner_id` and is independent of row order. Check the field values and their mathematical relationship yourself.

EDSL's authored `sample_questions`, required questions, within-block and whole-block order policies, and pinned option shuffles are drawn before printing. Each assignment saves the draw and each distinct version saves a fixed `survey.ep`. For sampling and question order, use the authored policy or the corresponding CLI flag. Use independent, printable questions. Exam preparation excludes dynamic routing, memory, instruction blocks, online follow-ups, option samples, dynamic matrix rows and randomized scale direction. Keep related questions together using EDSL block order. Verify that any question you sample remains meaningful on its own.

## Keys and grading

Use the question name as the key and the answer value as it appears in EDSL Results. Printed positions can vary. Every question in the bank needs a key or rubric. Examples follow.

```json
{
  "choice": "It stays the same",
  "estimate": {"answer": 3.14, "tolerance": 0.01, "points": 2},
  "features": {"answer": ["Cost", "Speed"], "points": 2},
  "ranking": {"answer": ["A", "B", "C"], "scoring": "pairs", "points": 3},
  "classify": {"answer": {"Rent": "Fixed", "Fuel": "Variable"}, "points": 2},
  "explain": {"max_points": 2, "criteria": "One point for the claim and one for supporting it."}
}
```

Numerical tolerance is absolute and inclusive. Checkboxes and top-K use exact membership. A matrix earns the fraction of correct rows. Pair scoring counts correctly ordered pairs out of all expected pairs. Other answers use equality. A blank objective answer earns zero. A missing submission has no score. An unresolved scan or rubric holds the final score pending.

Use `--answers submissions.json` for a complete local snapshot keyed by packet owner ID, with a named answer for every assigned question. Use `null` for an explicitly blank answer. After sync, omit this option to grade accepted Coopr answers.

For manual marking, inspect `reports/review.json`. Create a JSON object mapping each assigned review reference to points, for example `{"reference-from-review": 1.5}`. Supply the entire current marks file each time you grade. References change if the answer changes. The review file omits names, but wording and version numbers can still identify people. Keep it private.

```bash
bubblesheet grade --project assignments/quiz --marks marks.json
bubblesheet gradebook assignments/quiz assignments/final --weights 1 3 --output course.csv
```

The gradebook weights completed assignment percentages and shows missing and pending counts separately. Enrollments come from each assignment's roster. Inspect `reports/scores.json` for individual answers and points, `reports/grades.csv` for student totals and `reports/items.csv` for per-question mean credit across scored packets.

## Collection

Registration uses `proctor` by default. Choose `--mode self_upload` or `--mode either` for student uploads. Only register after checking all versions. Repeating registration reuses recorded deployments and completed forms. If a request times out before the response is saved, check Coopr before retrying. Coopr limits the size of each print run to 500 total sheets. Split large classes before registration.

All versions share one private Humanize survey and one form UUID. Print the project's `registered.pdf` once. Match **both** the version and packet number against `distribution.csv`. For example, V001 packet 1 and V002 packet 1 belong to different people. Each QR identifies a unique packet and page across the entire run.

Use `upload_url` in `registrations.json` or **Responses → Upload scans**. The owner can submit a mixed stack of up to 50 sheets and 32 MB per upload. Packets may span uploads. Always use the same print run. The owner can review answers in the browser without BubbleSheet. Keep previously issued exams on their original registrations. BubbleSheet can still sync the earlier per-version format.

In a mixed run, the survey is a bank of questions drawn from the printed versions. Use the registered PDF for the exam. A generic web survey link opens the bank and does not have an assigned packet. For each accepted response Coopr records the version, version-local packet number, printed question order, wording and visible scenario parameters. Unasked questions stay null in the combined Results. BubbleSheet matches the response UUID to the scan receipt and grades only the assigned questions. It excludes unrelated web responses. Unused columns from the ScenarioList, including key-only values, remain local.

Mixed registration requires Coopr's paper variants endpoint. Older servers cannot collect a mixed run. To fill or impose a mixed PDF programmatically, use a matching EDSL checkout with support for the second paper manifest format.

## Tests

Run `python -m pytest` with pytest installed. For the optional integration pilot, use a Coopr development test environment with a disposable migrated PostgreSQL database, the matching EDSL paper checkout and BubbleSheet's `src` on the Python path. Run `pytest -q /path/to/bubblesheet/tools/academic_pilot.py` from the Coopr backend. It shuffles six packets from two versions into one scan and checks the six grades. A second exercise uses three personalized versions, different page counts and manual review. Both run inside a rollback transaction.
