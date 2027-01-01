"use strict";

const $ = id => document.getElementById(id);
const stages = {whitespace: "首尾空白", missing: "字段缺失", swapped: "字段互换", clean: "未变化"};
const stageButtons = document.querySelectorAll("[data-stage]");
const formatButtons = document.querySelectorAll("[data-format]");
const smallScreen = matchMedia("(max-width: 880px)");
const maxInput = 10 * 1024 * 1024;
const columnsPerPage = 36;
const numeric = new Intl.NumberFormat("zh-CN");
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
    error = "请输入 0 到 100 之间的整数比例。";
  } else if (!faults.length) {
    error = "请至少开启一种故障类型。";
  } else if (!/^-?\d+$/.test(raw) || !Number.isSafeInteger(seed)) {
    error = "种子须为整数，绝对值不超过 9007199254740991。";
  }
  message("settingsError", error);
  return error ? null : new URLSearchParams({seed, percent, faults: faults.join(",")});
}

function controls() {
  if (!$("workspace")) return;
  const params = options();
  const stale = preview && (!params || params.toString() !== preview.query);
  const disabled = !!busy || !!remote;
  $("stale").hidden = !stale;
  $("copy").disabled = $("export").disabled = $("formats").disabled = disabled || !preview || !!stale;
  $("generate").disabled = disabled || !params || !source;
  $("generate").querySelector("span").textContent = busy === "preview" ? "正在生成…" : "生成预览";
  $("export").querySelector("span").textContent = busy === "export" ? "正在导出…" : "导出 " + format.toUpperCase();
  $("example").disabled = $("drop").disabled = !!busy || !params;
  $("usgs").disabled = disabled || !params;
  $("usgs").querySelector("span").textContent = remote ? "获取中…" : "USGS 快照";
  $("example").setAttribute("aria-pressed", source?.kind === "example");
  $("usgs").setAttribute("aria-pressed", source?.kind === "usgs");
  $("reset").disabled = !!busy;
  $("settingsForm").inert = !!busy;
  $("slider").style.setProperty("--rate", $("slider").value + "%");
  $("collapse").querySelector("span").textContent = $("settingsForm").hidden
    ? (params ? params.get("percent") + "% · 种子 " + params.get("seed") : "检查设置")
    : "收起";
}

function expand(open) {
  if (!$("workspace")) return;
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
    throw new Error("无法连接本地服务，请确认工作台正在运行。");
  }
  if (!response.ok) {
    const info = await response.json().catch(() => ({}));
    throw new Error(info.error || "本次操作失败，请重试。");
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
  if (busy) return;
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
    if (!candidate.blob.size) throw new Error("文件为空，请选择带表头的 CSV。");
    if (candidate.blob.size > maxInput) throw new Error("CSV 文件不能超过 10 MiB。");
    const query = params.toString();
    const response = await request("/api/preview?" + query, candidate.blob);
    const result = await response.json();
    // Commit only after validation, keeping the last usable dataset on failure.
    source = candidate;
    preview = {...result, query, keys: Object.keys(result.rows[0].data.clean)};
    $("filename").textContent = visible(source.name);
    $("filename").title = visible(source.name);
    $("data").hidden = false;
    $("initial").hidden = true;
    summary();
    clearFilters();
    if (smallScreen.matches) expand(false);
    if (candidate.kind !== "example" || candidate.replay) notify("预览已更新，共 " + numeric.format(result.counts.csv_rows) + " 行");
  } catch (err) {
    message("sourceError", err.message);
    if (!preview) message("initial", "暂无预览，请选择 CSV 文件。");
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

function loadFiles(files) {
  if (busy || !files.length) return;
  if (files.length !== 1 || !/\.csv$/i.test(files[0].name)) {
    message("sourceError", "请一次选择一个 .csv 文件。");
    return;
  }
  generate({kind: "file", name: files[0].name, blob: files[0]});
}

function summary() {
  const counts = preview.counts;
  const ratio = counts.affected_rows * 100 / counts.csv_rows;
  const label = Number(ratio.toFixed(1)) + "%";
  $("ratio").textContent = label;
  $("ratio").classList.toggle("long", label.length > 4);
  $("progress").setAttribute("stroke-dasharray", ratio + " 100");
  $("progress").style.visibility = ratio ? "visible" : "hidden";
  $("affected").textContent = numeric.format(counts.affected_rows);
  $("total").textContent = "/ " + numeric.format(counts.csv_rows) + " 行";
  for (const button of stageButtons) {
    const stage = button.dataset.stage;
    button.querySelector("strong").textContent = numeric.format(counts["csv_" + stage] || 0);
    button.title = "筛选预览中的「" + stages[stage] + "」";
  }
  message("skipped", counts.csv_skipped
    ? "有 " + numeric.format(counts.csv_skipped) + " 行未能按目标比例扰动。字段缺失需要非空值，字段互换需要同一行有两个不同的值。可开启首尾空白后重试。"
    : "");
}

function visible(raw, spaces = false) {
  const text = raw.replaceAll("\r", "␍").replaceAll("\n", "↵").replaceAll("\t", "⇥");
  return spaces ? text.replaceAll(" ", "␣") : text;
}

function showCell(record, key) {
  const {clean, dirty, row} = record.data;
  dialog("源行 " + row + " · " + visible(key),
    node("h3", "原始值"), node("pre", JSON.stringify(clean[key])),
    node("h3", "扰动值 · " + stages[record.stage]), node("pre", JSON.stringify(dirty[key])),
    node("p", "以 JSON 字符串显示，保留空格和转义字符。"));
}

function cell(record, key) {
  const before = record.data.clean[key];
  const after = record.data.dirty[key];
  const changed = before !== after;
  const markSpaces = changed && record.stage === "whitespace";
  const td = node("td", undefined, "value-cell");
  const text = after === "" ? "空值" : visible(after, markSpaces);
  td.append(node("span", text, "value"));
  if (changed) {
    td.classList.add("edited", record.stage);
    if ($("originals").checked) {
      const original = node("span", before === "" ? "空值" : visible(before, markSpaces), "before");
      original.setAttribute("aria-label", "原值 " + original.textContent);
      td.append(original);
    }
  }
  td.title = "查看完整对照";
  td.tabIndex = 0;
  td.onclick = () => showCell(record, key);
  td.onkeydown = event => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      showCell(record, key);
    }
  };
  return td;
}

function matches(record, term) {
  if (filter === "changed" && record.stage === "clean") return false;
  if (filter !== "changed" && filter !== "all" && record.stage !== filter) return false;
  if (!term || String(record.data.row) === term) return true;
  return preview.keys.some(key => record.data.clean[key].toLowerCase().includes(term)
    || record.data.dirty[key].toLowerCase().includes(term));
}

function render() {
  if (!preview) return;
  const keys = preview.keys.slice(columnOffset, columnOffset + columnsPerPage);
  const heading = node("tr");
  for (const name of ["源行", ...keys, "故障类型"]) {
    const th = node("th");
    th.scope = "col";
    th.title = visible(name);
    th.append(node("span", th.title));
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
    const badge = node("span", stages[record.stage], "badge " + record.stage);
    badge.prepend(icon(record.stage));
    const td = node("td");
    td.append(badge);
    tr.append(td);
    fragment.append(tr);
  }
  $("rows").replaceChildren(fragment);
  $("noMatch").hidden = !!records.length;
  $("all").setAttribute("aria-pressed", filter === "all");
  $("changed").setAttribute("aria-pressed", filter === "changed");
  for (const button of stageButtons) button.setAttribute("aria-pressed", filter === button.dataset.stage);
  $("filter").hidden = !stages[filter];
  $("filter").querySelector("span").textContent = stages[filter] || "";
  const limited = preview.counts.csv_rows > preview.rows.length;
  $("shown").textContent = "显示 " + records.length + " / " + preview.rows.length +
    (limited ? " 行 · 仅预览前 100 行，导出包含全部数据" : " 行");
  document.querySelector(".page-columns").hidden = preview.keys.length <= columnsPerPage;
  $("previous").disabled = !columnOffset;
  $("next").disabled = columnOffset + keys.length >= preview.keys.length;
  $("columnRange").textContent = (columnOffset + 1) + "–" + (columnOffset + keys.length) + " / " + preview.keys.length + " 列";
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
    notify("已生成 " + format.toUpperCase() + "，共 " + numeric.format(preview.counts.csv_rows) + " 行");
  } catch (err) {
    dialog("导出失败", node("p", err.message));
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
  const folder = preview.launcher === "python" ? "项目根目录" : "解压后的可执行文件目录";
  const shell = preview.launcher === "windows" ? "PowerShell" : "终端";
  let hint = "请在" + folder + "打开" + shell + "执行。";
  if (source.kind !== "example") {
    const action = source.kind === "usgs" ? "保存原始快照" : safe ? "复制输入文件" : "将文件另存为 input.csv";
    hint += "请先" + action + "到该目录，或调整输入路径。";
  }
  try {
    await navigator.clipboard.writeText(command);
    notify("已复制 " + format.toUpperCase() + " 命令。" + hint);
  } catch {
    dialog("手动复制 CLI", node("pre", command), node("p", hint));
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
$("metadata").onclick = () => dialog("USGS 地震快照",
  node("h3", "来源"), node("p", snapshot.url), node("h3", "获取时间（UTC）"),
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
  if (event.key === "Escape" && !$("formatMenu").hidden) {
    menu(false);
    $("formats").focus();
  }
});
$("copy").onclick = copyCLI;
$("help").onclick = () => dialog("使用说明", $("instructions").content.cloneNode(true));
$("dismiss").onclick = $("cancel").onclick = () => $("dialog").close();
$("quit").onclick = () => {
  dialog("退出工作台？", node("p", "本地服务将停止。请确认需要的结果和原始快照都已保存。"));
  document.querySelector(".dialog-actions").hidden = false;
};
$("confirm").onclick = async () => {
  $("confirm").disabled = true;
  try {
    stopRemote();
    await request("/api/quit");
    $("dialog").close();
    $("workspace").remove();
    $("detail").replaceChildren();
    for (const id of ["local", "help", "quit", "toast"]) $(id).hidden = true;
    $("closed").hidden = false;
    source = preview = snapshot = null;
  } catch (err) {
    $("dialog").close();
    dialog("退出失败", node("p", err.message));
  } finally {
    $("confirm").disabled = false;
  }
};

expand(!smallScreen.matches);
$("example").click();
