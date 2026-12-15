# BubbleSheet command reference

[Start with a coding agent](../README.md) · [Build your first exam](../skills/bubblesheet/FIRST_RUN.md)

## Install

Install directly from GitHub with uv and Git. These commands create an isolated environment on macOS or Linux and verify both CLIs.

```sh
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install "bubblesheet[heic] @ git+https://github.com/expectedparrot/bubblesheet.git"
ep --help
bubblesheet guide
```

With pip in an isolated Python 3.12 environment, use `python -m pip install "bubblesheet[heic] @ git+https://github.com/expectedparrot/bubblesheet.git"`. If Git is unavailable, replace the URL including `git+` with `https://github.com/expectedparrot/bubblesheet/archive/refs/heads/main.zip` in the installer command.

Every installation includes EDSL and its `ep` CLI. The optional `heic` extra adds HEIC photo support. For local scans only, you can skip creating the upload form with `setup --no-upload-survey`.

Run `bubblesheet guide` for the real exam workflow (`--exam` remains an alias). Build the exam and get feedback; demonstrations, simulations, and pilots are only for explicit requests.

Local setup, simulation and grading need no API key. Set `EXPECTED_PARROT_API_KEY`
in your environment for `deploy`, `fetch` and imports using `--coop`.

## Input files

- Always save the exam as `survey.ep` before paper conversion. Imports also accept JSON from `Survey.to_dict()` and save a native package first. Use unique question names. See [paper question types](question-types.md) for grids, scales, linked rulers, structured handwriting, diagrams and the `demo --all-types` walkthrough. See the [ten-question pool](../example/quickstart/survey.json).
- The roster can be [JSON](../example/quickstart/roster.json) or CSV with `id,name` columns. Keep IDs unique and stable.
- The [answer key](../example/quickstart/key.json) is a JSON object keyed by question name. Use an option's exact text or original label. For checkboxes, use an array of correct options. The reader can capture answers before you import a key.

## The flow

Choose a new project directory for every exam. EP Humanize collection is the default. The exam `survey.ep` and collection `upload/upload_survey.ep` are distinct surveys. For local scans, omit `deploy` and `fetch` and pass the scan or directory to `read`. For uploads, keep any manually collected files outside `uploads/` because `fetch` clears that directory before downloading.

Use the following commands one step at a time. Inspect flagged crops before using `correct`.
Record clear visual interpretations with `--source agent --note 'evidence'`; ask the instructor
only about unresolved ambiguity. Use `--source instructor` for answers they supply. Sources,
notes, prior answers and reader issues are saved in `grading/correction-history.json`.

    bubblesheet setup   --project exams/unit3 --survey survey.ep --roster roster.csv --key key.json --title "Unit 3 Quiz"
    bubblesheet deploy  --project exams/unit3        # publish the upload survey (Expected Parrot API key)
    # deploy returns printable.files.sheets: print that PDF with Scan to complete codes
    bubblesheet fetch   --project exams/unit3        # after the exam: download the photos
    bubblesheet read    --project exams/unit3        # or: read ... scan.pdf
    bubblesheet review  --project exams/unit3
    bubblesheet correct --project exams/unit3 --student 1004 --question 17 --answer B
    bubblesheet status  --project exams/unit3

| Command | What it does | Network |
|---|---|---|
| `setup` | import survey, roster, key; build sheets and the upload survey in one step | no |
| `preflight` | [Pilot every question](preflight.md) with synthetic EDSL respondents. Use `--plan` to preview calls, `--reuse` to rescore or `--compare` to include paper answers | only with `--model` and without `--plan` |
| `export-edsl` | Refresh `results/responses.ep` and `results/assignments.csv` from the last reading | no |
| `import-survey` | EDSL Survey `.ep`, JSON (`Survey.to_dict()`) or `--coop UUID` | only with `--coop` |
| `import-roster` | JSON `[{"id","name"}]` or CSV `id,name` | no |
| `cold-call` | print a dated, shuffled roster with four bubbles per student | no |
| `groups` | preview a random or named assignment, or inspect the groups saved with the sheets | no |
| `peer-feedback` | prepare personal paper rating sheets, publish one class photo upload link or read the photos | only with `--deploy` or `--fetch` |
| `import-key` | `{question_name: option text or letter}`; validated against the survey | no |
| `build-sheets` | `sheets/sheets.pdf`, `layout.json`, `questions.pdf` | no |
| `build-upload-survey` | EDSL survey with one `QuestionFileUpload` per answer page, optional follow-up questions and the roster as an `AgentList` | no |
| `deploy` | create the human survey (`Coop.create_human_survey`), export personal links to `upload/links.csv` | yes |
| `fetch` | download photos to `uploads/` with a manifest and save any follow-up answers separately | yes |
| `check-photo FILE` | usable / retake verdict for one photo | no |
| `read [INPUT...]` | read `uploads/` (or scans), apply corrections and key, write `results/` | no |
| `review` | list uncertain answers with image paths | no |
| `correct` | record a reviewed answer, its source and evidence, then regrade | no |
| `grade` | re-run reporting after a key or correction change, without re-reading images | no |
| `transcribe` | store text from handwriting crops or a local text file | only with `--model` |
| `grade-written` | request rubric scores on transcripts or diagram crops | yes |
| `status` | stage of the project and next steps | no |
| `simulate [--phone]` | fake scans/photos with known answers, read them, report accuracy | no |

A project is one folder. See [project.py](../src/bubblesheet/project.py) for what lives where.

## Cold calling

Use a CSV or JSON roster directly, or reuse the student roster from an existing project.

    bubblesheet cold-call --roster roster.csv --output class.pdf
    bubblesheet cold-call --project exams/unit3 --date 2027-02-09 --paper a4

Print `data.pdf` at actual size. The date defaults to today and paper defaults to Letter.
Each student appears once, even in a group project. Duplicate names include IDs.
Each run draws a fresh order. For a reprint, use the saved PDF or pass `--seed` with
the returned `data.seed` and the same date, roster and paper size. Keep the meeting folder
in `data.project` under `cold_calls/` for scanning. The exam files stay unchanged.

Fill one circle for each student called. A means **Answered**, B **Answered well**,
C **Pass** and D **Not present**. Leave uncalled rows blank. To save a digital record,
scan all pages together and use the meeting folder returned by the command.

    bubblesheet read --project MEETING_FOLDER scan.pdf
    bubblesheet review --project MEETING_FOLDER
    bubblesheet correct --project MEETING_FOLDER --student instructor --question 5 --answer B

Corrections use the printed row number. Use `-` for an intentional blank.
`data.cold_call.csv` from `read` points to `results/cold-call.csv`, one row per student
with the date, calling position, ID, name and status. Uncalled, missing page and
needs review are distinct. The native EDSL export records one instructor response
with one question per student. No answer key, grade or Humanize deployment is involved.

## Shared group assignments

Start with a regular roster, one row per student. Use `groups` to preview a plan without
changing the project. For balanced random teams, choose a maximum size. Nine students
with a maximum of five form groups of five and four. Keep the seed to reproduce the draw.

    bubblesheet groups --roster roster.csv --group-size 5 --group-seed 23
    bubblesheet setup --project exams/unit3 --survey survey.ep --roster roster.csv --key key.json --group-size 5 --group-seed 23

To choose teammates by name, save a mapping like this as `teams.json`. Use roster IDs for
duplicate names. Each student must appear exactly once. You can also supply a list of lists
and let BubbleSheet label the groups. To edit a draw, start with the preview's `data.assignment`.

```json
{"Blue": ["Ada Li", "Bo Chen"], "Gold": ["S003", "S004"]}
```

    bubblesheet groups --roster roster.csv --groups teams.json
    bubblesheet setup --project exams/unit3 --survey survey.ep --roster roster.csv --groups teams.json
    bubblesheet groups --project exams/unit3

The same options work on `build-sheets`. Omit them to reuse saved teams. Use `--individual`
to restore separate packets. Choose teams before deployment. If assignments change, rebuild
the upload survey and check the new form ID before distributing papers.

Every group gets one packet with all member names, one version, and one private Humanize
link. One member submits the photos and any follow-up answers for the team. Group IDs
such as `G001` occupy the `student_id` field in the upload manifest and follow-up file.
Use the group ID or a member ID with `--student` for review, corrections or written grading.
Correcting one shared response updates all members.

The gradebook, EDSL Results, assignments and written grade CSV have one row per student
for each applicable record, with `group_id` identifying shared work. Missing pages affect
every member. Item statistics count each shared answer once.

## 360 peer feedback

After building a group assignment, prepare separate paper surveys for everyone in the class.
By default, each student rates each teammate's contribution from 1 to 5. To customize
the paper survey, repeat `--question` once per rating prompt. A team of five gives each
reviewer four teammates to rate, or eight rows with the two prompts below. Solo groups are skipped.

    bubblesheet peer-feedback --project exams/unit3 \
        --question "How reliably did they meet deadlines?" \
        --question "How well did they support other team members?"
    bubblesheet peer-feedback --deploy --project exams/unit3
    bubblesheet peer-feedback --fetch --project exams/unit3

The first command creates a local draft. Review the names and prompts in `data.draft`.
Omitting the prompts keeps them for deployment and fetching. To revise an unpublished draft,
supply the new list or use `--default-questions` to restore the contribution question.
Deployment or scanning locks the questions so the meaning of existing ratings stays fixed. Deployment
creates one Humanize photo survey for the class. Print `data.printable` at actual size.
The **Scan to complete** QR opens the same `data.upload_url` on every paper. Repeating
`--deploy` reuses this link. The group project keeps its own upload survey and grade.

Give each student only the pages labeled with their name. Everyone fills one circle
per row in private and uploads their own pages in a single submission. Keep all four
corner squares and both codes visible. The reader identifies the reviewer from the
page code. The class link does not authenticate the uploader. The instructor sees who
rated whom, so keep the papers and reports private.

`--fetch` downloads and reads the photos. Check rejected images, retakes, missing pages
and unclear marks. Use the feedback project path in `data.project` for review and corrections.

    bubblesheet review --project FEEDBACK_FOLDER
    bubblesheet correct --project FEEDBACK_FOLDER --student S003 --question 2 --answer 4

Use the reviewer's ID and the printed row number. The ratings file in `data.ratings`
lists each reviewer, teammate, question and rating status. The summary file in
`data.summary` shows ratings given and received, and the average received per person for each question.
Missing and unresolved marks stay out of the average. Corrections update both files
without affecting project grades.

## Questions after the uploads

To ask students for feedback after they attach their photos, pass `--post-upload-questions FILE`
to `setup` or rebuild the Humanize survey before deployment. For example, save this as `feedback.json`.

```json
[
  {"question_type": "yes_no", "question_name": "enough_time", "question_text": "Did you have enough time?"},
  {"question_type": "free_text", "question_name": "comments", "question_text": "What would you change about the exam?"}
]
```

    bubblesheet build-upload-survey --project exams/unit3 --post-upload-questions feedback.json
    ep surveys show exams/unit3/upload/upload_survey.ep

Use a JSON question, a list of questions, or a plain EDSL Survey (`.ep` or JSON) with the
questions in display order. Use unique names and leave `answer_pages` and `page_N` for
the upload fields. Supply individual questions without survey-level routing, memory,
groups or randomization. The questions appear only in Humanize, after the last applicable
upload and before the single submission. They have no effect on the paper exam or grades.

Rebuilding keeps the saved questions. Supply a new file to replace them or use
`--clear-post-upload-questions` to remove them. A local rebuild leaves live links unchanged.
After deployment, `fetch` saves private responses in `upload/post_upload_answers.json`.
Each row has a `student_id` when available, the `response` number from the photo manifest,
and an `answer` object keyed by follow-up question name.

## Instruction-only cover page

Add `--cover-page` to `setup` or `build-sheets` for a cover that reads “Do not turn the page
until instructed.” Supply your own text directly or use `--cover-file directions.txt`
for multiple lines of UTF-8 text. The first line is emphasized. The directions must fit on one page.

    bubblesheet build-sheets --project exams/unit3 --cover-page "Keep this booklet closed until 10 am." --duplex

Each student packet and each separate question booklet starts with the cover. Its reverse
is blank on final duplex copies. Keep the blank backs when printing. Covers have no codes
or page numbers. Skip them when scanning or uploading. The sheet PDF counts include
`cover_pages` and count blank backs in `spacer_pages`. Answer page counts stay the same.
Rebuilds reuse the saved text. Use `--no-cover-page` to remove it.

## Choose what to print

For a long exam, the default is an answer grid in `sheets/sheets.pdf` and a separate
`sheets/questions.pdf` handout. On `setup` or `build-sheets`, use `--no-questions`
to request that layout explicitly. Add `--no-handout` if you already have an exam
booklet. For a short quiz, `--include-questions` puts the questions and choices
below the grid. If they do not fit, the command reports a validation error.

Use `--inline-bubbles` on `setup`, `build-sheets`, or `demo` to put a labeled circle or
square beside each choice. [Preview the inline sample](../example/quickstart/inline.pdf).

    bubblesheet demo --project exams/inline-practice --inline-bubbles

Each question stays with its choices. Longer exams span multiple pages with the
same page count for every student. Scan or upload every numbered answer page. For a question
too large for one page, shorten it or switch to a separate booklet. Add
`--no-handout` on `setup` or `build-sheets` to skip the extra booklet.

Reprints preserve inline placement. Choose the layout **before** printing or
deploying. Switching between inline and a grid changes the form ID, so old
scans need their original project. Use `--no-questions` or `--include-questions`
to switch back to a grid when building a new exam.

Before submission links are added, every page of the review PDFs carries a large
**DRAFT — NOT READY TO PRINT** watermark, including handouts and duplex spacers.
Draft approval covers exam content. Show the final PDFs and verify the submission QR
before print approval. Explicit local collection (`setup --no-upload-survey`) produces
print-ready PDFs without requiring a submission link.

Deployment automatically creates a private copy with submission QR codes and removes
the draft watermark. When a handout is enabled, it also creates `questions-submit.pdf`.
Use the final files returned in `printable.files`. To reprint, add `--submit-qr` to `build-sheets` for a private copy with
personal upload codes. This uses the current grading layout and matches students
to `upload/links.csv` by ID. The original sheets and handout stay unchanged.

| Command | Output under `sheets/` |
|---|---|
| `bubblesheet build-sheets --project exams/unit3 --submit-qr --no-questions` | `sheets-submit.pdf` |
| `bubblesheet build-sheets --project exams/unit3 --submit-qr --include-questions` | `quiz-submit.pdf` |
| `bubblesheet build-sheets --project exams/inline-practice --submit-qr --inline-bubbles` (after deploying an inline exam) | `quiz-submit.pdf` |

Print at 100%. Use `--duplex` for two-sided printing with long-edge flipping; each odd-length student packet gets a spacer. Use `--simplex` to remove padding. Spacers are excluded from answer-page counts and upload fields. Give each student only their own pages. Anyone
holding a page can access its personal link. Students scan **Scan to complete**
at the upper left or click the code in the PDF. The upper-right **Exam / page ID**
code is labeled **Do not scan** and identifies the paper for grading.
Keep both codes and all four corner squares in
the uploaded image so the reader can identify the page.

For a multi-page exam, ask whether students should mark bubbles beside the questions
(`--inline-bubbles`) or use a separate scannable answer grid (`--no-questions`).
Confirm the resulting page count: a separate grid often fits on one page, but this is
not guaranteed. Writing and other special response formats require inline placement.
Keep the instructor answer key private regardless of layout.

Students open their personal link once, attach each numbered answer page in its matching
`page_1`, `page_2`, … field, answer any follow-up questions, then submit once. Photograph
both sides separately when both contain answers. Skip covers, spacers and question-only handouts.
For versions with different page counts, students first enter the count from their page footer; fields beyond that count are skipped.
For local collection, pass all answer pages together to `read` (or keep them in `uploads/`);
each read processes the supplied inputs, so include earlier pages when adding a missing one.

## Written answers

Try `bubblesheet demo --written --project exams/writing`. Open `exams/writing/sheets/sheets.pdf` and the bundled `rubric.json`. The [worked example](../example/quickstart/written-report.md) shows a live transcription and grading run on fictional responses.

    bubblesheet simulate --project exams/writing --skip 0 --seed 42
    bubblesheet read --project exams/writing exams/writing/simulation/scan.pdf

The simulator uses fictional responses from `practice-answers.json`. Check the crops in `results/writing/`. You can compare later transcripts with the practice answers. These commands run locally.

For your own exam, use EDSL `QuestionFreeText` and pass a [line-count file](../example/quickstart/written-lines.json) to `setup` or `import-survey`. The file maps original question names to positive integers. An omitted count defaults to six.

```json
{"term": 1, "example": 6, "essay": 38}
```

    bubblesheet setup --project exams/unit4 --survey survey.ep --roster class.csv --lines lines.json --no-handout
    bubblesheet read --project exams/unit4 scans.pdf

Written prompts use inline placement. Keep written questions out of the objective answer key. Long answers continue onto numbered pages. Randomized forms may have different page counts. Check `student_pages` when present. Scan all pages together in any order. Each `read` replaces the current set of scans. Include previous pages when adding late scans.

The reader saves cropped PNGs under `results/writing/`. Each entry in `results/written.json` identifies the student, original question, printed number, ordered parts, missing pages, and transcript. Part image paths are relative to `results/`. Incomplete answers wait for the missing pages. Repeated identical readings preserve text and grades. When a crop changes the prior record is archived under `results/writing/history/`.

### Transcribe and check the text

A grading request covers the ordinary paid transcription and grading calls; separate per-call
quotes or approvals are unnecessary. Honor explicit budgets, local-only constraints and per-step
approval requirements. Ask before unusually expensive work or a material expansion of scope.
Configure `EXPECTED_PARROT_API_KEY`. EDSL runs private jobs via Expected Parrot. Transcription
sends one cropped image per part, excluding page headers. Students can write identifying
information in the answer itself. Grading is a separate call per answer with the prompt, rubric
and saved text. Neither call needs the roster.

Run `bubblesheet guide --written` for rubric development, provider dependency setup, and a
[three-step image-based EDSL job](../skills/bubblesheet/WRITTEN_GRADING.md): transcribe, score,
then explain each criterion. The built-in commands already use EDSL `FileStore` image inputs.

    bubblesheet transcribe --project exams/unit4 --model gpt-4.1-mini
    bubblesheet status --project exams/unit4

Review the text against the ordered images, especially blank answers, `[illegible]` markers, numbers, and page breaks. To enter or replace one full transcript locally, save it as UTF-8 and use the student ID and original question name.

    bubblesheet transcribe --project exams/unit4 --student D01 --question essay --text-file reviewed.txt

The updated text appears in `results/written.json`, `results/results.json` and `results/responses.csv`. Editing a transcript invalidates its prior draft grade. Original crops remain available.

Add `--source agent --note 'visual evidence'` for an agent's transcript edit. The default source
is `instructor`; `results/written.json` records the source and note.

### Develop and apply a rubric

Use the instructor's rubric or develop one from the prompt and learning objective. Specify
criterion points, partial credit, acceptable alternatives and whole versus fractional scores.
Show it with the exam draft for feedback. When grading is delegated, proceed with stated
reasonable assumptions and ask about material missing policy. Use JSON keyed by original
question name. Each entry needs a positive maximum and written criteria. You can grade just
the questions listed.

```json
{"example": {"max_points": 3, "criteria": "One point each for the forgone earnings, the $60 calculation, and explaining the cost of time."}}
```

    bubblesheet grade-written --project exams/unit4 --rubric rubric.json --model gpt-4.1-mini

Review `results/written-grades.csv` and the model, rubric, points and feedback in `results/written.json`. These are draft scores. The answer-key total excludes written questions. Changing the rubric or grading model reruns the affected grading calls without another transcription.

Check criterion totals and whole-point requirements against the explanation. Draft labeling does
not require instructor confirmation of every score. Import obvious transcript fixes and rerun
grading; ask about consequential illegibility. Missing provider components produce
`MODEL_DEPENDENCY_ERROR` with an installation command for the current EDSL version. Install in
the same environment, then retry without `--force` to preserve completed work.

Both model commands accept `--student ID` and `--question NAME` to narrow the run. Completed work is reused unless you pass `--force`. A forced transcription may replace instructor edits. Protect the whole project, including transcripts and crops.

## Numerical rulers

Try `bubblesheet demo --numerical --project exams/numbers`. The [sample PDF](../example/quickstart/numerical.pdf) mixes four rulers with one multiple-choice question. See the [EDSL survey](../example/quickstart/numerical-survey.json) and [key](../example/quickstart/numerical-key.json).

```python
from edsl import QuestionNumerical

year = QuestionNumerical(
    question_name="revolution",
    question_text="In what year did fighting begin at Lexington and Concord?",
    min_value=1770,
    max_value=1790,
)
```

Both bounds are required. BubbleSheet automatically selects inline placement for surveys with rulers. Leave off the grid flags. Sampling and question shuffling work normally. Shuffling choices keeps the ruler in ascending order.

**Continuous measurement is the default.** Students center a dark X anywhere along the 160 mm line. The reader interpolates the crossing position between the bounds. A line from 0 to 100 with a mark 60 mm from the left gives approximately 37.5. Use grayscale scans or clear phone photos. Test real marks before choosing precision for an exam.

For per-question settings, supply `--rulers rulers.json` to `setup` or `import-survey`. The file maps question names to settings, as in the [demo configuration](../example/quickstart/numerical-rulers.json).

```json
{
  "percentage": {"ruler_ticks": false, "ruler_decimals": 1},
  "revolution": {"ruler_mode": "snap", "ruler_step": 1}
}
```

| Setting | Effect |
|---|---|
| `ruler_mode` | `"continuous"` measures any position. `"snap"` selects the nearest tick and flags near-ties for review. |
| `ruler_ticks` | Set to `false` for endpoints only. Snapping requires visible ticks. |
| `ruler_step` | Tick spacing must divide the range into 1 to 25 equal intervals. Whole-number bounds spanning 2 to 25 units default to unit spacing. Other ranges default to 20 intervals. |
| `ruler_decimals` | Optionally round continuous answers to 0–12 decimal places before grading. Halfway values round away from zero. Results stay within the bounds. Extra digits do not increase scan accuracy. |

The reader saves unrounded positions in `results/results.json` under `raw_measurements`, including when a correction changes the final answer. The `answer` field and `results/responses.csv` show the reported value. Blanks, multiple marks and uncertain Xs go to review. After inspecting a clear mark, record a measured value with `correct --student D01 --question 4 --answer 37.5 --source agent --note 'Single mark halfway between 35 and 40'`, or use `--answer -` for a visibly blank response. On a snapped question, use a printed tick value. Ask about multiple plausible marks or uncertainty that spans a grading boundary; do not round toward the answer key.

The answer key controls grading separately. With one decimal place, a reading of 38.46 reports 38.5. A key of `{"percentage": {"value": 37.5, "tolerance": 1}}` accepts that answer because the bounds are inclusive. A bare number requires equality. Use rounding or tolerance for continuous answers to accommodate measurement error. To revise tolerance, import the updated key and run `grade`. Keep the original layout for prior sheets. Older tick-only layouts retain their original interpretation.

## Give students different versions

Use any combination of these options with `setup` or `build-sheets`.

    bubblesheet setup --project exams/midterm --survey example/survey.json \
        --roster example/roster.json --key example/key.json \
        --sample 20 --shuffle-questions --shuffle-options --seed 42

This prints 20 questions per student from the 40-question example. Each student
gets a separate booklet in `sheets/questions.pdf`. Match every page to the name,
student ID and form ID on the answer sheet. For short quizzes, add
`--include-questions` to put the questions on the sheet itself.

| Option | Effect |
|---|---|
| `--sample N` | Select N distinct questions per student. Sets may overlap, but every set is different. If too few combinations exist the build stops. |
| `--shuffle-questions` | Shuffle question order per student. Otherwise selected questions stay in survey order. |
| `--shuffle-options` | Shuffle each student's choices and label them A, B, C, etc. Avoid choices like “all of the above” and questions that refer to another question by number. |
| `--seed 42` | Reproduce the assignments for the same survey and student IDs. Omitting the seed generates one on the first build. |
| `--no-randomization` | Restore the full survey in its original order. |

Reprinting with no selection or shuffle flags reuses the saved design and seed.
When changing the design, specify all desired selection and shuffle flags together.
For a new draw, change the seed. Keep a separate project for each exam you have
already printed. Save `sheets/layout.json` with the original PDFs. It holds the
student assignments and zero-based option indexes. A changed design has a
different form ID and the reader rejects mismatched scans. `--submit-qr` uses the
saved assignments after deployment.

Keep one answer key in **original survey order**, keyed by question name. Use option
text or the original label. The instructor file `grading/forms-<form_id>.csv`
shows each printed question, the original question, the option mapping and both
keys. Keep it private. Importing a revised key refreshes this file for the matching
layout. Run `grade` to refresh scores. Only assigned, keyed questions count.

Use the **printed** number and letters when reviewing or correcting a student's
response. `responses.csv` uses the printed order, including the list of wrong
question numbers. `results.json` records the question names and selected option
texts. `items.csv` aggregates responses by original question and option.

The [native EDSL export](preflight.md#use-the-paper-data-in-edsl) records the printed version, the original question names and the status of each answer. Use `assignments.csv` to include students who returned no pages. Use `preflight --compare` to compare a saved pilot with valid answers to each assigned question.

## Troubleshooting

| Symptom | Action |
|---|---|
| The shell cannot find `bubblesheet` | Run `.venv/bin/bubblesheet commands` or the corresponding executable in `.venv\\Scripts` on Windows. |
| The questions do not fit below the grid | Use `--no-questions` and print the separate booklet. |
| A photo is unreadable | Run `bubblesheet check-photo --project exams/unit3 photo.jpg`. Retake it flat, in good light, with all corners and codes visible. |
| The form ID differs | Locate the original project and layout matching the printed sheets before grading. |
| The answer key changed | Run `bubblesheet import-key --project exams/unit3 --key revised.json` followed by `bubblesheet grade --project exams/unit3`. |

## CLI output

Each invocation returns one JSON object on standard output. Inspect `status`, `warnings`, and `data.next_steps` when present. Failures include an error code and message. Run `bubblesheet commands` or `bubblesheet setup --help` for more detail.

## What has and has not been tested

- Sheet generation, reading, review, corrections and grading: tested end to end on simulated scans and
  simulated phone photos (`bubblesheet simulate`).
- One real JPEG submission was fetched through EDSL 1.0.9 and graded. The upload
  form was created using the EDSL API. The CLI's `deploy` and `import-survey --coop`
  still need live tests.

## Developer checks

    python example/build_example.py                 # writes example/survey.json, roster.json, key.json with EDSL
    bubblesheet setup --project /tmp/exam --survey example/survey.json --roster example/roster.json --key example/key.json
    bubblesheet simulate --project /tmp/exam --phone
    python tests/smoke.py
    python -m unittest discover -s tests -v

## Additional paper formats

Use `bubblesheet demo --problem-set --project exams/budget` for a multi-part EDSL example. Pass `--paper-options FILE` to `setup` or `import-survey` for [matching, exact digits, plotted points, straight lines and written work](paper-options.md). EDSL `Instruction` and `ChangeInstruction` define shared context directly in the survey. The import receipt lists sections and print settings.
