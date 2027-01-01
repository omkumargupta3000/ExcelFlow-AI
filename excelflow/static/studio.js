import { initTabGlide, initUploadMotion, initHoldShortcut, setButtonBusy, clearButtonBusy, pulseCheck } from "./motion.js";

const $ = (id) => document.getElementById(id);
const state = {
  model: null,
  records: new Map(),
  inputs: new Set(),
  outputs: new Set(),
  overrides: {},
  results: [],
  request: 0,
  uploadTicket: 0,
  sensitivityTicket: 0,
  agentTicket: 0,
  debounce: null,
  drafts: new Map(),
  validation: new Map(),
  stale: false,
  staleReason: "",
  expired: false,
  loading: false,
  primaryFile: null,
  companionFiles: [],
  demoName: null,
};
const positionTabGlider = initTabGlide();
initUploadMotion($("dropzone"), $("browse"));
document.addEventListener("change", pulseCheck);
let activeAgentAction = "what_if";
let proposedAgentOverride = null;
const ROLE_NAMES = {
  input: "Editable input",
  constant: "Fixed value",
  intermediate: "Working step",
  output: "Result",
  label: "Label",
};
const asText = (s) => String(s ?? "");
function el(tag, cls = "", txt = "") {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (txt !== "") e.textContent = asText(txt);
  return e;
}
function svg(tag, attrs = {}) {
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  Object.entries(attrs).forEach(([k, v]) => e.setAttribute(k, v));
  return e;
}
function notify(message, error = false) {
  $("notice").hidden = !message;
  $("notice").textContent = message || "";
  $("notice").classList.toggle("error", error);
}
function fmt(v, format) {
  if (v === null || v === undefined) return "—";
  if (typeof v === "boolean") return v ? "TRUE" : "FALSE";
  if (typeof v !== "number") return String(v);
  if (format?.includes("%"))
    return new Intl.NumberFormat("en-IN", {
      style: "percent",
      maximumFractionDigits: 2,
    }).format(v);
  let currency = format?.includes("₹")
    ? "INR"
    : format?.includes("$")
      ? "USD"
      : format?.includes("€")
        ? "EUR"
        : null;
  const options = currency
    ? { style: "currency", currency, maximumFractionDigits: 2 }
    : { maximumFractionDigits: 4 };
  return new Intl.NumberFormat("en-IN", options).format(v);
}
async function api(path, options = {}) {
  const r = await fetch(path, options);
  let data;
  try {
    data = await r.json();
  } catch {
    const error = Error("Server returned an unexpected response.");
    error.status = r.status;
    throw error;
  }
  if (!r.ok) {
    const error = Error(data.error || "Request failed");
    error.status = r.status;
    throw error;
  }
  return data;
}
const post = (path, payload) =>
  api(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
function current(c) {
  return Object.hasOwn(state.overrides, c.id) ? state.overrides[c.id] : c.value;
}
function show(page, focusHeading = false) {
  if (!state.model && page !== "home") page = "home";
  document.querySelectorAll(".page").forEach((e) => {
    const open = e.id === page;
    e.classList.toggle("active", open);
    e.hidden = !open;
  });
  document.querySelectorAll(".nav-item").forEach((e) => {
    e.classList.toggle("active", e.dataset.page === page);
    if (e.dataset.page === page) e.setAttribute("aria-current", "page");
    else e.removeAttribute("aria-current");
  });
  positionTabGlider();
  if (page !== "calculator") setResetOpen(false, false);
  if (state.model) {
    if (page === "calculator") {
      renderInputs();
      renderOutputs();
    }
    if (page === "graph") renderGraph();
    if (page === "analysis") renderAnalysis();
  }
  window.scrollTo({ top: 0, behavior: "instant" });
  document
    .querySelector(".app-grid")
    ?.scrollTo({ top: 0, behavior: "instant" });
  if (focusHeading) {
    const heading = $(page)?.querySelector("h1");
    if (heading) {
      heading.tabIndex = -1;
      heading.focus({ preventScroll: true });
    }
  }
}
let assistantScrollTop = 0;
function setAgentOpen(open, focus = true) {
  open = Boolean(open && state.model);
  const scrollArea = document.querySelector(".app-grid");
  if (open && $("agent-dock").hidden)
    assistantScrollTop = scrollArea?.scrollTop || 0;
  $("agent-dock").hidden = !open;
  $("agent-toggle").setAttribute("aria-expanded", String(open));
  document.body.classList.toggle("assistant-open", open);
  if (!focus) return;
  if (open) {
    $("question").focus({ preventScroll: true });
    if (window.matchMedia("(max-width: 980px)").matches)
      $("agent-dock").scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth", block: "start" });
  } else {
    $("agent-toggle").focus({ preventScroll: true });
    if (window.matchMedia("(max-width: 720px)").matches)
      scrollArea?.scrollTo({ top: assistantScrollTop, behavior: "instant" });
  }
}
$("agent-toggle").onclick = () => setAgentOpen($("agent-dock").hidden);
$("agent-close").onclick = () => setAgentOpen(false);
document.querySelectorAll(".nav-item").forEach((b) =>
  b.addEventListener("click", () => {
    if (
      !state.loading &&
      !state.stale &&
      !state.expired &&
      !$("notice").classList.contains("error")
    )
      notify("");
    show(b.dataset.page, true);
  }),
);
function syncActions() {
  const blocked = !state.model || state.stale || state.expired || state.loading;
  $("download").disabled = blocked || !state.results.length;
  $("run-sensitivity").disabled = blocked || $("run-sensitivity").classList.contains("button-busy");
  $("agent-run").disabled = blocked || $("agent-run").classList.contains("button-busy");
  $("ask-assistant").disabled = blocked || $("ask-assistant").classList.contains("button-busy");
  $("confirm-pie").disabled = blocked;
  $("outputs").classList.toggle("stale-results", state.stale);
  $("comparison").classList.toggle("stale-results", state.stale);
  $("run-status").textContent = state.stale
    ? state.staleReason
    : "Calculation complete";
  $("run-status").classList.toggle("stale", state.stale);
  for (const group of $("comparison").querySelectorAll(".bar-line")) {
    const label = group.querySelector("span");
    if (label && ["Current", "Last valid"].includes(label.textContent))
      label.textContent = state.stale ? "Last valid" : "Current";
  }
}
function markStale(reason) {
  state.stale = true;
  state.staleReason = reason;
  syncActions();
  $("sensitivity-chart").dataset.stale = "true";
  $("sensitivity-chart").replaceChildren(el("p", "footnote", reason));
  $("pie-chart").replaceChildren(el("p", "footnote", reason));
}
function clearScenarioMessages() {
  state.agentTicket++;
  state.sensitivityTicket++;
  clearButtonBusy($("run-sensitivity"));
  clearButtonBusy($("agent-run"));
  clearButtonBusy($("ask-assistant"));
  proposedAgentOverride = null;
  $("agent-apply").hidden = true;
  $("assistant-answer").hidden = true;
  $("agent-steps").replaceChildren();
}
function invalidateScenario(reason) {
  clearTimeout(state.debounce);
  state.debounce = null;
  state.request++;
  clearButtonBusy($("recalculate"));
  clearScenarioMessages();
  markStale(reason);
}
function expireModel(error) {
  if (error.status !== 404 || !state.model) return false;
  state.expired = true;
  invalidateScenario("Workbook session expired. Last valid results are stale.");
  $("expired-state").hidden = false;
  return true;
}
function canUseScenario() {
  if (state.loading) {
    notify("Wait for the workbook to finish opening.", true);
    return false;
  }
  if (state.expired) {
    notify("Workbook session expired. Upload again to calculate.", true);
    return false;
  }
  if (state.stale) {
    notify("Finish valid inputs and wait for recalculation first.", true);
    return false;
  }
  return !!state.model;
}
function addOptions(select, items, empty = false) {
  const old = select.value;
  select.replaceChildren();
  if (empty) {
    const opt = el("option", "", empty);
    opt.value = "";
    select.append(opt);
  }
  for (const c of items) {
    const opt = el("option", "", c.label + " · " + c.coordinate);
    opt.value = c.id;
    select.append(opt);
  }
  if ([...select.options].some((o) => o.value === old)) select.value = old;
}
function setModel(m, source = {}) {
  const old = state.model;
  const samePrimary = Boolean(source.file && source.file === state.primaryFile);
  const previousInputs = samePrimary ? [...state.inputs] : [];
  const previousOutputs = samePrimary ? [...state.outputs] : [];
  const previousDrafts = samePrimary ? new Map(state.drafts) : new Map();
  clearTimeout(state.debounce);
  state.debounce = null;
  state.request++;
  clearScenarioMessages();
  state.model = m;
  state.records = new Map(m.cells.map((x) => [x.id, x]));
  state.inputs = new Set(
    [...previousInputs, ...m.inputs]
      .filter((id) => state.records.get(id)?.canInput)
      .slice(0, 250),
  );
  state.outputs = new Set(
    [...previousOutputs, ...m.outputs]
      .filter((id) => state.records.get(id)?.isFormula)
      .slice(0, 100),
  );
  state.drafts = new Map(
    [...previousDrafts].filter(([id]) => state.inputs.has(id)),
  );
  state.validation = new Map();
  state.overrides = {};
  state.primaryFile = source.file || null;
  state.companionFiles = source.companions || [];
  state.demoName = source.demo || null;
  state.expired = false;
  state.loading = false;
  clearButtonBusy($("recalculate"));
  setWorkbookBusy(false);
  setResetOpen(false, false);
  state.stale = false;
  $("expired-state").hidden = true;
  $("confirm-pie").checked = false;
  $("pie-choices").replaceChildren();
  $("sensitivity-chart").replaceChildren();
  delete $("sensitivity-chart").dataset.stale;
  for (const id of [
    "graph-target",
    "sensitivity-input",
    "sensitivity-output",
    "agent-input",
    "agent-target",
  ])
    $(id).value = "";
  state.results = [...state.outputs].map((id) => {
    const c = state.records.get(id);
    return { ...c, baseline: c.value };
  });
  $("agent-value").value = "";
  if (old && old.token !== m.token)
    fetch("/api/workbook/" + old.token, { method: "DELETE" }).catch(() => {});
  $("file-title").textContent = m.name;
  $("nav").hidden = false;
  $("model-context").hidden = false;
  $("model-actions").hidden = false;
  $("agent-toggle").hidden = false;
  $("top-companion").disabled = !state.primaryFile;
  $("agent-empty").hidden = true;
  $("agent-ready").hidden = false;
  $("assistant-answer").hidden = true;
  $("agent-steps").replaceChildren();
  $("agent-apply").hidden = true;
  $("scenario-tools").hidden = true;
  $("question").value = "";
  $("loaded").hidden = false;
  setAgentOpen(false, false);
  document.querySelectorAll("[data-empty]").forEach((e) => (e.hidden = true));
  document.querySelectorAll("[data-ready]").forEach((e) => (e.hidden = false));
  $("search").value = "";
  $("role-filter").value = "";
  $("only-useful").checked = true;
  $("sheet-filter").replaceChildren();
  const all = el("option", "", "All worksheets");
  all.value = "";
  $("sheet-filter").append(all);
  m.sheets.forEach((sheet) => {
    const op = el("option", "", sheet);
    op.value = sheet;
    $("sheet-filter").append(op);
  });
  renderStats();
  renderLinkedCheck(m.links);
  renderCacheCheck(m.cacheCheck);
  renderInventory();
  renderInputs();
  renderOutputSelectors();
  renderOutputs();
  renderGraph();
  renderAnalysis();
  const warnings = m.warnings || [];
  $("warnings").hidden = !warnings.length;
  $("warning-list").replaceChildren();
  warnings
    .slice(0, 60)
    .forEach((warning) =>
      $("warning-list").append(
        el(
          "li",
          "",
          warning.cell +
            ": " +
            warning.code +
            " " +
            warning.message +
            (warning.source ? " (" + warning.source + ")" : ""),
        ),
      ),
    );
  const ml = m.ml || {};
  $("ml-details").textContent = ml.trained
    ? "Random Forest trained on synthetic workbooks. Suggestions are advisory; verify cells before use."
    : "Rule-based suggestions. Trained model unavailable.";
  $("footer-ml").textContent = ml.trained
    ? "Machine learning suggests cell roles. Formulas determine results."
    : "Formula-based calculation. No macro execution.";
  show("calculator");
  const layout = document.querySelector(".calc-layout");
  layout.classList.remove("workbook-enter");
  requestAnimationFrame(() => {
    if (state.model === m) layout.classList.add("workbook-enter");
  });
  syncActions();
  notify(
    warnings.length
      ? "Workbook loaded. Review " + warnings.length + " calculation issue(s)."
      : "Workbook loaded. Adjust the editable inputs to recalculate.",
  );
  if (state.drafts.size) scheduleCalculation(0);
}
function setWorkbookBusy(busy) {
  $("upload-skeleton").hidden = !busy;
  if (busy) {
    $("dropzone").setAttribute("aria-busy", "true");
    setButtonBusy($("browse"), "Opening workbook…");
    setButtonBusy($("top-upload"), "Opening workbook…");
  } else {
    $("dropzone").removeAttribute("aria-busy");
    clearButtonBusy($("browse"));
    clearButtonBusy($("top-upload"));
  }
}
function beginLoad(message) {
  const ticket = ++state.uploadTicket;
  state.loading = true;
  setWorkbookBusy(true);
  setResetOpen(false, false);
  invalidateScenario("Opening workbook. Last displayed results are stale.");
  notify(message);
  return ticket;
}
function discardUnusedModel(m) {
  if (m?.token && m.token !== state.model?.token)
    fetch("/api/workbook/" + m.token, { method: "DELETE" }).catch(() => {});
}
function loadFailed(ticket, error) {
  if (ticket !== state.uploadTicket) return;
  state.loading = false;
  setWorkbookBusy(false);
  notify(error.message, true);
  if (state.model && !state.expired) scheduleCalculation(0);
  else syncActions();
}
async function upload(file, companions = []) {
  if (!file) return;
  if (
    !file.name.toLowerCase().endsWith(".xlsx") ||
    companions.some((f) => !f.name.toLowerCase().endsWith(".xlsx"))
  )
    return notify("Only .xlsx workbooks are supported.", true);
  if (companions.length > 3)
    return notify("Maximum three linked companion workbooks.", true);
  if (file.size + companions.reduce((n, f) => n + f.size, 0) > 5 * 1024 * 1024)
    return notify("Maximum 5 MB combined upload.", true);
  const ticket = beginLoad(
    "Inspecting workbook formulas and linked dependencies…",
  );
  const form = new FormData();
  form.append("file", file);
  companions.forEach((f) => form.append("companions", f));
  try {
    const model = await api("/api/upload", { method: "POST", body: form });
    if (ticket !== state.uploadTicket) return discardUnusedModel(model);
    setModel(model, { file, companions });
  } catch (e) {
    loadFailed(ticket, e);
  }
}
async function loadDemo(name) {
  const ticket = beginLoad("Opening sample workbook…");
  try {
    const model = await post("/api/demo/" + encodeURIComponent(name), {});
    if (ticket !== state.uploadTicket) return discardUnusedModel(model);
    setModel(model, { demo: name });
  } catch (e) {
    loadFailed(ticket, e);
  }
}
$("file").addEventListener("change", (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  upload(file, []);
});
$("companion-file").addEventListener("change", (e) => {
  const chosen = [...e.target.files];
  e.target.value = "";
  if (!state.primaryFile || !chosen.length) return;
  const merged = new Map(
    state.companionFiles.map((f) => [f.name.toLowerCase(), f]),
  );
  for (const f of chosen) merged.set(f.name.toLowerCase(), f);
  upload(state.primaryFile, [...merged.values()]);
});
$("top-companion").onclick = () => $("companion-file").click();
$("browse").onclick = $("top-upload").onclick = () => $("file").click();
$("expired-upload").onclick = () => {
  if (state.loading) return;
  if (state.primaryFile) upload(state.primaryFile, state.companionFiles);
  else if (state.demoName) loadDemo(state.demoName);
  else $("file").click();
};
for (const event of ["dragenter", "dragover"])
  $("dropzone").addEventListener(event, (e) => {
    e.preventDefault();
    $("dropzone").classList.add("drag");
  });
for (const event of ["dragleave", "drop"])
  $("dropzone").addEventListener(event, (e) => {
    $("dropzone").classList.remove("drag");
    e.preventDefault();
    if (event === "drop") upload(e.dataTransfer.files[0], []);
  });
$("sample-picker").onchange = () => {
  const name = $("sample-picker").value;
  $("sample-picker").value = "";
  if (name) loadDemo(name);
};
document
  .querySelectorAll("[data-demo]")
  .forEach((b) => b.addEventListener("click", () => loadDemo(b.dataset.demo)));
function renderLinkedCheck(links) {
  const root = $("linked-check");
  root.replaceChildren();
  root.hidden = !links;
  if (!links) return;
  if (!links.supplied.length && !links.required.length && !links.unresolved) {
    root.hidden = true;
    return;
  }
  const supplied = new Set(links.supplied.map((name) => name.toLowerCase()));
  if (state.primaryFile) supplied.add(state.primaryFile.name.toLowerCase());
  const missing = links.required.filter(
    (name) => !supplied.has(name.toLowerCase()),
  );
  root.append(el("h2", "", "Linked workbooks"));
  if (missing.length && links.unresolved)
    root.append(
      el("p", "result-warning", "Missing workbook(s): " + missing.join(", ")),
    );
  root.append(
    el(
      "p",
      "",
      "Supplied: " +
        (links.supplied.join(", ") || "none") +
        ". Required: " +
        (links.required.join(", ") || "none") +
        ". Values blocked by unresolved references: " +
        links.unresolved +
        ".",
    ),
  );
  if (links.unresolved)
    root.append(
      el(
        "p",
        "footnote",
        "Add the named .xlsx files to resolve those references. No saved value is substituted for a missing workbook.",
      ),
    );
  else
    root.append(
      el(
        "p",
        "footnote",
        "Only explicitly supplied workbooks are used. No links are fetched from disk or network.",
      ),
    );
  if (state.primaryFile) {
    const button = el("button", "btn secondary", "Upload linked files");
    button.type = "button";
    button.addEventListener("click", () => $("companion-file").click());
    root.append(button);
  }
}
function renderStats() {
  const m = state.model;
  const vals = [
    ["Populated cells", m.stats.cells],
    ["Formula cells", m.stats.formulas],
    ["Selected inputs", state.inputs.size],
    ["Issues", m.stats.issues],
  ];
  $("stats").replaceChildren();
  for (const [k, v] of vals) {
    const d = el("div", "stat" + (k === "Issues" && v ? " alert" : ""));
    d.append(el("small", "", k), el("strong", "", v));
    $("stats").append(d);
  }
}
function renderCacheCheck(c) {
  const root = $("cache-check");
  root.replaceChildren();
  if (!c) {
    root.hidden = true;
    return;
  }
  root.hidden = false;
  root.append(el("h2", "", "Saved Excel value check"));
  const compared = c.matched + c.matched_errors + c.different;
  root.append(
    el(
      "p",
      "",
      compared
        ? c.matched +
            " saved values matched · " +
            c.matched_errors +
            " saved errors matched · " +
            c.different +
            " differences · " +
            c.missing +
            " missing cached values."
        : "No saved formula values were available for cross-checking. Recalculate the source workbook in Excel before comparing.",
    ),
  );
  if (c.different) {
    const list = el("ul", "cache-differences");
    c.examples.forEach((d) =>
      list.append(
        el(
          "li",
          "",
          d.cell +
            " — Saved: " +
            fmt(d.saved) +
            "; calculated: " +
            fmt(d.computed),
        ),
      ),
    );
    root.append(list);
  }
  root.append(
    el(
      "p",
      "footnote",
      "Saved results may be stale. A match is a baseline cross-check, not proof that every future scenario is correct.",
    ),
  );
}
function renderInventory() {
  if (!state.model) return;
  const t = $("cell-table");
  t.replaceChildren();
  const term = $("search").value.toLowerCase().trim(),
    sheet = $("sheet-filter").value,
    role = $("role-filter").value,
    hide = $("only-useful").checked;
  let n = 0;
  for (const c of state.model.cells) {
    if (
      (sheet && c.sheet !== sheet) ||
      (role && c.role !== role) ||
      (hide && c.role === "label") ||
      (term &&
        !(c.label + " " + c.id + " " + c.formula).toLowerCase().includes(term))
    )
      continue;
    n++;
    if (n > 600) continue;
    const row = el("tr");
    const cell = el("td");
    cell.append(el("strong", "", c.label), el("small", "", c.id));
    const val = el("td");
    val.append(
      el(
        "div",
        c.formula ? "formula" : "",
        c.formula || fmt(c.value, c.format),
      ),
    );
    if (c.error)
      val.append(el("small", "", c.error.code + " " + c.error.message));
    else if (c.formula)
      val.append(el("small", "", "Baseline: " + fmt(c.value, c.format)));
    for (const warning of c.warnings || [])
      val.append(
        el(
          "small",
          "result-warning",
          warning.message + " (" + warning.source + ")",
        ),
      );
    const ml = el("td");
    ml.append(
      el("span", "role role-" + c.role, ROLE_NAMES[c.role] || "Please check"),
    );
    if (
      c.confidence === null ||
      c.confidence === undefined ||
      c.confidence < 0.65 ||
      c.modelRole !== c.role
    )
      ml.append(el("small", "role-review", "Please check"));
    const input = el("td"),
      output = el("td");
    if (c.canInput) {
      const check = el("input");
      check.type = "checkbox";
      check.checked = state.inputs.has(c.id);
      check.setAttribute("aria-label", "Use " + c.label + " as input");
      check.addEventListener("change", () => {
        if (check.checked) {
          if (state.inputs.size >= 250) {
            check.checked = false;
            return notify("Maximum 250 editable inputs.", true);
          }
          state.inputs.add(c.id);
        } else {
          state.inputs.delete(c.id);
          state.drafts.delete(c.id);
          state.validation.delete(c.id);
          delete state.overrides[c.id];
        }
        renderStats();
        renderInputs();
        renderOutputSelectors();
        scheduleCalculation(0);
      });
      input.append(check);
    } else input.textContent = "—";
    if (c.isFormula) {
      const check = el("input");
      check.type = "checkbox";
      check.checked = state.outputs.has(c.id);
      check.setAttribute("aria-label", "Show " + c.label + " result");
      check.addEventListener("change", () => {
        if (check.checked) {
          if (state.outputs.size >= 100) {
            check.checked = false;
            return notify("Maximum 100 outputs.", true);
          }
          state.outputs.add(c.id);
        } else state.outputs.delete(c.id);
        renderOutputSelectors();
        renderGraph();
        scheduleCalculation(0);
      });
      output.append(check);
    } else output.textContent = "—";
    row.append(cell, val, ml, input, output);
    t.append(row);
  }
  $("inventory-count").textContent =
    n +
    (n > 600
      ? " matching cells; first 600 shown. Use filters to narrow the list."
      : " matching cells.");
}
["search", "sheet-filter", "role-filter", "only-useful"].forEach((id) =>
  $(id).addEventListener(id === "search" ? "input" : "change", renderInventory),
);
$("go-calc").onclick = () => show("calculator");
function fieldValue(c) {
  return state.drafts.has(c.id)
    ? state.drafts.get(c.id)
    : String(current(c) ?? "");
}
function renderInputs() {
  const root = $("inputs");
  root.replaceChildren();
  if (!state.inputs.size) {
    root.append(el("p", "footnote", "Choose editable cells in Check cells."));
    return;
  }
  for (const id of state.inputs) {
    const c = state.records.get(id);
    if (!c) continue;
    const label = el("label", "model-input");
    const title = el("span", "", c.label);
    title.append(el("small", "", c.id));
    label.append(title);
    let f;
    if (c.kind === "boolean") {
      f = el("select");
      for (const v of [true, false]) {
        const o = el("option", "", v ? "True" : "False");
        o.value = String(v);
        f.append(o);
      }
    } else {
      f = el("input");
      // Preserve incomplete numeric drafts across pages. Native number inputs
      // erase invalid intermediate text, which could otherwise become zero.
      f.type = "text";
      if (c.kind === "number") {
        f.inputMode = "decimal";
        f.autocomplete = "off";
        f.spellcheck = false;
      } else f.maxLength = 300;
    }
    f.value = fieldValue(c);
    f.dataset.cell = id;
    f.setAttribute("aria-label", c.label + " (" + c.id + ")");
    label.append(f);
    if (c.format?.includes("%"))
      label.append(el("small", "", "Enter decimal (0.1 = 10%)"));
    const error = el("small", "input-error", state.validation.get(id) || "");
    error.dataset.inputError = "";
    error.hidden = !state.validation.has(id);
    label.append(error);
    f.setAttribute("aria-invalid", String(state.validation.has(id)));
    root.append(label);
  }
}
const NUMERIC_DRAFT = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/;
function parseNumberDraft(raw) {
  const text = String(raw).trim();
  if (!text || !NUMERIC_DRAFT.test(text)) return undefined;
  const number = Number(text);
  return Number.isFinite(number) ? number : undefined;
}
function validateDrafts() {
  const values = {};
  state.validation.clear();
  for (const id of state.inputs) {
    const c = state.records.get(id);
    if (!c) continue;
    const raw = fieldValue(c);
    let value;
    if (c.kind === "boolean") {
      if (raw === "true" || raw === "false") value = raw === "true";
      else state.validation.set(id, "Choose True or False.");
    } else if (c.kind === "number") {
      value = parseNumberDraft(raw);
      if (value === undefined)
        state.validation.set(
          id,
          "Enter a finite number; blank does not mean zero.",
        );
    } else {
      value = raw;
      if (raw.length > 300)
        state.validation.set(id, "Use at most 300 characters.");
    }
    if (!state.validation.has(id) && value !== c.value) values[id] = value;
  }
  for (const f of $("inputs").querySelectorAll("[data-cell]")) {
    const message = state.validation.get(f.dataset.cell);
    f.setAttribute("aria-invalid", String(Boolean(message)));
    const error = f.parentElement.querySelector("[data-input-error]");
    if (error) {
      error.textContent = message || "";
      error.hidden = !message;
    }
  }
  return state.validation.size ? null : values;
}
function payload(override = state.overrides, outputs = [...state.outputs]) {
  return { overrides: override, outputs };
}
function scheduleCalculation(delay = 300) {
  if (!state.model || state.loading || state.expired) return;
  invalidateScenario(
    "Inputs changed. Last valid results are stale while recalculation is pending.",
  );
  const values = validateDrafts();
  if (!values) {
    markStale("Invalid or incomplete input. Last valid results are stale.");
    return;
  }
  state.overrides = values;
  const ticket = state.request;
  const model = state.model;
  state.debounce = setTimeout(() => calculate(ticket, model, values), delay);
}
async function calculate(ticket, model, values) {
  state.debounce = null;
  if (
    ticket !== state.request ||
    model !== state.model ||
    state.loading ||
    state.expired
  )
    return;
  markStale("Recalculating. Last valid results are stale.");
  setButtonBusy($("recalculate"), "Recalculating…");
  try {
    const r = await post(
      "/api/calculate/" + model.token,
      payload(values, [...state.outputs]),
    );
    if (
      ticket !== state.request ||
      model !== state.model ||
      state.loading ||
      state.expired
    )
      return;
    state.results = r.outputs;
    state.stale = false;
    state.staleReason = "";
    if ($("sensitivity-chart").dataset.stale) {
      delete $("sensitivity-chart").dataset.stale;
      $("sensitivity-chart").replaceChildren();
    }
    renderOutputs();
    renderAnalysis();
    syncActions();
  } catch (e) {
    if (ticket !== state.request || model !== state.model) return;
    if (!expireModel(e)) {
      markStale("Calculation unavailable. Last valid results are stale.");
      notify(e.message, true);
    }
  } finally {
    if (ticket === state.request && model === state.model) clearButtonBusy($("recalculate"));
  }
}
function draftChanged(e) {
  const field = e.target.closest("[data-cell]");
  if (!field || !state.inputs.has(field.dataset.cell)) return;
  if (state.drafts.get(field.dataset.cell) === field.value) return;
  state.drafts.set(field.dataset.cell, field.value);
  scheduleCalculation(300);
}
$("inputs").addEventListener("input", draftChanged);
$("inputs").addEventListener("change", draftChanged);
$("input-form").addEventListener("submit", (e) => {
  e.preventDefault();
  scheduleCalculation(0);
});
function setResetOpen(open, focus = true) {
  $("reset-confirmation").hidden = !open;
  $("reset-values").setAttribute("aria-expanded", String(open));
  if (focus) (open ? $("cancel-reset") : $("reset-values")).focus({ preventScroll: true });
}
function resetValues() {
  setResetOpen(false, !$("reset-confirmation").hidden);
  state.drafts.clear();
  state.validation.clear();
  state.overrides = {};
  renderInputs();
  scheduleCalculation(0);
}
const hasEditedValues = () => state.drafts.size > 0 || Object.keys(state.overrides).length > 0;
initHoldShortcut($("reset-values"),
  () => hasEditedValues() && !state.loading && !state.expired,
  () => {
    if (state.loading || state.expired) return;
    if (!hasEditedValues()) return resetValues();
    setResetOpen($("reset-confirmation").hidden);
  },
  resetValues,
);
$("cancel-reset").onclick = () => setResetOpen(false);
$("confirm-reset").onclick = resetValues;
$("reset-confirmation").addEventListener("keydown", (event) => {
  if (event.key === "Escape") setResetOpen(false);
});
document.addEventListener("click", (event) => {
  if (!$("reset-confirmation").hidden && !event.target.closest(".reset-control"))
    setResetOpen(false, false);
});
function renderOutputs() {
  const root = $("outputs"),
    comp = $("comparison");
  root.replaceChildren();
  comp.replaceChildren();
  if (!state.results.length) {
    root.append(
      el(
        "p",
        "footnote",
        "No outputs selected. Choose formula cells in the workbook inventory.",
      ),
    );
    return;
  }
  for (const r of state.results) {
    const box = el("article", "output");
    box.append(el("h3", "", r.label));
    box.append(
      el(
        "strong",
        r.error ? "error" : "",
        r.error ? r.error.code : fmt(r.value, r.format),
      ),
    );
    if (r.error) box.append(el("p", "", r.error.message));
    else {
      const base = el("p", "", "Original: " + fmt(r.baseline, r.format));
      if (typeof r.baseline === "number" && typeof r.value === "number") {
        const delta = r.value - r.baseline;
        if (Number.isFinite(delta) && Math.abs(delta) > 1e-9)
          base.append(
            el(
              "span",
              "delta" + (delta < 0 ? " down" : ""),
              " · " + (delta > 0 ? "+" : "") + fmt(delta, r.format),
            ),
          );
      }
      box.append(base);
    }
    for (const warning of r.warnings || []) {
      box.append(
        el(
          "p",
          "result-warning",
          "Please check: " +
            warning.message +
            " (" +
            warning.source +
            "). This value may be incomplete.",
        ),
      );
    }
    root.append(box);
    if (
      !r.error &&
      !(r.warnings || []).length &&
      typeof r.value === "number" &&
      typeof r.baseline === "number"
    ) {
      const g = el("div", "bar-group");
      g.append(el("b", "", r.label));
      const max = Math.max(Math.abs(r.value), Math.abs(r.baseline), 1e-9);
      for (const [name, v, css] of [
        ["Base", r.baseline, "bar-base"],
        ["Current", r.value, "bar-current"],
      ]) {
        const line = el("div", "bar-line"),
          track = el("div", "bar-track"),
          bar = el("div", css);
        bar.style.width = (Math.abs(v) / max) * 100 + "%";
        track.append(bar);
        line.append(
          el("span", "", name),
          track,
          el("span", "bar-value", fmt(v, r.format)),
        );
        g.append(line);
      }
      comp.append(g);
    }
  }
  if (!comp.children.length)
    comp.append(
      el("p", "footnote", "Numeric output comparisons will appear here."),
    );
}
function renderOutputSelectors() {
  const outputs = [...state.outputs]
    .map((id) => state.records.get(id))
    .filter(Boolean);
  const inputs = [...state.inputs]
    .map((id) => state.records.get(id))
    .filter((c) => c?.kind === "number");
  addOptions($("graph-target"), outputs, "Selected outputs");
  addOptions($("sensitivity-input"), inputs);
  addOptions($("sensitivity-output"), outputs);
  addOptions($("agent-input"), inputs, "Choose confirmed input");
  addOptions($("agent-target"), outputs, "All selected outputs");
  renderAgentExamples(inputs, outputs);
}
function nodeKind(id, c) {
  if (state.inputs.has(id)) return "input";
  if (state.outputs.has(id)) return "output";
  return c?.isFormula ? "intermediate" : "constant";
}
const palette = {
  input: ["#E0F2F1", "#16756B"],
  constant: ["#F1F5F9", "#64748B"],
  intermediate: ["#D7EFEC", "#0F766E"],
  output: ["#BCE2DD", "#115E59"],
};
function renderGraph() {
  if (!state.model) return;
  const target = $("graph-target").value;
  const targets = target ? [target] : [...state.outputs];
  const canvas = $("graph-canvas");
  canvas.replaceChildren();
  if (!targets.length) {
    canvas.append(el("p", "footnote", "Select formula outputs."));
    return;
  }
  const nodes = new Map(),
    edges = [];
  let truncated = false;
  const work = targets.slice(0, 30).map((id) => [id, 0]);
  while (work.length) {
    const [id, depth] = work.shift();
    if (nodes.has(id)) {
      if (depth > nodes.get(id).depth && depth < 12)
        nodes.get(id).depth = depth;
      continue;
    }
    if (nodes.size >= 70 || depth > 11) {
      truncated = true;
      continue;
    }
    const c = state.records.get(id);
    const info = c || { label: id, coordinate: id, value: null };
    nodes.set(id, { id, depth, c: info });
    for (const d of c?.references || []) {
      if (edges.length < 400) {
        edges.push([d, id]);
        work.push([d, depth + 1]);
      } else truncated = true;
    }
  }
  // Lay out sources first, then formulas by longest path through the visible DAG.
  const visibleEdges = edges.filter(([a, b]) => nodes.has(a) && nodes.has(b));
  const dependencies = new Map([...nodes.keys()].map((id) => [id, []]));
  for (const [dep, out] of visibleEdges) dependencies.get(out).push(dep);
  const levels = new Map(),
    active = new Set();
  let cycle = false;
  function rank(id) {
    if (levels.has(id)) return levels.get(id);
    if (active.has(id)) {
      cycle = true;
      return 0;
    }
    active.add(id);
    const parents = dependencies.get(id) || [];
    const r = parents.length
      ? Math.min(11, 1 + Math.max(...parents.map(rank)))
      : 0;
    active.delete(id);
    levels.set(id, r);
    return r;
  }
  for (const id of nodes.keys()) rank(id);
  const maxDepth = Math.max(...levels.values());
  const cols = new Map();
  for (const a of nodes.values()) {
    const level = levels.get(a.id);
    if (!cols.has(level)) cols.set(level, []);
    cols.get(level).push(a);
  }
  const positions = new Map();
  let h = 360;
  for (const [level, items] of cols) {
    items.sort((a, b) =>
      a.c.coordinate.localeCompare(b.c.coordinate, undefined, {
        numeric: true,
      }),
    );
    items.forEach((a, i) =>
      positions.set(a.id, { x: 28 + level * 226, y: 30 + i * 76 }),
    );
    h = Math.max(h, 70 + items.length * 76);
  }
  // Centre shorter columns vertically relative to the most populated column.
  for (const [level, items] of cols) {
    const offset = Math.max(0, Math.round((h - 70 - items.length * 76) / 2));
    for (const a of items) positions.get(a.id).y += offset;
  }
  const w = Math.max(620, maxDepth * 226 + 219);
  const drawing = svg("svg", {
    width: w,
    height: h,
    viewBox: "0 0 " + w + " " + h,
    role: "img",
    "aria-label": "Spreadsheet dependency graph",
  });
  const defs = svg("defs"),
    marker = svg("marker", {
      id: "arrow",
      viewBox: "0 0 10 10",
      refX: 9,
      refY: 5,
      markerWidth: 6,
      markerHeight: 6,
      orient: "auto-start-reverse",
    });
  marker.append(svg("path", { d: "M 0 0 L 10 5 L 0 10 z", fill: "#769383" }));
  defs.append(marker);
  drawing.append(defs);
  for (const [dep, out] of edges) {
    const a = positions.get(dep),
      b = positions.get(out);
    if (!a || !b) continue;
    const x1 = a.x + 172,
      y1 = a.y + 25,
      x2 = b.x,
      y2 = b.y + 25,
      mid = (x1 + x2) / 2;
    drawing.append(
      svg("path", {
        d:
          "M " +
          x1 +
          " " +
          y1 +
          " C " +
          mid +
          " " +
          y1 +
          ", " +
          mid +
          " " +
          y2 +
          ", " +
          x2 +
          " " +
          y2,
        stroke: "#8AA89A",
        "stroke-width": 1.3,
        fill: "none",
        "marker-end": "url(#arrow)",
      }),
    );
  }
  for (const node of nodes.values()) {
    const p = positions.get(node.id),
      kind = nodeKind(node.id, node.c),
      [fill, stroke] = palette[kind];
    const g = svg("g", {
      class: "graph-node",
      tabindex: 0,
      role: "button",
      "aria-label": ROLE_NAMES[kind] + ": " + node.c.label,
    });
    const rect = svg("rect", {
      x: p.x,
      y: p.y,
      width: 172,
      height: 50,
      rx: 5,
      fill,
      stroke,
      "stroke-width": 1,
    });
    const text = svg("text", {
      x: p.x + 10,
      y: p.y + 19,
      fill: "#2b4034",
      "font-size": 11,
      "font-weight": 600,
    });
    const shortLabel =
      node.c.label.length > 19 ? node.c.label.slice(0, 17) + "…" : node.c.label;
    text.textContent = shortLabel;
    const sub = svg("text", {
      x: p.x + 10,
      y: p.y + 36,
      fill: "#4b6856",
      "font-size": 9,
    });
    const prefixName = {
      input: "Input",
      constant: "Fixed",
      intermediate: "Step",
      output: "Result",
    }[kind];
    const cellId = node.c.coordinate || node.id;
    sub.textContent =
      prefixName +
      " · " +
      (cellId.length > 19 ? cellId.slice(0, 17) + "…" : cellId);
    g.append(rect, text, sub);
    const detail = () => {
      $("node-detail").textContent =
        ROLE_NAMES[kind] +
        ": " +
        node.id +
        " · " +
        node.c.label +
        "\n" +
        (node.c.formula ||
          (state.stale
            ? "Original value: " + fmt(node.c.value, node.c.format)
            : "Value: " + fmt(current(node.c), node.c.format))) +
        "\nReferences: " +
        (node.c.references?.join(", ") || "none");
    };
    g.addEventListener("click", detail);
    g.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        detail();
      }
    });
    drawing.append(g);
  }
  canvas.append(drawing);
  $("graph-caption").textContent =
    nodes.size +
    " nodes · " +
    visibleEdges.length +
    " visible references" +
    (cycle ? " · Circular references detected." : "") +
    (truncated
      ? " · Graph capped at 70 nodes / 12 levels. Select a single output for more clarity."
      : "");
}
$("graph-target").onchange = renderGraph;
function renderAnalysis() {
  if (!state.model) return;
  renderOutputSelectors();
  const root = $("pie-choices");
  if (state.stale || state.expired || state.loading) {
    $("pie-chart").replaceChildren(
      el("p", "footnote", state.staleReason || "Recalculate first."),
    );
    return;
  }
  const old = new Set(
    [...root.querySelectorAll("input:checked")].map((x) => x.value),
  );
  root.replaceChildren();
  for (const r of state.results) {
    if (
      r.error ||
      (r.warnings || []).length ||
      typeof r.value !== "number" ||
      r.value < 0
    )
      continue;
    const label = el("label", "tick"),
      check = el("input");
    check.type = "checkbox";
    check.value = r.id;
    check.checked = old.has(r.id);
    check.onchange = () => {
      $("confirm-pie").checked = false;
      drawPie();
    };
    label.append(
      check,
      el("span", "", r.label + " — " + fmt(r.value, r.format)),
    );
    root.append(label);
  }
  drawPie();
}
function inferredUnit(result) {
  const f = result.format || "",
    label = result.label.toLowerCase(),
    match = label.match(/\(([^)]+)\)\s*$/);
  if (match) return match[1].replace(/\s+/g, "");
  if (f.includes("%") || label.includes("%")) return "%";
  if (f.includes("₹") || label.includes("₹")) return "₹";
  if (f.includes("$")) return "$";
  if (f.includes("€")) return "€";
  if (f.includes("£")) return "£";
  return null;
}
function hasSelectedAncestor(id, selected) {
  const visited = new Set(),
    queue = [...(state.records.get(id)?.references || [])];
  while (queue.length) {
    const ref = queue.pop();
    if (visited.has(ref)) continue;
    visited.add(ref);
    if (ref !== id && selected.has(ref)) return true;
    queue.push(...(state.records.get(ref)?.references || []));
  }
  return false;
}
$("confirm-pie").onchange = () => drawPie();
function drawPie() {
  if (state.stale || state.expired || state.loading) {
    $("pie-chart").replaceChildren(
      el("p", "footnote", state.staleReason || "Recalculate first."),
    );
    return;
  }
  const wanted = new Set(
      [...$("pie-choices").querySelectorAll("input:checked")].map(
        (x) => x.value,
      ),
    ),
    list = state.results.filter(
      (r) =>
        wanted.has(r.id) &&
        !r.error &&
        !(r.warnings || []).length &&
        typeof r.value === "number" &&
        r.value >= 0,
    ),
    total = list.reduce((s, r) => s + r.value, 0),
    root = $("pie-chart");
  root.replaceChildren();
  if (list.length < 2 || !Number.isFinite(total) || total <= 0) {
    root.append(
      el("p", "footnote", "Select at least two comparable positive outputs."),
    );
    return;
  }
  const units = new Set(list.map(inferredUnit).filter(Boolean));
  if (units.size > 1) {
    root.append(
      el(
        "p",
        "footnote",
        "Different units detected. Select only values with the same unit.",
      ),
    );
    return;
  }
  if (list.some((r) => hasSelectedAncestor(r.id, wanted))) {
    root.append(
      el(
        "p",
        "footnote",
        "Selected outputs depend on one another. Choose separate components to avoid double counting.",
      ),
    );
    return;
  }
  if (list.length > 8) {
    root.append(
      el(
        "p",
        "footnote",
        "Select up to eight categories for a readable chart.",
      ),
    );
    return;
  }
  if (!$("confirm-pie").checked) {
    root.append(
      el(
        "p",
        "footnote",
        "Confirm that the selected values represent comparable, non-overlapping parts.",
      ),
    );
    return;
  }
  const chart = svg("svg", {
    viewBox: "0 0 360 218",
    "aria-label": "Selected values pie chart",
    role: "img",
  });
  const cs = [
    "#5B46A3",
    "#9077CF",
    "#B4A4E4",
    "#483580",
    "#C6B9ED",
    "#7C62B4",
    "#A590D2",
    "#67518F",
  ];
  let angle = -Math.PI / 2;
  for (const [i, r] of list.entries()) {
    const portion = r.value / total;
    if (portion <= 0) continue;
    const next = angle + portion * Math.PI * 2;
    const color = cs[i % cs.length];
    if (portion >= 0.999999)
      chart.append(svg("circle", { cx: 86, cy: 90, r: 71, fill: color }));
    else {
      const a = [86 + 71 * Math.cos(angle), 90 + 71 * Math.sin(angle)],
        b = [86 + 71 * Math.cos(next), 90 + 71 * Math.sin(next)];
      chart.append(
        svg("path", {
          d:
            "M 86 90 L " +
            a.join(" ") +
            " A 71 71 0 " +
            (portion > 0.5 ? 1 : 0) +
            " 1 " +
            b.join(" ") +
            " Z",
          fill: color,
          stroke: "white",
          "stroke-width": 1.4,
        }),
      );
    }
    angle = next;
  }
  chart.append(svg("circle", { cx: 86, cy: 90, r: 41, fill: "white" }));
  const t = svg("text", {
    x: 86,
    y: 88,
    "text-anchor": "middle",
    "font-size": 9,
    fill: "#516457",
  });
  t.textContent = "Selected";
  const v = svg("text", {
    x: 86,
    y: 103,
    "text-anchor": "middle",
    "font-size": 14,
    "font-weight": 700,
    fill: "#54418F",
  });
  v.textContent = list.length + " values";
  chart.append(t, v);
  list.slice(0, 8).forEach((r, i) => {
    chart.append(
      svg("rect", {
        x: 179,
        y: 21 + i * 21,
        width: 8,
        height: 8,
        fill: cs[i % cs.length],
        rx: 1,
      }),
    );
    const t = svg("text", {
      x: 193,
      y: 29 + i * 21,
      "font-size": 10,
      fill: "#415346",
    });
    t.textContent =
      (r.label.length > 19 ? r.label.slice(0, 17) + "…" : r.label) +
      " " +
      ((100 * r.value) / total).toFixed(1) +
      "%";
    chart.append(t);
  });
  root.append(chart);
}
function sensitivitySelectionChanged() {
  state.sensitivityTicket++;
  clearButtonBusy($("run-sensitivity"));
  $("sensitivity-chart").replaceChildren();
  syncActions();
}
$("sensitivity-input").onchange = sensitivitySelectionChanged;
$("sensitivity-output").onchange = sensitivitySelectionChanged;
$("run-sensitivity").onclick = async () => {
  if (!canUseScenario()) return;
  const input = $("sensitivity-input").value,
    output = $("sensitivity-output").value;
  const c = state.records.get(input),
    outputRecord = state.records.get(output);
  if (!input || !output || !c || !outputRecord)
    return notify("Select a numeric input and calculated output.", true);
  const original = current(c);
  if (typeof original !== "number" || !Number.isFinite(original))
    return notify("Select an input with a valid numerical value.", true);
  if (original === 0)
    return notify(
      "A zero input has no percentage sensitivity range. Use an explicit assistant what-if value instead.",
      true,
    );
  const model = state.model,
    ticket = ++state.sensitivityTicket;
  const overrides = { ...state.overrides };
  const btn = $("run-sensitivity");
  const active = () =>
    model === state.model &&
    ticket === state.sensitivityTicket &&
    !state.stale &&
    !state.expired &&
    !state.loading;
  btn.disabled = true;
  setButtonBusy(btn, "Completed 0 of 5", 0);
  $("sensitivity-chart").replaceChildren(
    el("p", "footnote", "Calculating five scenarios…"),
  );
  try {
    const samples = [];
    for (const factor of [0.8, 0.9, 1, 1.1, 1.2]) {
      if (!active()) return;
      const val = original * factor;
      if (!Number.isFinite(val))
        throw Error("Sensitivity input exceeds the numeric range.");
      const r = await post(
        "/api/calculate/" + model.token,
        payload({ ...overrides, [input]: val }, [output]),
      );
      if (!active()) return;
      if (r.outputs[0]?.warnings?.length)
        throw Error(
          "Please check empty linked cells before charting this incomplete output.",
        );
      if (
        r.outputs[0]?.error ||
        typeof r.outputs[0]?.value !== "number" ||
        !Number.isFinite(r.outputs[0].value)
      )
        throw Error(
          "Sensitivity output is not numeric or contains a formula error.",
        );
      samples.push([val, r.outputs[0].value]);
      setButtonBusy(btn, "Completed " + samples.length + " of 5", samples.length * 20);
    }
    if (active()) {
      drawSensitivity(samples, c, outputRecord);
      notify("Sensitivity calculation completed across five scenarios.");
    }
  } catch (e) {
    if (active() && !expireModel(e)) {
      $("sensitivity-chart").replaceChildren(el("p", "footnote", e.message));
      notify(e.message, true);
    }
  } finally {
    if (active()) {
      clearButtonBusy(btn);
      btn.disabled = false;
    }
  }
};
function drawSensitivity(samples, i, o) {
  const root = $("sensitivity-chart");
  root.replaceChildren();
  const w = 400,
    h = 200,
    left = 68,
    right = 20,
    top = 20,
    bottom = 38;
  const ys = samples.map((s) => s[1]),
    lo = Math.min(...ys),
    hi = Math.max(...ys),
    pad = (hi - lo) * 0.08 || Math.max(Math.abs(hi) * 0.02, 1),
    min = lo - pad,
    max = hi + pad;
  if (!Number.isFinite(max - min) || max <= min) {
    root.append(
      el("p", "footnote", "The numeric range is too large to chart reliably."),
    );
    return;
  }
  const pts = samples.map((s, k) => [
    left + (k * (w - left - right)) / 4,
    top + ((max - s[1]) / (max - min)) * (h - top - bottom),
  ]);
  const chart = svg("svg", {
    viewBox: "0 0 " + w + " " + h,
    role: "img",
    "aria-label": "Five-scenario sensitivity chart",
  });
  for (let k = 0; k < 4; k++) {
    const y = top + (k * (h - top - bottom)) / 3;
    chart.append(
      svg("line", { x1: left, y1: y, x2: w - right, y2: y, stroke: "#E8E2F1" }),
    );
    const t = svg("text", {
      x: left - 7,
      y: y + 4,
      "text-anchor": "end",
      "font-size": 9,
      fill: "#5b6e61",
    });
    t.textContent = fmt(max - (k * (max - min)) / 3, o.format);
    chart.append(t);
  }
  chart.append(
    svg("polyline", {
      points: pts.map((p) => p.join(",")).join(" "),
      stroke: "#6E56B3",
      fill: "none",
      "stroke-width": 2.5,
    }),
  );
  pts.forEach((p, k) => {
    chart.append(
      svg("circle", {
        cx: p[0],
        cy: p[1],
        r: 4,
        fill: "#6E56B3",
        stroke: "white",
        "stroke-width": 1,
      }),
    );
    const t = svg("text", {
      x: p[0],
      y: h - 12,
      "text-anchor": "middle",
      "font-size": 9,
      fill: "#5c7061",
    });
    t.textContent = fmt(samples[k][0], i.format);
    chart.append(t);
  });
  root.append(chart);
  for (const [x, y] of samples) {
    root.append(
      el("p", "footnote", fmt(x, i.format) + ": " + fmt(y, o.format)),
    );
  }
}
$("agent-demo").onclick = () => loadDemo("transport");
api("/health")
  .then((h) => {
    if (h.externalConfigured) {
      $("agent-mode").textContent = "Local tools, optional LLM";
      $("external-consent").hidden = false;
      $("agent-privacy").textContent =
        "External narration is optional; verified tool results remain visible.";
    }
  })
  .catch(() => {});
function cancelAgentAction(clearAnswer = true) {
  state.agentTicket++;
  clearButtonBusy($("agent-run"));
  clearButtonBusy($("ask-assistant"));
  syncActions();
  proposedAgentOverride = null;
  $("agent-apply").hidden = true;
  if (clearAnswer) {
    $("assistant-answer").hidden = true;
    $("agent-steps").replaceChildren();
  }
}
function showScenarioControls(
  action,
  input = "",
  target = "",
  resetPrevious = true,
) {
  if (resetPrevious) cancelAgentAction();
  activeAgentAction = action;
  $("scenario-tools").hidden = false;
  $("agent-value").parentElement.hidden = action === "sensitivity";
  $("agent-run").textContent =
    action === "sensitivity" ? "Run 5 scenarios" : "Run calculation";
  if (input && state.inputs.has(input)) $("agent-input").value = input;
  if (target && state.outputs.has(target)) $("agent-target").value = target;
  if (action === "what_if") $("agent-value").value = "";
  $("agent-input").focus();
}
function renderAgentExamples(inputs, outputs) {
  const root = $("agent-examples");
  root.replaceChildren();
  const input = inputs[0],
    output = outputs[0];
  const add = (label, fn) => {
    const button = el("button", "agent-example", label);
    button.type = "button";
    button.addEventListener("click", fn);
    root.append(button);
  };
  if (output) {
    add("Explain " + output.label, () =>
      runAssistant("explain", false, { target: output.id }),
    );
    if (input)
      add("What if " + input.label + " changes?", () =>
        showScenarioControls("what_if", input.id, output.id),
      );
    else
      add("Trace " + output.label, () =>
        runAssistant("trace", false, { target: output.id }),
      );
    if (input && typeof output.value === "number" && Number.isFinite(output.value)) {
      const goal = Number((output.value === 0 ? 100 : output.value * 1.2).toPrecision(6));
      add("Find a way to reach " + output.label + " = " + goal, () => {
        $("question").value = "How can I change " + output.label + " to " + goal + "?";
        runAssistant();
      });
    } else if (input) {
      add("Sensitivity of " + output.label + " to " + input.label, () => {
        showScenarioControls("sensitivity", input.id, output.id);
        runAssistant("sensitivity", true);
      });
    } else add("Check saved Excel values", () => runAssistant("verify"));
  } else {
    add("Inspect workbook", () => runAssistant("inspect"));
    add("Check saved Excel values", () => runAssistant("verify"));
    add("Choose a result to explain", () => show("workspace"));
  }
}
function setAgentProposal(changes, token, ticket) {
  const entries = Object.entries(changes || {});
  if (
    entries.length &&
    entries.every(
      ([id, v]) =>
        state.inputs.has(id) &&
        state.records.get(id)?.kind === "number" &&
        typeof v === "number" &&
        Number.isFinite(v),
    )
  ) {
    proposedAgentOverride = { changes: Object.fromEntries(entries), token, ticket };
    $("agent-apply").hidden = false;
    return true;
  }
  return false;
}
function renderGoalOptions(root, result, token, ticket, active) {
  const options = result.goalOptions || [];
  if (!options.length) return;
  const panel = el("div", "goal-options");
  panel.append(el("h3", "", "Verified alternatives"), el("p", "", "Select one to preview all results. Nothing changes until you apply it."));
  const choiceList = el("div", "goal-choice-list");
  const preview = el("div", "goal-preview");
  preview.hidden = true;
  const buttons = [];
  const precision = (v) => typeof v === "number" && Number.isFinite(v)
    ? new Intl.NumberFormat("en-IN", {maximumSignificantDigits: 15}).format(v)
    : String(v);
  for (const option of options) {
    const button = el("button", "goal-choice");
    button.type = "button";
    button.setAttribute("aria-pressed", "false");
    button.append(
      el("strong", "", option.label),
      el("span", "", precision(option.current) + " → " + precision(option.value)),
      el("small", "", (result.goalTarget?.label || "Result") + " = " + precision(option.actual)),
    );
    button.addEventListener("click", () => {
      if (!active() || !setAgentProposal(option.proposedOverride, token, ticket)) return;
      buttons.forEach((b) => b.setAttribute("aria-pressed", String(b === button)));
      preview.replaceChildren(el("h4", "", "Selected scenario"));
      for (const [id, value] of Object.entries(option.proposedOverride)) {
        const record = state.records.get(id);
        preview.append(el("p", "goal-input-change", (record?.label || id) + ": " + precision(value)));
      }
      const details = el("div", "goal-preview-results");
      for (const r of option.results || []) {
        const row = el("div", "goal-preview-row");
        row.append(
          el("span", "", r.label),
          el("strong", "", r.error ? r.error.code : fmt(r.value, r.format)),
        );
        if (r.warnings?.length) {
          row.append(el("small", "result-warning", r.warnings.map(w => w.message).join("; ")));
        }
        details.append(row);
      }
      preview.append(details);
      preview.hidden = false;
    });
    buttons.push(button);
    choiceList.append(button);
  }
  panel.append(choiceList, preview);
  root.append(panel);
}
async function runAssistant(
  action = null,
  fromControls = false,
  explicit = {},
) {
  if (!canUseScenario()) return;
  cancelAgentAction();
  if (!fromControls) $("scenario-tools").hidden = true;
  const token = state.model.token,
    ticket = state.agentTicket;
  const question = action ? "" : $("question").value.trim();
  const input = explicit.input || (fromControls ? $("agent-input").value : "");
  const target =
    explicit.target || (fromControls ? $("agent-target").value : "");
  const req = {
    ...payload({ ...state.overrides }),
    inputs: [...state.inputs],
    question,
    allowExternal: $("allow-external").checked,
  };
  if (action) req.action = action;
  if (input) req.input = input;
  if (target) req.target = target;
  if (fromControls && action === "what_if") {
    const value = parseNumberDraft($("agent-value").value);
    if (value === undefined) {
      notify(
        "Enter a valid numeric what-if value; blank does not mean zero.",
        true,
      );
      $("agent-value").focus();
      return;
    }
    req.value = value;
  }
  if (!action && !question)
    return notify("Ask a question or choose an assistant action.", true);
  const output = $("assistant-answer"),
    steps = $("agent-steps");
  output.hidden = false;
  output.textContent = "Running verified workbook tools…";
  steps.replaceChildren();
  $("agent-apply").hidden = true;
  proposedAgentOverride = null;
  const active = () =>
    ticket === state.agentTicket &&
    state.model?.token === token &&
    !state.stale &&
    !state.expired &&
    !state.loading;
  const busyButton = $(fromControls ? "agent-run" : "ask-assistant");
  setButtonBusy(busyButton, "Calculating…");
  busyButton.disabled = true;
  try {
    const result = await post("/api/assistant/" + token, req);
    if (!active()) return;
    clearButtonBusy(busyButton);
    syncActions();
    output.replaceChildren(
      el(
        "strong",
        "agent-answer-label",
        result.mode === "generative"
          ? "Optional LLM narration"
          : "Local tool result",
      ),
      el("div", "answer-body", result.answer),
    );
    if (result.verifiedAnswer)
      output.append(
        el("hr"),
        el("strong", "", "Verified numeric tool output"),
        el("div", "answer-body", result.verifiedAnswer),
      );
    for (const [i, step] of (result.steps || []).entries()) {
      const row = el("div", "agent-step");
      const info = el("div", "step-info");
      info.append(el("b", "", step.label), el("small", "", step.summary));
      row.append(el("span", "step-number", String(i + 1)), info);
      steps.append(row);
    }
    if (result.needsInput || result.needsValue)
      showScenarioControls(
        action === "sensitivity" ? "sensitivity" : "what_if",
        req.input,
        req.target,
        false,
      );
    if (result.proposedOverride)
      setAgentProposal(result.proposedOverride, token, ticket);
    renderGoalOptions(output, result, token, ticket, active);

  } catch (err) {
    if (active() && !expireModel(err)) output.textContent = err.message;
  } finally {
    if (active()) {
      clearButtonBusy(busyButton);
      syncActions();
    }
  }
}
document.querySelectorAll("[data-agent]").forEach((b) =>
  b.addEventListener("click", () => {
    const action = b.dataset.agent;
    if (action === "what_if" || action === "sensitivity")
      showScenarioControls(action);
    else {
      $("scenario-tools").hidden = true;
      runAssistant(action);
    }
  }),
);
["question", "agent-value"].forEach((id) =>
  $(id).addEventListener("input", () => cancelAgentAction()),
);
["agent-input", "agent-target", "allow-external"].forEach((id) =>
  $(id).addEventListener("change", () => cancelAgentAction()),
);
$("assistant-form").onsubmit = (e) => {
  e.preventDefault();
  runAssistant();
};
$("agent-run").onclick = () => runAssistant(activeAgentAction, true);
$("agent-apply").onclick = () => {
  if (!canUseScenario()) return;
  if (
    !proposedAgentOverride ||
    proposedAgentOverride.token !== state.model.token ||
    proposedAgentOverride.ticket !== state.agentTicket
  )
    return;
  for (const [id, value] of Object.entries(proposedAgentOverride.changes))
    state.drafts.set(id, String(value));
  $("agent-apply").hidden = true;
  show("calculator");
  renderInputs();
  scheduleCalculation(0);
};
$("download").onclick = () => {
  if (!canUseScenario()) return;
  const safe = (v) => {
    let s = String(v ?? "");
    if (typeof v === "string" && /^[\s]*[=+\-@]/.test(s)) s = "'" + s;
    return '"' + s.replace(/"/g, '""') + '"';
  };
  const rows = [
    ["Worksheet cell", "Output", "Baseline", "Current", "Status"],
    ...state.results.map((r) => [
      r.id,
      r.label,
      r.baseline,
      r.value,
      r.error?.code ||
        (r.warnings?.length
          ? r.warnings.map((w) => w.message + " (" + w.source + ")").join("; ")
          : "OK"),
    ]),
  ];
  const blob = new Blob(
    [rows.map((row) => row.map(safe).join(",")).join("\r\n")],
    { type: "text/csv;charset=utf-8" },
  );
  const url = URL.createObjectURL(blob);
  const a = el("a");
  a.href = url;
  a.download = "excelflow-scenario.csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 500);
};
