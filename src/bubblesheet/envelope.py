"""The JSON envelope every command returns (same shape as the `edsl` CLI).

  success: {"status": "ok", "data": {...}, "warnings": [...]}
  failure: {"status": "error", "error": {"code", "message", "suggestion"?, "details"?}}

Exit codes: 0 ok, 1 error, 2 usage, 3 not found, 4 auth, 5 validation, 6 remote.
"""

import json
import sys

EXIT_OK, EXIT_ERROR, EXIT_USAGE, EXIT_NOT_FOUND, EXIT_AUTH, EXIT_VALIDATION, EXIT_REMOTE = range(7)


class BubbleError(Exception):
    def __init__(self, code, message, suggestion="", exit_code=EXIT_ERROR, details=None):
        super().__init__(message)
        self.code, self.message, self.suggestion = code, message, suggestion
        self.exit_code, self.details = exit_code, details


def emit_ok(data, warnings=None, stream=None):
    json.dump(
        {"status": "ok", "data": data, "warnings": warnings or []},
        stream or sys.stdout,
        indent=2,
        default=str,
        ensure_ascii=False,
    )
    (stream or sys.stdout).write("\n")


def emit_error(err, stream=None):
    body = {"code": err.code, "message": err.message}
    if err.suggestion:
        body["suggestion"] = err.suggestion
    if err.details:
        body["details"] = err.details
    json.dump(
        {"status": "error", "error": body},
        stream or sys.stdout,
        indent=2,
        default=str,
        ensure_ascii=False,
    )
    (stream or sys.stdout).write("\n")
