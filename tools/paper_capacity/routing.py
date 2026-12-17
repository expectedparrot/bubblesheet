"""Repeat the independent survey generator with mode-specific return guidance."""

import runpy
import design

original = design.design


def current(*args, **kwargs):
    study, config, record = original(*args, **kwargs)
    if record["route"] == "stop":
        record["hint"] = {
            "self_upload": "stop here and upload your answers",
            "either": "stop here and upload or return the form",
            "proctor": "stop here and return the form",
        }[record["mode"]]
    return study, config, record


if __name__ == "__main__":
    design.design = current
    runpy.run_module("run_survey", run_name="__main__")
