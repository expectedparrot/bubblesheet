"""Read actual PDF paths and text, independently of EDSL's coordinate system."""

import base64
import json
import random
import pymupdf as pdf


def tight(text):
    return "".join(text.split()).casefold()


def page_items(page):
    circles = []
    for path in page.get_drawings():
        if (
            path["type"] == "s"
            and len(path["items"]) == 4
            and all(v[0] == "c" for v in path["items"])
        ):
            rect = path["rect"]
            circles.append(
                ((rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2, rect.width / 2)
            )
    runs = []
    for span in page.get_texttrace():
        chars = span["chars"]
        text = "".join(chr(c[0]) for c in chars).strip()
        if text:
            runs.append((text, *chars[0][2], chars[-1][3][2], span["size"]))
    return circles, runs


def fill_and_check(data, d, pages, folder):
    doc = pdf.open(stream=data, filetype="pdf")
    count = len(d["keys"])
    assert len(doc) == pages * count
    fields = json.loads(base64.b64decode(doc.metadata["keywords"].split(":", 1)[1]))
    assert fields["pages"] == pages and fields["packets"] == count
    cw, ch = fields["canvas_size"]
    expected = [(q, v) for q in d["questions"] for v in q["options"]]
    # Use only drawing order and source survey options to select the printed
    # circles. The metadata is an assertion target, never a source of marks.
    manifest = [
        (f["name"], v, f["page"], *xy)
        for f in fields["fields"]
        for v, xy in zip(f["options"], f["bubbles"], strict=True)
    ]
    errors = []
    assignments = {}
    lengths = []
    grid_labels = 0
    for packet, key in enumerate(d["keys"]):
        index = 0
        packets_text = ""
        for pi in range(pages):
            number = packet * pages + pi
            page = doc[number]
            circles, runs = page_items(page)
            scale = min(page.rect.width / cw, page.rect.height / ch)
            dx, dy = (page.rect.width - cw * scale) / 2, (
                page.rect.height - ch * scale
            ) / 2
            txt = tight("".join(t[0] for t in runs))
            packets_text += txt
            if not packet:
                lengths.append(len(circles))
            if not circles:
                errors.append(f"page {pi+1} has no questions")
            if ch == 792 and tight(f"Page {pi+1} of {pages}") not in txt:
                errors.append("printed page number")
            if tight(f"Packet {packet+1:03}") not in txt:
                errors.append("printed packet number")
            heading = {
                "either": "Upload or return",
                "self_upload": "Scan to upload",
                "proctor": "Form identifier" if ch == 792 else "Return your card",
            }[d["mode"]]
            if tight(heading) not in txt:
                errors.append("return instructions")
            for t, tx, ty, right, sz in runs:
                if (
                    tx < 0
                    or right > page.rect.width + 0.5
                    or ty > page.rect.height
                    or ty - sz < 0
                ):
                    errors.append(f"outside paper on page {pi+1}")
            shape = page.new_shape()
            for x, y, radius in circles:
                q, option = expected[index]
                k = q["name"]
                mk, mv, mp, mx, my = manifest[index]
                if (mk, mv, mp) != (k, option, pi + 1) or max(
                    abs(x - (dx + mx * scale)), abs(y - (dy + my * scale))
                ) > 0.18:
                    errors.append(f"{k} geometry mismatch")
                if k in assignments and assignments[k] != pi + 1:
                    errors.append(f"{k} split")
                assignments[k] = pi + 1
                if tight(q["text"]) not in txt:
                    errors.append(f"{k} prompt")
                if tight(str(option)) not in txt:
                    errors.append(f"{k} option text")
                # Inline or stacked labels start immediately to the right.
                # Scale headers are shared vertically across consecutive rows.
                near = [
                    t
                    for t, tx, ty, end, sz in runs
                    if 0.95 * radius < tx - x < 3.1 * radius and abs(ty - y) < radius
                ]
                matches = any(
                    tight(t).startswith(tight(str(option)))
                    or tight(str(option)).startswith(tight(t))
                    for t in near
                )
                if not matches:
                    header = any(
                        t == str(option) and abs((tx + end) / 2 - x) < radius and ty < y
                        for t, tx, ty, end, sz in runs
                    )
                    if isinstance(option, int) and header:
                        grid_labels += 1
                    else:
                        errors.append(f"{k} label position")
                if any(
                    abs(ty - y) < radius * 0.84
                    and tx < x + 0.65 * radius
                    and end > x - 0.65 * radius
                    for t, tx, ty, end, sz in runs
                ):
                    errors.append(f"{k} text across bubble")
                mark = key["marks"][k]
                if option in (mark if isinstance(mark, list) else [mark]):
                    shape.draw_circle((x, y), 0.78 * radius)
                    shape.finish(color=None, fill=(0.06, 0.12, 0.19))
                index += 1
            shape.commit()
        if index != len(expected) or index != len(manifest):
            errors.append("circle count")
        if d["hint"] and tight("No, " + d["hint"]) not in packets_text:
            errors.append("branch instruction")
    d.update(
        audit=sorted(set(errors)),
        bubbles=len(expected) * count,
        per_page=lengths,
        header_checks=grid_labels,
        question_pages=assignments,
    )
    (folder / "marked.pdf").write_bytes(doc.tobytes(garbage=3, deflate=True))
    order = list(range(len(doc)))
    random.Random(d["seed"] + d["id"]).shuffle(order)
    if order == sorted(order):
        order.reverse()
    d["order"] = order
    doc.select(order)
    result = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return result
