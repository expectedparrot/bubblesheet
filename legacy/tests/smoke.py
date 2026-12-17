"""End-to-end smoke test: every command returns a parseable envelope and the reader makes no silent errors.
   python tests/smoke.py"""
import json, shutil, subprocess, sys, tempfile
from importlib.metadata import requires
from pathlib import Path
from packaging.requirements import Requirement

assert any(dep.name == "edsl" and dep.marker is None
           for dep in map(Requirement, requires("bubblesheet"))), "EDSL must be a base dependency"

here = Path(__file__).resolve().parent.parent
proj = Path(tempfile.mkdtemp()) / "exam"


def run(*args, expect="ok", code=0):
    p = subprocess.run([sys.executable, "-m", "bubblesheet.cli", *args, "--project", str(proj)],
                       capture_output=True, text=True)
    env = json.loads(p.stdout)                      # stdout must be exactly one JSON document
    assert env["status"] == expect, (args, env)
    assert p.returncode == code, (args, p.returncode)
    return env.get("data") or env.get("error")


ex = here / "example"
d = run("setup", "--survey", str(ex / "survey.json"), "--roster", str(ex / "roster.json"), "--key", str(ex / "key.json"))
assert d["steps"]["build-sheets"]["sheets_to_print"] == 12
assert d["steps"]["build-upload-survey"]["respondents"] == 12
for phone in ([], ["--phone"]):
    d = run("simulate", *phone)
    assert d["silent_errors"] == 0 and d["of_those_read_correctly"] == d["clearly_marked_answers"], d
shutil.copytree(proj / "simulation" / "photos", proj / "uploads")
d = run("read")
assert d["students_read"] >= 8 and d["graded"]
items = run("review")["items"]
assert items
first = items[0]
d = run("correct", "--student", first["student_id"], "--question", str(first["question"]), "--answer", first["valid_answers"][0])
assert d["answers_still_needing_review"] == len(items) - 1
run("correct", "--student", first["student_id"], "--question", "1", "--answer", "Z", expect="error", code=5)
run("grade")
assert run("status")["read"] is True
run("fetch", expect="error", code=3)
assert run("nonsense", expect="error", code=2)["code"] == "USAGE_ERROR"
assert "help" in run("read", "--help")
print("smoke test passed")
