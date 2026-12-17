"""Instructor commands. Registration and synchronization are the only network operations."""

import argparse
from importlib.resources import files

from . import grade, gradebook, prepare, register, sync
from .envelope import BubbleError, EXIT_VALIDATION, emit_error, emit_ok
from .storage import load


def parser():
    p = argparse.ArgumentParser(description="Prepare personalized exams and grade EDSL answers.")
    commands = p.add_subparsers(dest="action", required=True)
    commands.add_parser("guide", help="Show the instructor workflow.")
    setup = commands.add_parser(
        "prepare", aliases=["setup"], help="Prepare a new local exam and private keys."
    )
    setup.add_argument("--project", required=True)
    setup.add_argument("--survey", required=True, help="EDSL .ep survey or question JSON")
    setup.add_argument("--roster", required=True, help="CSV or JSON with stable id and name")
    setup.add_argument("--key", required=True, help="Answer and rubric JSON by question name")
    setup.add_argument("--title", default="Exam")
    setup.add_argument("--schema", help="Humanize paper settings JSON")
    setup.add_argument("--scenarios", help="ScenarioList .ep or JSON rows keyed by owner_id")
    setup.add_argument("--sample", type=int)
    setup.add_argument("--shuffle-questions", action="store_true")
    setup.add_argument("--shuffle-options", action="store_true")
    setup.add_argument(
        "--unique", action="store_true", help="Require a distinct survey per student or team"
    )
    setup.add_argument("--versions", type=int, help="Reuse N seeded draws across the class")
    setup.add_argument("--seed", type=int)
    setup.add_argument("--no-proof", dest="proofs", action="store_false")
    teams = setup.add_mutually_exclusive_group()
    teams.add_argument("--groups", dest="teams", help="Named teams JSON")
    teams.add_argument("--group-size", type=int)
    publish = commands.add_parser(
        "register", help="Register one private Humanize survey and its numbered packets."
    )
    publish.add_argument("--project", required=True)
    publish.add_argument("--mode", choices=["proctor", "self_upload", "either"], default="proctor")
    fetch = commands.add_parser("sync", help="Match accepted Coopr responses to packet owners.")
    fetch.add_argument("--project", required=True)
    score = commands.add_parser("grade", help="Grade synced submissions or an answer snapshot.")
    score.add_argument("--project", required=True)
    score.add_argument("--answers", help="Local JSON by owner ID instead of synced responses")
    score.add_argument("--marks", help="Complete map of review references to awarded points")
    book = commands.add_parser("gradebook", help="Combine graded assignments using stable IDs.")
    book.add_argument("projects", nargs="+")
    book.add_argument("--weights", type=float, nargs="+")
    book.add_argument("--output", required=True)
    return p


def main(argv=None):
    options = vars(parser().parse_args(argv))
    action = options.pop("action")
    try:
        if action == "guide":
            emit_ok(
                {
                    "guide": files("bubblesheet.guides")
                    .joinpath("SKILL.md")
                    .read_text(encoding="utf-8")
                }
            )
            return 0
        for key in ("schema", "key", "teams", "answers", "marks"):
            if options.get(key) is not None:
                options[key] = load(options[key])
        command = {
            "prepare": prepare,
            "setup": prepare,
            "register": register,
            "sync": sync,
            "grade": grade,
            "gradebook": gradebook,
        }[action]
        emit_ok(command(**options))
        return 0
    except BubbleError as exc:
        emit_error(exc)
        return exc.exit_code
    except Exception as exc:
        remote = action in ("register", "sync")
        code = 6 if remote else EXIT_VALIDATION
        emit_error(
            BubbleError("COLLECTION_ERROR" if remote else "EXAM_ERROR", str(exc), exit_code=code)
        )
        return code


if __name__ == "__main__":
    raise SystemExit(main())
