# First exam with BubbleSheet

Run `bubblesheet guide` and follow [the exam workflow](SKILL.md).

1. Gather or draft the actual exam questions, roster, and optional instructor key.
2. Save and reopen `survey.ep` before converting it to paper.
3. For a multi-page exam, ask about bubbles beside the questions versus a separate
   scannable answer sheet. Ask about duplex printing; use `--duplex` for spacers.
4. Build the draft PDF and separate `upload/upload_survey.ep`. Relay non-default
   question-format warnings. Every page is marked **DRAFT — NOT READY TO PRINT**.
   Show the PDF and get content feedback; revise as needed.
5. Deploy the collection survey as an EP Humanize job when authorized. Show the final
   PDFs and verify the submission QR before print approval. Print the returned final
   copies, including the handout when present. **Scan to complete** is at the upper left;
   **Exam / page ID — Do not scan** is at the upper right. Draft approval covers content only.
6. Each student opens one link, attaches every numbered answer page in its matching
   upload field, and submits once. Skip spacers and question-only handouts.
7. Fetch and read. Inspect flagged crops, record clear interpretations with
   `correct --source agent --note`, and ask about genuinely ambiguous marks.
8. For writing, develop or use the rubric and run EDSL transcription and grading jobs.
   Run `bubblesheet guide --written` for the complete workflow. A grading request includes
   ordinary model costs; do not require separate quotes for each paid step unless requested.

Do not steer the instructor into a rehearsal, simulation, or pilot. Those tools are
available only when explicitly requested, and are never prerequisites for an exam.
