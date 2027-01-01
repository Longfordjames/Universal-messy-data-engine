# Universal Messy Data Engine

![Messy Data. Catch the bugs clean CSVs hide. Add errors to a CSV and keep the original rows. An orange strip of punched tape slips out of line between two white strips.](docs/media/github-card.png)

Use Messy Data to test how your importer handles missing values, swapped fields and extra whitespace. The desktop app and CLI run offline. To repeat a test after a fix, use the same CSV, seed and settings.

[Desktop package and CLI](https://github.com/Longfordjames/Universal-messy-data-engine/blob/app/desktop/docs/desktop.md) · [Download the demo (MP4)](https://github.com/Longfordjames/Universal-messy-data-engine/raw/refs/heads/main/docs/media/messy-data.mp4) · [Sample files (ZIP, no install)](https://github.com/Longfordjames/Universal-messy-data-engine/raw/refs/heads/main/docs/media/orders.zip)

## Test your importer with ten sample orders

Unzip the sample files and run `orders-dirty.csv` through your importer. Five orders differ from `orders.csv`. Two have extra whitespace, two have a missing value and one has two fields swapped.

<div align="center">

[![Messy Data shows the quantity and ship date for order 00103 before and after the swap.](docs/media/orders.gif)](https://github.com/Longfordjames/Universal-messy-data-engine/raw/refs/heads/main/docs/media/messy-data.mp4)

</div>

For order `00103`, the original quantity was `8` and the ship date was `2026-06-12`. In the demo, Messy Data puts `2026-06-12` in `Qty` and `8` in `Ship date`. The matching record in `orders.jsonl` marks the change as `swapped`.

Each line in `orders.jsonl` corresponds to a data row in `orders-dirty.csv`, in the same order. Compare your repairs with `data.clean` and use `stage` to see which errors your code missed. The field `data.row` points back to the source record in `orders.csv`. To train a model, use `data.dirty` as input and `data.clean` as the target.

## Reproduce the swap

The [native builds and browser tests](https://github.com/Longfordjames/Universal-messy-data-engine/actions/runs/53112720647) passed on Windows x64, macOS (Apple silicon) and Linux x64. Sign in to GitHub to download your platform's package under **Artifacts**. If the downloads have expired, check [other native builds](https://github.com/Longfordjames/Universal-messy-data-engine/actions?query=branch%3Aapp%2Fdesktop).

To run from source, use Python 3.10 or newer and the [`app/desktop` branch](https://github.com/Longfordjames/Universal-messy-data-engine/tree/app/desktop).

```bash
git clone --branch app/desktop https://github.com/Longfordjames/Universal-messy-data-engine.git
cd Universal-messy-data-engine
python -B -m messy_data.app
```

The demo opens with seed `42` and **Rows to change** set to 50%. Choose **Quit** to stop the local server, then run the CLI in the same folder. Pick new output names if these files already exist.

```bash
python -B -m messy_data --csv examples/orders.csv --seed 42 --fault-percent 50 --format csv --output orders-dirty.csv
python -B -m messy_data --csv examples/orders.csv --seed 42 --fault-percent 50 --format jsonl --output orders.jsonl
```

The app processes UTF-8 CSV files up to 10 MiB on your computer. Keep sensitive exports private, especially JSONL, which includes the originals. The app goes online only when you choose **USGS snapshot** to fetch the [public earthquake feed](https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.csv).

The [original CLI](messy_data/__main__.py) remains on `main`. Run `python -B -m messy_data --list` there to see its built-in cases. [Compare the architecture before and after the desktop app](https://github.com/Longfordjames/Universal-messy-data-engine/blob/app/desktop/docs/architecture.md).

Have a real import failure to reproduce? [Open an issue](https://github.com/Longfordjames/Universal-messy-data-engine/issues/new) with the smallest redacted example that triggers it and the result you expected.
