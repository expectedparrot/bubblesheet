"""Paper drawing templates and EDSL-compatible PNG answers."""
import base64
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps
from reportlab.lib.utils import ImageReader

from .envelope import BubbleError, EXIT_VALIDATION


def invalid(message):
    raise BubbleError("VALIDATION_ERROR", message, exit_code=EXIT_VALIDATION)


def embed(config, directory):
    """Only an explicit local --diagrams file can select a file to embed."""
    if not isinstance(config, dict):
        invalid("--diagrams needs an object keyed by question name")
    for name, item in config.items():
        if not isinstance(item, dict) or "image" not in item:
            continue
        try:
            path = Path(directory) / item.pop("image")
            with Image.open(path) as source:
                source.thumbnail((1800, 1800))
                image = source.convert("RGBA")
                canvas = Image.new("RGB", image.size, "white")
                canvas.paste(image, mask=image.getchannel("A"))
                stream = BytesIO()
                canvas.convert("L").save(stream, format="PNG")
            item["png"] = base64.b64encode(stream.getvalue()).decode()
        except (OSError, TypeError, ValueError) as exc:
            invalid(f"{name}: cannot read annotation image ({exc})")
    return config


def setup(src, config):
    name = src["question_name"]
    if not isinstance(config, dict) or set(config) - {"template", "height_mm", "prompt", "png"}:
        invalid(f"{name}: invalid diagram settings")
    template = config.get("template", "blank")
    height = config.get("height_mm", 80)
    prompt = config.get("prompt", src.get("question_text", ""))
    if template not in ("blank", "cartesian", "grid", "supply_demand", "annotation"):
        invalid(f"{name}: unknown diagram template")
    if type(height) not in (int, float) or not 40 <= height <= 180 or not isinstance(prompt, str):
        invalid(f"{name}: use a text prompt and a diagram height from 40 to 180 mm")
    png = config.get("png")
    if template == "annotation":
        try:
            with Image.open(BytesIO(base64.b64decode(png, validate=True))) as img:
                if img.format != "PNG":
                    invalid(f"{name}: expected PNG")
                img.verify()
        except (ValueError, OSError, TypeError) as exc:
            invalid(f"{name}: supply an annotation image with --diagrams ({exc})")
    elif png is not None:
        invalid(f"{name}: image requires the annotation template")
    return dict(text=prompt, template=template, height_mm=height, png=png, fields=["diagram"])


def draw(p, q):
    box = q["boxes"][0]
    x, y, w, h = box["left"], box["start"], box["right"]-box["left"], q["height_mm"]
    c = p.c
    c.saveState()
    c.setStrokeGray(.58)
    c.setLineWidth(.7)
    c.rect(p.X(x), p.Y(y+h), p.X(w), p.X(h))

    def line(x1, y1, x2, y2):
        c.line(p.X(x+x1), p.Y(y+y1), p.X(x+x2), p.Y(y+y2))

    if q["template"] == "annotation":
        with Image.open(BytesIO(base64.b64decode(q["png"]))) as img:
            # Leave dark ink distinguishable from the supplied background.
            pale = ImageOps.grayscale(img).point(lambda v: 140 + 115*v/255)
            c.drawImage(ImageReader(pale), p.X(x+2), p.Y(y+h-2), p.X(w-4), p.X(h-4),
                        preserveAspectRatio=True, anchor="c")
    elif q["template"] == "grid":
        c.setStrokeGray(.82)
        c.setLineWidth(.45)
        for i in range(5, int(w), 5):
            line(i, 0, i, h)
        for i in range(5, int(h), 5):
            line(0, i, w, i)
    elif q["template"] in ("cartesian", "supply_demand"):
        econ = q["template"] == "supply_demand"
        a, b = (13, h-10) if econ else (w/2, h/2)
        line(a, 4, a, b if econ else h-4)
        line(a if econ else 4, b, w-4, b)
        for sign in (-1, 1):
            line(a, 4, a+sign*1.5, 7)
            line(w-4, b, w-7, b+sign*1.5)
        p.text(x+a+3, y+6, "Price" if econ else "y", gray=.55)
        p.text(x+w-5, y+b+5, "Quantity" if econ else "x", gray=.55, align="right")
    c.restoreState()


def answer(path):
    from edsl import FileStore
    return FileStore(base64_string=base64.b64encode(path.read_bytes()).decode(), binary=True,
                     suffix="png", mime_type="image/png", extracted_text="").to_dict()
