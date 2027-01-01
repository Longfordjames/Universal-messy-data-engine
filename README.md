<picture>
  <source media="(max-width: 650px)" srcset="docs/media/github-card-mobile.png">
  <img src="docs/media/github-card.png" width="100%" alt="Messy Data Generator turns CSV and JSON into synthetic examples to train models and test software. A CSV of 189 USGS events yielded 1,792 distinct training pairs.">
</picture>

**[Download 1,792 training pairs](https://github.com/Longfordjames/Universal-messy-data-engine/raw/refs/heads/main/docs/media/usgs-pairs.zip)** · [Desktop builds (GitHub sign-in required)](https://github.com/Longfordjames/Universal-messy-data-engine/actions/runs/53115806952)

**Messy Data Generator** creates labeled variations of your own industry data. Train a model to repair purchase orders or test how your importer handles missing readings.

The desktop app works with CSV files. The CLI also handles JSON documents (including CycloneDX) and EPSS scores from CSV or SQLite snapshots. It can replay simulated API failures and retries offline.

## One earthquake, two ways to test your software

**CSV.** Nine stations helped locate [USGS event `uw714153971`](https://earthquake.usgs.gov/earthquakes/eventpage/uw714153971). Eight contributed to its magnitude estimate. Swap those counts and both values still pass an integer check.

**GeoJSON.** In a copy of the [same event](examples/usgs/event.geojson), the generator adds `{"name":"a","nam\u0065":"b"}`. Both keys decode to `name`. Does your parser reject the duplicate or silently keep the last value?

Run this example from the repository root with Python 3.10 or newer. The `--sbom` flag accepts a JSON object.

```bash
python -B -m messy_data --sbom examples/usgs/event.geojson --seed 42 --format jsonl --output event-cases.jsonl
```

The command produces three damaged copies (truncation, invalid UTF-8 and a duplicate key), then a byte-for-byte retry. Each JSONL record carries a `stage` label and the bytes in `base64`.

## When an API repeats a record

In this simulation, the second page repeats a record from the first and returns the missing one only after a restart.

```bash
python -B -m messy_data --case feeds/nvd-pages --seed 1 --emit
```

## What’s in the training download?

We changed each of [189 USGS records](examples/usgs/observations.csv) once per seed, using seeds 0 through 9. Removing 98 repeated pairs left **1,792 distinct pairs** with 656 swaps, 587 missing values and 549 whitespace changes.

| File | Original events | Labeled pairs |
| --- | ---: | ---: |
| `train.jsonl` | 151 | 1,431 |
| `test.jsonl` | 38 | 361 |

All versions of an earthquake stay in one split. For these CSV pairs, use `data.dirty` as input and `data.clean` as the target. The `stage` label describes the synthetic edit. The original may already contain empty fields.

<details>
<summary>Verify the count and reproduce the training files offline</summary>

Run the [verifier](examples/usgs/verify.py) from the repository root. It checks the snapshot checksum, every original value and each change. It counts pairs by their original and modified field values. Use a new folder for each run.

```bash
python -B examples/usgs/verify.py --save earthquake-pairs
```

The U.S. Geological Survey supplied the [daily CSV](https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.csv) and [GeoJSON feed](https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.geojson). We saved the [CSV snapshot](examples/usgs/observations.csv) with its [metadata](examples/usgs/observations.csv.json) at 08:41:47 UTC on January 1, 2027 and extracted the single GeoJSON Feature at 09:04 UTC that day.

</details>

<details>
<summary>Make your own training pairs and a CSV for your importer</summary>

The CLI on `main` uses the Python standard library. Try [ten sample orders](examples/orders.csv) or your own comma-separated UTF-8 file with a header. Split your records by customer or event before generating variants. Keep exports private if the source is sensitive.

```bash
python -B -m messy_data --csv examples/orders.csv --seed 42 --fault-percent 50 --format jsonl --output orders.jsonl
python -B -m messy_data --csv examples/orders.csv --seed 42 --fault-percent 50 --format csv --output orders-dirty.csv
```

Five of ten orders change. Order `00103` gets a ship date in the quantity field. The data rows in `orders-dirty.csv` match the lines in `orders.jsonl` in order. Use `data.row` to find the source record, counting from 1 after the header.

[Download the ten-order sample ZIP](https://github.com/Longfordjames/Universal-messy-data-engine/raw/refs/heads/main/docs/media/orders.zip) to try the files directly. Use fresh output names for each run and `--rounds 10` for ten consecutive seeds.

</details>

<details>
<summary>Download fresh USGS observations or explore other cases</summary>

Only the download needs internet access. Save the CSV and its `.json` metadata for replay. The live feed changes throughout the day.

```bash
python -B -m messy_data.fetch --output observations.csv
python -B -m messy_data --csv observations.csv --seed 42 --fault-percent 50 --faults missing,swapped --format jsonl --output observations.jsonl
```

Use `--epss` with a local EPSS CSV, gzipped CSV or SQLite snapshot. Run `python -B -m messy_data --list` for the built-in cases and `python -B -m messy_data --help` for options.

</details>

<details>
<summary>Run the desktop app on Windows, macOS or Linux</summary>

The [desktop builds](https://github.com/Longfordjames/Universal-messy-data-engine/actions/runs/53115806952) require GitHub sign-in and expire on 1 April 2027. You can still [run the desktop app from source](https://github.com/Longfordjames/Universal-messy-data-engine/tree/app/desktop) after that date.

Under **Artifacts**, choose Windows x64, macOS (Apple silicon) or Linux x64. Extract the package and [launch the app](https://github.com/Longfordjames/Universal-messy-data-engine/blob/app/desktop/docs/desktop.md).

Choose **Open CSV**, select the errors and click **Generate preview**. Choose **JSONL** from the arrow beside **Export CSV** to save training pairs. Choose **Quit** to stop the server.

[Compare the CLI and desktop architecture](https://github.com/Longfordjames/Universal-messy-data-engine/blob/app/desktop/docs/architecture.md)

</details>
