<img align="right" src="docs/logo.png" width="160" alt="BubbleSheet logo showing the Expected Parrot filling in a quiz">

# BubbleSheet

**Created by [Expected Parrot](https://www.expectedparrot.com/)**<br>
Turn an EDSL survey into personalized paper exams. By default, collect completed exams through an [EP Humanize upload job](#two-ways-to-collect-answers). Students open the link on their phones and upload a photo of each completed page. BubbleSheet grades the answers locally, and your coding agent shows you any marks that need your judgment.

[All 19 question types](#question-gallery) · [Fun ideas for class](#fun-ideas-for-class) · [Sample with inline bubbles](example/quickstart/inline.pdf) · [Sample with an answer grid](example/quickstart/sample.pdf) · [Exam guide](skills/bubblesheet/SKILL.md) · [Command reference](docs/cli.md)

## Start with your coding agent

Open your coding agent in any folder where you want to keep the exam. Use an agent that can run commands, such as Codex or Claude Code.

**Click the copy icon** on the block below, paste it into your agent's chat, and press Enter. The agent installs BubbleSheet directly from GitHub. **EDSL installs automatically** in the same environment. You don't need to download a ZIP, clone a repository, or run a terminal command.

```text
Use uv or pip in an isolated Python 3.12 environment to install
"bubblesheet[heic] @ git+https://github.com/expectedparrot/bubblesheet.git"
Verify that the included EDSL CLI works by running "ep --help" in that environment.

Run "bubblesheet guide" and follow its instructions using the installed CLI.
Help me build my exam: save survey.ep first, then show me the paper draft for feedback.
Offer individual or group packets, an instruction cover, and optional follow-up
questions on the Humanize upload survey.
For a multi-page exam, ask about inline bubbles versus a separate answer sheet.
Ask about duplex printing. Use EP Humanize to collect completed exams, and print
Scan to complete links on the final PDFs. Do not start with a rehearsal or simulation.
```

**What you'll see** — Your exam saved as `survey.ep`, a paper draft to review, and a separate
`upload/upload_survey.ep` containing file-upload questions. After feedback and authorized
deployment, the printable PDF includes a **Scan to complete** QR at the upper left and
a distinct **Exam / page ID — Do not scan** code at the upper right. Review PDFs carry
a large **DRAFT — NOT READY TO PRINT** watermark until submission links are added.
Review the final PDFs before printing; draft approval covers exam content only.

## How it works

![The agent turns questions, a class list, and a key into personalized PDFs. Completed sheets arrive through EP Humanize by default. BubbleSheet grades them, you review uncertain marks, and the agent shows you the results.](docs/workflow.svg)

**Before class**, give your agent a question document, a class list, and an answer key. It saves your questions as a native EDSL `survey.ep` before building the paper exam. You can also start with an existing survey or ask the agent to draft questions. Check the wording and key before you print.

**In class**, give each student the pages bearing their name and ID. Print at **100% actual size**. For duplex, build with `--duplex` and flip on the long edge; spacer pages keep students on separate physical sheets. Students fill circles for single answers and squares for questions with multiple answers. Use dark pencil or black pen.

**After class**, ask your agent to download the photos students submitted through the survey, or give it a PDF of the scanned exams in any order. BubbleSheet uses the corner squares to straighten each image and the grading code to identify the student, form, and page. It reads the marks and applies the key. Your agent shows you missing pages, rejected images, and any marks that need review.

## Manage a semester

Give your agent one class list with stable student IDs. Each assignment keeps its own
roster, so joining or dropping the course leaves earlier work intact. Try asking your agent
to do the following.

> Set up Economics for the fall semester. Print an attendance sheet for today and put
> students with fewer turns first on my cold-call list. For the next lab, make teams
> of four and minimize repeated pairings. Show me who has missing work and who is below
> 70% on the scored questions.

The [course workflow](docs/cli.md#manage-a-semester) creates a private, offline overview.
Search by student, filter for pending work, and open any name to check assignment scores,
attendance and participation. Downloadable CSVs keep assignment details and dated records
alongside the weighted gradebook. The objective average excludes unresolved scores, written
grades and participation.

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
| [Shared group assignments](docs/cli.md#shared-group-assignments) | “Preview random groups of up to five, then let me swap a few names. Print one packet per team and give everyone on it the same grade.” |
| [Cold calling](docs/cli.md#cold-calling) | “Shuffle my roster for today. Give me a printable list with bubbles for Answered, Answered well, Pass and Not present.” |
| [Restaurant comment cards](docs/cli.md#restaurant-comment-cards) | “Print two 4 × 6 cards per sheet with one shared photo upload QR. Summarize ratings and show me the handwritten notes.” |
| [360 peer feedback](docs/cli.md#360-peer-feedback) | “Give everyone their own paper to rate their teammates on meeting deadlines and supporting others. Put the same feedback upload QR on every sheet. Show me the results separately from grades.” |
| Phone submissions | “Create a live survey where students can upload photos of their exams. Print each student's personal link as a QR code on their paper.” |
| [Questions after the uploads](docs/cli.md#questions-after-the-uploads) | “After the last photo, ask students in Humanize how much time they spent studying. Keep that answer separate from grades.” |
| [A cover for a timed start](docs/cli.md#instruction-only-cover-page) | “Put ‘Keep this booklet closed until 10 am’ on an otherwise blank cover. Leave the back blank for duplex printing.” |
| A revised key | “I found an error in the answer key. Update it and regrade the saved readings.” |

## Question gallery

[Open the completed six-page exam](docs/gallery/completed.pdf) · [Answer formats and scoring](docs/question-types.md) · [Paper settings](docs/paper-options.md)

This café economics exam shows **all 19 supported EDSL question types**. Blue marks show a fictional student's responses. BubbleSheet read the completed PDF and scored all nine keyed answers correctly. The other ten questions collect preferences, written answers and a drawing.

### Pick one or several

**Multiple choice and dropdowns both ask students to choose one answer.** On paper, both use the same row or grid of circles. The [full exam](docs/gallery/completed.pdf) includes both EDSL types in questions 1 and 2, so the gallery shows one example.

Squares let students pick several answers. In question 4 they can choose any number of extras. In question 5 they must pick exactly two fixed costs.

![Multiple choice and dropdowns share a single-choice format. The student picks $120, answers Yes, selects two optional extras and chooses exactly two fixed costs.](docs/gallery/choices.png)

`QuestionMultipleChoice` · `QuestionDropdown` · `QuestionYesNo` · `QuestionCheckBox` · `QuestionTopK`

### Classify, rank and rate

A matrix gives credit row by row. For [matching](docs/paper-options.md#matching), require a different column for each row. A ranking can earn partial credit for each correctly ordered pair. In question 7 the student ranks Cy first, Ava second and Bo third.

![The student classifies three market shifts, ranks buyers by surplus, agrees with a statement on a five-point Likert scale and rates confidence four out of five.](docs/gallery/grids.png)

`QuestionMatrix` · `QuestionRank` · `QuestionLikertFive` · `QuestionLinearScale`

### Mark a number, split a budget or predict an outcome

The first X lands at **37.5%**. Students can mark anywhere on a continuous ruler. For whole years, you can [snap to ticks](docs/cli.md#numerical-rulers). For exact amounts, use [one column of bubbles per digit](docs/paper-options.md#exact-numerical-entry).

![A continuous ruler marked at 37.5 percent, a $100 budget split equally, a forecast of 75 and 25 percent, and purchases of three, two and one cups as prices rise.](docs/gallery/numbers.png)

`QuestionNumerical` · `QuestionBudget` · `QuestionDistribution` · `QuestionDemand`

Linked rulers get one X per row, including zeros. BubbleSheet checks that a budget adds up to the stated amount and probabilities add up to 100%. Question 13 gives you one quantity at each price, enough to draw a demand curve.

### Collect a list, named values or a write-in

A list keeps the order of the answers. A dictionary gives each value a name and a type. In question 15, the buyer and seller each get a separate integer field. For either kind of **Other** answer, students mark the option and write in the box.

![Two coffee substitutes in a list, $3 each for buyer and seller, Hot chocolate as a single write-in, and Price plus Quiet seating as a multiple-selection response.](docs/gallery/fields.png)

`QuestionList` · `QuestionDict` · `QuestionMultipleChoiceWithOther` · `QuestionCheckBoxWithOther`

### Draw a graph and explain it

Give students a blank frame, a grid, axes or an image to annotate. Follow the drawing with a one-line response, a short explanation or a multi-page essay. BubbleSheet saves the drawing and writing separately so you can review both.

![A supply and demand graph shows the supply curve shifting up. The student explains in two lines why higher roasting costs raise the equilibrium price.](docs/gallery/drawing.png)

`QuestionDiagram` · `QuestionFreeText`

For a [single point or straight line](docs/paper-options.md#plot-a-point-or-draw-a-line), BubbleSheet can measure the mark and grade it locally within your tolerance. For a freehand sketch like question 18, review the image yourself or request a draft vision-model grade with a rubric.

## Fun ideas for class

These are activities you can ask your coding agent to set up. BubbleSheet collects the responses. Your agent can use the exported data to make the charts and comparisons.

| Activity | Try asking your coding agent |
|---|---|
| **Make a live demand curve** | “Ask how many cups each student would buy at five prices. After we scan, add up the quantities at each price and plot the class demand curve. Let everyone predict its shape first.” |
| **Run a framing experiment** | “Randomly split my roster in two. Give one group a choice framed as a 90% chance of success and the other a 10% chance of failure. Make two ungraded quizzes in separate folders, then compare the share choosing each option.” |
| **Find confident mistakes** | “After each problem, ask students for the probability that they got it right. Group answers by confidence. When students said 80%, how often were they right?” |
| **Vote, discuss, vote again** | “Collect a first vote on a tricky question. Show the class the distribution without revealing the key. After a minute of discussion, collect a second vote and show which answers people switched between.” |
| **Test for a first-choice effect** | “Give everyone the same questions and shuffle the choices. Use the saved option order to check whether an answer was picked more often when it appeared first.” |
| **Challenge the models** | “Pilot the quiz with two models. After class, find one question the students handled better and one the models handled better. Show me the common wrong answers and the number of responses behind each comparison.” |

For class discussion, show aggregate results and keep names and individual answers private. When students get different questions, [compare only the students assigned each item](docs/preflight.md#after-scanning).

## More ways to use BubbleSheet

### Try the included examples

These examples are available when you explicitly request a demo in a fresh folder. The examples are included with the CLI. For your own exam, ask the agent to check the PDF and flag missing keys before you print. If a question type is unsupported, the importer stops and names the affected questions.

| Ask for | Command | What to look for |
|---|---|---|
| [Inline bubbles](example/quickstart/inline.pdf) | `bubblesheet demo --inline-bubbles --project exams/inline` | Students fill the letter beside each choice. Scan every page. |
| [Coffee markets](example/quickstart/types.pdf) | `bubblesheet demo --all-types --project exams/coffee` | This four-page example covers 14 of the 19 types in the gallery. |
| [Numerical rulers](example/quickstart/numerical.pdf) | `bubblesheet demo --numerical --project exams/numbers` | Try whole years and continuous percentages. Check rounding and tolerance on a practice scan. |
| [Multi-part problems](example/quickstart/practice.pdf) | `bubblesheet demo --problem-set --project exams/budget` | One EDSL `Instruction` keeps the budget and prices with all four parts when shuffling. |
| [Short answers and essays](example/quickstart/written.pdf) | `bubblesheet demo --written --project exams/writing` | One line for a term, six for an explanation and 38 for an essay across pages. |

### Review the reasoning as well as the answer

[Completed writing sample](example/quickstart/written-example.pdf) · [Transcripts and draft grades](example/quickstart/written-report.md) · [Example rubric](example/quickstart/written-rubric.json)

You can [add space for calculations](docs/paper-options.md#show-your-work) below an objective question. Grade the final answer with the key and award separate credit for the method. For longer answers, choose how many lines to print and scan every page. BubbleSheet tracks missing pages and saves the answer areas locally.

Supply your own transcripts or ask for [model transcription and grading](docs/cli.md#written-answers).
These commands use EDSL jobs with image inputs. The agent can develop a scoring rubric from your
prompt and learning objective, then return the transcript, score and criterion-level feedback.
A grading request covers ordinary model costs without separate approval for every call; explicit
budgets and approval conditions still apply. Selected crops, prompts and rubrics go through
Expected Parrot and may contain identifying details. Check transcripts against the scan and
review model grades separately from answer-key scores. Use `bubblesheet guide --written` for
the full workflow and a custom EDSL job example.

### Optional pilots, only when requested

A pilot is not part of the default exam workflow. If explicitly requested, the [EDSL pilot](docs/preflight.md) tries every question in the pool. It highlights common wrong answers, possible wording problems and disagreements with your key. A live pilot sends exam material and fictional profiles through Expected Parrot and may incur model charges. The key and student records stay local.

After scanning, ask **“Compare the class with the pilot, question by question.”** If only 12 of 30 students got a question and 10 answered, the report shows **10 / 12 answered**. The other 18 never received it. Different versions may have different difficulty.

### One answer key for every version

You can sample questions, shuffle their order, and shuffle the choices independently. Sampling gives every student a distinct set without repeats within a set. Students can have some questions in common. BubbleSheet tells you if the pool is too small to give everyone a different set.

For example, in the [sample quiz](example/quickstart/sample.pdf), the question about a platform fee is **question 4, answer B** for the first student and **question 2, answer C** for the third. Both choices mean **$10**. You enter that answer once in the master key. BubbleSheet keeps track of the printed letters.

Keep the original PDFs and the entire exam folder together. The saved layout records each student's version. Use the **printed** question number and letter when making a correction. Ask the agent to check for wording such as “all of the above” or “see question 3” before shuffling.

### Two ways to collect answers

- **Default: students submit through EP Humanize.** Deploy the separate collection survey, then print the returned PDF with each student's personal **Scan to complete** QR. Each student opens their link once, uploads one photo per numbered answer page into its matching field, answers any follow-up questions in Humanize, and submits once. Photograph both sides separately when both have answers. Skip covers, duplex spacers and question-only handouts. The separate **Exam / page ID** QR identifies the form, student, and page for grading.
- **Local collection, when requested.** Give your agent a PDF or folder of images. Scan at 200–300 dpi or photograph each answer page flat in good light, with all four corner markers and codes visible. Read all pages together; BubbleSheet identifies them in any order.

For a multi-page exam, choose bubbles beside each question or a separate answer grid. A separate grid often needs just one upload; the actual page count depends on the exam. Special response formats, including written answers, currently require inline pages. BubbleSheet warns about non-default question formats.

**Humanize** is Expected Parrot's service for hosting live surveys and collecting responses. With your approval, your agent publishes the upload survey and class roster to Expected Parrot. Expected Parrot receives the photos, and your agent downloads them for local grading.

To use phone submissions, configure `EXPECTED_PARROT_API_KEY` in your agent's environment. Keep the key, personal links, and coded PDFs private. If you're using a hosted coding agent, check your school's data rules before giving it student files.

## Review and export

When the reader flags a blank, faint mark, or multiple answers, your agent inspects the saved
crop. It records clear readings with an evidence note and asks you about genuinely ambiguous
marks or a needed rescan. Correction history distinguishes agent interpretations from your
decisions. Treat scores as provisional while pages are missing or marks still need review.

| Ask your agent to show you | Where it lives in the exam folder |
|---|---|
| Each assigned question, its printed number, choices and response status | `results/assignments.csv` |
| [Native EDSL Results](docs/preflight.md#use-the-paper-data-in-edsl) with each student's version and original question names | `results/responses.ep` |
| Scores and printed answers for each student | `results/responses.csv` |
| Answers to any follow-up questions on the Humanize upload survey | `upload/post_upload_answers.json` |
| Handwriting, transcripts, and draft rubric scores | `results/writing/`, `results/written.json`, `results/written-grades.csv` |
| How often each choice was selected across versions | `results/items.csv` |
| Missing pages, unreadable scans, and uncertain answers | `results/missing.csv`, `results/problems.csv`, `results/review.csv` |
| The private key for each randomized version | `grading/forms-<form_id>.csv` |

To pick up later, open the same folder and tell your agent, **“Check the status of my exam and show me what still needs review.”** Use a fresh folder for the next exam.

For manual installation, input formats, commands, and troubleshooting, see the [command reference](docs/cli.md). The [agent instructions](skills/bubblesheet/SKILL.md) describe the default exam workflow.
