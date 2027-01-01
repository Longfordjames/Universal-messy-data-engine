Messy Data
==========

Before you open the archive, compare its SHA-256 checksum with the .sha256
file from a source you trust. Extract the whole folder. Both the app and
the command-line tool include Python.

Open the app
------------
Windows x64          Double-click MessyData.exe.
Mac (Apple silicon)  Double-click MessyData.app.
Linux x64            Run ./MessyData in a terminal in the extracted folder.

Your browser opens a local page with ten sample orders. Try the demo or
choose Open CSV to load your own UTF-8 file with a header (up to 10 MiB).
Adjust the fault settings and choose Generate preview.

Export CSV saves the generated table. To keep the original values and fault
labels too, use the arrow beside Export CSV to select JSONL, then export.

The app processes your files on this computer. It contacts the USGS
earthquake feed only when you request a snapshot. Keep sensitive exports
private. Changing a few values doesn't anonymize the data.

To stop the local server, choose Quit, then Quit Messy Data. Closing the
tab leaves the server running. If you closed the tab by mistake, reopen
it from your browser history and quit the app there.

Use the command line
--------------------
To repeat a run, choose Copy CLI in the app and paste the command into a
terminal in the extracted folder. If you opened your own file, put a copy
in that folder or change the input path. Use a new output filename each time.

In Windows PowerShell, replace ./messy-data in these examples with .\messy-data.exe.

./messy-data --csv examples/orders.csv --seed 42 --fault-percent 50 --format csv --output dirty.csv
./messy-data fetch --output observations.csv
./messy-data --help

The fetch command saves the original USGS data in observations.csv. You'll
find its source URL, retrieval time and SHA-256 checksum in observations.csv.json.

Signing and licenses
--------------------
These builds have no publisher signature. The Mac app uses an ad hoc
signature. Apple hasn't notarized it. Your operating system may block the
app, so follow your organization's security guidance.

The licenses folder contains copyright notices and runtime licenses.
