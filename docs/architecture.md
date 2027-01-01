# How the app and CLI share one engine

The browser and CLI run the same code to select rows, apply faults and write files. You can inspect an edit in the app, copy the command and reproduce it offline.

![Original main at 06003db supported synthetic cases, EPSS and SBOM. On app/desktop, the local web app and CLI also accept CSV files or USGS snapshots. Both export dirty CSV for importer tests and labeled JSONL for scoring.](architecture.svg)

## What changed

On the original `main` at `06003db`, the engine could read EPSS scores and SBOM documents. The CLI reported counts for local files and could print synthetic samples with `--emit`. To get individual samples from a local file, you had to call Python.

An interim update added ordinary CSV input and labeled JSONL export. The independent downloader was still a proposal at that point.

On `app/desktop`, the original cases remain available through the CLI and Python. For CSV files, you can now choose fault types in either the CLI or the local web app. Both export a table for testing importers or labeled records for scoring a cleaning routine. You can also request a USGS snapshot from either interface.

## Follow a CSV through the engine

1. The [local app](../messy_data/app.py) saves the bytes it receives from the browser in a private temporary directory. The [CLI](../messy_data/__main__.py) reads the file at the path you supply.
2. Both select `inputs/csv` with [`cases()` and `run_case()`](../messy_data/__init__.py). The case name and seed determine the random sequence. The engine puts the fault names in a fixed order, so listing all three in any order gives the default result.
3. [`mix_csv()`](../messy_data/inputs.py) processes 100 records at a time. It keeps the original values and row numbers, samples eligible rows and reports any shortfall. Batches with no changes stay in source order.
4. The app uses `csv_record()` to preview up to 100 records. It reads the rest to validate the file and count every change. Both interfaces call `write_csv_export()` to write all rows.

For a [byte-for-byte comparison](desktop.md), run one CLI round with the same file, seed, rate, fault types and export format. Keep the engine and Python versions the same too.

## Local processing and network access

The browser sends files up to 10 MiB to a server listening only on `127.0.0.1`. The server checks the Host and browser origin headers, requires a custom header on POST requests and disallows cross-origin requests. It validates the whole file before returning an export and removes temporary files when the request finishes or fails. Quitting the app stops the server.

The CLI writes a temporary file in the destination directory. Once every round succeeds, it creates a hard link at the requested path. This protects existing files even if another process creates one during the run. Python iterators can yield earlier batches before a later input error. When you supply an EPSS reference, the engine compares the entire snapshot before returning the first page.

The app's USGS button and `messy_data.fetch` both call [`fetch_usgs()`](../messy_data/fetch.py). It requests the [official 24-hour earthquake feed](https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.csv) over HTTPS without sending local data. It verifies TLS, rejects redirects, sets timeouts and limits downloads to 10 MiB. It checks UTF-8 decoding, required columns, row widths, event IDs, timestamps and numeric fields.

The app lets you save the original CSV and view its source. The CLI also writes a `.json` file alongside the CSV with the source URL, UTC retrieval time and SHA-256. Use the saved CSV for replay because the feed changes throughout the day.

## Verification

Native CLI tests passed on GitHub Actions runners for Windows x64, macOS ARM64 and Linux x64 before and after the CLI update. The tests cover seeded replay, Unicode paths, line endings, fault selection, failed exports and download validation.

Check the [Desktop workflow](../.github/workflows/desktop.yml) and the matching `evidence-…` artifact for the build and platform you plan to use.

| Record | What it verifies |
|---|---|
| `smoke.log` | [Archive checks](../packaging/smoke.py) run the extracted binaries, compare exports, check the bundled example and stop the server. |
| `browser.log` | [Browser tests](../packaging/browser_test.py) change settings in the packaged app and compare both downloads with the bundled CLI. |
| `usgs.log` | The live check downloads the feed and verifies the source, timestamp and digest. This step can fail even when the overall build passes. |

A separate Linux check verified a live USGS snapshot's digest and reproduced the same export offline.

## Using the samples for evaluation

`clean` holds the value from the input file, including any errors already present. For training, split by source file or business entity before adding faults. That keeps variants of the same record out of the validation set if the original is in the training set.

Check what each synthetic stage represents before using it as a label. In `recovery/epss`, a [retry](../messy_data/feeds.py) can contain an updated score. The control arrays in `standards/draft7` and `standards/draft2020-12` can already contain duplicates. Some [CycloneDX samples](../messy_data/inventories.py) have a different byte order mark from the retry.
