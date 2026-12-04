// fs-tool web UI — generic, schema-driven interface over the CLI.
"use strict";

const state = {
  schema: null,
  config: null,
  command: null,
  settings: {
    source: "",
    format: "json",
    verbose: false,
  },
};

const $ = (id) => document.getElementById(id);

// --------------------------------------------------------------------------- //
// Boot
// --------------------------------------------------------------------------- //
async function init() {
  loadSettings();
  try {
    const [schema, config] = await Promise.all([fetchJson("/api/schema"), fetchJson("/api/config")]);
    state.schema = schema;
    state.config = config;
    applyConfigToGlobals(config);
    buildSidebar();
    const first = schema.commands[0];
    if (first) selectCommand(first.path);
    setGlobalStatus(`Config: ${config.config_path}`, "ok");
  } catch (error) {
    setGlobalStatus(`Failed to load: ${error}`, "err");
  }
}

function loadSettings() {
  try {
    const stored = JSON.parse(localStorage.getItem("fs-tool-settings") || "{}");
    state.settings = { source: "", format: "json", verbose: false, ...stored };
  } catch {
    /* ignore corrupt settings */
  }
  $("g-source").value = state.settings.source;
  $("g-format").value = state.settings.format;
  $("g-verbose").checked = state.settings.verbose;
}

function saveSettings() {
  state.settings.source = $("g-source").value.trim();
  state.settings.format = $("g-format").value;
  state.settings.verbose = $("g-verbose").checked;
  localStorage.setItem("fs-tool-settings", JSON.stringify(state.settings));
}

function applyConfigToGlobals(config) {
  $("g-allowed").value = (config.allowed_roots || []).join("\n");
  $("g-write").value = (config.write_roots || []).join("\n");
  $("g-originals").checked = Boolean(config.allow_manipulate_originals);
}

// --------------------------------------------------------------------------- //
// Sidebar
// --------------------------------------------------------------------------- //
function buildSidebar() {
  const container = $("sidebar");
  container.innerHTML = "";
  const groups = new Map();
  for (const command of state.schema.commands) {
    const key = command.group || "commands";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(command);
  }
  for (const [group, commands] of groups) {
    const wrap = document.createElement("div");
    wrap.className = "nav-group";
    const title = document.createElement("div");
    title.className = "nav-group-title";
    title.textContent = group;
    wrap.appendChild(title);
    for (const command of commands) {
      const button = document.createElement("button");
      button.className = "nav-item";
      button.dataset.path = command.path;
      button.textContent = command.path;
      button.addEventListener("click", () => selectCommand(command.path));
      wrap.appendChild(button);
    }
    container.appendChild(wrap);
  }
}

function selectCommand(path) {
  const command = state.schema.commands.find((item) => item.path === path);
  if (!command) return;
  state.command = command;
  for (const item of document.querySelectorAll(".nav-item")) {
    item.classList.toggle("active", item.dataset.path === path);
  }
  $("command-title").textContent = command.path;
  $("command-help").textContent = command.help || "";
  $("run-button").disabled = false;
  renderForm(command);
  const isWrite = command.path.startsWith("write ") || command.path === "photosort apply";
  $("dry-run-wrap").classList.toggle("hidden", !isWrite);
  $("dry-run").checked = true;
}

// --------------------------------------------------------------------------- //
// Parameter form (generated from the schema)
// --------------------------------------------------------------------------- //
function renderForm(command) {
  const form = $("param-form");
  form.innerHTML = "";
  for (const spec of command.params) {
    form.appendChild(renderParam(spec));
  }
}

function renderParam(spec) {
  const wrapper = document.createElement("div");
  wrapper.className = "param";

  const label = document.createElement("label");
  label.innerHTML = `${escapeHtml(spec.opts[0] || spec.name)}${spec.required ? ' <span class="req">*</span>' : ""}`;
  wrapper.appendChild(label);

  if (spec.kind === "flag") {
    const flag = document.createElement("div");
    flag.className = "flag";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.id = `p-${spec.name}`;
    input.checked = Boolean(spec.default);
    flag.appendChild(input);
    wrapper.appendChild(flag);
  } else if (spec.kind === "multiple") {
    const container = document.createElement("div");
    container.id = `p-${spec.name}`;
    container.dataset.multiple = "true";
    addMultiRow(container, spec, "");
    const add = document.createElement("button");
    add.type = "button";
    add.className = "btn multi-add";
    add.textContent = "+ add";
    add.addEventListener("click", () => addMultiRow(container, spec, ""));
    wrapper.appendChild(container);
    wrapper.appendChild(add);
  } else if (spec.kind === "path" || (spec.kind === "str" && spec.is_argument)) {
    const row = document.createElement("div");
    row.className = "path-row";
    const input = document.createElement("input");
    input.type = "text";
    input.id = `p-${spec.name}`;
    input.spellcheck = false;
    if (spec.is_argument && state.settings.source) input.value = state.settings.source;
    const browse = document.createElement("button");
    browse.type = "button";
    browse.className = "btn";
    browse.textContent = "Browse";
    browse.addEventListener("click", () => openBrowse(input));
    row.appendChild(input);
    row.appendChild(browse);
    wrapper.appendChild(row);
  } else if (spec.choices) {
    const select = document.createElement("select");
    select.id = `p-${spec.name}`;
    for (const choice of spec.choices) {
      const option = document.createElement("option");
      option.value = choice;
      option.textContent = choice;
      option.selected = choice === spec.default;
      select.appendChild(option);
    }
    wrapper.appendChild(select);
  } else {
    const input = document.createElement("input");
    input.type = spec.kind === "int" || spec.kind === "float" ? "number" : "text";
    input.id = `p-${spec.name}`;
    if (spec.kind === "int" || spec.kind === "float") {
      if (typeof spec.default === "number") input.value = spec.default;
      if (spec.min !== null && spec.min !== undefined) input.min = spec.min;
      if (spec.max !== null && spec.max !== undefined) input.max = spec.max;
    } else if (spec.default !== null && spec.default !== undefined) {
      input.value = spec.default;
    }
    wrapper.appendChild(input);
  }

  if (spec.help) {
    const help = document.createElement("div");
    help.className = "muted";
    help.style.fontSize = "0.72rem";
    help.textContent = spec.help;
    wrapper.appendChild(help);
  }
  return wrapper;
}

function addMultiRow(container, spec, value) {
  const row = document.createElement("div");
  row.className = "multi-row";
  const input = document.createElement("input");
  input.type = "text";
  input.spellcheck = false;
  input.value = value;
  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "btn";
  remove.textContent = "×";
  remove.addEventListener("click", () => row.remove());
  row.appendChild(input);
  row.appendChild(remove);
  container.appendChild(row);
}

function collectParams(command) {
  const params = {};
  for (const spec of command.params) {
    if (spec.kind === "flag") {
      params[spec.name] = $(`p-${spec.name}`).checked;
    } else if (spec.kind === "multiple") {
      const container = $(`p-${spec.name}`);
      const values = [...container.querySelectorAll("input")].map((i) => i.value.trim()).filter(Boolean);
      if (values.length) params[spec.name] = values;
    } else {
      const value = $(`p-${spec.name}`).value.trim();
      if (value !== "") {
        params[spec.name] = spec.kind === "int" || spec.kind === "float" ? Number(value) : value;
      }
    }
  }
  return params;
}

// --------------------------------------------------------------------------- //
// Run
// --------------------------------------------------------------------------- //
function currentGlobals() {
  return {
    allow_root: splitLines($("g-allowed").value),
    format_value: $("g-format").value,
    json_output: $("g-format").value === "json",
    plain_output: $("g-format").value === "plain",
    verbose: $("g-verbose").checked,
  };
}

async function run() {
  if (!state.command) return;
  saveSettings();
  const command = state.command;
  const params = collectParams(command);
  const dryRun = $("dry-run").checked;
  applyExecutionFlags(command, params, dryRun);

  if (!dryRun) {
    const confirmed = await askConfirm();
    if (!confirmed) {
      setRunStatus("Cancelled.", "");
      return;
    }
  }

  setRunStatus("Running…", "");
  $("run-button").disabled = true;
  try {
    const payload = await fetchJson("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ command: command.path, params, globals: currentGlobals() }),
    });
    renderResult(payload);
    setRunStatus(`Done (exit ${payload.exit_code}).`, payload.exit_code === 0 ? "ok" : "err");
  } catch (error) {
    setRunStatus(`Error: ${error}`, "err");
  } finally {
    $("run-button").disabled = false;
  }
}

function applyExecutionFlags(command, params, dryRun) {
  const hasDryRun = command.params.some((p) => p.name === "dry_run");
  const hasApply = command.params.some((p) => p.name === "apply");
  const hasYes = command.params.some((p) => p.name === "yes");
  if (hasDryRun) {
    params.dry_run = dryRun;
    if (hasYes) params.yes = !dryRun;
  }
  if (hasApply) {
    params.apply = !dryRun;
  }
}

function askConfirm() {
  const dialog = $("confirm-dialog");
  return new Promise((resolve) => {
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "confirm"), { once: true });
    dialog.showModal();
  });
}

// --------------------------------------------------------------------------- //
// Directory browser (validated server-side against allowed roots)
// --------------------------------------------------------------------------- //
function openBrowse(input) {
  state.browseTarget = input;
  const start = input.value.trim() || state.settings.source || "/";
  $("browse-dialog").showModal();
  loadBrowse(start);
}

async function loadBrowse(path) {
  try {
    const data = await fetchJson(`/api/browse?path=${encodeURIComponent(path)}`);
    state.browsePath = data.path;
    $("browse-path").textContent = data.path;
    $("browse-up").disabled = !data.parent;
    $("browse-up").onclick = () => data.parent && loadBrowse(data.parent);
    const list = $("browse-list");
    list.innerHTML = "";
    if (!data.directories.length) {
      const empty = document.createElement("div");
      empty.className = "muted";
      empty.textContent = "No subdirectories.";
      list.appendChild(empty);
    }
    for (const name of data.directories) {
      const item = document.createElement("button");
      item.className = "browse-item";
      item.textContent = `📁 ${name}`;
      item.addEventListener("click", () => loadBrowse(`${data.path}/${name}`));
      list.appendChild(item);
    }
  } catch (error) {
    $("browse-path").textContent = `Error: ${error}`;
    $("browse-list").innerHTML = "";
  }
}

// --------------------------------------------------------------------------- //
// Result rendering
// --------------------------------------------------------------------------- //
function renderResult(payload) {
  const container = $("result");
  const badges = $("badges");
  container.innerHTML = "";
  badges.innerHTML = "";

  addBadge(badges, `exit ${payload.exit_code}`, payload.exit_code === 0 ? "ok" : "err");

  if (payload.envelope) {
    const env = payload.envelope;
    addBadge(badges, env.success ? "success" : "failure", env.success ? "ok" : "err");
    addBadge(badges, env.complete ? "complete" : "incomplete", env.complete ? "ok" : "warn");
    if (env.command) addBadge(badges, env.command, "info");

    renderErrors(container, env.errors);
    renderWarnings(container, env.warnings);

    const resultTitle = document.createElement("div");
    resultTitle.className = "section-title";
    resultTitle.textContent = "result";
    container.appendChild(resultTitle);
    container.appendChild(renderJson(env.result, "result"));
  } else {
    container.appendChild(renderStream("stdout", payload.stdout));
    if (payload.stderr) container.appendChild(renderStream("stderr", payload.stderr));
  }

  const argvTitle = document.createElement("div");
  argvTitle.className = "section-title";
  argvTitle.textContent = "argv";
  container.appendChild(renderStream("stdout", payload.argv.join(" ")));
}

function renderErrors(container, errors) {
  if (!errors || !errors.length) return;
  const title = document.createElement("div");
  title.className = "section-title";
  title.textContent = `errors (${errors.length})`;
  container.appendChild(title);
  const list = document.createElement("div");
  list.className = "err-list";
  for (const error of errors) {
    const item = document.createElement("div");
    item.className = "err-item";
    item.textContent = `${error.code || "ERROR"}: ${error.message || ""}${error.path ? ` (${error.path})` : ""}`;
    list.appendChild(item);
  }
  container.appendChild(list);
}

function renderWarnings(container, warnings) {
  if (!warnings || !warnings.length) return;
  const title = document.createElement("div");
  title.className = "section-title";
  title.textContent = `warnings (${warnings.length})`;
  container.appendChild(title);
  const list = document.createElement("div");
  list.className = "warn-list";
  for (const warning of warnings) {
    const item = document.createElement("div");
    item.className = "warn-item";
    item.textContent = `${warning.code || "WARN"}: ${warning.message || ""}${warning.path ? ` (${warning.path})` : ""}`;
    list.appendChild(item);
  }
  container.appendChild(list);
}

function renderStream(cls, text) {
  const pre = document.createElement("div");
  pre.className = `stream ${cls}`;
  pre.textContent = text || "";
  return pre;
}

function renderJson(value, key) {
  if (value === null) return jsonLeaf("null", "null", key);
  if (typeof value === "string") {
    const link = pathLink(value);
    return jsonLeaf("str", link || value, key, Boolean(link));
  }
  if (typeof value === "number") return jsonLeaf("num", String(value), key);
  if (typeof value === "boolean") return jsonLeaf("bool", String(value), key);

  const node = document.createElement("div");
  node.className = "node";
  const toggle = document.createElement("span");
  toggle.className = "toggle";
  const isArray = Array.isArray(value);
  const entries = isArray ? value.map((v, i) => [String(i), v]) : Object.entries(value);
  toggle.textContent = entries.length ? "▾ " : "";
  node.appendChild(toggle);
  if (key !== null) {
    const keySpan = document.createElement("span");
    keySpan.className = "key";
    keySpan.textContent = `${key}: `;
    node.appendChild(keySpan);
  }
  const bracket = document.createElement("span");
  bracket.className = "muted";
  bracket.textContent = isArray ? "[" : "{";
  node.appendChild(bracket);

  const inner = document.createElement("div");
  inner.className = "node";
  for (const [childKey, childValue] of entries) {
    inner.appendChild(renderJson(childValue, childKey));
  }
  node.appendChild(inner);

  const close = document.createElement("span");
  close.className = "muted";
  close.textContent = isArray ? "]" : "}";
  node.appendChild(close);

  if (entries.length) {
    toggle.addEventListener("click", () => {
      node.classList.toggle("collapsed");
      toggle.textContent = node.classList.contains("collapsed") ? "▸ " : "▾ ";
    });
  }
  return node;
}

function jsonLeaf(cls, text, key, isLink) {
  const span = document.createElement("div");
  span.className = "node";
  if (key !== null) {
    const keySpan = document.createElement("span");
    keySpan.className = "key";
    keySpan.textContent = `${key}: `;
    span.appendChild(keySpan);
  }
  if (isLink) {
    const anchor = document.createElement("a");
    anchor.href = text;
    anchor.textContent = text;
    span.appendChild(anchor);
  } else {
    const valueSpan = document.createElement("span");
    valueSpan.className = cls;
    valueSpan.textContent = text;
    span.appendChild(valueSpan);
  }
  return span;
}

function pathLink(value) {
  if (typeof value !== "string" || !value) return null;
  if (/^\/[^\/]/.test(value) || /^\/[^\/]/.test(value)) {
    return "file://" + encodeURI(value);
  }
  if (/^[A-Za-z]:[\\/]/.test(value)) {
    return "file:///" + encodeURI(value.replace(/\\/g, "/"));
  }
  return null;
}

// --------------------------------------------------------------------------- //
// Config + helpers
// --------------------------------------------------------------------------- //
async function saveConfig() {
  saveSettings();
  const body = {
    allowed_roots: splitLines($("g-allowed").value),
    write_roots: splitLines($("g-write").value),
    allow_manipulate_originals: $("g-originals").checked,
  };
  try {
    const config = await fetchJson("/api/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    state.config = config;
    applyConfigToGlobals(config);
    setGlobalStatus("Config saved.", "ok");
  } catch (error) {
    setGlobalStatus(`Save failed: ${error}`, "err");
  }
}

function splitLines(text) {
  return text.split("\n").map((line) => line.trim()).filter(Boolean);
}

function addBadge(container, text, cls) {
  const badge = document.createElement("span");
  badge.className = `badge ${cls}`;
  badge.textContent = text;
  container.appendChild(badge);
}

function setGlobalStatus(text, cls) {
  const el = $("global-status");
  el.textContent = text;
  el.className = `status ${cls || ""}`;
}

function setRunStatus(text, cls) {
  const el = $("run-status");
  el.textContent = text;
  el.className = `status ${cls || ""}`;
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

async function fetchJson(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}

$("run-button").addEventListener("click", run);
$("save-config").addEventListener("click", saveConfig);
$("browse-use").addEventListener("click", () => {
  if (state.browseTarget && state.browsePath) state.browseTarget.value = state.browsePath;
  $("browse-dialog").close();
});
$("browse-close").addEventListener("click", () => $("browse-dialog").close());
for (const id of ["g-source", "g-format", "g-verbose"]) {
  $(id).addEventListener("change", saveSettings);
}

init();