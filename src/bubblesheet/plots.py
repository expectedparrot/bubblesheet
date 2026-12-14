"""Calibrated Cartesian answer areas. Measurements use the printed axes' units."""
import cv2
import numpy as np

from .rulers import number, label

HEIGHT = 100
WIDTH = 120
PLOT_HEIGHT = 80


def setup(settings):
    bounds = {}
    for axis in ("x", "y"):
        pair = settings.get(axis, [0, 10])
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError(f"{axis} needs [minimum, maximum]")
        lo, hi = map(number, pair)
        if hi <= lo or any(len(label(lo+(hi-lo)*i/10)) > 8 for i in range(11)):
            raise ValueError(f"{axis} needs increasing bounds with legible tick labels")
        bounds[axis] = [float(lo), float(hi)]
    return dict(plot=settings["format"], bounds=bounds, height_mm=HEIGHT)


def hint(q):
    if q["plot"] == "point":
        return "Mark one small X at the point."
    return "Draw one straight line at least 3 cm long. Use a straightedge."


def rect(q):
    box = q["boxes"][0]
    return (box["left"]+box["right"]-WIDTH)/2, box["start"]+7


def draw(p, q):
    left, top = rect(q)
    for axis in ("x", "y"):
        lo, hi = map(number, q["bounds"][axis])
        for i in range(11):
            tick = lo+(hi-lo)*i/10
            p.c.setStrokeGray(.72 if tick == 0 or i in (0, 10) else .85)
            p.c.setLineWidth(1 if tick == 0 else .6)
            if axis == "x":
                x = left + i*WIDTH/10
                p.c.line(p.X(x), p.Y(top), p.X(x), p.Y(top+PLOT_HEIGHT))
                p.text(x, top+PLOT_HEIGHT+8, label(tick), 9, align="center", max_w=11)
            else:
                y = top + (10-i)*PLOT_HEIGHT/10
                p.c.line(p.X(left), p.Y(y), p.X(left+WIDTH), p.Y(y))
                p.text(left-7, y+1, label(tick), 9, align="right", max_w=17)
    p.text(left+WIDTH+7, top+PLOT_HEIGHT+1, "x", 11, bold=True)
    p.text(left-7, top-5, "y", 11, bold=True, align="right")


def validate(q, data, key=False):
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    names = ("x", "y") if q["plot"] == "point" else ("x",) if "x" in data else ("slope", "intercept")
    if set(data) - ({"tolerance"} if key else set()) != set(names):
        raise ValueError("supply " + " and ".join(names))
    result = {k: float(number(data[k])) for k in names}
    for k in names:
        if k in q["bounds"]:
            lo, hi = q["bounds"][k]
            if not lo <= result[k] <= hi:
                raise ValueError(f"{k} is outside the graph")
    if not key:
        return result
    dx, dy = [q["bounds"][k][1] - q["bounds"][k][0] for k in ("x", "y")]
    default = {"x": dx*.02, "y": dy*.02, "slope": .05*dy/dx, "intercept": .03*dy}
    tolerance = data.get("tolerance", {k: round(default[k], 12) for k in names})
    if isinstance(tolerance, dict) and set(tolerance) != set(names):
        raise ValueError("give a tolerance for each coordinate or coefficient")
    tolerances = {k: float(number(tolerance[k] if isinstance(tolerance, dict) else tolerance)) for k in names}
    if min(tolerances.values()) < 0:
        raise ValueError("tolerances must be nonnegative")
    return dict(result, tolerance=tolerances)


def matches(answer, key):
    return bool(answer) and answer.keys() == key["tolerance"].keys() and all(
        abs(answer[k]-key[k]) <= tolerance + 1e-10 for k, tolerance in key["tolerance"].items())


def read(dark, q, px):
    """Threshold the pale grid away. Reject multiple strokes and ambiguous shapes."""
    left, top = rect(q)
    x0, y0 = round(left*px), round(top*px)
    pad = 4*px
    patch = dark[y0-pad:y0+PLOT_HEIGHT*px+pad, x0-pad:x0+WIDTH*px+pad]
    ink = (patch > .37).astype(np.uint8)
    joined = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    _, ids, stats, _ = cv2.connectedComponentsWithStats(joined)
    found = np.flatnonzero(stats[1:, cv2.CC_STAT_AREA] >= 12) + 1
    if not len(found):
        return None, "blank or faint graph", []
    if len(found) > 1:
        return None, "multiple graph marks", []
    y, x = np.nonzero((ids == found[0]) & (ink > 0))
    pts = (np.column_stack([x, y])-pad)/px
    xmin, xmax = q["bounds"]["x"]
    ymin, ymax = q["bounds"]["y"]
    scale = np.array([(xmax-xmin)/WIDTH, -(ymax-ymin)/PLOT_HEIGHT])
    if q["plot"] == "point":
        lower, upper = pts.min(axis=0), pts.max(axis=0)
        center = (lower+upper)/2
        spans = upper-lower
        arms = pts-center
        if (min(spans) < 1.5 or max(spans) > 10 or
                any(np.count_nonzero((arms[:, 0]*a > .45) & (arms[:, 1]*b > .45)) < 4
                    for a in (-1, 1) for b in (-1, 1)) or
                np.mean(abs(abs(arms[:, 0])-abs(arms[:, 1]))) > .65 or
                len(pts) > .73 * np.prod(spans) * px**2):
            return None, "unclear X", []
        if np.any(center < -1) or np.any(center > [WIDTH+1, PLOT_HEIGHT+1]):
            return None, "point outside graph", []
        x, y = [xmin, ymax] + np.clip(center, 0, [WIDTH, PLOT_HEIGHT])*scale
        result = {"x": x, "y": y}
    else:
        center = pts.mean(axis=0)
        _, _, axes = np.linalg.svd(pts-center, full_matrices=False)
        along, across = ((pts-center) @ axes.T).T
        if np.ptp(along) < 29 or np.percentile(abs(across), 98) > 1.2 or max(abs(across)) > 2.5:
            return None, "line too short or not straight", []
        x, y = [xmin, ymax] + center*scale
        vx, vy = axes[0]
        if np.any(center < -1) or np.any(center > [WIDTH+1, PLOT_HEIGHT+1]):
            return None, "line outside graph", []
        if abs(vx) < .01:
            result = {"x": np.clip(x, xmin, xmax)}
        elif abs(vx) < .04:
            return None, "almost vertical line", []
        else:
            slope = vy*scale[1]/(vx*scale[0])
            result = {"slope": slope, "intercept": y - slope*x}
    return {k: round(float(v), 8) for k, v in result.items()}, None, []
