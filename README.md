<img align="right" src="docs/logo.png" width="160" alt="BubbleSheet logo showing the Expected Parrot filling in a quiz">

# BubbleSheet

**Created by [Expected Parrot](https://www.expectedparrot.com/)**<br>
Turn an EDSL survey into personalized paper exams. Grade scans locally or collect photos through **Expected Parrot Humanize**. Your coding agent runs the software and shows you any marks that need your judgment.

![The practice run starts with three personalized quizzes. BubbleSheet flags a blank on a simulated scan. After you confirm the blank, the gradebook shows scores of 1/5, 2/5 and 4/5.](docs/practice.png)

[Sample with inline bubbles](example/quickstart/inline.pdf) · [Sample with an answer grid](example/quickstart/sample.pdf) · [Guided tour](skills/bubblesheet/FIRST_RUN.md) · [Command reference](docs/cli.md)

## Start with your coding agent

Open your coding agent in any folder where you want to keep the practice exam. Use an agent that can run commands, such as Codex or Claude Code.

**Click the copy icon** on the block below, paste it into your agent's chat, and press Enter. The agent installs BubbleSheet directly from GitHub. **EDSL installs automatically** in the same environment. You don't need to download a ZIP, clone a repository, or run a terminal command.

```text
Use uv or pip in an isolated Python 3.12 environment to install
"bubblesheet[heic] @ git+https://github.com/expectedparrot/bubblesheet.git"
Verify that the included EDSL CLI works by running "ep --help" in that environment.

Run "bubblesheet guide" and follow its instructions using the installed CLI.
Show me the sample quiz, simulate a scan, and walk me through grading it.
Explain one step at a time and wait for my decisions. Keep the demo local.
Use only fictional data. Don't publish anything or ask for an API key.
```

**What you'll see** — Three fictional students each get five questions from a pool of ten. Your agent shows you the PDF, grades a simulated scan, and brings you a close-up of a blank answer. You can confirm the blank and see the gradebook update. You don't need a printer, student records, or an Expected Parrot account for the tour.

## How it works

![The agent turns questions, a class list, and a key into personalized PDFs. Completed sheets arrive by scanner or optional phone upload. BubbleSheet grades them, you review uncertain marks, and the agent shows you the results.](docs/workflow.svg)

**Before class**, give your agent a question document, a class list, and an answer key. It can turn your questions into an EDSL survey, the structured file BubbleSheet uses to build the exam. You can also start with an existing survey or ask the agent to draft questions. Check the wording and key before you print.

**In class**, give each student the pages bearing their name and ID. Print single-sided at **100% actual size**. Students fill circles for single answers and squares for questions with multiple answers. Use dark pencil or black pen.

**After class**, scan the stack into a PDF in any order, or collect phone photos. BubbleSheet uses the corner squares to straighten each image and the grading code to identify the student, form, and page. It reads the marks and applies the key. Your agent shows you missing pages, rejected images, and any marks that need review.

## What you can ask for

| What you want | Try saying this to your agent |
|---|---|
| Bubbles next to each choice | “Use inline bubbles so students mark their answers right beside the choices. Show me the PDF before I print.” |
| Written answers | “Give the definition one line, the explanation six lines, and the essay 38 lines. Save the handwriting and let me review the text before grading.” |
| Continuous answers | “Give students a line from 0 to 100 labeled only at the ends. Record the X position and report one decimal place.” |
| Whole years | “Print a ruler from 1770 to 1790. Snap to the nearest year and give credit for 1775.” |
| A short quiz with a grid | “Put the answer grid at the top and the five questions below it.” |
| A long exam | “Make a separate question booklet and answer sheet for each student. Use A4.” |
| An existing booklet | “I already have the questions printed. Give me just the answer grids in the same order.” |
| Different versions | “Give each student 20 of my 40 questions. Shuffle both the questions and the choices.” |
| A practice run | “Simulate phone photos, show me one flagged answer, and explain what happens if I leave it blank.” |
| A revised key | “I found an error in the answer key. Update it and regrade the saved readings.” |

With [inline bubbles](example/quickstart/inline.pdf), students fill the letter next to their answer. Scan or photograph **every page**. Each question and its choices stay together, even when versions differ. To try this layout, ask your agent to use `bubblesheet demo --inline-bubbles` in a fresh project.

### Try a multi-part problem set

[Preview the three-page exam](example/quickstart/practice.pdf) · [Set up paper formats](docs/paper-options.md)

Ask your agent to run `bubblesheet demo --problem-set --project exams/budget`. One EDSL `Instruction` gives students a household budget and two prices. They bubble an exact dollar amount, show their calculations, plot a basket, match prices and draw the budget line. The shared information repeats on each page.

BubbleSheet reads the digits, matches, point and straight line locally. You set the graph tolerances. For partial credit, review the saved calculations and optionally grade them with a separate rubric.

### Try 14 more EDSL question types

[See the four-page coffee market exam](example/quickstart/types.pdf) · [Question types and answer formats](docs/question-types.md)

Ask your agent to run `bubblesheet demo --all-types --project exams/coffee` in a fresh folder. The example combines ranking, a matrix, yes/no, Likert and numeric scales, Top K, lists, typed fields, two kinds of write-ins, a budget, a probability distribution, demand at several prices, and a supply and demand drawing.

The reader checks marks and totals locally. It saves individual handwriting and drawing crops for review. You can enter text yourself or request transcription. To grade a drawing, include it in a rubric and choose a vision model. That step sends the crop through Expected Parrot. Review its draft score separately.

Ask your agent to show the PDF and check missing keys before printing. Unsupported question types stop the import and identify the affected questions.

### Short answers and essays

[Blank exam](example/quickstart/written.pdf) · [Completed example](example/quickstart/written-example.pdf) · [Transcripts and draft grades](example/quickstart/written-report.md)

Ask your agent to run `bubblesheet demo --written --project exams/writing`. The demo uses one line for a term, six for an explanation, and 38 for an essay that continues onto two more pages.

1. **Collect the handwriting.** Choose the number of lines for each EDSL `QuestionFreeText`. Scan every page in any order. BubbleSheet saves the answer areas locally and tracks missing pages.
2. **Save the text.** Ask your agent to transcribe the crops with a vision model, or supply your own text. Compare each transcript with the images and correct any mistakes.
3. **Grade when ready.** Provide a [rubric](example/quickstart/written-rubric.json) with criteria and points for each question. The model suggests scores and gives feedback. You review them separately from the answer-key scores.

Scanning stays local. Model transcription sends cropped images through Expected Parrot. Model grading sends the question, text and rubric. Student work can contain identifying details. Approve each use before sending it. See the [written answer commands](docs/cli.md#written-answers).

### Mark a number with an X

[See the numerical quiz PDF](example/quickstart/numerical.pdf) or ask your agent to run `bubblesheet demo --numerical --project exams/numbers`. By default students can mark an X **anywhere on the line**. On a 0–100 scale, an X three eighths of the way across gives about 37.5. You can hide intermediate ticks, round the result, or snap to the nearest tick for whole years. BubbleSheet saves the original measurement and flags unclear marks for review.

Use EDSL's `QuestionNumerical` with lower and upper bounds. You can mix rulers and bubbles on the same page. Allow for printing and scanning error when setting [rounding and grading tolerance](docs/cli.md#numerical-rulers).

### Try the exam before you print

Ask your agent to **“Plan a pilot with three fictional students per model. Show me the call count before running it.”** The optional [EDSL pilot](docs/preflight.md) tries every question in the pool. It highlights common wrong answers, possible wording problems and disagreements with your key. A live pilot sends exam material and fictional profiles through Expected Parrot and may incur model charges. The key and student records stay local.

After scanning, ask **“Compare the class with the pilot, question by question.”** If only 12 of 30 students got a question and 10 answered, the report shows **10 / 12 answered**. The other 18 never received it. Different versions may have different difficulty.

### One answer key for every version

You can sample questions, shuffle their order, and shuffle the choices independently. Sampling gives every student a distinct set without repeats within a set. Students can have some questions in common. BubbleSheet tells you if the pool is too small to give everyone a different set.

For example, in the [sample quiz](example/quickstart/sample.pdf), the question about a platform fee is **question 4, answer B** for the first student and **question 2, answer C** for the third. Both choices mean **$10**. You enter that answer once in the master key. BubbleSheet keeps track of the printed letters.

Keep the original PDFs and the entire exam folder together. The saved layout records each student's version. Use the **printed** question number and letter when making a correction. Ask the agent to check for wording such as “all of the above” or “see question 3” before shuffling.

### Two ways to collect answers

- **Local scans and photos.** Give your agent a PDF or a folder of images. Scan at 200–300 dpi or photograph the sheet flat in good light. Include all four corner squares and the codes. BubbleSheet can grade these files locally without an API key.
- **Personal upload links.** Ask your agent to create an Expected Parrot upload form and add a **SCAN ME to submit** code to each student's sheet. Students scan the larger code with their phone and upload a full-page photo. The smaller code identifies the page for grading. You can also distribute the personal links individually.

The upload option uses Expected Parrot's **Humanize** service. With your approval, the agent publishes an upload form and roster to Expected Parrot. Student uploads go there too. Configure `EXPECTED_PARROT_API_KEY` in the agent's environment. Keep the key, personal links, and coded PDFs private. If you're using a hosted coding agent, check your school's data rules before giving it student files.

## Review and export

When the reader flags a blank, faint mark, or multiple answers, your agent shows you the cropped image. You can confirm the answer, record a blank, or ask for a better scan. Treat scores as provisional while pages are missing or marks still need review.

| Ask your agent to show you | Where it lives in the exam folder |
|---|---|
| Each assigned question, its printed number, choices and response status | `results/assignments.csv` |
| [Native EDSL Results](docs/preflight.md#use-the-paper-data-in-edsl) with each student's version and original question names | `results/responses.ep` |
| Scores and printed answers for each student | `results/responses.csv` |
| Handwriting, transcripts, and draft rubric scores | `results/writing/`, `results/written.json`, `results/written-grades.csv` |
| How often each choice was selected across versions | `results/items.csv` |
| Missing pages, unreadable scans, and uncertain answers | `results/missing.csv`, `results/problems.csv`, `results/review.csv` |
| The private key for each randomized version | `grading/forms-<form_id>.csv` |

To pick up later, open the same folder and tell your agent, **“Check the status of my exam and show me what still needs review.”** Use a fresh folder for the next exam.

For manual installation, input formats, commands, and troubleshooting, see the [command reference](docs/cli.md). The [agent instructions](skills/bubblesheet/SKILL.md) explain how to run a real exam after the tour.
