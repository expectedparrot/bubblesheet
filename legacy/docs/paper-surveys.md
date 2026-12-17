# Paper surveys in EDSL and Coopr

Product and architecture proposal

**Make Paper a collection option on an existing Humanize survey.** A researcher can hand out paper, share a web link, or do both. Each accepted submission contributes one ordinary EDSL `Result` to the same `Results` collection.

## The first experience

A seminar organizer opens **Collect → Paper**, chooses **One-page photocopies**, and downloads a PDF. It asks for a rating and a handwritten suggestion. The organizer prints 40 copies, collects 32, and drops one 32-page scan into Coopr. Nobody in the audience needs a phone.

With automatic transcription enabled, Coopr might show **32 received · 29 accepted · 3 need review**. For each uncertain answer, the organizer sees the original crop beside the proposed value. They can correct it, confirm a blank where allowed, or discard the submission. Clear sheets appear in **Responses** immediately.

For self-submission, the organizer can enable **Upload by phone**. The printed QR opens a camera page for that form. Give participants one instruction per event to avoid collecting the same sheet twice. Staff can always use the authenticated bulk endpoint.

## EDSL interface

Proposed Python usage. The two PDF methods are new. Humanize and response retrieval already exist.

```python
from edsl import Coop

survey.to_pdf("proof.pdf")  # Local proof, no live collection

coop = Coop()
live = survey.humanize(human_survey_name="Seminar feedback")
coop.create_paper_form(live["uuid"], filename="handout.pdf", phone_upload=True)

# After collection, web and paper answers have the same question names and types.
results = coop.get_human_survey_responses(live["uuid"])
results.select("agent.collection_interface", "answer.rating", "answer.suggestion")
```

An existing deployment needs only its Humanize UUID. Creating a live form registers the exact PDF and its layout in Coopr. A local proof can show every survey's questions, with annotations for interactive behavior that cannot be represented faithfully.

## Skip instructions on paper

Print branching surveys by default. Translate EDSL rules into plain language wherever possible. Put a jump next to the choice that triggers it, and mark where everyone rejoins.

> **1. Did you attend the discussion after the talk?**
>
> ○ Yes → Continue to question 2
>
> ○ No → Go to question 3
>
> **2. What did the discussion add?**
>
> *Answer only if you marked Yes in question 1.*
>
> **3. What should the speaker change next time?**
>
> *Everyone answers this question.*

For a rule checked before a question, put the condition above the answer area. For an early ending, print **Stop here. Please return your form.** Use the final printed numbers and labels, adding page numbers for jumps across pages.

Respect EDSL rule priority when conditions overlap. If a rule is too complex to express reliably, flag the affected questions in the print preview and let the author supply wording. Offer a general fallback such as “Answer the questions that apply to you” where appropriate. Keep the original rule for processing.

When reading scans, use the saved rules and answers to reconstruct the path. A blank question 2 after **No** is a valid skip, even if question 2 is required. If question 1 is unclear or someone marked **No** and answered question 2, show both answers together for review. Preserve the marks and recompute the path after any correction.

## What the QR identifies

Use one small QR per page, on the writing side. Its opaque URL identifies the form revision and page. The scanner reads it even when phone uploads are disabled. Print alignment marks separately.

| Print mode | What counts as one submission |
| --- | --- |
| One-page photocopies | Each page in a batch or each confirmed phone upload. Copies share a QR. Identical answers are valid. |
| Unique packets, later | A generated packet ID groups pages across scans, even out of order. Print a distinct packet per respondent. An anonymous packet needs no name. |

A shared QR cannot reliably distinguish a second photo from another person's identical sheet. Deduplicate transport retries by upload key and page index. Flag suspected rescans for review. Use unique packets when preventing double submission matters.

## Where the work happens

1. **Render.** Extract BubbleSheet's layout and recognition code into a shared library. EDSL uses the renderer as an optional dependency. Coopr runs recognition in a dedicated worker. Keep rosters, grading and local project files outside this interface.
2. **Register.** Store an immutable form with the Humanize UUID, survey snapshot and digest, layout version, page geometry, and mapping from printed marks to original question names and typed values. Hold incompatible revisions for review if the live survey changes. Never interpret old paper using a new layout.
3. **Receive.** The proposed owner endpoint `POST /api/v0/human-surveys/{uuid}/paper-scans` accepts images or a PDF and returns a batch ID for status polling. Phone uploads use a revocable, upload-only link. Both paths check access, size and form membership, store scans privately, and enqueue the same Celery work.
4. **Read and review.** Align each page, decode marks, and propose handwriting transcripts if enabled. Keep crops, confidence, corrections and pending submissions in separate scan records. Check the response path before flagging missing required answers. Route unreadable codes, ambiguous marks and routing conflicts to review. Apply an explicit scan retention policy.
5. **Accept.** Validate against the original questions and enforce collection rules. In one transaction, claim the submission, create the human response, write typed answers, finalize it and link its UUID back to the scan. Dispatch normal completion callbacks after commit. Retrying an accepted submission returns the existing UUID.

## Integration details

Coopr's `HumanSurveyResponseProcessor.to_result_dicts` already feeds EDSL's `Results.from_human_responses`. Reuse that path for the web table, Python and saved Results. For example, marking the fourth circle on a 1–5 scale produces the integer `4` in `answer.rating`. The scan stays private to authorized reviewers. There is no second file-upload survey or synthetic interview.

Add `collection_interface="paper"` to Coopr's response constraints and schemas. Keep the existing live versus preview distinction. Update agent-only constraints, handoff queries and table visibility to check for agent interfaces explicitly. Paper responses have no agent participation mode.

### Code to build on

| Repository | Starting points |
| --- | --- |
| BubbleSheet | [Layout](../src/bubblesheet/sheets.py), [scan reader](../src/bubblesheet/reader.py) and [anonymous cards](../src/bubblesheet/feedback.py) |
| Coopr | `backend/app/crud/human_surveys.py` for answer writes and finalization, `backend/app/models/orm.py` for constraints, and `backend/app/helpers/human_surveys/human_survey_response_processor.py` for export |
| EDSL | `edsl/surveys/survey.py` for PDF export, `edsl/coop/coop.py` for live forms and `edsl/results/results.py` for the existing conversion |

Source review used the local `origin/main` snapshots of Coopr (`8f0f1521e`) and EDSL (`f3b44e1c7`).

## First release and acceptance test

Start with anonymous, single-page surveys containing choices, checkboxes, scales and short text. Include best-effort skip instructions and manual transcription. Before issuing a live form, name any remaining blockers such as answer-dependent wording, file uploads, randomized assignments or sign-in requirements.

Test with the 32-sheet seminar batch and eight browser responses. After resolving all three reviews and retrying the batch, expect 40 results, 32 marked `paper`, matching value types and no duplicate completion events. Then test a phone photo, a wrong-survey page and an old revision separately.

For the branching example, compare paper and browser results for both paths. Verify that a required blank in question 2 triggers review only on the **Yes** path. Test a conflicting mark and a correction to question 1.
