"""Build a standalone illustrated report from the verified survey records."""

import base64
from html import escape
import io
from pathlib import Path
import sys
from PIL import Image
import pymupdf as pdf
from verify import verify

root = Path(sys.argv[1])
cases, again, counts = verify(root)
assert counts == dict(
    surveys=360,
    images=2300,
    circles=27081,
    multi=215,
    paper=720,
    questions=5400,
    web=66,
    conflicts=54,
)
assert len(again) == 13


def embed(im):
    stream = io.BytesIO()
    im.thumbnail((1150, 1400))
    im.save(stream, format="JPEG", quality=91, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(stream.getvalue()).decode()


def page(i, index):
    with pdf.open(root / f"cases/{i:04d}/marked.pdf") as d:
        pix = d[index].get_pixmap(matrix=pdf.Matrix(2, 2))
        return embed(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))


def choice(group, items):
    controls = ""
    views = ""
    css = ""
    for i, (label, title, text, image) in enumerate(items):
        key = group + str(i)
        controls += f'<input type="radio" name="{group}" id="{key}" {"checked" if not i else ""}><label for="{key}">{label}</label>'
        css += f"#{key}:checked~.{key}{{display:grid}}"
        views += f'<section class="{key}"><div><img src="{image}" alt="{escape(title)}"></div><aside><small>Example 0{i+1} / 0{len(items)}</small><h3>{title}</h3><p>{text}</p></aside></section>'
    return f'<style>{css}</style><div class="switch">{controls}{views}</div>'


examples = [
    (
        "Circled word",
        "A choice that looks blank",
        "The simulated respondent circled “stations” at the far end of a checkbox label. Coopr accepted a blank. The earlier check inspected only the start of the label. The revised check follows the printed words and requests review.",
        "circle_word",
    ),
    (
        "Glare",
        "A missing outline",
        "Glare erased the selected bubble. The page still aligned and the QR was readable. Missing sections of the printed outline are a reason to inspect the original or ask for another photo.",
        "glare",
    ),
    (
        "Margin note",
        "Where the label ends",
        "The word “ok” sits outside the printed label. We assigned no selection to this trial. The revised check leaves it blank. A real respondent’s intent could be ambiguous.",
        "note",
    ),
    (
        "Write-in",
        "A separate review path",
        "The comment is in the designated writing area. Coopr correctly asks for manual transcription. This test makes no handwriting recognition or paid model calls.",
        "write_in",
    ),
]
transfer = choice(
    "marks",
    [
        (a, b, c, embed(Image.open(root / f"transfer/013-{s}.jpg")))
        for a, b, c, s in examples
    ],
)
packets = choice(
    "forms",
    [
        (
            "Follow a jump",
            "Skip from 1 to 8",
            "In survey 346, the second respondent answered No. Coopr reconstructed a ten-page packet from shuffled sheets and recorded questions 2 through 7 as unseen. The numbering and answers matched the independent key.",
            page(346, 10),
        ),
        (
            "See the destination",
            "Resume on page 4",
            "Question 8 is on the fourth sheet of the same packet. Page order was randomized before upload. The result retained the respondent’s intended selections.",
            page(346, 13),
        ),
        (
            "Break a rule",
            "A skipped question has ink",
            "The third respondent in survey 000 answered No and then rated clarity. Coopr flagged question 2 for review. No completed result was created for this packet.",
            page(0, 2),
        ),
    ],
)
rows = ""
for d in cases:
    retry = d["status"] == "blocked" and not d["boundary"]
    status = (
        "Letter retry"
        if retry
        else "Blocked as designed" if d["boundary"] else "Matched"
    )
    folder = ("retry" if retry else "cases") + f'/{d["id"]:04d}'
    detail = next(r for r in again if r["id"] == d["id"]) if retry else d
    link = f'<a href="{folder}/marked.pdf">PDF</a>' if not d["boundary"] else ""
    rows += f'<tr><td>{d["id"]:03d}</td><td>{d["size"]}</td><td>{d["n"]}</td><td>{d["route"]}</td><td>{detail.get("pages","—")}</td><td>{status}</td><td>{link} <a href="{folder}/case.json">Key</a></td></tr>'
html = (
    """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Generated surveys · Paper survey lab</title>
<style>
*{box-sizing:border-box}body{max-width:1100px;margin:auto;padding:32px 5%;background:#faf9f5;color:#173539;font:16px/1.52 system-ui,sans-serif}
header,.stats{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #bbc9c5;padding-bottom:18px}
small,th,summary{font:600 12px/1.5 ui-monospace,monospace;text-transform:uppercase;letter-spacing:1px;color:#006659}
h1,h2,h3,.stats b{font:normal 42px/1.1 Georgia,serif;letter-spacing:-1px;margin:32px 0 14px}h1{font-size:clamp(38px,6vw,66px)}h2{font-size:34px}h3{margin-top:10px;font-size:30px}
p{max-width:810px;color:#43595d;margin:12px 0 20px}.stats{align-items:flex-start;border-top:2px solid #173539;margin:24px 0;gap:15px}.stats b{display:block;color:#006659;margin:17px 0 4px}
.switch{position:relative}input{position:absolute;width:1px;height:1px;opacity:0}
label{display:inline-block;background:#e4ebe6;border-radius:6px;cursor:pointer;font-size:14px;margin:2px 6px 4px 0;padding:8px 12px}input:checked+label{background:#124841;color:white}input:focus-visible+label{outline:3px solid #d09241}
section{display:none;align-items:center;grid-template-columns:48% 52%;background:#ecf1eb;margin:12px 0 32px;border-radius:12px;overflow:hidden}
section div{background:#dde2db;padding:18px;text-align:center}img{width:100%;max-height:480px;object-fit:contain;vertical-align:middle;filter:drop-shadow(0 2px 3px #13291623)}aside{padding:9%}
table{font-variant-numeric:tabular-nums;width:100%;font-size:14px;text-align:left;border-collapse:collapse}
td,th{padding:10px 6px;border-bottom:1px solid #ced6d0}th{background:#e8eee8;position:sticky;top:0}
.scroll{overflow:auto;max-height:450px}summary{cursor:pointer;margin:30px 0 10px;padding:14px 0;border-top:2px solid}a{color:#006659}
@media(max-width:680px){.stats{display:grid;grid-template-columns:1fr 1fr;font-size:13px}.stats b{font-size:34px}section{grid-template-columns:1fr}aside{padding:20px}header{font-size:14px}small{font-size:10px}img{max-height:360px}}
</style>
<header><b>Expected Parrot</b><small>Paper survey lab &nbsp; / &nbsp; 02</small></header>
<h1>From printed page to Result</h1>
<p>Coopr reconstructed every valid response after we shuffled the pages of generated EDSL surveys. A separate scan experiment found that circling a single word in a long answer can still look like a blank.</p>
<div class="stats"><div><b>400</b>Survey designs tested</div><div><b>2,300</b>Pages uploaded</div><div><b>720 / 720</b>Valid responses matched</div><div><b>54 / 54</b>Conflicts flagged</div></div>
<h2>Follow a packet</h2>
<p>These are the marked sheets before shuffling. The simulator located the actual circles in each PDF. A separate set of rules determined which questions each respondent should see.</p>"""
    + packets
    + """
<h2>Which layouts made it through?</h2>
<p>Of 360 ordinary designs, 347 fit the requested stock. The other 13 fit on Letter with the same content. Coopr blocked 40 additional designs with intentionally oversized prompts or labels. The 360 successful designs spanned six sizes, three collection modes, five question types and up to ten pages per respondent.</p>
<p>Across 27,081 printed circles we checked placement and option order against the layout. We also checked prompts, page and packet numbers, return instructions and routing hints. All 5,400 question values and presentation flags matched the independent keys. Another 66 submissions through the browser service matched too.</p>
<h2>When the words carry the answer</h2>
<p>Two sets of simulated scans varied label length, line breaks, glare, notes and write-ins. Try switching between the same form’s examples.</p>"""
    + transfer
    + """
<div class="scroll"><table><thead><tr><th>Check</th><th>Silent misses / first 1,008</th><th>Silent misses / next 1,008</th></tr></thead>
<tbody><tr><td>Local Coopr scanner</td><td>432</td><td>366</td></tr>
<tr><td>Earlier experimental checks</td><td>86</td><td>118</td></tr>
<tr><td>Full label and bubble coverage</td><td>0</td><td>0</td></tr></tbody></table></div>
<p>The revised check requests review when unexpected ink crosses printed label text or too little of a bubble remains visible. Three correct glare cases in the second set also went to review. The checks never choose an answer. These are deliberately difficult synthetic cases, with no estimate of real-world frequencies.</p>
<h2>What remains uncertain</h2><p>The new checks are experimental. A circle around a word is an assigned intent in this lab. Physical cards, unfamiliar layouts, scribbles and other languages still need testing. The clean packet tests used staff PDF uploads and the local database. They did not exercise live camera access or a remote worker.</p>
<details><summary>Browse all 400 survey designs</summary><p>PDF and key links use the adjacent folders in the full bundle. Pages are counted per respondent. Each PDF contains two or three respondents’ copies, with local test QR codes.</p><div class="scroll"><table><thead><tr><th>ID</th><th>Stock</th><th>Items</th><th>Route</th><th>Pages</th><th>Outcome</th><th>Files</th></tr></thead><tbody>"""
    + rows
    + """</tbody></table></div></details></html>"""
)
(root / "index.html").write_text(html)
