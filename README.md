# Universal Messy Data Engine

![Messy Data. Catch the bugs clean CSVs hide. Add errors to a CSV and keep the original rows. An orange strip of punched tape slips out of line between two white strips.](docs/media/github-card.png)

Messy Data adds repeatable errors to a copy of your CSV. Use the changed rows to test an importer or pair them with the originals to train a data cleaner.

[Download the desktop app](https://github.com/Longfordjames/Universal-messy-data-engine/actions/runs/53115806952) · [Try the ten-order sample ZIP](https://github.com/Longfordjames/Universal-messy-data-engine/raw/refs/heads/main/docs/media/orders.zip)

## Make training pairs in three steps

### 1. Choose a CSV

Use [ten sample orders](examples/orders.csv) or a comma-separated UTF-8 file with a header. Split your data before generating training pairs. Keep records for the same customer or event together to avoid overlap between training and validation sets.

### 2. Generate the pairs

The engine and CLI run on Python 3.10 or newer with only the standard library. Run this command from the repository root on `main`.

```bash
python -B -m messy_data --csv examples/orders.csv --seed 42 --fault-percent 50 --format jsonl --output orders.jsonl
```

Five orders change. Two gain extra whitespace, two lose a value and one has two fields swapped. To repeat the run, keep the same input and settings and choose a new output filename.

### 3. Check a repair

Each line in `orders.jsonl` contains one pair. Give your cleaner `data.dirty` as input and compare its output with `data.clean`. The `stage` label tells you what changed. For order `00103`, it reads `swapped`.

| Field | Input | Target |
| --- | --- | --- |
| Qty | `2026-06-12` | `8` |
| Ship date | `8` | `2026-06-12` |

Keep the JSONL private if the source contains sensitive data. It includes all the original values.

To test an importer, export the same run as CSV. Its data rows match the JSONL lines in order. The field `data.row` points to the source record, counting from 1 after the header.

```bash
python -B -m messy_data --csv examples/orders.csv --seed 42 --fault-percent 50 --format csv --output orders-dirty.csv
```

## Run the desktop app

Sign in to GitHub and [open the desktop build](https://github.com/Longfordjames/Universal-messy-data-engine/actions/runs/53115806952). Under **Artifacts**, download the package for Windows x64, macOS (Apple silicon) or Linux x64.

Extract the package and [launch the app](https://github.com/Longfordjames/Universal-messy-data-engine/blob/app/desktop/docs/desktop.md). Choose **Open CSV**, select the errors and click **Generate preview**. To save training pairs, choose **JSONL** from the arrow beside **Export CSV**, then export. Choose **Quit** to stop the server.

[Desktop source and reference](https://github.com/Longfordjames/Universal-messy-data-engine/tree/app/desktop) · [Compare the original and desktop architectures](https://github.com/Longfordjames/Universal-messy-data-engine/blob/app/desktop/docs/architecture.md)

## Try real earthquake records

From the repository root, download the [USGS earthquake feed for the past 24 hours](https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.csv) and generate pairs offline.

```bash
python -B -m messy_data.fetch --output observations.csv
python -B -m messy_data --csv observations.csv --seed 42 --fault-percent 50 --faults missing,swapped --format jsonl --output observations.jsonl
```

Only the download needs internet access. Keep `observations.csv` for replay. Its source URL, UTC retrieval time and SHA-256 checksum are in `observations.csv.json`. A `clean` label means the engine left the record as supplied, including any empty fields.

Run `python -B -m messy_data --list` to see built-in cases or `python -B -m messy_data --help` for CLI options.
