# Paper survey lab

Generate synthetic completed EDSL surveys, send each JPEG through Coopr's local image reader and answer validation, and compare the result with the recorded intent. The optional second pass investigates whether the image contains enough evidence to trust an automatic acceptance. It never supplies an answer.

## Open an existing run

Open `index.html` with its adjacent `images` folder, or open `sample.html` on its own. The latter keeps all aggregate metrics and a resized selection of images. Select a scan to compare its intended answers with the reader's output. On the primary run, try case 43 for text circles and case 2665 for glare. The numbered buttons hold a sheet constant while moving through ten severities. The search field accepts either padded or plain numeric IDs.

## Reproduce

Run with Python 3.12 and Coopr backend dependencies, including paper extras. The recorded environment used Python 3.12.7 on macOS arm64, numpy 1.26.4, opencv-python-headless 4.11.0.86, pypdfium2 5.15.2, zxing-cpp 3.2.2, reportlab 4.5.1 and Pillow 13.0.0. Font and codec versions can affect byte hashes. EDSL was at 1f7d9e0d85cba936ffeefc68987b7535a425d880. Coopr was at 2b72c69f7fb94136b4c839a6c44c2837afae4ab7 with the previous paper-validation patch applied. The optional checks here are separate from that patch.

Set LAB to the absolute directory containing these scripts, EDSL to the EDSL repository root and COOPR_BACKEND to the Coopr backend directory. Use its development Python environment. Set OUT to a fresh absolute output directory. Allow about 2 GB for all JPEGs. Use a fresh OUT for each run since files with the same name are overwritten. No provider credentials, running server, database, login, real scans or network calls are required. Backend startup may log missing example settings for unused services.

```sh
cd "$COOPR_BACKEND"
export PYTHONPATH="$LAB:$EDSL:$COOPR_BACKEND:$PYTHONPATH" OPENAI_API_KEY="" EDSL_TRACKING=false
python "$LAB/checks.py" -v
python "$LAB/run.py" --count 10000 --seed 20261216 --jobs 4 --save-all --out "$OUT"
python "$LAB/guard.py" --jobs 4 --out "$OUT"
python "$LAB/report.py" --check-images --gallery --out "$OUT"
python "$LAB/run.py" --ids 43 2665 --seed 20261216 --jobs 2 --out "$OUT/replay"
```

For the second run, use seed 83175 with 2,000 images and a separate output directory. The scripts can run smaller experiments in multiples of 100. A complete set of 12 effects requires at least 400 cases. Use `run.py` alone without `--save-all` for a compact record of the baseline. The guard and gallery need the JPEGs. To recheck saved records from the bundle with just the Python standard library, run `python report.py --out /path/to/records` from this directory. This verifies the case sequence, image hash uniqueness, outcomes, paired intent, guard coverage and regenerates the two CSV tables. Adding `--check-images` checks actual bytes.

## Test design

Each 100 IDs include 40 ordinary forms, 20 behavior challenges, 30 captures and 10 combined trials. Per-case random streams separate the design, respondent, print and camera parameters. The capture trials deliberately share a base seed in groups of ten. The printed template and human marks stay fixed while one effect varies. Severity is local to each effect. Level 6 for glare has no physical equivalence to level 6 for motion.

- The fixture uses a required yes/no item, a rating skipped on No, and optional checkboxes. The scanner receives the same layout EDSL used to render the blank PDF. The QR points to example.org. The six sizes are 4 × 6, 5 × 7, Half Letter, A5, Letter and A4.
- Ordinary forms include dark or lighter filled marks, a consistent hand offset, printed scale variation, paper color and texture, optional blanks, phone and flatbed captures.
- Behavior tests cover ticks, crosses, circles around bubbles or checkbox labels, pale fills, offset fills, changed answers, double marks, skipped instructions and intentional blanks. Label trials deliberately fill the other questions normally. Changes of mind, double marks and routing conflicts require review by construction.
- Capture sweeps vary toner loss, ink spread, repeated copying, print scale, perspective, shadow, glare, page bow, a folded corner, motion blur, JPEG compression and resolution. Combined trials use one behavior and three varying effects.
- A retake means the scan was rejected. A review means the scanner or rule evaluator raised an issue. Remaining scans count as exact, silently wrong or unresolved conflicts accepted automatically. The comparisons use raw scanner selections after rule checking. The run stops before database persistence, human adjudication and notifications.
- The experimental guard examines accepted forms only. It measures contrast near each printed bubble and checks for extra ink beside checkbox labels against a dilated mask from the blank PDF. Contrast under 28 grayscale units or at least 32 unexpected dark pixels trigger review. Thresholds were developed on the primary set and kept fixed for the second seed. The label window assumes horizontally adjacent short labels. Validate other layouts and label lengths before using it in Coopr.

The stress mix is intentionally artificial. These observations cannot estimate actual customer error rates. New random draws from the same generator test repeatability within that model. The simulator and scanner share the EDSL layout, so both could miss a renderer defect. A useful independent check is to measure actual printed positions separately from the layout manifest.
