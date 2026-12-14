# Paper formats for EDSL exams

[Exam PDF](../example/quickstart/practice.pdf) · [EDSL survey](../example/quickstart/practice-survey.json) · [Paper options](../example/quickstart/practice-options.json) · [Answer key](../example/quickstart/practice-key.json) · [Method rubric](../example/quickstart/practice-rubric.json)

Generate the three-page problem set locally and run a practice scan.

```sh
bubblesheet demo --problem-set --project exams/budget
bubblesheet simulate --project exams/budget --skip 0 --seed 42
bubblesheet read --project exams/budget exams/budget/simulation/scan.pdf
bubblesheet review --project exams/budget
```

Use `--paper-options paper.json` on `setup` or `import-survey`. This local JSON file maps original EDSL question names to settings. Omit placement flags to use inline layout. Each answer stays associated with its original question, including on shuffled forms.

## Matching

Set `{"match":{"format":"matching"}}` for a `QuestionMatrix` named `match`. Each row needs a distinct column. Extra columns can be distractors. A key or a correction uses the original values, e.g. `{"Japan":"Tokyo","France":"Paris"}`. Repeated columns flag the response for review and leave all affected rows without credit. Ordinary matrices allow repeated columns.

## Exact numerical entry

Use `{"price":{"format":"digits","digits":5,"decimals":2,"signed":true}}` for a `QuestionNumerical`. The example prints three integer columns and two fractional columns. For −7.50 mark the minus bubble and 0, 0, 7, 5, 0. Boxes above the bubbles are for scratch work. Only filled bubbles are read. The default is four integer digits. Specify 1–10 total digits with at least one before the decimal. A negative minimum enables the sign column by default.

Survey bounds are optional and enforced when present. Give the exact number as the answer key or `correct --answer` value. Blank, multiple, faint and out-of-range marks go to review. Omit the format to keep the usual numerical ruler.

## Multi-part questions with EDSL Instruction

Place an EDSL `Instruction` before questions that share a passage. Use `ChangeInstruction` to end its scope. The importer follows EDSL's cumulative keep and drop lists and reports the sections it found. Only the instruction text appears on paper. Include all information students need in the text.

```python
from edsl import Instruction, Survey, QuestionYesNo
from edsl.instructions.change_instruction import ChangeInstruction

survey = Survey([
    Instruction(name="case", text="A ticket costs $10. Ava values it at $15."),
    QuestionYesNo(question_name="buys", question_text="Would Ava buy a ticket?"),
    QuestionYesNo(question_name="gain", question_text="Is her surplus $10?"),
    ChangeInstruction(drop=["case"]),
    QuestionYesNo(question_name="next_item", question_text="Is rent usually a fixed cost?")
])
```

Consecutive questions with identical active instructions stay together in the original order. A shared prompt prints above the first part and repeats when another part starts on a new page. Each part has its own question name, number and key. The default is inline. For choice-only exams, `--no-questions` places the passage in the separate booklet. Include the whole context in a rubric review by leaving the instructions in the survey.

`--shuffle-questions` moves entire sections. `--sample N` counts individual questions and draws only complete sections. If too few distinct sets exist the CLI reports the count. A general instruction left active over the whole exam creates one section. End it explicitly to resume independent shuffling.

## Plot a point or draw a line

Start with `QuestionDiagram` and a student-facing prompt. These paper formats return measurements in axis units. For unmeasured freehand drawings use [diagram templates](question-types.md#drawings-and-graphs) and a rubric instead.

```json
{
  "bundle": {"format":"point","x":[-5,5],"y":[0,10]},
  "constraint": {"format":"line","x":[0,10],"y":[0,10]}
}
```

Each axis defaults to 0–10 with ten equal divisions. Students mark one small dark X or draw one straight line at least 3 cm long with a straightedge. Leave other work off the graph. The scanner estimates the X center or fits a straight line locally. It saves a PNG path in `graph_images` relative to the results directory, the original estimate in `raw_measurements`, and the reviewed value in `answer`. Check the crop if a mark is faint, repeated or ambiguous.

Use a key like the following. A vertical line takes `{"x":3}`. Corrections use the same objects without tolerance.

```json
{
  "bundle": {"x":-2,"y":4,"tolerance":0.2},
  "constraint": {"slope":-0.5,"intercept":6,"tolerance":{"slope":0.05,"intercept":0.3}}
}
```

A number sets the same absolute tolerance for every value. Each measurement must be within its tolerance. Defaults are 2% of the corresponding axis span for position, 5% of the y-span divided by the x-span for slope, and 3% of the y-span for intercept. Check tolerances on a practice scan, especially for steep lines. Near-vertical lines may need manual review.

## Show your work

Add `work_lines` to an objective item without a write-in. For example, `{"cost":{"format":"digits","digits":4,"work_lines":6}}` adds a six-line box below the digit entry. Longer work continues on numbered pages. Read every page together. The objective key still scores the final answer. A separate rubric under the same original question name can award partial credit for the method.

1. Review the saved work crops and missing pages in `results/written.json`.
2. Import a local solution with `transcribe --student ID --question cost --text-file steps.txt` or explicitly request vision transcription with `transcribe --model VISION_MODEL`. Verify equations against the crops. `results.json` keeps `work` separate from `answer`.
3. Use a rubric like `{"cost":{"max_points":2,"criteria":"One point for the formula and one for substituting the values."}}`. Run `grade-written --question cost --rubric rubric.json --model MODEL`. The grader gets the prompt, applicable instructions, transcript and rubric. Keep method credit separate from the objective point until you review the draft in `written-grades.csv`.

Model commands send selected material through Expected Parrot. A grading request covers ordinary
transcription and grading costs; respect explicit spending and approval conditions.
[Review and correct transcripts](cli.md#written-answers) before grading.
