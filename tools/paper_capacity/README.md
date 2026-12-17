# Paper survey integration checks

Run these scripts in a local development environment with the matching EDSL and Coopr paper survey feature branches. They create synthetic surveys, scans, and responses. The service tests use a disposable PostgreSQL database, fake owner authentication, and local callback records. The browser test serves a synthetic account on loopback. Never point these fixtures at a shared application or production database.

Use Coopr's backend Python environment with the EDSL paper dependencies, PyMuPDF, OpenCV, pypdfium2, and zxingcpp. Use the database guard and setup in [the survey lab](../survey_lab/README.md) with the current Coopr migrations. Set B to the backend directory, E to the EDSL checkout, and SRC to this repository's tools directory. Run from the backend directory so the fixture can read its example configuration.

```sh
export PYTHONPATH="$SRC/paper_capacity:$SRC/paper_event:$SRC/survey_lab:$SRC/paper_lab:$E:$B:$PYTHONPATH"
export COOPR_BACKEND="$B" OPENAI_API_KEY="" EDSL_TRACKING=false
export NOTIFICATION_QUEUE_REDIS_BROKER_URL=memory:// NOTIFICATION_QUEUE_REDIS_RESULT_URL=cache+memory://
export HUMAN_SURVEY_BACKGROUND_INLINE=true APP_DOMAIN=http://127.0.0.1:59525
export APP_DATABASE_PATH_READ_ONLY=''
CAP="$SRC/paper_capacity"
python "$SRC/paper_lab/checks.py"
python "$CAP/burst.py" --count 300 --out "$OUT/class"
python "$CAP/burst.py" --count 90 --reusable --out "$OUT/reusable"
python "$CAP/fairness.py" "$OUT/retries.json"
python "$CAP/queued.py" "$OUT/queue" 120
python "$CAP/legibility.py" "$OUT/type"
python "$CAP/writing.py" --out "$OUT/writing"
python "$CAP/writing.py" --noise --seed 35189 --out "$OUT/noise"
python "$CAP/routing.py" --seed 262912 --out "$OUT/routes"
python "$SRC/paper_event/event.py" --out "$OUT/event"
```

Choose a fresh OUT directory and set APP_DATABASE_PATH to the isolated database accepted by survey_fixture.py. The queue check needs redis-server and runs a private Unix socket and a worker subprocess. The event and survey lab reports and preview patch document earlier experiments. Their saved-count assertions target those historical runs. Use routing.py for the updated stop instructions.

To replay saved JPEGs, generate the main and holdout image sets with the [paper lab](../paper_lab/README.md), then run the following command. The source directory contains cases.jsonl and images, with the second set under holdout. The transfer and challenge groups generate their own images.

```sh
python "$CAP/scans.py" --source "$SOURCE" --out "$OUT/replay" transfer challenge holdout main
```

The experimental browser fixture uses the Collect and Responses components with a synthetic owner. Set NODE_PATH to the frontend node_modules directory. Build panel.js using bundle.cjs and compile the frontend Tailwind styles to panel.css in the same output directory. Run web.py with that directory and APP_DOMAIN=http://127.0.0.1:59591. Run browser.py in a second process with the same directory, Playwright and Chrome. The fixture shuts down after 20 minutes. Its initial end-to-end run was interrupted before it could connect.

These tests use simulated marks and image effects. They measure known cases and can be rerun to check regressions. They do not measure accuracy on physical submissions.
