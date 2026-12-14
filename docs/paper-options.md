# Paper formats for EDSL exams

Use `--paper-options paper.json` on `setup` or `import-survey`. This local JSON file maps original EDSL question names to settings. Omit placement flags to use inline layout. Each answer stays associated with its original question, including on shuffled forms.

## Matching

Set `{"match":{"format":"matching"}}` for a `QuestionMatrix` named `match`. Each row needs a distinct column. Extra columns can be distractors. A key or a correction uses the original values, e.g. `{"Japan":"Tokyo","France":"Paris"}`. Repeated columns flag the response for review and leave all affected rows without credit. Ordinary matrices allow repeated columns.

## Exact numerical entry

Use `{"price":{"format":"digits","digits":5,"decimals":2,"signed":true}}` for a `QuestionNumerical`. The example prints three integer columns and two fractional columns. For −7.50 mark the minus bubble and 0, 0, 7, 5, 0. Boxes above the bubbles are for scratch work. Only filled bubbles are read. The default is four integer digits. Specify 1–10 total digits with at least one before the decimal. A negative minimum enables the sign column by default.

Survey bounds are optional and enforced when present. Give the exact number as the answer key or `correct --answer` value. Blank, multiple, faint and out-of-range marks go to review. Omit the format to keep the usual numerical ruler.
