"""Exercise the frozen app with the runner's installed browser. Test dependency only."""

import json
import os
import shutil
import subprocess

from playwright.sync_api import expect, sync_playwright

from build import digest


def download(page, fmt, evidence, cli, example):
    if fmt == "jsonl":
        page.locator("#formats").click()
        page.locator('[data-format="jsonl"]').click()
    arguments = ["--csv", example.relative_to(cli.parent).as_posix(), "--seed", "319",
                 "--fault-percent", "80", "--faults", "missing", "--format", fmt,
                 "--output", f"messy.{fmt}"]
    launcher = r".\messy-data.exe" if os.name == "nt" else "./messy-data"
    command = " ".join([launcher, *arguments])
    page.locator("#copy").click()
    expect(page.locator("#toast")).to_contain_text("已复制 " + fmt.upper())
    if not page.evaluate("async expected => (await navigator.clipboard.readText()) === expected", command):
        raise RuntimeError("Copied command does not match the native CLI")
    print(f"Checked copied command: {command}", flush=True)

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
    page.goto(url)
    rows = page.locator("#rows tr")
    expect(rows).to_have_count(10)
    expect(rows.first).to_be_visible()
    expect(page.locator("#affected")).to_have_text("5")
    page.screenshot(path=evidence / "orders.png", full_page=True)
    print("Demo loaded in browser, 5 of 10 orders changed.", flush=True)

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
    page.screenshot(path=evidence / "missing.png", full_page=True)
    print("Changed seed to 319, 80% missing only. Filter shows 8 orders.", flush=True)
    page.locator("#all").click()
    expect(rows).to_have_count(10)
    for fmt in ("csv", "jsonl"):
        download(page, fmt, evidence, cli, example)

    page.locator("#percent").fill("0")
    with page.expect_file_chooser() as chooser:
        page.locator("#drop").click()
    data = "id,name\n" + "".join(f"{i:03},测试 {i}\n" for i in range(1, 102))
    chooser.value.set_files({"name": "upload.csv", "mimeType": "text/csv", "buffer": data.encode()})
    expect(page.locator("#filename")).to_have_text("upload.csv")
    expect(page.locator("#affected")).to_have_text("0")
    expect(page.locator("#total")).to_contain_text("101")
    expect(rows).to_have_count(100)
    expect(rows.first).to_contain_text("001")
    print("Uploaded 101 local UTF-8 rows. Preview limited to 100, 0 changed.", flush=True)

    page.locator("#quit").click()
    with page.expect_response(url + "api/quit") as response:
        page.locator("#confirm").click()
    if response.value.status != 200:
        raise RuntimeError(f"Quit returned HTTP {response.value.status}")
    expect(page.locator("#closed")).to_be_visible()
    page.screenshot(path=evidence / "closed.png", full_page=True)


def interact(url, evidence, cli, example):
    evidence.mkdir(parents=True, exist_ok=True)
    chromium = shutil.which("chromium") if not os.environ.get("GITHUB_ACTIONS") else None
    with sync_playwright() as driver:
        options = {"executable_path": chromium} if chromium else {"channel": "chrome"}
        browser = driver.chromium.launch(**options)
        print(f"Browser {browser.version}, headless, 1440 x 1000", flush=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000}, locale="zh-CN")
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
