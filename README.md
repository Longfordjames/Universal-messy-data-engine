# Universal Messy Data Engine

Messy Data adds repeatable errors to a CSV so you can test an importer or score a cleaning routine. Try a few changes in your browser, then copy the command to run the same test again.

[Download and run the desktop app](docs/desktop.md) · [Sample purchase orders](examples/orders.csv) · [Architecture and verification](docs/architecture.md)

## Try the sample orders

The desktop package includes Python and the command-line tool (CLI). After extracting the package, open `MessyData.exe` on Windows x64 or `MessyData.app` on a Mac with Apple silicon. On Linux x64, run `./MessyData` in the extracted folder.

If you're running from source, use Python 3.10 or later and start the app from the repository root. The app and CLI use only the standard library.

```bash
python -B -m messy_data.app
```

The app opens ten sample orders for espresso equipment. The default settings (seed 42, 50% fault rate) change five rows. Two gain extra whitespace, two lose a value and one has two fields swapped.

Choose **Changed only** and look for order `00103`, the espresso tamper. Click either changed cell to compare the values.

| Field | Original | After the swap |
|---|---|---|
| Qty | `8` | `2026-06-12` |
| Ship date | `2026-06-12` | `8` |

To try your own data, click **Open CSV** or drop a UTF-8 CSV up to 10 MiB onto the page. Set the fault types, rate and seed, then click **Generate preview**. Search and filters apply to the first 100 results. Counts and exports cover the entire file.

Click **Export CSV** to download the table, or use the arrow beside it to select JSONL. When you're done, choose **Quit** and confirm. Closing the tab leaves the local server running.

## Reproduce the example from the CLI

Run these commands from the repository root. They set the seed and rate to match the app because the CLI defaults to seed `82371` and a rate of `5%`.

```bash
python -B -m messy_data --csv examples/orders.csv --seed 42 --fault-percent 50 --format csv --output orders-dirty.csv
python -B -m messy_data --csv examples/orders.csv --seed 42 --fault-percent 50 --format jsonl --output orders.jsonl --json
```

| File | What it contains | How to use it |
|---|---|---|
| `orders-dirty.csv` | The original columns, with edits applied to the selected rows | Feed all rows to the importer, including unchanged rows |
| `orders.jsonl` | One record per row with `case`, `seed`, `stage`, `data.row`, `data.clean` and `data.dirty` | Compare the cleaned output with `data.clean` and group failures by `stage` |

Both exports use the same row order. The first data record in the source has `data.row` equal to 1. The header and line breaks inside quoted fields don't count.

Use `--json` for a machine-readable summary. For local files, the CLI prints only a summary unless you specify `--output`. The default export format is JSONL. Choose a new filename in a writable directory that supports hard links. The CLI creates the final file only after every round succeeds.

## Choose the faults

Use a comma-separated list such as `--faults missing,swapped`. Omitting the flag selects all three types. Listing all three explicitly produces the same result in any order.

| Fault | Change | Eligible rows |
|---|---|---|
| `whitespace` | Add a leading space and a trailing tab to one field | At least one field has room for two more characters |
| `missing` | Clear one field | At least one nonempty value |
| `swapped` | Exchange two fields | At least two different values |

`--fault-percent` takes an integer from 0 to 100. The engine processes batches of 100 rows and rounds the target for the last batch to the nearest row, with ties rounded up. It applies one fault per selected row and shuffles only batches with changes.

If too few rows qualify, `affected_rows` counts actual changes and `csv_skipped` reports the shortfall. For instance, choosing only `swapped` for a one-column file leaves every row in place.

Use a comma-separated UTF-8 file with an optional BOM. Give every column a name. The engine ignores surrounding whitespace when checking for blank or duplicate names. Include at least one data record and keep the field count consistent. Values stay strings, preserving leading zeros and decimal places.

Python's `csv.field_size_limit()` sets the maximum length of each field, usually 131,072 characters. If adding whitespace would exceed the limit, the engine looks for another field in the same record. If none fits, only the other faults you selected can apply.

CSV errors count columns from 1 and data records from the first record after the header. A quoted field can span several lines and still belong to one record. The CLI prints the problem and a suggested fix on standard error. With `--json`, check `failures` in the summary for the error type. A failed run leaves no partial export.

## Get an optional USGS snapshot

Choose **USGS snapshot** to fetch the [official earthquake feed for the past 24 hours](https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.csv). Click **Save original** to download the unmodified CSV or **Source details** to see the URL, retrieval time and SHA-256.

Only the first command below needs internet access.

```bash
python -B -m messy_data.fetch --output observations.csv
python -B -m messy_data --csv observations.csv --seed 42 --fault-percent 50 --faults missing,swapped --format csv --output observations-dirty.csv
```

The downloader saves the original bytes in `observations.csv` and the source URL, UTC retrieval time and SHA-256 in `observations.csv.json`. Both paths must be new. The feed changes throughout the day, so reuse the saved file for replay. Keep the engine and Python versions, seed, rate and fault selection the same.

## Other inputs and Python use

```bash
python -B -m messy_data --list
python -B -m messy_data --case recovery/kev --seed 42 --emit
python -B -m messy_data --case inputs/epss --rounds 2 --json
python -B -m unittest discover -v
```

- `--emit` prints synthetic samples only. `--rounds N` uses consecutive seeds starting at `--seed`.
- `--epss FILE` reads a CSV or gzipped CSV with `cve,epss` columns, or a closed SQLite snapshot with `epss(id, probability)`. Use `--reference-epss OTHER` to check a trusted snapshot of the same release before generating any rows. Each page produces a `mixed` sample and a `retry`. Even a 0% rate permits changes to case, spacing and order in `mixed`.
- `--sbom FILE` accepts a trusted JSON object in UTF-8, or UTF-16 with a BOM. It produces three variants with truncation, invalid encoding and a duplicate key, followed by a byte-exact `retry`. JSONL stores binary data as `base64`.
- `--faults` and `--format csv` apply only to ordinary CSV input. Exit codes are `0` for success, `1` for generation or save failure and `2` for invalid options or paths.

To inspect individual records in Python, use the same case as the app. The iterator can return valid rows before it encounters a malformed record in a later batch.

```python
from collections import Counter
from pathlib import Path
from messy_data import cases, run_case

counts = Counter()
name = "inputs/csv"
operation = cases(
    csv_path=Path("examples/orders.csv"),
    counts=counts,
    fault_percent=50,
    faults=("whitespace", "missing", "swapped"),
)[name]

for stage, pair in run_case(name, operation, seed=42):
    print(pair["row"], stage)
print(counts)
```

## Data privacy

Your CSV stays on your computer. The app uses temporary files while processing each request. The optional USGS request sends no local data. **Adding faults does not anonymize records.** Remove sensitive data before use and store exports privately, especially JSONL files containing originals. Check untrusted CSV cells for formulas before opening them in a spreadsheet.
