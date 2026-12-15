"""Test helper: fake a scanned stack or a set of phone photos from sheets.pdf, with known answers."""
import json
import random
import textwrap
from pathlib import Path

import cv2
import numpy as np
import pymupdf

from . import digits, fields, grids, plots, series
from .forms import printed_questions, on_page, page_count
from .rulers import continuous


def run(sheets, layout, out_dir, skip=0, seed=1, phone=False, examples=None):
    rng = random.Random(seed)
    nrng = np.random.default_rng(seed)

    students = layout["students"]
    DPI = 200
    S = DPI / 25.4
    R = layout["bubble_r_mm"] * S
    doc = pymupdf.open(sheets)
    absent = set(s["id"] for s in rng.sample(students, skip))
    truth, pages, bad_photos = {}, [], []
    BAD = ["blur", "cropped", "folded"] if phone else []


    def phone_photo(img, bad=None):
        """Sheet lying on a desk, photographed by hand."""
        h, w = img.shape
        ow, oh = 1500, 2000
        ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
        if bad == "folded":                                   # sharp crease: lower half shifted 6 mm
            img = cv2.remap(img, xs + np.where(ys > h * 0.55, 47, 0).astype(np.float32), ys, cv2.INTER_LINEAR,
                            borderValue=255)
        elif rng.random() < 0.5:                              # gently curved paper, up to about 5 mm of bow
            bow, sag = rng.uniform(-40, 40), rng.uniform(-25, 25)
            img = cv2.remap(img, xs + bow * np.sin(np.pi * ys / h), ys + sag * np.sin(np.pi * xs / w),
                            cv2.INTER_LINEAR, borderValue=255)
        desk = cv2.resize(nrng.normal(rng.randint(60, 140), 14, (25, 19)).clip(0, 255).astype(np.uint8), (ow, oh),
                          interpolation=cv2.INTER_CUBIC)
        mx, my = ow * 0.07, oh * 0.07
        quad = np.float32([[mx, my], [ow - mx, my], [ow - mx, oh - my], [mx, oh - my]])
        quad += np.float32([[rng.uniform(-1, 1) * ow * 0.05, rng.uniform(-1, 1) * oh * 0.05] for _ in range(4)])
        R = cv2.getRotationMatrix2D((ow / 2, oh / 2), rng.uniform(-8, 8), 1.0)
        quad = cv2.transform(quad.reshape(-1, 1, 2), R).reshape(-1, 2)
        if bad == "cropped":
            quad[:, 0] += ow * 0.13                           # one side slides out of the frame
        H = cv2.getPerspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]), np.float32(quad))
        out = cv2.warpPerspective(img, H, (ow, oh), dst=desk, flags=cv2.INTER_AREA, borderMode=cv2.BORDER_TRANSPARENT)
        # light falls off across the picture, and a soft-edged shadow (hand / phone) covers part of it
        ang = rng.uniform(0, 2 * np.pi)
        gy, gx = np.mgrid[0:oh // 4, 0:ow // 4].astype(np.float32)
        ramp = (gx * np.cos(ang) + gy * np.sin(ang))
        ramp = (ramp - ramp.min()) / (ramp.max() - ramp.min())
        light = rng.uniform(0.68, 0.85) + (1 - rng.uniform(0.68, 0.85)) * ramp
        a2 = rng.uniform(0, 2 * np.pi)
        side = (gx - ow / 8) * np.cos(a2) + (gy - oh / 8) * np.sin(a2) + rng.uniform(-80, 80)
        light *= np.where(side > 0, rng.uniform(0.55, 0.8), 1.0).astype(np.float32)
        light = cv2.GaussianBlur(light, (0, 0), rng.uniform(4, 12))
        light = cv2.resize((light * 255).clip(0, 255).astype(np.uint8), (ow, oh), interpolation=cv2.INTER_LINEAR)
        out = cv2.multiply(out, light, scale=1 / 255)
        out = cv2.GaussianBlur(out, (0, 0), 7 if bad == "blur" else rng.uniform(0.6, 1.3))
        noise = nrng.normal(0, 5, out.shape)
        out = np.clip(out + noise, 0, 255).astype(np.uint8)
        k = rng.choice([0, 0, 1, 2, 3])                       # some shot sideways or upside down
        return np.rot90(out, k).copy()



    def pencil(img, x, y, level, cover=1.0):
        """A hand-filled bubble: an uneven dark blob."""
        blob = np.full(img.shape, 255, np.uint8)
        cx, cy = x * S + rng.uniform(-3, 3), y * S + rng.uniform(-3, 3)
        axes = (int(R * cover * rng.uniform(0.85, 1.05)), int(R * cover * rng.uniform(0.85, 1.05)))
        cv2.ellipse(blob, (int(cx), int(cy)), axes, rng.uniform(0, 180), 0, 360, int(level), -1, cv2.LINE_AA)
        x0, y0 = int(cx - 2 * R), int(cy - 2 * R)
        patch = blob[y0:y0 + int(4 * R), x0:x0 + int(4 * R)]
        tex = nrng.normal(0, 18, patch.shape)
        patch[:] = np.where(patch < 250, np.clip(patch + tex, 0, 255), patch).astype(np.uint8)
        np.minimum(img, blob, out=img)


    offset = 0
    for si, s in enumerate(students):
        if layout.get("cover_instructions"):
            offset += 2 if layout.get("duplex") else 1
        first = offset
        n_pages = page_count(layout, s["id"])
        offset += n_pages + (n_pages % 2 if layout.get("duplex") else 0)
        if s["id"] in absent:
            continue
        truth[s["id"]] = {}
        questions = printed_questions(layout, s["id"])
        for p in range(n_pages):
            pix = doc[first + p].get_pixmap(dpi=DPI, colorspace=pymupdf.csGRAY)
            img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width).copy()
            dark = rng.choice([35, 60, 90, 115])            # this student's pencil pressure
            for q in on_page(questions, p + 1):
                if q["type"] == "free_text":
                    parts = (examples or {}).get(s["id"], {}).get(q["name"], [])
                    text = (parts[q["part"]-1] if len(parts) >= q["part"] else
                            f"Practice answer {q['number']}, part {q['part']}.")
                    for i, line in enumerate(textwrap.wrap(text, 56)[:q["count"]]):
                        cv2.putText(img, line, (int(21*S), int((q["start"]+8+9*i)*S)),
                                    cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 1.15, dark, 2, cv2.LINE_AA)
                    continue
                if q["type"] == "plot":
                    left, top = plots.rect(q)
                    xmin, xmax = q["bounds"]["x"]
                    ymin, ymax = q["bounds"]["y"]
                    def xy(u, v):
                        return round((left+u*plots.WIDTH)*S), round((top+(1-v)*plots.PLOT_HEIGHT)*S)
                    if q["plot"] == "point":
                        u, v = rng.random(), rng.random()
                        x, y = xy(u, v)
                        for d in (-16, 16):
                            cv2.line(img, (x-16, y-d), (x+16, y+d), dark, 3, cv2.LINE_AA)
                        answer = dict(x=xmin+(xmax-xmin)*u, y=ymin+(ymax-ymin)*v)
                    else:
                        cv2.line(img, xy(.1,.8), xy(.9,.2), dark, 3, cv2.LINE_AA)
                        slope = -.75*(ymax-ymin)/(xmax-xmin)
                        answer = dict(slope=slope, intercept=ymin+.875*(ymax-ymin)-slope*xmin)
                    truth[s["id"]][q["name"]] = {"marks": {k: round(v, 10) for k, v in answer.items()}, "kind": "clean"}
                    continue
                if q["type"] == "diagram":
                    box = q["boxes"][0]
                    for sign in (-1, 1):
                        x = (box["left"] + box["right"])/2
                        y = (box["start"] + box["bottom"])/2
                        cv2.line(img, (int((x-45)*S), int((y-15*sign)*S)), (int((x+45)*S), int((y+15*sign)*S)),
                                 dark, 3, cv2.LINE_AA)
                    continue
                if q["type"] in fields.STRUCTURED:
                    for i, box in enumerate(q["boxes"]):
                        cv2.putText(img, f"Item {i+1}", (int((box["left"]+3)*S), int((box["start"]+8)*S)),
                                    cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 1.15, dark, 2, cv2.LINE_AA)
                    continue
                n = len(q["options"])
                roll = rng.random()
                kind = "clean"
                if q["type"] in series.TYPES:
                    # Use random partitions of a whole budget, independent quantities for demand.
                    count = len(q["series"])
                    last = len(q["scale"]["options"]) - 1
                    cuts = sorted([0, last] + [rng.randint(0, last) for _ in range(count-1)])
                    marks = []
                    for i in range(count):
                        scale = series.ruler(q, i)
                        j = rng.randint(0, last) if q["type"] == "demand" else cuts[i+1] - cuts[i]
                        x, y = scale["bubbles"][j]
                        for direction in (-1, 1):
                            cx, cy = round(x*S), round(y*S)
                            cv2.line(img, (cx-16, cy-direction*16), (cx+16, cy+direction*16), dark, 3, cv2.LINE_AA)
                        marks.append(scale["options"][j])
                    truth[s["id"]][q["name"]] = {"marks": marks, "kind": kind}
                    continue
                if q["type"] == "numerical":
                    marks = [rng.randrange(n)]
                    if roll < .03:
                        kind, marks = "blank", []
                    elif roll < .06:
                        kind, marks = "double", sorted(rng.sample(range(n), 2))
                    if continuous(q) and kind == "clean":
                        # Place the crossing anywhere on the line. Record its physical
                        # center after rasterization, before camera distortion.
                        left, y = q["bubbles"][0]
                        right = q["bubbles"][-1][0]
                        cx = round(rng.uniform(left, right) * S)
                        fraction = (cx / S - left) / (right - left)
                        lo, hi = q["options"][0], q["options"][-1]
                        marks = [lo + fraction * (hi - lo)]
                        centers = [(cx, round(y * S + rng.uniform(-3, 3)))]
                    else:
                        centers = []
                        for j in marks:
                            x, y = q["bubbles"][j]
                            centers.append((round(x * S + rng.uniform(-4, 4)), round(y * S + rng.uniform(-3, 3))))
                    for cx, cy in centers:
                        for direction in (-1, 1):
                            dx, dy = rng.randint(14, 21), direction * rng.randint(14, 21)
                            cv2.line(img, (cx - dx, cy - dy), (cx + dx, cy + dy), dark, 3, cv2.LINE_AA)
                    truth[s["id"]][q["name"]] = {"marks": marks, "kind": kind}
                    continue
                if q["type"] == "digits":
                    value = rng.randint(q["minimum"], q["maximum"]) / 10**q["decimals"]
                    marks = digits.encode(q, value)
                elif q["type"] == "matrix":
                    count = len(grids.rows(q))
                    columns = rng.sample(range(n), count) if q.get("matching") else rng.choices(range(n), k=count)
                    marks = [i*n + col for i, col in enumerate(columns)]
                elif q["type"] == "rank":
                    k = q["columns"]
                    marks = sorted(i*k + j for j, i in enumerate(rng.sample(range(n), k)))
                elif q["multi"]:
                    count = q["min_selections"] if q["type"] == "top_k" else rng.randint(1, min(3, n))
                    marks = sorted(rng.sample(range(n), count))
                    if roll < 0.04:
                        kind = "unclear"
                else:
                    marks = [rng.randrange(n)]
                    if roll < 0.03:
                        kind, marks = "blank", []
                    elif roll < 0.06:
                        kind, marks = "double", sorted(rng.sample(range(n), 2))
                    elif roll < 0.12:
                        kind = "erased"                      # changed their mind; residue left behind
                    elif roll < 0.15:
                        kind = "faint"
                if q["type"] in fields.OTHER and n-1 in marks:
                    box = q["boxes"][0]
                    cv2.putText(img, "Other answer", (int((box["left"]+3)*S), int((box["start"]+8)*S)),
                                cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 1.15, dark, 2, cv2.LINE_AA)
                for j in marks:
                    x, y = q["bubbles"][j]
                    pencil(img, x, y, 185 if kind == "faint" else dark + rng.uniform(-10, 10))
                if kind in ("erased", "unclear"):
                    others = [j for j in range(n) if j not in marks]
                    if others:
                        x, y = q["bubbles"][rng.choice(others)]
                        pencil(img, x, y, 222 if kind == "erased" else 150, 0.9)
                    else:
                        kind = "clean"
                truth[s["id"]][q["name"]] = {"marks": marks, "kind": kind}

            if phone:
                bad = BAD.pop() if BAD and si % 3 == 1 else None
                if bad:
                    bad_photos.append({"student_id": s["id"], "page": p + 1, "defect": bad})
                pages.append(cv2.imencode(".jpg", phone_photo(img, bad), [cv2.IMWRITE_JPEG_QUALITY, 75])[1].tobytes())
                continue
            # scanner effects: skew, shift, scale, sometimes fed upside down, noise, blur, JPEG
            h, w = img.shape
            angle = rng.uniform(-2.5, 2.5) + (180 if rng.random() < 0.25 else 0)
            M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, rng.uniform(0.97, 1.01))
            M[:, 2] += [rng.uniform(-15, 15), rng.uniform(-15, 15)]
            img = cv2.warpAffine(img, M, (w, h), borderValue=int(rng.uniform(235, 255)))
            img = cv2.GaussianBlur(img, (3, 3), 0)
            img = cv2.add(cv2.subtract(img, int(rng.uniform(0, 25))),      # grey-ish paper
                          nrng.normal(0, 6, img.shape).clip(0, 255).astype(np.uint8))
            ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 55])
            pages.append(jpg.tobytes())

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if phone:
        (out / "photos").mkdir(exist_ok=True)
        for f in (out / "photos").glob("*.jpg"):
            f.unlink()
        rng.shuffle(pages)
        for i, jpg in enumerate(pages, 1):
            (out / "photos" / f"IMG_{i:04d}.jpg").write_bytes(jpg)
        (out / "truth.json").write_text(json.dumps({"absent": sorted(absent), "bad_photos": bad_photos, "answers": truth}))
        return {"kind": "phone photos", "inputs": str(out / "photos"), "count": len(pages),
                "deliberately_bad": bad_photos, "absent": sorted(absent), "truth": str(out / "truth.json")}

    rng.shuffle(pages)
    blank = np.full((2200, 1700), 250, np.uint8)                  # a stray blank page in the stack
    pages.insert(len(pages) // 2, cv2.imencode(".jpg", blank)[1].tobytes())

    pdf = pymupdf.open()
    for jpg in pages:
        page = pdf.new_page(width=612, height=792)
        page.insert_image(page.rect, stream=jpg)
    pdf.save(out / "scan.pdf")
    (out / "truth.json").write_text(json.dumps({"absent": sorted(absent), "answers": truth}))
    return {"kind": "scanner pdf", "inputs": str(out / "scan.pdf"), "count": len(pages),
            "deliberately_bad": [{"defect": "stray blank page"}], "absent": sorted(absent), "truth": str(out / "truth.json")}
