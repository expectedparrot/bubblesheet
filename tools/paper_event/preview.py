"""Run the identical event with the proposed route patch in a temporary module."""

import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import sys
import runpy

# Import the normal router and app dependencies before loading the experimental copy.
import survey_fixture

root = Path(__file__).resolve().parent
module = Path("backend/app/routers/human_surveys_paper.py")
with tempfile.TemporaryDirectory() as temp:
    copy = Path(temp) / module
    copy.parent.mkdir(parents=True)
    copy.write_bytes((Path(os.environ["COOPR_BACKEND"]).parent / module).read_bytes())
    subprocess.run(["git", "apply", str(root / "receipts.patch")], cwd=temp, check=True)
    spec = importlib.util.spec_from_file_location("app.routers.event_receipts", copy)
    router = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = router
    spec.loader.exec_module(router)
    survey_fixture.router = router.router
    survey_fixture.owner_routes = router.owner_routes
    os.environ["EVENT_CANDIDATE"] = "1"
    name = "event.py"
    if len(sys.argv) > 1 and sys.argv[1] == "--interruptions":
        sys.argv.pop(1)
        name = "interruptions.py"
    elif len(sys.argv) > 1 and sys.argv[1] == "--receipt-check":
        sys.argv.pop(1)
        name = "receipt_check.py"
    runpy.run_path(str(root / name), run_name="__main__")
