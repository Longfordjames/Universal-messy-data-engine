"use strict";

const $ = id => document.getElementById(id);
const stages = {whitespace: "Whitespace", missing: "Missing", swapped: "Swapped", clean: "Unchanged"};
const stageButtons = document.querySelectorAll("[data-stage]");
const formatButtons = document.querySelectorAll("[data-format]");
const smallScreen = matchMedia("(max-width: 950px)");
const maxInput = 10 * 1024 * 1024;
const columnsPerPage = 36;
const numeric = new Intl.NumberFormat("en-US");
let preview = null;
let source = null;
let snapshot = null;
let remote = null;
let busy = "";
let filter = "all";
let format = "csv";
let columnOffset = 0;
let noticeTimer;

// Never interpret source filenames, columns, cells or server messages as HTML.
function node(tag, text, className) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  return el;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  svg.classList.add("icon");
  svg.setAttribute("aria-hidden", "true");
  use.setAttribute("href", "/icons.svg#" + name);
  svg.append(use);
  return svg;
}

function message(id, text) {
  $(id).textContent = text;
  $(id).hidden = !text;
}

function notify(text) {
  clearTimeout(noticeTimer);
  message("toast", text);
  noticeTimer = setTimeout(() => message("toast", ""), 3500);
}

function dialog(title, ...contents) {
  $("dialogTitle").textContent = title;
  $("detail").replaceChildren(...contents);
  document.querySelector(".dialog-actions").hidden = true;
  $("dialog").showModal();
}

function options() {
  const raw = $("seed").value;
  const seed = Number(raw);
  const percent = $("percent").valueAsNumber;
  const faults = [...document.querySelectorAll("[name=fault]:checked")].map(el => el.value);
  let error = "";
  if (!Number.isInteger(percent) || percent < 0 || percent > 100) {
    error = "Enter a whole number from 0 to 100.";
  } else if (!faults.length) {
    error = "Select at least one fault type.";
  } else if (!/^-?\d+$/.test(raw) || !Number.isSafeInteger(seed)) {
    error = "Use an integer from -9007199254740991 to 9007199254740991 for the seed.";
  }
  message("settingsError", error);
  return error ? null : new URLSearchParams({seed, percent, faults: faults.join(",")});
}

function controls() {
  if ($("workspace").hidden) return;
  const params = options();
  const stale = preview && (!params || params.toString() !== preview.query);
  const disabled = !!busy || !!remote;
  const paused = !$("previousSource").hidden;
  $("resume").disabled = disabled;
  $("stale").hidden = paused || !stale;
  $("copy").disabled = $("export").disabled = $("formats").disabled = disabled || paused || !preview || !!stale;
  $("generate").disabled = disabled || paused || !params || !source;
  $("generate").querySelector("span").textContent = busy === "preview" ? "Generating…" : "Generate preview";
  $("export").querySelector("span").textContent = busy === "export" ? "Exporting…" : "Export " + format.toUpperCase();
  $("example").disabled = $("drop").disabled = !!busy || !params;
  $("usgs").disabled = disabled || !params;
  $("usgs").querySelector("span").textContent = remote ? "Fetching…" : "USGS snapshot";
  $("example").setAttribute("aria-pressed", source?.kind === "example");
  $("usgs").setAttribute("aria-pressed", source?.kind === "usgs");
  $("reset").disabled = !!busy;
  $("settingsForm").inert = !!busy;
  document.querySelector(".track").style.setProperty("--rate", $("slider").value + "%");
  $("collapse").querySelector("span").textContent = $("settingsForm").hidden
    ? (params ? params.get("percent") + "% · Seed " + params.get("seed") : "Check settings")
    : "Collapse";
}

function expand(open) {
  if ($("workspace").hidden) return;
  $("settingsForm").hidden = !open;
  $("reset").hidden = !open;
  $("collapse").setAttribute("aria-expanded", String(open));
  controls();
}

async function request(path, body) {
  const headers = {"X-Messy-Data": "1"};
  if (body) headers["Content-Type"] = "application/octet-stream";
  let response;
  try {
    response = await fetch(path, {
      method: path === "/example.csv" ? "GET" : "POST",
      headers, body, mode: "same-origin", redirect: "error",
      signal: path === "/api/usgs" ? remote.signal : undefined,
    });
  } catch (err) {
    if (err.name === "AbortError") throw err;
    throw new Error("Cannot reach the local server. Check that Messy Data is running.");
  }
  if (!response.ok) {
    const info = await response.json().catch(() => ({}));
    throw new Error(info.error || "The request failed. Try again.");
  }
  return response;
}

function save(blob, filename) {
  const link = node("a");
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}

function stopRemote() {
  remote?.abort();
  remote = null;
}

async function generate(candidate) {
  if (busy || $("workspace").hidden) return;
  const params = options();
  if (!params) return expand(true);
  stopRemote();
  busy = "preview";
  message("sourceError", "");
  controls();
  try {
    if (candidate.kind === "example" && !candidate.blob) {
      candidate.blob = await (await request("/example.csv")).blob();
    }
    if (candidate.blob.size > maxInput) throw new Error("Open a CSV no larger than 10 MiB.");
    const query = params.toString();
    const response = await request("/api/preview?" + query, candidate.blob);
    const result = await response.json();
    if ($("workspace").hidden) return;
    // Commit only after validation, keeping the last usable dataset on failure.
    source = candidate;
    preview = {...result, query};
    $("previousSource").hidden = true;
    $("demo").hidden = source.kind !== "example";
    $("filename").textContent = visible(source.name);
    $("filename").title = visible(source.name);
    $("data").hidden = false;
    $("initial").hidden = true;
    summary();
    clearFilters();
    if (smallScreen.matches) expand(false);
    if (candidate.replay) notify("Preview updated.");
  } catch (err) {
    if (candidate.kind === "file" && !candidate.replay) rejectUpload(err.message);
    else message("sourceError", err.message);
    if (!preview) message("initial", "Open a CSV to start a preview.");
  } finally {
    busy = "";
    controls();
  }
}

async function fetchSnapshot() {
  if (busy || remote) return;
  const controller = new AbortController();
  remote = controller;
  message("sourceError", "");
  controls();
  try {
    const response = await request("/api/usgs");
    const blob = await response.blob();
    if (controller.signal.aborted) return;
    snapshot = {
      kind: "usgs", name: "observations.csv", blob,
      url: response.headers.get("X-Source-URL"),
      hash: response.headers.get("X-SHA256"),
      time: response.headers.get("X-Fetched-At"),
    };
    $("snapshot").hidden = false;
    remote = null;
    await generate(snapshot);
  } catch (err) {
    if (!controller.signal.aborted) message("sourceError", err.message);
  } finally {
    if (remote === controller) remote = null;
    controls();
  }
}

function rejectUpload(text) {
  stopRemote();
  message("toast", "");
  message("sourceError", text);
  // Never let a failed replacement silently export the previous dataset.
  $("previousSource").hidden = !preview;
  controls();
  $("sourceError").scrollIntoView({block: "nearest"});
}

$("resume").onclick = () => {
  $("previousSource").hidden = true;
  message("sourceError", "");
  controls();
  $("grid").focus();
};

function loadFiles(files) {
  if ($("workspace").hidden || busy || !files.length) return;
  if (files.length !== 1 || !/\.csv$/i.test(files[0].name)) {
    return rejectUpload("Choose one .csv file at a time.");
  }
  if (!options()) {
    expand(true);
    return rejectUpload("Check the fault settings, then open the CSV again.");
  }
  generate({kind: "file", name: files[0].name, blob: files[0]});
}

function quantity(count, unit) {
  return numeric.format(count) + " " + unit + (count === 1 ? "" : "s");
}

function summary() {
  const counts = preview.counts;
  $("affected").textContent = numeric.format(counts.affected_rows);
  $("total").textContent = numeric.format(counts.csv_rows);
  $("unit").textContent = counts.csv_rows === 1 ? "row" : "rows";
  // For small files each mark corresponds to one row in the output.
  $("map").replaceChildren();
  if (counts.csv_rows <= 18) {
    for (const row of preview.rows) $("map").append(node("i", undefined, row.stage !== "clean" ? "marked" : ""));
  }
  for (const button of stageButtons) {
    const stage = button.dataset.stage;
    button.querySelector("strong").textContent = numeric.format(counts["csv_" + stage] || 0);
    button.title = {
      clean: "Show unchanged rows", missing: "Show rows with missing values",
      swapped: "Show rows with swapped values", whitespace: "Show rows with added whitespace",
    }[stage];
  }
  let reason = "A swap needs two different values in the same row.";
  if (preview.query.includes("whitespace")) {
    reason = "Adding a space and a tab would exceed the CSV field limit.";
  } else if (preview.query.includes("missing")) {
    reason = "There were no values to clear.";
  }
  message("skipped", counts.csv_skipped
    ? "Skipped " + quantity(counts.csv_skipped, "row") + ". " + reason
    : "");
}

function visible(raw, spaces = false) {
  const text = raw.replaceAll("\r", "␍").replaceAll("\n", "↵").replaceAll("\t", "⇥");
  return spaces ? text.replaceAll(" ", "␣") : text;
}

function showCell(record, key) {
  const {clean, dirty, row} = record.data;
  dialog("Source row " + row + " · " + visible(key),
    node("h3", "Original"), node("pre", JSON.stringify(clean[key])),
    node("h3", "Generated · " + stages[record.stage]), node("pre", JSON.stringify(dirty[key])),
    node("p", "Both values use JSON notation so you can see tabs and line breaks."));
}

function showChanges(record) {
  const {clean, dirty, row} = record.data;
  const content = [];
  for (const key of preview.headers) {
    if (clean[key] === dirty[key]) continue;
    content.push(node("h3", visible(key)), node("pre",
      "− " + JSON.stringify(clean[key]) + "\n+ " + JSON.stringify(dirty[key])));
  }
  dialog("Source row " + row + " · " + stages[record.stage], ...content);
}

function cell(record, key) {
  const before = record.data.clean[key];
  const after = record.data.dirty[key];
  const changed = before !== after;
  const markSpaces = changed && record.stage === "whitespace";
  const td = node("td", undefined, "value-cell");
  const line = (raw, kind) => {
    const span = node("span", raw === "" ? "empty" : visible(raw, markSpaces), kind);
    if (raw === "") span.classList.add("blank");
    return span;
  };
  if (changed) {
    td.classList.add("edited");
    if ($("originals").checked) td.append(line(before, "before"));
    td.setAttribute("aria-label", "Original " + (before || "empty") + ", generated " + (after || "empty"));
  }
  td.append(line(after, "value"));
  td.title = "Compare original and generated values";
  td.tabIndex = -1;
  td.onclick = () => {
    focusCell(td);
    showCell(record, key);
  };
  return td;
}

function matches(record, term) {
  if (filter === "changed" && record.stage === "clean") return false;
  if (filter !== "changed" && filter !== "all" && record.stage !== filter) return false;
  if (!term || String(record.data.row) === term) return true;
  return preview.headers.some(key => record.data.clean[key].toLowerCase().includes(term)
    || record.data.dirty[key].toLowerCase().includes(term));
}

function render() {
  if (!preview) return;
  const keys = preview.headers.slice(columnOffset, columnOffset + columnsPerPage);
  const heading = node("tr");
  for (const name of ["Row", ...keys, "Change"]) {
    const th = node("th");
    th.scope = "col";
    th.title = visible(name);
    th.append(node("span", th.title));
    if (!heading.children.length) th.title = "Source row, excluding the header";
    heading.append(th);
  }
  $("columns").replaceChildren(heading);
  const term = $("search").value.toLowerCase();
  const records = preview.rows.filter(r => matches(r, term));
  const fragment = document.createDocumentFragment();
  for (const record of records) {
    const tr = node("tr");
    tr.append(node("td", record.data.row));
    for (const key of keys) tr.append(cell(record, key));
    const td = node("td");
    if (record.stage === "clean") {
      td.append(node("span", "—", "unchanged"));
      td.setAttribute("aria-label", "Unchanged");
    } else {
      tr.className = "changed";
      const change = node("button", undefined, "change");
      change.title = "Inspect changes in source row " + record.data.row;
      change.setAttribute("aria-label", stages[record.stage] + ", " + change.title);
      change.append(icon(record.stage), node("span", stages[record.stage]));
      change.onclick = () => showChanges(record);
      td.append(change);
    }
    tr.append(td);
    fragment.append(tr);
  }
  $("rows").replaceChildren(fragment);
  $("noMatch").hidden = !!records.length;
  sizeGrid();
  $("all").setAttribute("aria-pressed", filter === "all");
  $("changed").setAttribute("aria-pressed", filter === "changed");
  for (const button of stageButtons) button.setAttribute("aria-pressed", filter === button.dataset.stage);
  $("filter").hidden = !stages[filter];
  $("filter").querySelector("span").textContent = stages[filter] || "";
  const limited = preview.counts.csv_rows > preview.rows.length;
  $("shown").textContent = (limited ? records.length + " of first 100 rows" : quantity(records.length, "row"))
    + " · " + quantity(preview.headers.length, "column") + (limited ? " · Export includes all rows" : "");
  $("beforeLegend").hidden = !$("originals").checked;
  document.querySelector(".page-columns").hidden = preview.headers.length <= columnsPerPage;
  $("previous").disabled = !columnOffset;
  $("next").disabled = columnOffset + keys.length >= preview.headers.length;
  $("columnRange").textContent = (columnOffset + 1) + "–" + (columnOffset + keys.length) + " / " + preview.headers.length + " columns";
}

function setFilter(value) {
  filter = value;
  render();
  document.querySelector(".table-wrap").scrollTop = 0;
}

function clearFilters() {
  $("search").value = "";
  columnOffset = 0;
  setFilter("all");
  document.querySelector(".table-wrap").scrollLeft = 0;
}

function menu(show) {
  $("formatMenu").hidden = !show;
  $("formats").setAttribute("aria-expanded", show);
  for (const button of formatButtons) button.setAttribute("aria-pressed", button.dataset.format === format);
}

function targetName() {
  const output = "messy." + format;
  return source.name.toLowerCase() === output ? "messy-output." + format : output;
}

async function exportFile() {
  if ($("export").disabled) return;
  busy = "export";
  controls();
  try {
    const response = await request("/api/export?" + preview.query + "&format=" + format, source.blob);
    save(await response.blob(), targetName());
    notify("Exported " + quantity(preview.counts.csv_rows, "row") + " as " + format.toUpperCase() + ".");
  } catch (err) {
    dialog("Export failed", node("p", err.message));
  } finally {
    busy = "";
    controls();
  }
}

async function copyCLI() {
  const params = new URLSearchParams(preview.query);
  // Only portable, unquoted basename characters. No shell expansion or option prefixes.
  const safe = /^[a-zA-Z0-9_][a-zA-Z0-9._-]*\.csv$/i.test(source.name)
    && !/^(con|prn|aux|nul|com\d|lpt\d)\./i.test(source.name);
  const input = source.kind === "example" ? "examples/orders.csv" : safe ? source.name : "input.csv";
  const launcher = preview.launcher === "windows" ? ".\\messy-data.exe"
    : preview.launcher === "posix" ? "./messy-data" : "python -m messy_data";
  const command = [
    launcher, "--csv", input, "--seed", params.get("seed"),
    "--fault-percent", params.get("percent"), "--faults", params.get("faults"),
    "--format", format, "--output", targetName(),
  ].join(" ");
  const folder = preview.launcher === "python" ? "project root" : "folder containing the executable";
  const shell = preview.launcher === "windows" ? "PowerShell" : "a terminal";
  let hint = "Open " + shell + " in the " + folder + ".";
  if (source.kind !== "example") {
    const action = source.kind === "usgs" ? "Save observations.csv" : safe ? "Copy your CSV" : "Save a copy as input.csv";
    hint += " " + action + " there or edit the input path.";
  }
  try {
    await navigator.clipboard.writeText(command);
    notify("Copied " + format.toUpperCase() + " command. " + hint);
  } catch {
    dialog("Copy this command", node("pre", command), node("p", hint));
    const selection = window.getSelection();
    selection.selectAllChildren($("detail").querySelector("pre"));
  }
}

$("file").onchange = event => {
  loadFiles(event.target.files);
  event.target.value = "";
};
$("drop").onclick = () => $("file").click();
document.addEventListener("dragover", event => {
  event.preventDefault();
  if (event.dataTransfer.types.includes("Files")) document.body.classList.add("drag");
});
document.addEventListener("dragleave", event => {
  if (!event.relatedTarget) document.body.classList.remove("drag");
});
document.addEventListener("drop", event => {
  event.preventDefault();
  document.body.classList.remove("drag");
  if (!$("dialog").open) loadFiles(event.dataTransfer.files);
});
$("example").onclick = () => generate({kind: "example", name: "orders.csv"});
$("usgs").onclick = fetchSnapshot;
$("save").onclick = () => save(snapshot.blob, snapshot.name);
$("metadata").onclick = () => dialog("USGS earthquake snapshot",
  node("h3", "Source"), node("p", snapshot.url), node("h3", "Fetched at (UTC)"),
  node("p", snapshot.time), node("h3", "SHA-256"), node("pre", snapshot.hash));

$("settingsForm").oninput = event => {
  if (event.target === $("slider")) $("percent").value = event.target.value;
  if (event.target === $("percent") && event.target.validity.valid) $("slider").value = event.target.value;
  controls();
};
$("settingsForm").onsubmit = event => {
  event.preventDefault();
  if (source && !$("generate").disabled) generate({...source, replay: true});
};
$("random").onclick = () => {
  $("seed").value = Math.floor(Math.random() * 1000000);
  controls();
};
$("reset").onclick = () => {
  $("settingsForm").reset();
  controls();
};
$("collapse").onclick = () => expand($("settingsForm").hidden);
smallScreen.addEventListener("change", () => expand(!smallScreen.matches));
$("all").onclick = $("filter").onclick = () => setFilter("all");
$("changed").onclick = () => setFilter("changed");
for (const button of stageButtons) {
  button.onclick = () => setFilter(filter === button.dataset.stage ? "all" : button.dataset.stage);
}
$("clear").onclick = clearFilters;
$("search").oninput = () => setFilter(filter);
$("originals").onchange = render;
for (const [id, delta] of [["previous", -1], ["next", 1]]) {
  $(id).onclick = () => {
    columnOffset += columnsPerPage * delta;
    render();
    document.querySelector(".table-wrap").scrollLeft = 0;
  };
}

$("export").onclick = exportFile;
$("formats").onclick = () => menu($("formatMenu").hidden);
for (const button of formatButtons) {
  button.onclick = () => {
    format = button.dataset.format;
    menu(false);
    controls();
    $("export").focus();
  };
}
document.addEventListener("click", event => {
  if (!event.target.closest(".export")) menu(false);
});
document.addEventListener("keydown", event => {
  if ($("workspace").hidden || $("dialog").open) return;
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
    event.preventDefault();
    $("generate").click();
  }
  if (event.key === "/" && event.target.tagName !== "INPUT" && preview) {
    event.preventDefault();
    $("search").focus();
  }
  if (event.key === "Escape" && !$("formatMenu").hidden) {
    menu(false);
    $("formats").focus();
  }
});
$("copy").onclick = copyCLI;
$("help").onclick = () => dialog("Help and shortcuts", $("instructions").content.cloneNode(true));
$("dismiss").onclick = $("cancel").onclick = () => $("dialog").close();
$("quit").onclick = () => {
  dialog("Quit Messy Data?", node("p", "Quitting stops the local server. Save any exports or snapshots you want to keep first."));
  document.querySelector(".dialog-actions").hidden = false;
};
$("confirm").onclick = async () => {
  $("confirm").disabled = true;
  try {
    stopRemote();
    await request("/api/quit");
    $("dialog").close();
    $("workspace").hidden = true;
    $("detail").replaceChildren();
    document.querySelector("header").hidden = true;
    $("toast").hidden = true;
    $("rows").replaceChildren();
    $("closed").hidden = false;
    source = preview = snapshot = null;
  } catch (err) {
    $("dialog").close();
    dialog("Could not stop the server", node("p", err.message));
  } finally {
    $("confirm").disabled = false;
  }
};

const grid = $("grid");
function sizeGrid() {
  const count = $("columns").querySelectorAll("th").length - 2;
  if (count < 1 || !grid.clientWidth) return;
  // Reserve the pinned row and change columns. Snap to whole fields on touch screens.
  const space = grid.clientWidth - 104;
  const fit = Math.max(1, Math.min(count, Math.floor(space / 125)));
  grid.style.setProperty("--width", 104 + space * count / fit + "px");
  const first = $("columns").querySelector("th:first-child");
  const last = $("columns").querySelector("th:last-child");
  grid.style.scrollPaddingInline = first.offsetWidth + "px " + last.offsetWidth + "px";
  updateScroll();
}

function updateScroll() {
  const extra = grid.scrollWidth - grid.clientWidth;
  $("scrollTools").hidden = extra < 2;
  const left = grid.scrollLeft > 1;
  const right = grid.scrollLeft < extra - 1;
  grid.classList.toggle("more-left", left);
  grid.classList.toggle("more-right", right);
  if (extra < 2 || !preview) return;
  $("scrollLeft").disabled = !left;
  $("scrollRight").disabled = !right;
  const cells = [...$("columns").querySelectorAll("th")];
  const start = cells.shift().getBoundingClientRect().right;
  const end = cells.pop().getBoundingClientRect().left;
  const inView = cells.map(c => c.getBoundingClientRect()).map(rect => rect.right > start + 1 && rect.left < end - 1);
  const a = columnOffset + inView.indexOf(true) + 1;
  const b = columnOffset + inView.lastIndexOf(true) + 1;
  $("visibleColumns").textContent = (a === b ? a : a + "–" + b) + " of " + preview.headers.length;
}

function shiftColumns(forward) {
  const cells = [...$("columns").querySelectorAll("th")];
  const start = cells.shift().getBoundingClientRect().right;
  const end = cells.pop().getBoundingClientRect().left;
  const next = forward ? cells.find(c => c.getBoundingClientRect().right > end + 1)
    : cells.reverse().find(c => c.getBoundingClientRect().left < start - 1);
  if (!next) return;
  const rect = next.getBoundingClientRect();
  grid.scrollLeft += forward ? rect.left - start : rect.right - end;
}

$("scrollLeft").onclick = () => shiftColumns(false);
$("scrollRight").onclick = () => shiftColumns(true);
grid.onscroll = updateScroll;
new ResizeObserver(sizeGrid).observe(grid);

function focusCell(td) {
  td.focus({preventScroll: true});
  td.scrollIntoView({block: "nearest", inline: "nearest"});
}

grid.onkeydown = event => {
  if (event.target.tagName === "BUTTON") return;
  if (event.key === "Enter" && event.target.matches("td") && !event.ctrlKey && !event.metaKey) {
    // Otherwise the same Enter press activates the dialog's focused Close button.
    event.preventDefault();
    event.target.click();
    return;
  }
  const direction = {ArrowUp: [-1,0], ArrowDown: [1,0], ArrowLeft: [0,-1], ArrowRight: [0,1]}[event.key];
  if (!direction) return;
  event.preventDefault();
  const td = event.target.closest("td");
  const row = td ? td.parentElement.sectionRowIndex + direction[0] : 0;
  const col = td ? td.cellIndex + direction[1] : 1;
  const target = $("rows").rows[row]?.cells[col];
  if (target?.matches(".value-cell")) {
    focusCell(target);
  }
};

expand(!smallScreen.matches);
$("example").click();
