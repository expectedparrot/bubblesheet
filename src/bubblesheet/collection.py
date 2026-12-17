"""A single Humanize survey and a single numbered print run for a class."""

import base64
import hashlib
import inspect
from pathlib import Path

from .storage import load, read_exam, save


def _fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _compile_run(root, exam):
    """Use only rendered questions. Keep identities, solutions and unused scenario data local."""
    from edsl import Survey

    bank, variants = {}, []
    schema = {"survey": {}, "questions": {}}
    for label, data in exam["versions"].items():
        path = root / label / "survey.ep"
        if _fingerprint(path) != data["sha256"]:
            raise ValueError(f"Survey changed since preparation: {label}")
        survey = Survey.load(str(path))
        schema["survey"] = data["schema"]["survey"]
        schema["questions"].update(data["schema"]["questions"])
        questions = []
        for q in survey.questions:
            name = q.question_name
            canonical = bank.setdefault(name, q)
            fixed = canonical.to_dict(add_edsl_version=False)
            printed = q.to_dict(add_edsl_version=False)
            change = {"name": name}
            for attr, field in (("question_text", "text"), ("question_options", "options")):
                if fixed.get(attr) != printed.get(attr):
                    change[field] = printed[attr]
                    fixed[attr] = printed[attr]
            if fixed != printed:
                raise ValueError(f"Version {label} changes the structure of {name}.")
            questions.append(change)
        variants.append(
            dict(
                label=label,
                packets=data["packets"],
                questions=questions,
                parameters=data.get("parameters", {}),
            )
        )
    return Survey(list(bank.values())), schema, variants


def _register_variants(client, uid, pdf, variants, mode):
    # The last published EDSL paper branch predates the variants keyword.
    # Use exactly the same authenticated route on that pinned client.
    signature = inspect.signature(client.create_paper_form)
    if "variants" in signature.parameters or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in signature.parameters.values()
    ):
        return client.create_paper_form(uid, str(pdf), variants=variants, collection_mode=mode)
    response = client._send_server_request(
        uri=f"api/v0/human-surveys/{uid}/paper-forms/variants",
        method="POST",
        payload=dict(variants=variants, collection_mode=mode),
        timeout=180,
    )
    client._resolve_server_response(response)
    form = response.json()
    pdf.write_bytes(base64.b64decode(form.pop("pdf_base64"), validate=True))
    return form


def register(project, *, mode="proctor", client=None):
    """Register once. Retry an unfinished form on the same private deployment."""
    from edsl import Coop

    root = Path(project)
    exam = read_exam(root)
    path = root / "registrations.json"
    pdf = root / "registered.pdf"
    if mode not in {"proctor", "self_upload", "either"}:
        raise ValueError("Unknown collection mode.")
    if len(exam["assignments"]) > 500:
        raise ValueError("Coopr supports at most 500 packets per print run.")
    if path.exists():
        state = load(path)
        if state["exam_id"] != exam["id"] or state["mode"] != mode:
            raise ValueError("The registration belongs to a different exam or collection mode.")
        if "survey_uuid" not in state:
            # Previously issued QR codes must continue using their original deployments.
            for label in exam["versions"]:
                run = state["versions"].get(label, {})
                old_pdf = root / label / "registered.pdf"
                if not old_pdf.exists() or _fingerprint(old_pdf) != run.get("pdf_sha256"):
                    raise ValueError("Incomplete legacy run. Check the original forms in Collect.")
            return state
        if "form_uuid" in state:
            if not pdf.exists() or _fingerprint(pdf) != state["pdf_sha256"]:
                raise ValueError("Restore the original PDF from Collect before reprinting.")
            return state
    else:
        state = None
    bank, schema, variants = _compile_run(root, exam)
    if client is None:
        client = Coop()
    if state is None:
        live = client.create_human_survey(
            bank,
            human_survey_name=exam["title"],
            survey_visibility="private",
            humanize_schema=schema,
        )
        state = dict(
            exam_id=exam["id"],
            mode=mode,
            survey_uuid=live["uuid"],
            admin_url=live["admin_url"],
            versions=[v["label"] for v in variants],
        )
        save(path, state)
    uid = state["survey_uuid"]
    if len(variants) == 1:
        form = client.create_paper_form(
            uid, str(pdf), packets=variants[0]["packets"], collection_mode=mode
        )
    else:
        form = _register_variants(client, uid, pdf, variants, mode)
        if form.get("versions") != state["versions"]:
            raise ValueError("Unexpected version order. Check Collect before printing.")
    if form["packets"] != len(exam["assignments"]) or form["online"]:
        raise ValueError("Unexpected print configuration. Check Collect before proceeding.")
    state.update(
        form_uuid=form["uuid"],
        pdf_sha256=_fingerprint(pdf),
        upload_url=form.get("owner_upload_url") or state["admin_url"],
        packets=form["packets"],
        sheets=form.get("sheets"),
        warnings=form.get("warnings", []),
    )
    save(path, state)
    return state


def _runs(state, exam):
    """Map the global QR packet number to the version and printed packet number."""
    if state["exam_id"] != exam["id"] or list(state["versions"]) != list(exam["versions"]):
        raise ValueError("Complete registration for this exam first.")
    sequence = []
    for label, data in exam["versions"].items():
        packets = [(label, n) for n in range(1, data["packets"] + 1)]
        if "survey_uuid" not in state:
            yield state["versions"][label], dict(enumerate(packets, 1))
        else:
            sequence.extend(packets)
    if sequence:
        yield state, dict(enumerate(sequence, 1))


def sync(project, *, client=None):
    """Join only accepted packet receipts to their response UUID, never by submission order."""
    from edsl import Coop

    root = Path(project)
    exam = read_exam(root)
    state = load(root / "registrations.json")
    owners = {(a["version"], a["packet"]): a for a in exam["assignments"]}
    if client is None:
        client = Coop()
    answers, receipts, pending, waiting = {}, {}, [], set()
    for run, packets in _runs(state, exam):
        if "form_uuid" not in run:
            raise ValueError("Complete registration for this exam first.")
        uid = run["survey_uuid"]
        selected = {}
        for batch in client.get_paper_batches(uid, run["form_uuid"]):
            if batch["queued"]:
                raise ValueError("Scans are processing. Retry when all batches finish.")
            for page in batch["pages"]:
                status = page["status"]
                pair = packets.get(page.get("packet"))
                if pair is None:
                    if status in {"rejected", "discarded", "expired"}:
                        pending.append(dict(status=status, reason=page.get("reason")))
                        continue
                    raise ValueError("Unidentified packet. Check the registered form.")
                label, number = pair
                if ("version" in page or len(run.get("versions", [])) > 1) and (
                    page.get("version"),
                    page.get("version_packet"),
                ) != pair:
                    raise ValueError("Packet version disagrees with the private distribution list.")
                assignment = owners[pair]
                sid = assignment["owner"]["id"]
                if status != "accepted":
                    if status in {"review", "received"}:
                        waiting.add(sid)
                    if status != "received":
                        pending.append(dict(version=label, packet=number, status=status))
                    continue
                rid = page.get("response_uuid")
                if not rid or rid in selected or sid in receipts:
                    raise ValueError(f"Duplicate or unidentified accepted response for {label}.")
                selected[rid] = assignment
                receipts[sid] = dict(version=label, packet=number, response_uuid=rid)
        if not selected:
            continue
        for result in client.get_human_survey_responses(uid):
            rid = result.agent.traits.get("response_uuid") or result.agent.name
            assignment = selected.get(str(rid))
            if assignment is None:
                continue
            sid = assignment["owner"]["id"]
            if sid in answers:
                raise ValueError(f"Duplicate result for {sid}")
            names = assignment["key"].keys()
            row = dict(result.answer)
            if names - row.keys() or any(row[k] is not None for k in row.keys() - names):
                raise ValueError(f"Result does not match assigned questions for {sid}.")
            answers[sid] = {name: row[name] for name in names}
    if set(answers) != set(receipts):
        raise ValueError("Some accepted responses are unavailable. Check Coopr and retry.")
    waiting.difference_update(answers)
    save(
        root / "submissions.json",
        dict(exam_id=exam["id"], receipts=receipts, answers=answers, pending=sorted(waiting)),
    )
    return dict(accepted=len(answers), pending=len(waiting), unresolved=pending)
