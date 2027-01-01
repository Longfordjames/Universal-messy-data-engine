"""Test the packaged app in the browser installed on the runner."""

import csv
import json
import os
import re
import shutil
import subprocess

from playwright.sync_api import expect, sync_playwright

from build import digest

FIELDS = ["Order ID", "Item", "Qty", "Unit price", "Ship date"]
CJK = re.compile(r"[\u1100-\u11ff\u2e80-\u9fff\uac00-\ud7ff\uf900-\ufaff\uff01-\uff9f\U00020000-\U000323af]")


def check_english(page, view):
    # Include document title, tooltips, aria-labels, placeholders and hidden templates.
    if CJK.search(page.content()):
        raise RuntimeError(f"Found CJK text while checking {view}.")
    print(f"Checked {view} for CJK text.", flush=True)


def check_table(page, records, example):
    with example.open(encoding="utf-8-sig", newline="") as stream:
        original = list(csv.DictReader(stream))
    if len(original) != 10 or list(original[0]) != FIELDS:
        raise RuntimeError("Expected ten sample orders with the five English column names.")
    expect(page.locator("#columns th")).to_have_text(["Row", *FIELDS, "Change"])
    cells = page.locator("#rows tr .value").all_text_contents()
    if len(cells) != 50 or sorted(r["data"]["row"] for r in records) != list(range(1, 11)):
        raise RuntimeError("Expected all 50 order cells and source rows 1 through 10")
    for i, record in enumerate(records):
        data = record["data"]
        if data["clean"] != original[data["row"] - 1]:
            raise RuntimeError("Preview source row differs from packaged orders.csv")
        for j, field in enumerate(FIELDS):
            displayed = cells[i * len(FIELDS) + j].replace("\u2423", " ").replace("\u21e5", "\t")
            value = data["dirty"][field]
            if displayed != (value or "empty"):
                raise RuntimeError(f"The preview differs from the table in row {i + 1}, field {field}.")
    print("Checked all 10 orders and 5 fields against the preview and packaged example.", flush=True)


def copied_arguments(page, fmt, cli, example, seed, percent, faults):
    args = [
        "--csv", example.relative_to(cli.parent).as_posix(), "--seed", seed,
        "--fault-percent", percent, "--faults", faults, "--format", fmt,
        "--output", f"messy.{fmt}",
    ]
    launcher = r".\messy-data.exe" if os.name == "nt" else "./messy-data"
    command = " ".join([launcher, *args])
    page.locator("#copy").click()
    expect(page.locator("#toast")).to_contain_text(f"Copied {fmt.upper()} command")
    page.wait_for_function("async cmd => (await navigator.clipboard.readText()) === cmd", arg=command)
    print(f"Checked copied command: {command}", flush=True)
    return args


def download(page, fmt, evidence, cli, example):
    if fmt == "jsonl":
        page.locator("#formats").click()
        page.locator('[data-format="jsonl"]').click()
    arguments = copied_arguments(page, fmt, cli, example, "319", "80", "missing")

    with page.expect_download() as event:
        page.locator("#export").click()
    result = event.value
    actual = evidence / f"download.{fmt}"
    result.save_as(actual)
    expected = cli.parent / f"messy.{fmt}"
    # Replay only the known test arguments, never execute clipboard data.
    subprocess.run([cli, *arguments], cwd=cli.parent, timeout=60, check=True)
    if not result.suggested_filename.lower().endswith("." + fmt) or digest(actual) != digest(expected):
        raise RuntimeError(f"{fmt} download does not match the packaged CLI")
    if fmt == "jsonl":
        rows = [json.loads(line) for line in actual.read_bytes().splitlines()]
        if len(rows) != 10 or sum(r["stage"] == "missing" and r["seed"] == 319 for r in rows) != 8:
            raise RuntimeError("Downloaded JSONL has unexpected records")
    print(f"{result.suggested_filename} matches packaged CLI. SHA-256 {digest(actual)}", flush=True)


def exercise(page, url, evidence, cli, example):
    with page.expect_response(lambda r: r.url.startswith(url + "api/preview?")) as preview:
        page.goto(url)
    expect(page.locator("html")).to_have_attribute("lang", re.compile(r"^en(-US)?$", re.I))
    expect(page).to_have_title(re.compile(r"Messy Data", re.I))
    expect(page.locator("#help")).to_have_attribute("title", re.compile("Help"))
    rows = page.locator("#rows tr")
    expect(rows).to_have_count(10)
    expect(rows.first).to_be_visible()
    expect(page.locator("#affected")).to_have_text("5")
    check_table(page, preview.value.json()["rows"], example)
    check_english(page, "sample orders, title and tooltips")
    page.screenshot(path=evidence / "orders.png", full_page=True)
    print("The demo changed 5 of 10 orders.", flush=True)
    tamper = rows.filter(has_text="Espresso tamper")
    quantity = tamper.locator(".value-cell").nth(2)
    quantity.click()
    expect(page.locator("#detail pre")).to_have_text(['"8"', '"2026-06-12"'])
    check_english(page, "the quantity comparison for order 00103")
    page.screenshot(path=evidence / "order-00103.png", full_page=True)
    page.locator("#dismiss").click()
    # Send a full keystroke. A keydown alone misses Enter activating Close.
    expect(quantity).to_be_focused()
    page.keyboard.press("ArrowRight")
    expect(tamper.locator(".value-cell").nth(3)).to_be_focused()
    page.keyboard.press("ArrowLeft")
    expect(quantity).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator("#dialog")).to_be_visible()
    expect(page.locator("#detail pre")).to_have_text(['"8"', '"2026-06-12"'])
    page.keyboard.press("Escape")
    expect(page.locator("#dialog")).to_be_hidden()
    expect(quantity).to_be_focused()
    print("Checked arrow keys, Enter, Escape and focus return.", flush=True)
    copied_arguments(page, "csv", cli, example, "42", "50", "whitespace,missing,swapped")

    page.locator("#help").click()
    expect(page.locator("#dialog")).to_be_visible()
    expect(page.locator("#detail")).to_contain_text("CSV")
    check_english(page, "help")
    page.screenshot(path=evidence / "help.png", full_page=True)
    page.locator("#dismiss").click()

    page.locator("#percent").fill("101")
    expect(page.locator("#settingsError")).to_be_visible()
    expect(page.locator("#generate")).to_be_disabled()
    check_english(page, "invalid percentage")
    page.screenshot(path=evidence / "validation.png", full_page=True)

    page.locator("#percent").fill("80")
    page.locator("#seed").fill("319")
    for fault in ("whitespace", "swapped"):
        page.locator("label.fault." + fault).click()
    expect(page.locator("#export")).to_be_disabled()
    page.locator("#generate").click()
    expect(page.locator("#affected")).to_have_text("8")
    expect(page.locator('.metric-type[data-stage="missing"] strong')).to_have_text("8")
    page.locator("#changed").click()
    expect(rows).to_have_count(8)
    check_english(page, "changes and filters")
    page.screenshot(path=evidence / "missing.png", full_page=True)
    print("The filter shows 8 orders with missing values at 80% and seed 319.", flush=True)
    page.locator("#all").click()
    expect(rows).to_have_count(10)
    for fmt in ("csv", "jsonl"):
        download(page, fmt, evidence, cli, example)

    page.locator("#percent").fill("0")
    with page.expect_file_chooser() as chooser:
        page.locator("#drop").click()
    data = "id,name\n" + "".join(f"{i:03},Zo\u00eb {i}\n" for i in range(1, 102))
    chooser.value.set_files({"name": "upload.csv", "mimeType": "text/csv", "buffer": data.encode()})
    expect(page.locator("#filename")).to_have_text("upload.csv")
    expect(page.locator("#affected")).to_have_text("0")
    expect(page.locator("#total")).to_contain_text("101")
    expect(rows).to_have_count(100)
    expect(rows.first).to_contain_text("001")
    expect(rows.first).to_contain_text("Zo\u00eb")
    print("Uploaded 101 UTF-8 rows. The preview shows 100 rows and no changes.", flush=True)

    page.locator("#file").set_input_files(
        {"name": "invalid.csv", "mimeType": "text/csv", "buffer": b"id,name\n1\n"}
    )
    error = page.locator("#sourceError")
    expect(error).to_be_visible()
    expect(error).to_contain_text("Data record 1 has 1 field instead of 2.")
    expect(page.locator("#export")).to_be_disabled()
    expect(page.locator("#copy")).to_be_disabled()
    resume = page.get_by_role("button", name="Use previous file", exact=True)
    expect(resume).to_be_visible()
    check_english(page, "malformed CSV")
    resume.click()
    expect(error).to_be_hidden()
    expect(resume).to_be_hidden()
    expect(page.locator("#filename")).to_have_text("upload.csv")
    expect(page.locator("#total")).to_have_text("101")
    expect(page.locator("#affected")).to_have_text("0")
    expect(rows).to_have_count(100)
    expect(rows.first).to_contain_text("Zo\u00eb")
    expect(page.locator("#export")).to_be_enabled()
    expect(page.locator("#copy")).to_be_enabled()
    print("Rejected a short record and restored the previous 101-row file.", flush=True)
    page.locator("#quit").click()
    expect(page.locator("#confirm")).to_be_visible()
    check_english(page, "quit confirmation")
    with page.expect_response(url + "api/quit") as response:
        page.locator("#confirm").click()
    if response.value.status != 200:
        raise RuntimeError(f"Quit returned HTTP {response.value.status}")
    expect(page.locator("#closed")).to_be_visible()
    check_english(page, "shutdown")
    page.screenshot(path=evidence / "closed.png", full_page=True)


def interact(url, evidence, cli, example):
    evidence.mkdir(parents=True, exist_ok=True)
    chromium = shutil.which("chromium") if not os.environ.get("GITHUB_ACTIONS") else None
    with sync_playwright() as driver:
        options = {"executable_path": chromium} if chromium else {"channel": "chrome"}
        browser = driver.chromium.launch(**options)
        print(f"Browser {browser.version}, headless, 1440 x 1000", flush=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000}, locale="en-US")
        page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=url.rstrip("/"))
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            exercise(page, url, evidence, cli, example)
            if errors:
                raise RuntimeError(f"Uncaught JavaScript errors: {errors}")
        except Exception:
            page.screenshot(path=evidence / "browser-failure.png", full_page=True)
            raise
        finally:
            browser.close()
