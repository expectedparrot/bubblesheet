"""Local files contain student identities and keys. Keep them out of survey data."""

import csv
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)


def digest(value):
    data = json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False)
    return hashlib.sha256(data.encode()).hexdigest()


def save(path, value):
    data = json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False)
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        stream.write(data + "\n")
    Path(stream.name).replace(path)


def csv_report(path, columns, rows):
    def cell(x):
        if isinstance(x, str) and x.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + x
        return x

    with NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False, newline=""
    ) as stream:
        writer = csv.writer(stream)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([cell(row.get(col)) for col in columns])
    Path(stream.name).replace(path)


def read_exam(root):
    exam = load(root / "exam.json")
    if exam["id"] != digest({k: v for k, v in exam.items() if k != "id"}):
        raise ValueError("Exam snapshot changed. Use the saved original or prepare a new project.")
    return exam
