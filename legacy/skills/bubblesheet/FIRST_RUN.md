# First exam with BubbleSheet

Run `bubblesheet guide` and follow [the exam workflow](SKILL.md).

For a semester, start with `bubblesheet course --project courses/econ --roster roster.csv`
and use `setup --course courses/econ --project courses/econ/quiz1` with the survey.
Use `attendance` or `cold-call --least-called` in the course folder for dated instructor
sheets. Use `course-report` there to refresh the private overview.

For a cold-call list, run `bubblesheet cold-call --roster roster.csv --project DIR`
and show `data.pdf`. Add `--date YYYY-MM-DD` for a different day. Save `data.project`
for reading this meeting's marked pages. Skip the exam workflow below.

1. Gather or draft the actual exam questions, roster, and optional instructor key.
   Offer individual or shared packets. For groups, preview `bubblesheet groups --roster roster.csv`
   with `--group-size N` or `--groups teams.json`. Show the teams. Add the same group options
   to setup, including `--group-seed SEED` from the preview for a random draw.
2. Save and reopen `survey.ep` before converting it to paper.
3. For a multi-page exam, ask about bubbles beside the questions versus a separate
   scannable answer sheet. Ask about duplex printing; use `--duplex` for spacers.
   Offer an optional instructions-only cover with `--cover-page`.
4. Build the draft PDF and separate `upload/upload_survey.ep`. Offer optional follow-up
   questions on the Humanize form after the photos with `--post-upload-questions FILE`. Relay non-default
   question-format warnings. Every page is marked **DRAFT — NOT READY TO PRINT**.
   Show the PDF and get content feedback; revise as needed.
   For group work, offer 360 paper feedback. Use `bubblesheet peer-feedback --project DIR`
   after setup. Repeat `--question "TEXT"` for each 1–5 rating the instructor wants
   on paper for each teammate. Check the draft. When authorized, add `--deploy`
   for a single class upload QR on all feedback papers.
5. Deploy the collection survey as an EP Humanize job when authorized. Show the final
   PDFs and verify the submission QR before print approval. Print the returned final
   copies, including the handout when present. **Scan to complete** is at the upper left;
   **Exam / page ID — Do not scan** is at the upper right. Draft approval covers content only.
6. Each student or one member per group opens one link, attaches every numbered answer page in its matching
   upload field, answers any Humanize follow-ups, and submits once. Skip covers, spacers and question-only handouts.
   For 360 feedback, everyone submits their own paper using the shared feedback link.
   Run `bubblesheet peer-feedback --fetch --project DIR` and review the separate feedback reports.
7. Fetch and read. Inspect flagged crops, record clear interpretations with
   `correct --source agent --note`, and ask about genuinely ambiguous marks.
   Review shared work once by group ID and verify equal grades in every member's row.
8. For writing, develop or use the rubric and run EDSL transcription and grading jobs.
   Run `bubblesheet guide --written` for the complete workflow. A grading request includes
   ordinary model costs; do not require separate quotes for each paid step unless requested.

Do not steer the instructor into a rehearsal, simulation, or pilot. Those tools are
available only when explicitly requested, and are never prerequisites for an exam.
