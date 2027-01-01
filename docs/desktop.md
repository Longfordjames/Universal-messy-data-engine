# Run Messy Data on your computer

The desktop app runs in your browser. The package includes Python, the command-line tool and ten sample orders in `examples/orders.csv`.

## Download the build for your platform

Sign in to GitHub and open **Actions → Desktop** in this repository. Select a successful run for the version you want. Under **Artifacts**, choose the matching `MessyData-…` download. The `evidence-…` artifacts contain test records. If the build is unavailable, you can [run from source](../README.md).

| Platform | Actions artifact | Archive inside |
|---|---|---|
| Windows x64 | `MessyData-windows-x64` | `MessyData-windows-x64.zip` |
| macOS ARM64 (Apple silicon) | `MessyData-macos-arm64` | `MessyData-macos-arm64.zip` |
| Linux x64 | `MessyData-linux-x64` | `MessyData-linux-x64.tar.gz` |

Extract the Actions ZIP into a new folder because the archive inside may have the same name. If you already have the platform archive and its matching `.sha256` file, skip this step.

Only run builds from a source you trust. These builds have no publisher signature. The Mac app has an ad hoc signature and Apple hasn't notarized it. If your system blocks the app, follow your organization's security guidance.

## Verify and open the app

Open a terminal in the folder containing the archive and checksum. Compare the SHA-256 with the build summary. Stop if the checksums differ. If you have no default browser, verify and extract the archive, then use the [manual start](#start-without-a-default-browser).

### Windows x64

In PowerShell, compare the two hashes below, ignoring letter case. If they match, use **Extract All** on the platform ZIP, open the extracted folder and double-click `MessyData.exe`.

```powershell
(Get-FileHash -Algorithm SHA256 -LiteralPath .\MessyData-windows-x64.zip).Hash
Get-Content -LiteralPath .\MessyData-windows-x64.zip.sha256
```

### macOS ARM64

Verify and extract the archive. In Finder, open the resulting `MessyData-macos-arm64` folder and double-click `MessyData.app`.

```bash
shasum -a 256 -c MessyData-macos-arm64.zip.sha256 && ditto -x -k MessyData-macos-arm64.zip .
```

### Linux x64

The Linux x64 build requires glibc 2.35 or newer. Check your version with `getconf GNU_LIBC_VERSION`.

```bash
sha256sum -c MessyData-linux-x64.tar.gz.sha256 &&
  tar -xzf MessyData-linux-x64.tar.gz &&
  cd MessyData-linux-x64
```

Run `./MessyData` to open the app in your default browser.

## Start without a default browser

If the terminal already shows a local address, open it on this computer. You don't need a second launch. If the app is running but you can't see the address, stop it first with Ctrl+C in the foreground terminal, Task Manager on Windows or Activity Monitor on macOS.

From the extracted folder containing `examples`, run one command. Use a new filename in a writable folder if `messy-url.txt` already exists or you can't write there.

| Platform | Command |
|---|---|
| Windows PowerShell | `.\MessyData.exe --no-browser --port-file messy-url.txt` |
| macOS | `./MessyData.app/Contents/MacOS/MessyData --no-browser --port-file messy-url.txt` |
| Linux | `./MessyData --no-browser --port-file messy-url.txt` |

Open the file and paste the full `http://127.0.0.1:…/` address into a browser on the same computer. Choose **Quit** and confirm to stop the server.

## Check a run against the CLI

Five of the ten sample orders should have changes. For CLI exports and snapshots, choose a new filename in a writable local folder on a filesystem that supports hard links.

1. Set **Rows to change** to 80% and **Random seed** to 319. Leave only **Missing values** enabled.
2. Select **Generate preview**, then **Changed only**. You should see eight orders.
3. Select **Export CSV**. The download includes all ten orders, regardless of the preview filter.
4. Open a terminal in the extracted folder containing `examples`. Run the command for your platform. Use a fresh output name if `check.csv` already exists.

**Windows PowerShell**

```powershell
.\messy-data.exe --csv examples/orders.csv --seed 319 --fault-percent 80 --faults missing --format csv --output check.csv
```

**macOS and Linux**

```bash
./messy-data --csv examples/orders.csv --seed 319 --fault-percent 80 --faults missing --format csv --output check.csv
```

The summary should include `csv_rows=10`, `affected_rows=8` and `csv_missing=8`. The downloaded CSV and `check.csv` should match byte for byte. For a labeled copy that includes original values, use `--format jsonl --output check.jsonl`.

For your own tests, **Copy CLI** gives you the command for the current settings and export format. The desktop build uses its bundled CLI. The source version uses `python -m messy_data`. Check the input path before running the command. If you see `input.csv` as a placeholder, substitute the actual path in quotes.

## Offline work and shutdown

- You can preview and export local files offline. Only a USGS snapshot needs internet access. To save the original CSV from the terminal, run `./messy-data fetch --output observations.csv` or `.\messy-data.exe fetch --output observations.csv` in PowerShell.
- The app listens only on `127.0.0.1` and processes files in a local temporary directory. Keep exports private, especially JSONL files containing original rows.
- Save your work, choose **Quit** and confirm. If you closed the tab first, reopen the page from browser history and quit there. If you started the server in the foreground in a terminal, you can also press Ctrl+C.
- When running from source, use `python -B -m messy_data.app --no-browser --port 0` to print a local address you can open manually on the same computer.
