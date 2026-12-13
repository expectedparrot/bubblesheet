"""Bounded EDSL numerical questions, represented by ordered ticks on paper."""
from decimal import Decimal, InvalidOperation

import cv2
import numpy as np

from .envelope import BubbleError, EXIT_VALIDATION


def number(value):
    try:
        v = Decimal(str(value))
    except InvalidOperation:
        raise ValueError("expected a number") from None
    if not v.is_finite() or abs(v) > 10**12 or v.as_tuple().exponent < -12:
        raise ValueError("expected a finite number in the printable range")
    return v


def label(value):
    return format(value.normalize(), "f") if value else "0"


def ticks(question):
    """Use whole units for small integer ranges. Keep tick spacing at least 6.4 mm."""
    try:
        lo, hi = (number(question.get(k)) for k in ("min_value", "max_value"))
        if hi <= lo:
            raise ValueError("max_value must exceed min_value")
        span = hi - lo
        if "ruler_step" in question:
            step = number(question["ruler_step"])
        elif lo == int(lo) and hi == int(hi) and 2 <= span <= 25:
            step = Decimal(1)
        else:
            step = span / 20
        if step <= 0 or span % step or span / step > 25:
            raise ValueError("ruler_step must divide the range into 1 to 25 equal intervals")
        values = [lo + i * step for i in range(int(span / step) + 1)]
        labels = [label(v) for v in values]
        if max(map(len, labels)) > 12:
            raise ValueError("use shorter numbers for legible tick labels")
        return [int(v) if v == int(v) else float(v) for v in values], labels, label(step)
    except ValueError as e:
        raise BubbleError("VALIDATION_ERROR", f"{question['question_name']} needs numeric min_value and "
                          f"max_value for a ruler ({e})", exit_code=EXIT_VALIDATION) from e


def accepted_ticks(q, key):
    """Return all ticks within the inclusive tolerance, using decimal arithmetic."""
    try:
        if isinstance(key, dict):
            if set(key) != {"value", "tolerance"}:
                raise ValueError("supply value and tolerance")
            value, tolerance = number(key["value"]), number(key["tolerance"])
        else:
            value, tolerance = number(key), Decimal(0)
        ticks = [number(v) for v in q["labels"]]
        if tolerance < 0 or not ticks[0] <= value <= ticks[-1]:
            raise ValueError("expected an in-range value and a nonnegative tolerance")
        indexes = [i for i, v in enumerate(ticks) if abs(value - v) <= tolerance]
        if not indexes:
            raise ValueError("no printed tick matches this key")
        return indexes
    except ValueError as e:
        raise BubbleError("VALIDATION_ERROR", f"answer key for {q['name']}: {e}", exit_code=EXIT_VALIDATION) from e


def read_x(dark, q, px):
    """Follow the aligned tick coordinates, looking for one dark crossing on the pale line."""
    xs, ys = np.asarray(q["bubbles"]).T * px
    xs = xs.astype(np.float32)
    x = np.arange(xs[0] - 5 * px, xs[-1] + 5 * px, dtype=np.float32)
    y = np.interp(x, xs, ys).astype(np.float32)
    offsets = np.arange(-4 * px, 4 * px + 1, dtype=np.float32)
    strip = cv2.remap(dark, np.broadcast_to(x, (len(offsets), len(x))), y + offsets[:, None], cv2.INTER_LINEAR)
    # Printed ticks are light gray. Ignore the thin baseline even on high-contrast scans.
    ink = strip > .36
    ink[np.abs(offsets) <= 1] = False
    columns = np.flatnonzero(ink.sum(axis=0) >= 2)
    if len(columns) < px:
        return None, "blank or faint X", []
    if np.any(np.diff(columns) > px) or np.ptp(columns) > 9 * px:
        return None, "multiple or unclear marks", []

    row, col = np.nonzero(ink)
    dx = x[col] - (x[columns[0]] + x[columns[-1]]) / 2
    dy = offsets[row]
    # Require ink in all four arms and a narrower crossing near the line.
    for sx in (-1, 1):
        for sy in (-1, 1):
            if np.count_nonzero((dx * sx > .55 * px) & (dy * sy > .55 * px)) < 5:
                return None, "unclear X", []
    center = np.abs(dy) <= .65 * px
    if not center.any() or np.mean(np.abs(dx[center])) >= np.mean(np.abs(dx[~center])):
        return None, "unclear X", []
    crossing = float(np.median(x[col[center]]))
    i = int(np.argmin(abs(xs - crossing)))
    spacing = (xs[-1] - xs[0]) / (len(xs) - 1)
    if abs(xs[i] - crossing) > min(3 * px, .36 * spacing):
        return None, "X between or outside ticks", []
    return [i], None, [i]
