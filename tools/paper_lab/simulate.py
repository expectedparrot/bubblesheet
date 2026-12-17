"""Deterministic printing, marking and image formation. No scanner logic here."""

import functools
import cv2 as cv
import numpy as np
from forms import form, SIZES, TOPICS

WRITERS = (
    "tick",
    "cross",
    "circle",
    "label",
    "faint",
    "offset",
    "correction",
    "double",
    "ignored_skip",
    "blank",
)
EFFECTS = (
    "toner",
    "bleed",
    "copy",
    "scale",
    "tilt",
    "shadow",
    "glare",
    "bow",
    "fold",
    "motion",
    "compression",
    "resolution",
)
STOCKS = {
    "white": (254, 254, 254),
    "cream": (221, 245, 253),
    "linen": (206, 222, 226),
    "blue": (246, 227, 202),
}
PROFILES = ("ordinary", "writer", "capture", "combined")


def plan(seed, i):
    # Interleave 40 normal, 20 respondent, 30 capture and 10 combined trials.
    block, slot = divmod(i, 100)
    if slot < 40:
        group, index = "ordinary", block * 40 + slot
    elif slot < 60:
        group, index = "writer", block * 20 + slot - 40
    elif slot < 90:
        group, index = "capture", block * 30 + slot - 60
    else:
        group, index = "combined", block * 10 + slot - 90
    base, level = divmod(index, 10) if group == "capture" else (index, 0)
    rng = np.random.default_rng([seed, PROFILES.index(group), base, 0])
    style = WRITERS[index % len(WRITERS)] if group == "writer" else "fill"
    effects = {}
    if group == "capture":
        effects[EFFECTS[base % len(EFFECTS)]] = (level + 1) / 10
    elif group == "combined":
        style = str(rng.choice(WRITERS))
        effects = {
            str(k): round(float(rng.uniform(0.15, 1)), 3)
            for k in rng.choice(EFFECTS, 3, replace=False)
        }
    size = (
        SIZES[(base // len(EFFECTS) + base) % 6]
        if group == "capture"
        else (
            SIZES[(base // 10 + base % 10) % 6]
            if group != "ordinary"
            else SIZES[base % 6]
        )
    )
    device = (
        "flatbed"
        if group in ("ordinary", "writer")
        and ((base // 60 + base) if group == "writer" else base // 6) % 2 == 0
        else "phone"
    )
    return dict(
        id=i,
        seed=seed,
        group=group,
        pair=base,
        size=size,
        device=device,
        style=style,
        effects=effects,
    )


def stream(p, k):
    return np.random.default_rng([p["seed"], PROFILES.index(p["group"]), p["pair"], k])


def mark(sheet, layout, p):
    rng = stream(p, 1)
    style = p["style"]
    attend = "Yes" if rng.random() < 0.8 else "No"
    if style in ("correction", "double", "blank"):
        attend = "Yes"
    if style == "ignored_skip":
        attend = "No"
    rating = (
        int(rng.integers(1, 6)) if attend == "Yes" or style == "ignored_skip" else None
    )
    if style == "blank" or (
        style not in ("double", "correction", "ignored_skip") and rng.random() < 0.1
    ):
        rating = None
    topics = [t for t in TOPICS if rng.random() < 0.46]
    if style == "label" and not topics:
        topics = [str(rng.choice(TOPICS))]
    if style == "blank":
        topics = []
    truth = dict(attend=attend, rating=rating, topics=topics)
    cw, ch = layout.get("canvas_size", (612, 792))
    h, w = sheet.shape
    s = min(w / cw, h / ch)
    origin = np.array([(w - cw * s) / 2, (h - ch * s) / 2]) / s
    bias = rng.normal(0, 0.48, 2)
    color = int(rng.integers(9, 59) if rng.random() < 0.6 else rng.integers(74, 134))
    if style == "faint":
        color = int(rng.integers(175, 236))
    p.update(ink=color, bias=bias.round(3).tolist())

    def draw(x, y, how, shade):
        x, y = np.array((x, y)) + origin + bias + rng.normal(0, 0.36, 2)
        if how == "offset":
            x += 4.9

        def pt(a, b):
            return (round((x + a) * s), round((y + b) * s))

        thick = max(1, round(s * rng.uniform(0.68, 1.45)))
        if how in ("label", "circle"):
            offset = (20 if "canvas_size" in layout else 27) if how == "label" else 0
            cv.ellipse(
                sheet,
                pt(offset, 0),
                (round((13 if offset else 9) * s), round(8 * s)),
                rng.uniform(-9, 9),
                0,
                360,
                shade,
                thick,
                cv.LINE_AA,
            )
        elif how in ("tick", "cross"):
            paths = (
                [[(-5, 0), (-1, 4), (7, -7)]]
                if how == "tick"
                else [[(-5, -5), (5, 5)], [(5, -5), (-5, 5)]]
            )
            for path in paths:
                cv.polylines(
                    sheet,
                    [
                        np.int32(
                            [pt(*(np.array(a) + rng.normal(0, 0.42, 2))) for a in path]
                        )
                    ],
                    False,
                    shade,
                    thick,
                    cv.LINE_AA,
                )
        else:
            # A hand-shaded disk with irregular edges and overlapping strokes.
            radius = rng.uniform(4.0, 5.05)
            contour = [
                pt(
                    *(
                        rng.uniform(0.88, 1.08)
                        * radius
                        * np.array([np.cos(t), np.sin(t)])
                    )
                )
                for t in np.arange(0, 6.27, 0.34)
            ]
            cv.fillPoly(sheet, [np.int32(contour)], shade, cv.LINE_AA)
            for j in range(-3, 4):
                u = (radius**2 - j * j) ** 0.5
                cv.line(
                    sheet,
                    pt(-u, j + 0.5),
                    pt(u, j - 0.5),
                    max(0, shade - int(rng.integers(1, 20))),
                    thick,
                    cv.LINE_AA,
                )

    for field in layout["fields"]:
        key = field["name"]
        chosen = truth[key] if key == "topics" else [truth[key]]
        for val, (x, y) in zip(field["options"], field["bubbles"]):
            if val in chosen:
                how = style
                if style == "label" and key != "topics":
                    how = "fill"
                draw(x, y, how, color)
            elif (
                key == "rating"
                and style in ("double", "correction")
                and val == rating % 5 + 1
            ):
                draw(x, y, "fill", color if style == "double" else 145)
                if style == "correction":
                    draw(x, y, "cross", 30)
    p.update(
        expected=truth, needs_review=style in ("double", "correction", "ignored_skip")
    )


@functools.lru_cache(maxsize=16)
def grain(h, w, seed):
    rng = np.random.default_rng(seed)
    return np.clip(rng.normal(0, 1, (h, w)) * 3, -12, 12).astype(np.int16)


def photograph(sheet, p):
    rng = stream(p, 2)
    h, w = sheet.shape
    e = p["effects"]
    phone = p["device"] == "phone"
    stock = str(rng.choice(list(STOCKS), p=[0.5, 0.25, 0.15, 0.10]))
    angle = int(rng.choice([0, 0, 0, 1, 2, 3])) if phone else 0
    target = int(rng.integers(1160, 1550)) if phone else 1480
    quality = int(rng.integers(78, 96))
    if "compression" in e:
        quality = round(94 - 91 * e["compression"])
    if "resolution" in e:
        target = round(1500 - 1180 * e["resolution"])
    # Distort the sheet at fixed resolution before the camera projects it.
    if "bow" in e:
        yy, xx = np.indices(sheet.shape, dtype=np.float32)
        yy += h * 0.032 * e["bow"] * np.sin(xx * np.pi / w) * np.sin(yy * np.pi / h)
        sheet = cv.remap(sheet, xx, yy, cv.INTER_LINEAR, borderMode=cv.BORDER_REPLICATE)
    if "fold" in e:
        # Fold back the top left corner. A fine crease runs across the sheet.
        d = int(w * 0.24 * e["fold"])
        cv.fillConvexPoly(sheet, np.int32([(0, 0), (0, d), (d, 0)]), 106)
        cv.fillConvexPoly(sheet, np.int32([(d, d), (0, d), (d, 0)]), 216)
        cv.line(sheet, (0, h // 2), (w, h // 2 + 7), int(248 - 60 * e["fold"]), 4)
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = src.copy()
    if phone:
        dst = (
            (dst - [w / 2, h / 2]) * 0.875
            + [w / 2, h / 2]
            + rng.uniform(-0.035, 0.035, (4, 2)) * [w, h]
        )
    if "tilt" in e:
        t = e["tilt"]
        dst[:2] += np.array([[0.31 * w, 0.17 * h], [-0.31 * w, 0.14 * h]]) * t
    dst = np.float32(dst * target / h)
    sheet = cv.warpPerspective(
        sheet,
        cv.getPerspectiveTransform(src, dst),
        (round(w * target / h), target),
        borderValue=109,
    )
    H, W = sheet.shape
    # Low resolution lighting map, then interpolate to sensor resolution.
    y, x = np.mgrid[0:1:96j, 0:1:72j].astype(np.float32)
    light = (
        1
        - rng.uniform(0.03, 0.15 if phone else 0.045) * x
        - rng.uniform(0.01, 0.06) * y
    )
    if "shadow" in e:
        light *= 1 - 0.87 * e["shadow"] / (1 + np.exp((x + y * 0.5 - 0.81) * 26))
    sheet = cv.multiply(sheet, cv.resize(light, (W, H)), dtype=cv.CV_8U)
    if "glare" in e:
        spot = np.exp(-((x - 0.56) ** 2 + (y - 0.41) ** 2) / 0.054) * 255 * e["glare"]
        sheet = cv.add(sheet, cv.resize(spot, (W, H)), dtype=cv.CV_8U)
    if "motion" in e:
        n = 1 + 2 * round(11 * e["motion"])
        sheet = cv.blur(sheet, (n, 1))
    if phone:
        sheet = cv.GaussianBlur(sheet, (3, 3), 0.62)
    texture = grain(1600, 1250, 1 if stock == "linen" else 2)
    a, b = rng.integers(0, 40, 2)
    sheet = cv.addWeighted(
        sheet,
        1,
        texture[a : a + H, b : b + W],
        2 if stock == "linen" else 0.8,
        0,
        dtype=cv.CV_8U,
    )
    lut = np.rint(np.arange(256)[:, None] * np.array(STOCKS[stock]) / 255).astype(
        np.uint8
    )
    color = cv.merge([cv.LUT(sheet, lut[:, j]) for j in range(3)])
    p.update(stock=stock, rotation=90 * angle, height=target, quality=quality)
    ok, buf = cv.imencode(
        ".jpg", np.rot90(color, angle), [cv.IMWRITE_JPEG_QUALITY, quality]
    )
    if not ok:
        raise ValueError("JPEG encoding failed")
    return buf.tobytes()


def generate(seed, i):
    p = plan(seed, i)
    base, layout, _, _ = form(p["size"])
    rng = stream(p, 3)
    e = p["effects"]
    sheet = base.copy()
    # Printer effects apply to the printed template, before the respondent writes.
    if "toner" in e:
        t = 0.94 * e["toner"]
        sheet = cv.convertScaleAbs(sheet, alpha=1 - t, beta=255 * t)
    if "bleed" in e:
        # Interpolate between adjacent dilation radii for subpixel ink spread.
        spread = 3 * e["bleed"]
        k = 1 + 2 * int(spread)
        sheet = cv.erode(sheet, np.ones((k, k), np.uint8))
        blend = spread % 1
        if blend:
            wider = cv.erode(sheet, np.ones((3, 3), np.uint8))
            sheet = cv.addWeighted(sheet, 1 - blend, wider, blend, 0)
    scale = 1 - 0.09 * float(rng.random())
    if "scale" in e:
        scale = 1 - 0.43 * e["scale"]
    mark(sheet, layout, p)
    # Move all coordinates together, as on a scaled physical copy.
    h, w = sheet.shape
    sheet = cv.warpAffine(
        sheet, cv.getRotationMatrix2D((w / 2, h / 2), 0, scale), (w, h), borderValue=255
    )
    p["scale"] = round(scale, 5)
    if "copy" in e:
        # Blend a partial final pass to separate adjacent severity levels.
        passes = 5 * e["copy"]
        for j in range(int(np.ceil(passes))):
            previous = sheet
            small = cv.resize(
                sheet, None, fx=0.53, fy=0.53, interpolation=cv.INTER_AREA
            )
            sheet = cv.resize(small, (w, h))
            sheet = cv.convertScaleAbs(sheet, alpha=1.12, beta=-13)
            fraction = min(1, passes - j)
            if fraction < 1:
                sheet = cv.addWeighted(previous, 1 - fraction, sheet, fraction, 0)
    return photograph(sheet, p), p
