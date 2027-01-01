# Messy Data Generator guide

The desktop app works with CSV files. The command line also handles JSON documents, EPSS scores and simulated API failures. You can run the examples offline.

Keep exports private if your source is sensitive. They can contain the original data. For training, split your records by customer or event before you generate copies.

## Try the desktop app

1. Sign in to GitHub and open the [desktop downloads](https://github.com/Longfordjames/Universal-messy-data-engine/actions/runs/53115806952#artifacts). Under **Artifacts**, choose the MessyData package for Windows x64, macOS (Apple silicon) or Linux x64.
2. [Extract and launch the app](https://github.com/Longfordjames/Universal-messy-data-engine/blob/app/desktop/docs/desktop.md). It opens in your browser with ten sample orders. Choose **Changed only** and click a changed cell in order `00103` to see the original.
3. For your own file, choose **Open CSV**, select the errors and click **Generate preview**. Use **Export CSV** for the table or the arrow beside it to select **JSONL** for training pairs.
4. Choose **Quit** and confirm to stop the local server. Closing the tab leaves it running.

The downloads expire on 1 April 2027. You can still [run the app from source](https://github.com/Longfordjames/Universal-messy-data-engine/tree/app/desktop). The [desktop test results](https://github.com/Longfordjames/Universal-messy-data-engine/actions/runs/53115806952) cover the same 60 tests on each platform.

[Compare the command line and desktop architecture](https://github.com/Longfordjames/Universal-messy-data-engine/blob/app/desktop/docs/architecture.md)

## Make your own CSV examples

[Download the ten orders and both exports (ZIP)](https://github.com/Longfordjames/Universal-messy-data-engine/raw/refs/heads/main/docs/media/orders.zip) or recreate them with the commands below.

Run all commands from the repository root on `main` with Python 3.10 or newer. The command-line tool uses only the standard library. Choose new output names for each run.

```bash
python -B -m messy_data --csv examples/orders.csv --seed 42 --fault-percent 50 --format jsonl --output orders.jsonl
python -B -m messy_data --csv examples/orders.csv --seed 42 --fault-percent 50 --format csv --output orders-dirty.csv
```

Five of the [ten orders](../examples/orders.csv) change. On order `00103`, the quantity (`8`) and ship date (`2026-06-12`) switch places.

- Feed `orders-dirty.csv` to your importer. Its data rows match the lines in `orders.jsonl` in order.
- For training, use `data.dirty` as input and `data.clean` as the target. Each JSONL line includes the original row number (`data.row`, starting at 1 after the header) and a `stage` label for the edit or `clean`. The source may already contain empty fields.

To use your own data, replace `examples/orders.csv` with a comma-separated UTF-8 file with a header. Add `--rounds 10` for ten consecutive seeds.

## Reproduce the USGS results

[Download the 1,792 training and test pairs (ZIP)](https://github.com/Longfordjames/Universal-messy-data-engine/raw/refs/heads/main/docs/media/usgs-pairs.zip) or run the [verifier](../examples/usgs/verify.py) offline. Choose a new folder for each run.

```bash
python -B examples/usgs/verify.py --save earthquake-pairs
```

The verifier checks the [CSV snapshot](../examples/usgs/observations.csv) against its checksum, then checks every original value and edit. Seeds 0 through 9 each change all 189 events once. Removing 98 repeats by comparing the original and modified field values leaves 1,792 distinct pairs.

| File | Original events | Labeled pairs |
| --- | ---: | ---: |
| `train.jsonl` | 151 | 1,431 |
| `test.jsonl` | 38 | 361 |

All versions of an event stay in the same file. The pairs include 656 swaps, 587 missing values and 549 whitespace changes (a leading space and a trailing tab).

### Where the records came from

On 1 January 2027 we saved the U.S. Geological Survey's [daily CSV](https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.csv) and its [metadata](../examples/usgs/observations.csv.json) at 08:41:47 UTC. At 09:04 UTC we extracted [one event](../examples/usgs/event.geojson) from the [GeoJSON feed](https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.geojson).

### Download fresh observations

Only the first command needs internet access. The feed changes throughout the day. Keep `observations.csv` and `observations.csv.json` together so you can replay the same snapshot.

```bash
python -B -m messy_data.fetch --output observations.csv
python -B -m messy_data --csv observations.csv --seed 42 --fault-percent 50 --faults missing,swapped --format jsonl --output observations.jsonl
```

## Test one earthquake in CSV and JSON

Nine stations helped locate [USGS event `uw714153971`](https://earthquake.usgs.gov/earthquakes/eventpage/uw714153971). Eight contributed to its magnitude estimate. Swap those counts in the CSV and both still pass an integer check.

To test a JSON reader, try the [same event in GeoJSON](../examples/usgs/event.geojson). The `--sbom` flag accepts a JSON object, including a CycloneDX document.

```bash
python -B -m messy_data --sbom examples/usgs/event.geojson --seed 42 --format jsonl --output event-cases.jsonl
```

You get three damaged copies (truncation, invalid UTF-8 and a duplicate key), then a byte-for-byte retry of the original. Each JSONL line carries a `stage` label and the bytes in `base64`.

The duplicate case adds `{"name":"a","nam\u0065":"b"}`. Both keys decode to `name`. Does your reader reject the duplicate or silently keep the last value?

## Replay an API failure

```bash
python -B -m messy_data --case feeds/nvd-pages --seed 1 --emit
```

In this offline simulation, the second page repeats a record from the first. The missing record arrives only after a restart. Check that your app ends up with five distinct records.

Run `python -B -m messy_data --list` for other built-in cases and `python -B -m messy_data --help` for options. For local EPSS scores, use `--epss` with a CSV, gzipped CSV or SQLite snapshot.
