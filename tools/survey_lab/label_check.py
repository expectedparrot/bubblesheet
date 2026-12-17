"""Experimental review only. Uses a blank template, never a response key."""

import cv2 as cv
import numpy as np

THETA = np.arange(32) * np.pi / 16
RADII = np.arange(14, 23)[:, None]
XX = np.rint(np.cos(THETA) * RADII).astype(int)
YY = np.rint(np.sin(THETA) * RADII).astype(int)


def label_zones(layout, runs, width, height):
    w, h = layout.get("canvas_size", (612, 792))
    scale = min(width / w, height / h)
    ox, oy = (width - w * scale) / 2, (height - h * scale) / 2
    zones = []
    for field in layout["fields"]:
        if field["kind"] != "checkbox":
            continue
        for (x, y), label in zip(field["bubbles"], field["options"], strict=True):
            start = next(
                i
                for i, (_, a, b, _, _) in enumerate(runs)
                if 7 < (a - ox) / scale - x < 20 and abs((b - oy) / scale - y) < 6
            )
            remaining = "".join(str(label).split())
            for text, left, baseline, right, font in runs[start:]:
                part = "".join(text.split())
                if not remaining.startswith(part):
                    raise ValueError("Missing printed checkbox text")
                remaining = remaining[len(part) :]
                x0, x1 = [round(3 * (u - ox) / scale) for u in (left, right)]
                y0, y1 = [
                    round(3 * (baseline - oy + t * font) / scale) for t in (-1.22, 0.57)
                ]
                zones.append(np.s_[y0:y1, x0:x1])
                if not remaining:
                    break
            assert not remaining
    return zones


def evidence(aligned, layout, mask, zones):
    sectors = 32
    for field in layout["fields"]:
        for x, y in field["bubbles"]:
            x, y = round(3 * x), round(3 * y)
            band = aligned[y + YY, x + XX]
            # A localized white-out can leave some dark pixels in the box.
            # Check coverage around the perimeter rather than just overall contrast.
            sectors = min(sectors, int(np.count_nonzero(np.ptp(band, axis=0) > 22)))
    scores = []
    for zone in zones:
        area = aligned[zone]
        local = cv.GaussianBlur(area, (31, 31), 0)
        extra = (cv.subtract(local, area) > np.maximum(9, local * 0.08)) & (
            mask[zone] == 0
        )
        scores.append(int(np.count_nonzero(extra)))
    return sectors, max(scores, default=0)
