"""Drive the locally served Coopr components and the QR page in headless Chrome."""

import base64, json, re, sys
from pathlib import Path
import cv2
import numpy as np
from playwright.sync_api import sync_playwright, expect
import pymupdf
import zxingcpp
from inspect_pdf import page_items

base = "http://127.0.0.1:59591"
out = Path(sys.argv[1])


def forms(data):
    cards = []
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for n, p in enumerate(doc):
            scale = 4
            circles, runs = page_items(p)
            assert len(circles) == 5
            pix = p.get_pixmap(
                matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY
            )
            img = (
                np.frombuffer(pix.samples, np.uint8)
                .reshape(pix.height, pix.width)
                .copy()
            )
            url = zxingcpp.read_barcode(img, formats=zxingcpp.BarcodeFormat.QRCode).text
            assert url.startswith(base + "/api/paper/") and "#" in url
            for i in [1, 2 + n % 3]:
                x, y, r = circles[i]
                cv2.circle(
                    img,
                    (round(scale * x), round(scale * y)),
                    round(r * scale * 0.79),
                    26,
                    -1,
                )
            if n == 1:
                first = next(
                    y for text, _, y, *_ in runs if "suggestion" in text.lower()
                )
                cv2.putText(
                    img,
                    "More examples",
                    (135, round((first + 16) * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    1.05,
                    48,
                    2,
                    cv2.LINE_AA,
                )
            file = out / f"card-{n}.jpg"
            cv2.imwrite(str(file), img)
            cards.append((url, file))
    return cards


def check_width(p):
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"), p.locator(
        "body"
    ).inner_text()[:110]


with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome", headless=True)
    ctx = browser.new_context(viewport={"width": 1200, "height": 930})
    ctx.route(
        "**/*",
        lambda route: (
            route.continue_()
            if route.request.url.startswith(base + "/")
            else route.abort()
        ),
    )
    owner = ctx.new_page()
    errors = []
    owner.on("pageerror", lambda err: errors.append(str(err)))
    owner.on("dialog", lambda dialog: dialog.accept())
    owner.set_default_timeout(12000)
    owner.goto(base + "/collect")
    owner.get_by_role("button", name="Add Collection Method").click()
    owner.get_by_text("Printable form", exact=True).click()
    count = owner.get_by_label("Unique packets")
    expect(count).to_have_attribute("max", "500")
    owner.get_by_text("Reusable forms accept 60", exact=False).wait_for()
    count.fill("501")
    assert not count.evaluate("e=>e.checkValidity()")
    count.fill("300")
    assert count.evaluate("e=>e.checkValidity()")
    count.fill("3")
    owner.screenshot(path=out / "setup.png")
    with owner.expect_response(
        lambda r: r.request.method == "POST" and r.url.endswith("/paper-forms")
    ) as response:
        owner.get_by_role("button", name="Create printable form").click()
    assert response.value.ok, response.value.text()[:200]
    info = response.value.json()
    assert info["packets"] == 3
    owner.get_by_text("View PDF", exact=True).first.wait_for()
    owner.screenshot(path=out / "collect.png")
    with owner.expect_download() as download:
        owner.get_by_text("Download PDF", exact=True).first.click()
    data = download.value.path().read_bytes()
    assert data == base64.b64decode(info["pdf_base64"])
    cards = forms(data)
    print("Create, validate and download", len(cards), flush=True)
    mobile = browser.new_context(
        viewport={"width": 360, "height": 770}, is_mobile=True, has_touch=True
    )
    mobile.route(
        "**/*",
        lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort(),
    )
    phone = mobile.new_page()
    phone.on("pageerror", lambda e: errors.append(str(e)))
    phone.set_default_timeout(10000)
    get_urls = []
    phone.on(
        "request",
        lambda r: get_urls.append(r.url.split("#")[0]) if r.method == "GET" else None,
    )

    def send(n, image, title, name):
        url = cards[n][0]
        phone.goto(url)
        token = url.split("#")[1].split(".")[0]
        assert phone.locator("input[name=packet_token]").input_value() == token
        check_width(phone)
        phone.get_by_label("Survey photo").set_input_files(cards[image][1])
        phone.get_by_role("button", name="Send photo").click()
        phone.get_by_role("heading", name=title, exact=True).wait_for()
        check_width(phone)
        phone.screenshot(path=out / (name + ".png"))
        print(name, title, flush=True)

    send(0, 1, "Check your sheet", "mismatch")
    send(0, 0, "Response saved", "accepted")
    send(0, 0, "Page already received", "duplicate")
    send(1, 1, "Photo received", "pending")
    owner.goto(base + "/responses")
    owner.get_by_role("button", name="Review now").click()
    start = owner.get_by_role("button", name="Start review")
    if start.count():
        start.click()
    owner.get_by_label("suggestion", exact=True).fill("More examples")
    owner.screenshot(path=out / "review.png", full_page=True)
    owner.get_by_role("button", name="Accept and advance").click()
    owner.get_by_text("Review complete", exact=False).first.wait_for()
    phone.get_by_role("button", name="Check again").click()
    phone.get_by_role("heading", name="Response saved", exact=True).wait_for()
    phone.screenshot(path=out / "reviewed.png")
    assert all(
        url.split("#")[1].split(".")[0] not in u for url, _ in cards for u in get_urls
    )
    assert not errors, errors
    checks = ctx.request.get(base + "/checks").json()
    assert checks["callbacks"] == len(checks["answers"])
    assert any(
        a["suggestion"] == "More examples" and a["topics"] == ["Policy"]
        for a in checks["answers"]
    )
    print("Reviewed", checks, flush=True)
    revoke = ctx.request.delete(response.value.url + "/" + info["uuid"] + "/phone")
    assert revoke.ok
    assert phone.goto(cards[2][0]).status == 404
    phone.get_by_text("Keep your sheet", exact=False).wait_for()
    phone.screenshot(path=out / "closed.png")
    (out / "metrics.json").write_text(
        json.dumps(
            dict(
                results=len(checks["answers"]),
                callbacks=checks["callbacks"],
                pending_review_resolved=True,
                wrong_link="retake",
                duplicate=True,
                phone_disabled=True,
                errors=errors,
            ),
            indent=2,
        )
    )
    browser.close()
