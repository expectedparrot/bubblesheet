# Paper formats for EDSL exams

Use `--paper-options paper.json` on `setup` or `import-survey`. This local JSON file maps original EDSL question names to settings. Omit placement flags to use inline layout. Each answer stays associated with its original question, including on shuffled forms.

## Matching

Set `{"match":{"format":"matching"}}` for a `QuestionMatrix` named `match`. Each row needs a distinct column. Extra columns can be distractors. A key or a correction uses the original values, e.g. `{"Japan":"Tokyo","France":"Paris"}`. Repeated columns flag the response for review and leave all affected rows without credit. Ordinary matrices allow repeated columns.
