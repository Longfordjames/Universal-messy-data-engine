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
                     Requires glibc 2.35 or newer.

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

Start without a default browser
-------------------------------
If the terminal shows a local address, open it on this computer. You don't
need a second launch. If the app is running without a visible address, stop
it first with Ctrl+C in the foreground terminal, Task Manager on Windows
or Activity Monitor on macOS.

Run one command from the extracted folder containing examples. Use a new
filename in a writable folder if messy-url.txt exists or you can't write there.

Windows PowerShell
.\MessyData.exe --no-browser --port-file messy-url.txt

macOS
./MessyData.app/Contents/MacOS/MessyData --no-browser --port-file messy-url.txt

Linux
./MessyData --no-browser --port-file messy-url.txt

Open the file and paste the full local address into a browser on the same
computer. Choose Quit and confirm to stop the server.

Use the command line
--------------------
To repeat a run, choose Copy CLI in the app and paste the command into a
terminal in the extracted folder. If you opened your own file, put a copy
in that folder or change the input path. For exports and snapshots, choose
a new filename in a writable local folder on a filesystem that supports
hard links.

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
