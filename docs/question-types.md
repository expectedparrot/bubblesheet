# Paper question types

See the [illustrated guide to all 19 supported EDSL types](../README.md#question-gallery) or [open a completed example](gallery/completed.pdf). The coffee market demo below focuses on 14 of those types.

[Preview one student's exam](../example/quickstart/types.pdf) · [Survey](../example/quickstart/types-survey.json) · [Answer key](../example/quickstart/types-key.json) · [Rubric](../example/quickstart/types-rubric.json)

Run the coffee market example from the installed CLI in a new folder. It covers all 14 types below and prepares an upload survey locally. The four unkeyed choice questions ask about preferences or confidence.

```sh
bubblesheet demo --all-types --project exams/coffee
bubblesheet simulate --project exams/coffee --skip 0 --seed 42
bubblesheet read --project exams/coffee exams/coffee/simulation/scan.pdf --overlays
bubblesheet review --project exams/coffee
```

Open `sheets/sheets.pdf` to see each student's copy. The simulated stack includes a stray blank page to exercise rejection. Check `results/results.json` for answers by original name and `results/responses.csv` for answers by printed number. A score with pending reviews is provisional. The simulation measures optical marks and saves example handwriting and drawings. It makes no model calls.

## Layout and versions

Use a JSON export of an EDSL survey with unique question names. The importer reports unsupported names and types before printing. If an exam includes grids, write-ins, linked rulers, or drawings, omit placement flags and BubbleSheet chooses inline placement. Each of these questions must fit on one page. Shorten a long prompt or split an oversized question before printing. Free-text essays can continue onto later pages.

Yes/no, Likert, numeric scales, and Top K also work on separate answer sheets and in short quizzes below a grid. With separate sheets, distribute the matching question booklet for the wording and labels. Use `--shuffle-questions`, `--shuffle-options`, `--sample N`, and `--seed N` as usual. Check `student_pages` for individual page counts. The reader keeps matrix columns, scales, ranks and prices in order. It can shuffle the items being ranked. The write-in choice stays last.

## Grids and scales

Each keyed question is worth one point. Omit ungraded questions from the key. The following examples show the value under a question's original name in the key.

| EDSL type | Paper and export | Grading |
|---|---|---|
| `QuestionMatrix` | One bubble per row, shared headers with optional labels. Returns an object keyed by the exact `question_items`. | Use e.g. `{"Rent":"Fixed","Milk":"Variable"}`. Each row earns an equal fraction. Check `matrix_rows` for individual outcomes. |
| `QuestionRank` | Item rows and numbered rank columns. `num_selections` sets the number of ranks. Omit it to rank all items. Returns an ordered list. | Use `["Ava","Bo","Cy"]` for exact order or `{"order":["Ava","Bo","Cy"],"scoring":"pairs"}` for the fraction of expected pairs in the correct order. Missing items earn no pair credit. |
| `QuestionYesNo` | Y/N bubbles, original value on export. | Use `"Yes"` or `"No"`. |
| `QuestionLikertFive` | Five ordered response labels. | Use the original option, e.g. `"Agree"`. |
| `QuestionLinearScale` | Ordered numeric choices with supplied `option_labels`. | Use the numeric option, e.g. `4`. |
| `QuestionTopK` | Square bubbles. The minimum and maximum must both equal K. | Use an array of exactly K distinct options. Order is immaterial. |

Matrix and rank grids allow up to 14 columns, subject to label width. Blank or multiply marked rows, missing or repeated ranks, repeated items, unclear marks and invalid selection counts go to review. The scanner preserves the raw cell indexes. Invalid matrix rows export as `null`, and invalid rankings have no ordered answer. For a correction use the complete matrix object or rank array with original values. For ordinary bubbles use the printed labels. A confirmed blank uses `-`.

```sh
bubblesheet correct --project exams/coffee --student D01 --question values \
  --answer '["Cy values it at $30","Ava values it at $20","Bo values it at $15"]'
```

## Lists, dictionaries and write-ins

Each box has a separate local PNG. See `parts` in `results/written.json` for field names, image paths and transcripts. Use `transcribe --model VISION_MODEL` only with permission to send the crops through Expected Parrot. To import or replace one answer locally, supply a UTF-8 file and the original question name.

```sh
printf '%s\n' '{"Buyer":3,"Seller":3}' > trade.json
bubblesheet transcribe --project exams/coffee --student D01 --question trade --text-file trade.json
```

| EDSL type | Paper and transcript | Result and review |
|---|---|---|
| `QuestionList` | Numbered boxes. Uses `max_list_items` or five when unspecified, at least the minimum. Override with `--lines FILE` within the list bounds. Supply a JSON array. | Keeps completed items in order and flags too few items or illegible text. |
| `QuestionDict` | One box per `answer_keys` entry. Supply a JSON object with every key. | Checks `str`, `int`, `float`, `bool`, `list`, and lists of those scalar types. Missing or invalid fields export as `null` for review. Write lists as JSON arrays or comma-separated items. |
| `QuestionMultipleChoiceWithOther` | Single choice and one box. Supply only the write-in as plain text. | Returns the chosen option or e.g. `"Other: Cocoa"`. |
| `QuestionCheckBoxWithOther` | Multiple selections and one box. Supply only the write-in as plain text. | Returns the selected options in survey order plus the write-in, e.g. `["Price","Other: Seating"]`. Enforces selection limits. |

For both write-in types, `other_option_text` sets the prefix. A blank write-in with Other selected or handwriting without the corresponding mark needs review. Use `correct` for bubbles and `transcribe --text-file` for the text. An objective key for these types checks the selected options, including the Other label, without grading the wording. List and dictionary answers can be graded separately with a rubric after transcription and review.

## Linked rulers

Mark one X for **every** row, including zeros. Each linked question earns one point for an exact match across its rows after rounding. Supply a JSON object keyed by the printed categories or prices for both answer keys and `correct --answer`. The reader also accepts the exported array of single-key objects for budget and demand.

| EDSL type | Rulers | Example exported answer |
|---|---|---|
| `QuestionBudget` | Zero to `budget_sum` per option. Amounts must add up to the budget. | `[{"Rent":50},{"Labor":50}]` |
| `QuestionDistribution` | Zero to 100 percent per category or EDSL bin. Total must be 100%. Use probabilities summing to one in keys and corrections. | `{"Sells out":0.75,"Stock remains":0.25}` |
| `QuestionDemand` | Quantities from zero to 20 by default. Prices must be distinct in cents. | `[{"$1.50":3},{"$2.50":2},{"$3.50":1}]` |

Linked rulers snap to ticks by default. A 0–100 ruler uses five-unit steps. For different settings, pass a JSON file to `setup --rulers FILE` or `import-survey --rulers FILE`. For example, `{"cups":{"max_value":40,"ruler_step":2},"spend":{"ruler_mode":"continuous","ruler_decimals":1}}` changes the demand scale and allows decimal spending. Continuous linked rulers round half up to whole units by default. See [ruler settings](cli.md#numerical-rulers) for tick limits.

Check `raw_measurements` for each original crossing in printed units. The reader flags unclear marks, blanks and mismatched totals. It leaves the structured answer null until corrected and preserves the measured values. It never redistributes a difference among categories.

## Drawings and graphs

`QuestionDiagram` uses a framed drawing area. The printed prompt defaults to `question_text`. For a survey containing Graphviz source, provide a student-facing `prompt` override. Pass a JSON file to `setup --diagrams FILE` or `import-survey --diagrams FILE`. Include only the names used on your exam.

```json
{
  "sketch": {"template":"blank"},
  "plot": {"template":"cartesian"},
  "graph": {"template":"supply_demand","height_mm":85},
  "geometry": {"template":"grid"},
  "label": {"template":"annotation","image":"starter.png","prompt":"Label the two curves."}
}
```

The default blank area is 80 mm tall. Choose 40–180 mm subject to page space. Annotation images resolve relative to the settings file and are embedded in gray for reproducible reprints. Have students draw in dark ink.

The PNG path in `responses.csv` is relative to `results/`. The JSON answer is a serialized EDSL PNG file. Use `FileStore.from_dict(record["answer"]["graph"])` to recover it. Keep the entire results folder private. Review `possibly_blank` in `written.json` against the image, especially for faint pencil. Diagrams skip transcription.

To request **draft** vision grading, explicitly include the diagram in the rubric and choose a vision-capable model. This sends the drawing crop, prompt, template name and rubric via Expected Parrot. Obtain permission before sending student work. Use `--student` and `--question` to limit the run.

```sh
bubblesheet grade-written --project exams/coffee --rubric exams/coffee/rubric.json \
  --student D01 --question graph --model VISION_MODEL
```

Check the points and feedback in `results/written-grades.csv` alongside the saved image. Rubric grades remain separate from objective scores. Replacing a scan with a changed crop invalidates the previous draft.
