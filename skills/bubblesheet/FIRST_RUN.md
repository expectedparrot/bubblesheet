# First run with BubbleSheet

You are guiding an instructor through a local practice exam. Run the commands yourself with the installed CLI, using its full path if needed. Explain the results in plain language and pause for the instructor's decisions. Use fictional data only. Do not publish a survey, fetch real submissions, or request credentials.

## 1. Introduce the tour

Introduce BubbleSheet as a tool created by Expected Parrot and show the installed version returned by `bubblesheet guide`. Explain that it uses EDSL to prepare exams and can collect photos through Expected Parrot Humanize. For this local tour, you will generate three quizzes, simulate a scan, and let the instructor handle an uncertain mark. All materials are bundled with the CLI. Check each command's JSON status and warnings. If a command fails, resolve it before moving on.

## 2. Make three versions

For a multi-part problem, use `bubblesheet demo --problem-set --project exams/budget`. Show the repeated shared instruction, digit entry and work box, the matching matrix and both graphs. Run the local practice scan when ready. Show `graph_images`, the estimated coordinates and the work crops. Explain the separate method rubric. This demo uses three pages per student.

For a tour of the 14 additional paper types, run `bubblesheet demo --all-types --project exams/coffee` in a new folder. Show the coffee market PDF, the key and the practice rubric. Explain which items are ungraded. After the instructor is ready, use `simulate --skip 0 --seed 42` and `read` on the practice scan. Compare matrix row credit, rank order, ruler totals and the local handwriting and drawing crops. Keep model calls outside this local tour.

For written practice, run `bubblesheet demo --written --project exams/writing` in a new folder. Show the one-line response, six-line answer, multi-page essay and practice rubric. Run `simulate --skip 0` and `read` on that project's practice scan. Inspect the ordered crop paths in `results/written.json`. For a fully local example, save a fictional response as UTF-8 and use `transcribe --student D01 --question term --text-file FILE`. Show the stored text and stop here. Model transcription and grading are separate paid steps outside the local tour.

Use a **new** project. If `exams/first-run` exists, choose an unused sibling such as `exams/first-run-2` and substitute it throughout, including the scan path. Never reuse a class project for simulation.

```sh
bubblesheet demo --project exams/first-run
```

If the instructor wants to mark answers beside each choice, add `--inline-bubbles` to the demo command. Otherwise the standard demo uses an answer grid above the questions.

For a numerical demo, add `--numerical` instead. Expect three students with the same five questions. Show how the year ruler snaps to ticks and the 0–100 percentage line accepts an X anywhere. Compare the exact year key with the percentage tolerance in `key.json`. Skip the checks about sampling, versions and the form key below. Pause before simulation and resume at step 3. Show the original measurement and reported answer in `results/results.json`. Confirm a ruler value with the instructor before correcting it.

Check the receipt for three students, a pool of ten, five questions per student, and one page each. Confirm that `data.steps.build-upload-survey` lists three respondents. Explain that EDSL prepared an upload form locally and nothing has been published.

Open `sheets/sheets.pdf` in a local viewer or give a clickable file link. Explain the bubbles, corner markers, and grading code. Compare two versions using the printed PDF and the instructor CSV at `data.steps.build-sheets.files.form_keys`. Show how one answer maps to two printed letters. Explain how a separate booklet works for a long exam.

**Pause.** Ask whether they want to inspect the versions further or continue to the simulated scan. Wait for their reply.

## 3. Read the practice scan

```sh
bubblesheet simulate --project exams/first-run --skip 0 --seed 42
bubblesheet read --project exams/first-run exams/first-run/simulation/scan.pdf
bubblesheet review --project exams/first-run
```

Explain that `simulate` creates a practice scan with known marks. It replaces only this project's simulation folder. Check `silent_errors` and the count of correctly read clear answers. If any clear marks were misread, tell the instructor. The simulator includes a stray blank page to test rejection. Confirm that the three fictional students are accounted for separately.

The `read` step grades the scan against the key. The simulated students mark answers at random. Their grades measure different things from reader accuracy. Show the actual provisional scores from `results/responses.csv`.

**Pause for a grading decision.** The seeded example normally flags a blank for D01 on printed question 1. Use the actual review result. Open the item's `image` or link to it. Report the student's ID, printed number, issue, and valid choices. Ask whether to record a blank, enter a specific choice, or leave it pending. Wait. Never infer an answer from the image or the key. If there are no flags, say so and move on.

## 4. Show the effect of the decision

Only after the instructor confirms a decision, run `correct` with that student's printed number and answer. For example, **only if they confirm a blank for D01 on question 1**, run

```sh
bubblesheet correct --project exams/first-run --student D01 --question 1 --answer -
```

A correction regrades the saved reading. Show the actual change in pending items and scores, even if the score stayed the same. If they defer a decision, keep the score provisional. For any additional flags, follow the same review procedure.

```sh
bubblesheet status --project exams/first-run
```

Link to the gradebook and `results/items.csv`. Show one example from `results/assignments.csv` of how an original question maps to a printed number. Point out that `results/responses.ep` preserves each student's version for EDSL analysis. Keep the practice tour local. Summarize what the instructor did and what remains open. Ask whether they want to try printing one page, create an exam from their own questions, or stop here. Wait before starting a real project. Use a fresh folder and run `bubblesheet guide --exam` for the real exam workflow.
