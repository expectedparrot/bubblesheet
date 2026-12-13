"""Bounded EDSL numerical questions, represented by ordered ticks on paper."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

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


def settings(question):
    """New sheets measure continuously by default. Old saved layouts have no mode."""
    mode = question.get("ruler_mode", "continuous")
    show = question.get("ruler_ticks", True)
    decimals = question.get("ruler_decimals")
    if mode not in ("continuous", "snap") or not isinstance(show, bool):
        raise BubbleError("VALIDATION_ERROR", "ruler_mode must be continuous or snap and ruler_ticks must be boolean",
                          exit_code=EXIT_VALIDATION)
    if mode == "snap" and (not show or decimals is not None):
        raise BubbleError("VALIDATION_ERROR", "snap requires visible ticks and no ruler_decimals", exit_code=EXIT_VALIDATION)
    if decimals is not None and (type(decimals) is not int or not 0 <= decimals <= 12):
        raise BubbleError("VALIDATION_ERROR", "ruler_decimals must be an integer from 0 to 12", exit_code=EXIT_VALIDATION)
    return dict(ruler_mode=mode, ruler_ticks=show, ruler_decimals=decimals)


def continuous(q):
    return q.get("ruler_mode") == "continuous"


def reported(q, raw):
    """Round after measuring, retaining the original reading for audit."""
    value = number(raw)
    places = q.get("ruler_decimals")
    if places is not None:
        value = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
        value = max(number(q["labels"][0]), min(number(q["labels"][-1]), value))
    return int(value) if value == int(value) else float(value)


def ruler_key(q, key):
    """Continuous keys retain their target and tolerance. Discrete keys list accepted ticks."""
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
        if continuous(q):
            return value, tolerance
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
    if "ruler_mode" in q:
        # Interpolate through locally straightened points, including invisible guides.
        if crossing < xs[0] - px or crossing > xs[-1] + px:
            return None, "X outside ruler", []
        value = round(float(np.interp(crossing, xs, q["options"])), 12)
        if continuous(q):
            return [value], None, [value]
        distances = np.abs(xs - crossing)
        nearest = np.argsort(distances)[:2]
        if distances[nearest[1]] - distances[nearest[0]] < px:
            return None, "X between ticks", [value]
        return [int(nearest[0])], None, [value]
    # Compatibility with sheets printed before continuous rulers were introduced.
    i = int(np.argmin(abs(xs - crossing)))
    spacing = (xs[-1] - xs[0]) / (len(xs) - 1)
    if abs(xs[i] - crossing) > min(3 * px, .36 * spacing):
        return None, "X between or outside ticks", []
    return [i], None, [i]
