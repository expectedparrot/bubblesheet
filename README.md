# BubbleSheet

BubbleSheet helps instructors give different versions of an exam and explain each grade afterwards. It keeps a private record of who received each packet, the exact questions and choices, the applicable key, and the credit awarded.

EDSL draws questions, renders student-specific values and produces the PDF. Coopr registers the printed version, reads scans and returns EDSL Results. BubbleSheet matches each accepted response to the class roster and computes grades locally.

## Try it with a three-student economics quiz

From this checkout, install with `uv pip install -e .` in a Python 3.12 virtual environment. The package pins a paper-enabled EDSL revision. Preparing and grading the example run locally.

```bash
ex=example/quickstart
bubblesheet prepare --project assignments/quiz --title "Economics quiz" \
  --survey "$ex/personalized.json" --roster "$ex/roster.json" \
  --scenarios "$ex/scenarios.json" --key "$ex/personalized-key.json" \
  --shuffle-options --unique --seed 42

bubblesheet grade --project assignments/quiz --answers "$ex/submissions.json"
```

The students see the same economic problem with different ticket values and costs. Open `assignments/quiz/V001/proof.pdf` and compare it with `V002/proof.pdf`. Check the local distribution list and keys before registering anything.

| Student | Buyer value | Seller cost | Correct surplus |
| --- | ---: | ---: | ---: |
| D01 | $120 | $40 | $80 |
| D02 | $110 | $50 | $60 |
| D03 | $135 | $45 | $90 |

Two students submitted answers. Their written explanations appear in `reports/review.json` without names. The third student is missing. Assign points by review reference and run the same grade command with `--marks marks.json`. Each response is worth seven points. The [instructor guide](docs/cli.md) covers marking, distribution and the gradebook.

## Use it in class

1. Prepare a local project with **one stable ID per student**. Use named groups for a shared submission. Set a seed for reproducible selection and ordering.
2. Inspect the proofs and `answer-keys.csv`. Check the number of distinct versions. All versions share one private Humanize survey and one registered print run.
3. Run `bubblesheet register --project assignments/quiz` with EP credentials when ready to collect. Print the project's **registered.pdf** once. Hand out packets using the version and printed packet number in `distribution.csv`.
4. Use the owner upload link from registration or open **Responses → Upload scans** in Coopr. Mix versions and page orders freely within that run. Submit at most 50 sheets per upload. Resolve ambiguous marks and handwriting there. The instructor can do this in a browser without an agent.
5. Run `bubblesheet sync --project assignments/quiz` followed by `bubblesheet grade --project assignments/quiz`. Inspect outstanding work, grade written responses and export the gradebook.

Keep the project private. The roster, keys, and grades stay local. Rendered question text, choices, visible scenario parameters, the title and paper settings go to Coopr on registration. Never use a student identifier or solution in an exposed template. The assignment records who was handed a packet. It cannot authenticate who filled it out.

## Existing projects

The former standalone scanner, course manager, classroom tools, examples and guides are preserved in [legacy](legacy/README.md). Use a separate environment for that package and finish already-issued exams with their original software. This rewrite uses new assignment folders. It does not convert old scan layouts.

See the [agent skill](skills/bubblesheet/SKILL.md) or run `bubblesheet guide`. The [command reference](docs/cli.md) describes the supported inputs and current limits.
