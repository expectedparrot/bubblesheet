"""Exercise the actual Coopr owner API, batch worker and persisted Result compiler."""

import argparse
import asyncio
import base64
import json
from pathlib import Path
import traceback
import survey_fixture as lab
from design import design, SEED
from inspect_pdf import fill_and_check


def same(x, y):
    return json.dumps(x, sort_keys=True) == json.dumps(y, sort_keys=True)


async def exercise(i, seed, folder, resize=None):
    survey, cfg, d = design(i, seed)
    if resize:
        d["original_size"] = d["size"]
        d["size"] = resize
    async with lab.Study(survey, cfg) as study:
        resp = await study.client.post(
            study.root + "/paper-forms",
            json=dict(
                page_size=d["size"], packets=len(d["keys"]), collection_mode=d["mode"]
            ),
        )
        if resp.status_code == 422:
            d.update(status="blocked", reason=resp.json()["detail"].splitlines()[0])
            return d
        form = lab.verify(resp)
        study.fid = form["uuid"]
        study.path = study.root + "/paper-forms/" + study.fid + "/batches"
        pages = d["pages"] = form["page_count"]
        assert pages * len(d["keys"]) <= 50
        pdf = base64.b64decode(form["pdf_base64"])
        data = fill_and_check(pdf, d, pages, folder)
        lab.verify(await study.send(data), 202)
        batch = (await study.batches())[0]
        scanned = batch["pages"]
        assert len(scanned) == len(d["order"])
        d["page_states"] = [p["status"] for p in scanned]
        d["packet_faults"] = []
        finals = {}
        for src, page in zip(d["order"], scanned):
            packet = src // pages + 1
            if (
                page.get("packet") != packet
                or page.get("page_number", src % pages + 1) != src % pages + 1
            ):
                d["packet_faults"].append(
                    [src, page["status"], page.get("reason", "identity")]
                )
            if page["status"] not in ("received", "rejected"):
                assert packet not in finals
                finals[packet] = page
        online = {}
        if i % 11 == 0:
            for number, key in enumerate(d["keys"][:2], 1):
                online[number] = await study.online(key["answers"])
        results = await study.results()
        d["compiled"] = len(results)
        d["callbacks"] = len(study.events())
        d["events_match"] = sorted(results) == sorted(study.events())
        for packet, key in enumerate(d["keys"], 1):
            p = finals.get(packet, {})
            key["state"] = p.get("status", "incomplete")
            if p.get("issues"):
                key["issues"] = p["issues"]
            result = results.get(p.get("response_uuid"))
            if result:
                key["actual"] = result
                key["match"] = (
                    result["interface"] == "paper"
                    and same(result["answers"], key["answers"])
                    and same(result["presented"], key["presented"])
                )
            if packet in online:
                uid, seen = online[packet]
                web = results[uid]
                key["web"] = web
                key["web_match"] = (
                    web["interface"] == "browser"
                    and same(web["answers"], key["answers"])
                    and same(web["presented"], key["presented"])
                    and seen == [k for k, v in key["presented"].items() if v]
                )
        d["status"] = "complete"
        return d


async def main(a):
    for i in a.ids or range(a.shard, a.count, a.workers):
        folder = a.out / f"{i:04d}"
        folder.mkdir(exist_ok=True, parents=True)
        target = folder / "case.json"
        if target.exists() and not a.replace:
            assert json.loads(target.read_text())["seed"] == a.seed
            continue
        try:
            d = await exercise(i, a.seed, folder, a.resize)
        except Exception as e:
            traceback.print_exc()
            d = dict(
                id=i,
                seed=a.seed,
                status="exception",
                reason=type(e).__name__ + " " + str(e)[:220],
            )
        target.write_text(json.dumps(d, ensure_ascii=False, indent=2))
        print(
            i,
            d["status"],
            d.get("pages"),
            d.get("audit"),
            [
                (k.get("state"), k.get("match"), k.get("web_match"))
                for k in d.get("keys", [])
            ],
            d.get("reason", "")[:60],
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--ids", type=int, nargs="+")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--count", type=int, default=400)
    parser.add_argument("--shard", type=int, default=0)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--resize", choices=["letter", "a4"])
    parser.add_argument("--replace", action="store_true")
    a = parser.parse_args()
    asyncio.run(main(a))
