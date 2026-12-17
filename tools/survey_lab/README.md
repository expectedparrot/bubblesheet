# Generated survey lab

Open the results folder's index.html. The embedded illustrations work offline. Expand the last section to open marked test packets or inspect expected and recorded values. Each PDF contains synthetic data and QR codes for the isolated local test environment. The first run and Letter retries are separate. The CSV retains both rows when a survey was resized.

## What ran

The primary seed was 121612. The generator interleaves sizes, question types, prompt and label lengths, collection instructions, optional blanks, forward jumps, early stops and skips. A few short forms can repeat across configurations. There are 400 test cases, including 40 deliberate overflow controls. The two valid answers per accepted design exercise both sides of the initial yes/no decision. Some forms also receive an extra conflicting packet. No instruction or rule execution is shared between the key generator and Coopr's routing engine.

The printed circles are located by their cubic vector paths. Actual positions, text runs, option labels and packet metadata are checked against the survey and EDSL layout. The filler selects vector paths by source option order. It does not use layout coordinates to place marks. A deterministic permutation shuffles pages from all respondents on a form. Coopr registers forms and accepts PDFs through the owner routes in an in-process ASGI app. Its background scan runs inline. A local PostgreSQL database persists responses. The fixture compiles EDSL Results and compares typed values and question presentation to the key. Sampled online attempts call the browser service directly. Notification dispatch is mocked.

The first label experiment (seed 93595) and its follow-up (192701) separate recognition from collection. These JPEGs go through the Coopr image reader and rules, with review proposals applied offline. The second experiment changes label wording, glare strength and the targeted line of wrapped answers. Multiple cases share a template. These are repeated conditions, not independent samples from a known population. The tests assign an intended selection to a text circle. Notes beside text are defined as nonselections. A human reader might disagree.

The revised experiment in label_check.py measures extra ink over the actual text runs, including continuations. It compares 32 angular sectors around a bubble and retains the earlier low-contrast check. Fewer than 23 sectors with sufficient contrast or at least 32 unexpected dark pixels on a printed text line request review. The experiment uses short Latin-script templates with known typefaces. It has no production fallback for a template where the printed label cannot be matched. The current scanner in Coopr is unchanged by this lab.

## Reproduce

From the bundle root, verify the saved records with Python 3.12 alone using `python survey_lab/verify.py .`. Run with assertions enabled. This also rebuilds surveys.csv.

Full reruns need Coopr 2b72c69f7 with the earlier paper-validation patch, EDSL 1f7d9e0d8 with its paper extras, the Coopr backend environment and PyMuPDF 2.2. See the earlier simulator README for image versions. Use an isolated, disposable, migrated PostgreSQL database. The fixture in survey_lab/survey_fixture.py checks the socket URL and database name before adding records. Match the local configuration below or adapt both guards to the dedicated database. No external provider is needed. Set B to the Coopr backend, E to the EDSL repository, SRC to the extracted bundle root and OUT to an empty results directory. Use Coopr's Python environment.

```sh
cd "$B"
export COOPR_BACKEND="$B" OPENAI_API_KEY="" EDSL_TRACKING=false
export PYTHONPATH="$SRC/survey_lab:$SRC/paper-validation:$SRC/paper_lab:$E:$B:$PYTHONPATH"
export APP_DATABASE_PATH='postgresql+asyncpg://johnhorton@/paper_lab_1216?host=/private/tmp/paper-postgres&port=59471'
export APP_DATABASE_PATH_READ_ONLY='' APP_DOMAIN=http://127.0.0.1:59525
export NOTIFICATION_QUEUE_REDIS_BROKER_URL=memory:// NOTIFICATION_QUEUE_REDIS_RESULT_URL=cache+memory://
export HUMAN_SURVEY_BACKGROUND_INLINE=true
T="$SRC/survey_lab"
python "$T/run_survey.py" --out "$OUT/cases"
python "$T/run_survey.py" --out "$OUT/retry" --resize letter --ids 14 36 37 38 39 46 62 63 78 84 85 87 110
python "$T/transfer.py" --out "$OUT/transfer"
python "$T/transfer.py" --challenge --seed 192701 --out "$OUT/challenge"
python "$T/verify.py" "$OUT"
```

The retry list corresponds to the saved first run. Test fixtures add users, surveys and responses. Survey designs and marks are seeded. Registration generates new packet tokens and QR codes on each run. The tests can therefore surface changes in alignment or QR recognition. Existing case files are skipped unless --replace is set. The report is a snapshot of this run. Its builder checks the expected totals.

For the optional replay use `python "$T/replay.py" --source /path/to/paper-simulator --out "$OUT"`. The original 12,000 full-resolution files stay in the local simulator directory to keep this archive small. They can be regenerated from the included paper_lab scripts. Only the 7,827 originally accepted images are eligible for a new review decision. Their bytes are checked against the previous SHA-256 hashes. The other 4,173 already went to review or retake.
