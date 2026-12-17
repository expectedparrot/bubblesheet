# Local paper event

Open index.html in the results folder. Run `python paper_event/verify.py .` in the extracted bundle to compare the saved rosters, every result, retry and review counts, and both versions of the participant receipts. It regenerates participants.csv with the standard library. The fixtures use synthetic seats. The ledger response UUIDs refer only to the test database.

The event starts with four local surveys with 80 individually numbered packets each. Group A uses one card. Group B uses two sheets per participant. Group C requires processing paper before the follow-up. Its prompt includes the first rating. Group D permits independent online questions and starts half of its online submissions before the paper burst. All forms permit both staff and phone uploads. A packet is the unit of identity. Reusable unnumbered photocopies cannot support this assertion.

Room preparation derives marks from PDF drawing paths. Synthetic phones send rotated JPEGs. Staff send interleaved PDF pages from one form, with a separate wrong-form upload as a negative control. The clock runs in real time through the HTTP 429 window. The client retries with the original upload IDs after the window. The proposed patch gives people an explanation and a link. It does not automatically resubmit a file. The program acts as two reviewers for each double mark. Both send the intended answer and only one may commit it.

The local ASGI app uses Coopr routes and a real PostgreSQL database. Authentication is stubbed for the owner. The scan worker runs inline. To test recovery, one batch is held, its clock is advanced by setting its creation timestamp back four minutes, and a synthetic exception interrupts the worker after two answers are written. Four workers retry the same committed batch. Separate probes inject a client disconnect during a multipart body and a broken pipe as the app starts the response. Agent inference and external notification delivery are out of scope. We record the callback handoff with a mock. Completion resolves through Coopr’s browser attempt service and the EDSL Results compiler. No physical camera, production browser, proxy, broker or external account participates.

The two runs use the same seed 84627, different packet tokens and separate database rows. Task ordering can vary. In particular a dual submission may land through the proctor or phone first. The timeline records concurrent jobs. Additional staged faults, reviewer calls and final retries are recorded in metrics and interruptions. A receipt count is per upload. The results count is per participant.

## Reproduction

Use Python 3.12 with Coopr backend dependencies, EDSL paper extras and PyMuPDF 2.2. The test used EDSL 1f7d9e0d8 and Coopr 2b72c69f7 with the previous paper validation changes (coopr-base.patch in the archive). Apply the base patch only to a clean matching checkout. Keep the router unmodified for comparison. preview.py applies receipts.patch in a temporary folder and loads it into the test app only.

Use an isolated disposable PostgreSQL database with the migrated schema. The fixture checks the socket, database name and empty read-only URL. Configure the same dedicated test database as below or adapt both guards in survey_lab/survey_fixture.py. Recovery sweeps can expire old test records. Never run on a shared database. Set SRC to the unzipped bundle root, B to Coopr’s backend directory, E to the EDSL root and OUT to a fresh directory. The test adds local users, surveys and responses. Both event runs wait through the real one-minute limit.

```sh
cd "$B"
export COOPR_BACKEND="$B" OPENAI_API_KEY="" EDSL_TRACKING=false
export PYTHONPATH="$SRC/paper_event:$SRC/survey_lab:$E:$B:$PYTHONPATH"
export APP_DATABASE_PATH='postgresql+asyncpg://johnhorton@/paper_lab_1216?host=/private/tmp/paper-postgres&port=59471'
export APP_DATABASE_PATH_READ_ONLY='' APP_DOMAIN=http://127.0.0.1:59525
export NOTIFICATION_QUEUE_REDIS_BROKER_URL=memory:// NOTIFICATION_QUEUE_REDIS_RESULT_URL=cache+memory://
export HUMAN_SURVEY_BACKGROUND_INLINE=true
EV="$SRC/paper_event"
python "$EV/event.py" --out "$OUT/first"
python "$EV/preview.py" --out "$OUT/preview"
python "$EV/interruptions.py" "$OUT/first"
python "$EV/preview.py" --interruptions "$OUT/preview"
python "$EV/preview.py" --receipt-check
python "$EV/verify.py" "$OUT"
```

The included HTML report is a snapshot. retry.html is a captured response with the local return link disabled. The only code proposed for Coopr is receipts.patch. It preserves the existing rate limit, restricts the receipt lookup to the same form and packet, and uses the existing receipt response fields.
