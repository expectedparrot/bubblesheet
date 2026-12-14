"""Exact base-ten entry. Each printed column contributes one optical mark."""
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

from .rulers import number


def setup(src, options):
    width = options.get("digits", 4)
    places = options.get("decimals", 0)
    if type(width) is not int or not 1 <= width <= 10 or type(places) is not int or not 0 <= places < width:
        raise ValueError("use 1 to 10 digits, with at least one before the decimal")
    low, high = (number(src[k]) if src.get(k) is not None else None for k in ("min_value", "max_value"))
    signed = options.get("signed", low is not None and low < 0)
    if type(signed) is not bool:
        raise ValueError("signed must be boolean")
    limit = 10**width - 1
    scale = 10**places
    minimum = -limit if signed else 0
    if low is not None:
        minimum = max(minimum, int((low*scale).to_integral_value(rounding=ROUND_CEILING)))
    maximum = limit if high is None else min(limit, int((high*scale).to_integral_value(rounding=ROUND_FLOOR)))
    if minimum > maximum:
        raise ValueError("no printable value within question bounds")
    return dict(digits=width, decimals=places, signed=signed, minimum=minimum, maximum=maximum)


def hint(q):
    sign = " Choose + or -." if q["signed"] else ""
    return f"Fill one bubble in each digit column, including leading zeros.{sign}"


def encode(q, value):
    scaled = number(value) * 10**q["decimals"]
    if scaled != int(scaled) or not q["minimum"] <= scaled <= q["maximum"]:
        raise ValueError("number outside bounds or not representable with the printed digits")
    sign = [int(scaled < 0)] if q["signed"] else []
    return sign + [2*len(sign) + i*10 + int(d) for i, d in enumerate(str(abs(int(scaled))).zfill(q["digits"]))]


def decode(q, picked):
    if not picked:
        return None
    start = int(q["signed"])
    value = sum(((j - start*2) % 10) * 10**i for i, j in enumerate(reversed(picked[start:])))
    if start and picked[0] == 1:
        value = -value
    if not q["minimum"] <= value <= q["maximum"]:
        return None
    return float(Decimal(value).scaleb(-q["decimals"])) if q["decimals"] else value


def decide(q, marked, faint):
    groups = ["sign"] * (2 if q["signed"] else 0)
    for i in range(q["digits"]):
        groups.extend([f"digit {i+1}"]*10)
    marked_groups = [groups[j] for j in marked]
    errors = ["faint mark"] if faint else []
    for group in dict.fromkeys(groups):
        count = marked_groups.count(group)
        if count != 1:
            errors.append(group + (" has multiple marks" if count else " is blank"))
    value = decode(q, marked) if not errors else None
    if value is None and not errors:
        errors.append("number outside bounds")
    return (marked if value is not None else None), ", ".join(errors) or None, marked + faint


def positions(q, y, width):
    pitch = min(14, width / (q["digits"] + int(q["signed"]) + 1))
    start = 30 + (width - (q["digits"] - 1 + int(q["signed"])) * pitch)/2
    sign = [[start, y], [start, y+8]] if q["signed"] else []
    return sign + [[start + pitch * (i + int(q["signed"])), y + d*8]
                   for i in range(q["digits"]) for d in range(10)]


def draw(p, q):
    offset = 2 if q["signed"] else 0
    for i, (x, y) in enumerate(q["bubbles"]):
        if i < offset:
            p.bubble(x, y, False, "+-"[i])
            continue
        col, d = divmod(i-offset, 10)
        if d == 0:
            p.c.rect(p.X(x-4), p.Y(y-5), p.X(8), p.X(8))
            if col == q["digits"] - q["decimals"]:
                mid = (x + q["bubbles"][i-10][0])/2
                p.text(mid, y-5, ".", 18, bold=True, align="center")
                p.c.line(p.X(mid), p.Y(y-3), p.X(mid), p.Y(y+75))
        p.bubble(x, y, False, str(d))
