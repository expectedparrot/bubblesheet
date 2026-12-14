# Paper formats for EDSL exams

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
