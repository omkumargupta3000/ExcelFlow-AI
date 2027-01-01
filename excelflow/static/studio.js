const $ = (id) => document.getElementById(id);
const state = {
  model: null,
  records: new Map(),
  inputs: new Set(),
  outputs: new Set(),
  overrides: {},
  results: [],
  request: 0,
  primaryFile: null,
  companionFiles: [],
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
    throw Error("Server returned an unexpected response.");
  }
  if (!r.ok) throw Error(data.error || "Request failed");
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
function show(page) {
  $("agent-dock").hidden = !["workspace", "assistant"].includes(page);
  document
    .querySelectorAll(".page")
    .forEach((e) => e.classList.toggle("active", e.id === page));
  document.querySelectorAll(".nav-item").forEach((e) => {
    e.classList.toggle("active", e.dataset.page === page);
    e.setAttribute("aria-current", e.dataset.page === page ? "page" : "false");
  });
  if (state.model) {
    if (page === "calculator") {
      renderInputs();
      renderOutputs();
    }
    if (page === "graph") renderGraph();
    if (page === "analysis") renderAnalysis();
  }
  window.scrollTo({ top: 0, behavior: "instant" });
}
document
  .querySelectorAll(".nav-item")
  .forEach((b) => b.addEventListener("click", () => show(b.dataset.page)));
function replaceChildren(e, children) {
  e.replaceChildren(...children);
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
async function setModel(m) {
  const old = state.model;
  state.model = m;
  state.records = new Map(m.cells.map((x) => [x.id, x]));
  state.inputs = new Set(m.inputs);
  state.outputs = new Set(m.outputs);
  state.overrides = {};
  $("confirm-pie").checked = false;
  state.results = m.outputs.map((id) => {
    const c = state.records.get(id);
    return { ...c, baseline: c.value };
  });
  state.request++;
  agentTicket++;
  $("agent-value").value = "";
  if (old)
    fetch("/api/workbook/" + old.token, { method: "DELETE" }).catch(() => {});
  $("file-title").textContent = m.name;
  $("agent-empty").hidden = true;
  $("agent-ready").hidden = false;
  $("assistant-answer").hidden = true;
  $("agent-steps").replaceChildren();
  $("agent-apply").hidden = true;
  $("scenario-tools").hidden = true;
  $("question").value = "";
  $("welcome").hidden = true;
  $("loaded").hidden = false;
  $("download").disabled = false;
  document.querySelectorAll("[data-empty]").forEach((e) => (e.hidden = true));
  document.querySelectorAll("[data-ready]").forEach((e) => (e.hidden = false));
  $("search").value = "";
  $("role-filter").value = "";
  $("only-useful").checked = true;
  $("sheet-filter").replaceChildren();
  const all = el("option", "", "All worksheets");
  all.value = "";
  $("sheet-filter").append(all);
  m.sheets.forEach((s) => {
    const op = el("option", "", s);
    op.value = s;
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
  const w = $("warnings");
  w.hidden = !m.warnings.length;
  $("warning-list").replaceChildren();
  m.warnings
    .slice(0, 60)
    .forEach((w) =>
      $("warning-list").append(
        el("li", "", w.cell + " · " + w.code + " — " + w.message),
      ),
    );
  const ml = m.ml || {};
  $("ml-details").textContent = ml.trained
    ? "Random Forest • " +
      ml.train_workbooks +
      " synthetic training workbooks • " +
      ml.holdout_workbooks +
      " held-out workbooks • " +
      (100 * ml.holdout_f1_macro).toFixed(1) +
      "% macro F1 (synthetic holdout)"
    : "Rule-based fallback; trained artifact unavailable.";
  $("footer-ml").textContent = ml.trained
    ? "Trained classifier • exact calculation for supported formulas"
    : "Deterministic calculation • no macro execution";
  show("workspace");
  notify(
    m.warnings.length
      ? "Workbook loaded. Review " +
          m.warnings.length +
          " calculation issue(s)."
      : "Workbook parsed successfully. Review suggested inputs and outputs.",
  );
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
  notify("Inspecting workbook formulas and linked dependencies…");
  const form = new FormData();
  form.append("file", file);
  companions.forEach((f) => form.append("companions", f));
  try {
    await setModel(await api("/api/upload", { method: "POST", body: form }));
    state.primaryFile = file;
    state.companionFiles = companions;
    $("top-companion").disabled = false;
  } catch (e) {
    notify(e.message, true);
  }
  $("file").value = "";
  $("companion-file").value = "";
}
$("file").addEventListener("change", (e) => upload(e.target.files[0], []));
$("companion-file").addEventListener("change", (e) => {
  if (!state.primaryFile) return;
  const companions = [...e.target.files];
  upload(state.primaryFile, companions);
});
$("top-companion").onclick = () => $("companion-file").click();
$("browse").onclick = $("top-upload").onclick = () => $("file").click();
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
  if (name) document.querySelector('[data-demo="' + name + '"]').click();
};
document.querySelectorAll("[data-demo]").forEach((b) =>
  b.addEventListener("click", async () => {
    notify("Opening illustrative sample workbook…");
    try {
      await setModel(await post("/api/demo/" + b.dataset.demo, {}));
      state.primaryFile = null;
      state.companionFiles = [];
      $("top-companion").disabled = true;
    } catch (e) {
      notify(e.message, true);
    }
  }),
);
function renderLinkedCheck(links) {
  const root = $("linked-check");
  root.replaceChildren();
  if (
    !links ||
    (!links.supplied.length && !links.required.length && !links.unresolved)
  ) {
    root.hidden = true;
    return;
  }
  root.hidden = false;
  root.append(el("h2", "", "Linked workbooks"));
  root.append(
    el(
      "p",
      "",
      "Supplied companions: " +
        (links.supplied.join(", ") || "none") +
        " · Metadata references: " +
        (links.required.join(", ") || "none") +
        " · Unresolved output/dependency cells: " +
        links.unresolved +
        ".",
    ),
  );
  if (links.unresolved)
    root.append(
      el(
        "p",
        "footnote",
        "Use + Linked files to add the missing named .xlsx workbook(s). All companion files must be selected together. Missing references never use stale Excel caches.",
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
}
function renderStats() {
  const m = state.model;
  const vals = [
    ["Populated cells", m.stats.cells],
    ["Formula cells", m.stats.formulas],
    ["Confirmed inputs", state.inputs.size],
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
    ml.append(el("span", "role role-" + c.role, c.role));
    ml.append(
      el(
        "small",
        "",
        c.confidence === null
          ? "rule based"
          : Math.round(c.confidence * 100) +
              "% ML confidence" +
              (c.modelRole !== c.role ? " · adjusted" : ""),
      ),
    );
    const input = el("td"),
      output = el("td");
    if (c.canInput && c.role !== "label") {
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
          delete state.overrides[c.id];
        }
        renderStats();
        renderInputs();
        renderOutputSelectors();
      });
      input.append(check);
    } else if (c.canInput) {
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
          delete state.overrides[c.id];
        }
        renderStats();
        renderInputs();
        renderOutputSelectors();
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
        calculate();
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
$("go-calc").onclick = () => {
  show("calculator");
  calculate();
};
function renderInputs() {
  const root = $("inputs");
  root.replaceChildren();
  if (!state.inputs.size) {
    root.append(
      el("p", "footnote", "Select editable cells in the Workbook inventory."),
    );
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
        const o = el("option", "", v ? "TRUE" : "FALSE");
        o.value = String(v);
        f.append(o);
      }
      f.value = String(current(c));
    } else {
      f = el("input");
      f.type = c.kind === "number" ? "number" : "text";
      if (f.type === "number") f.step = "any";
      f.required = true;
      f.maxLength = 300;
      f.value = current(c);
    }
    f.dataset.cell = id;
    label.append(f);
    if (c.format?.includes("%"))
      label.append(el("small", "", "Enter decimal (0.1 = 10%)"));
    root.append(label);
  }
}
function readFields() {
  const values = {};
  for (const f of $("inputs").querySelectorAll("[data-cell]")) {
    const id = f.dataset.cell,
      c = state.records.get(id);
    const v =
      c.kind === "boolean"
        ? f.value === "true"
        : c.kind === "number"
          ? Number(f.value)
          : f.value;
    if (v !== c.value) values[id] = v;
  }
  return values;
}
function payload(override = state.overrides, outputs = [...state.outputs]) {
  return { overrides: override, outputs };
}
async function calculate() {
  if (!state.model) return;
  const ticket = ++state.request;
  const model = state.model;
  try {
    $("run-status").textContent = "Calculating…";
    const r = await post("/api/calculate/" + model.token, payload());
    if (ticket !== state.request || model !== state.model) return;
    state.results = r.outputs;
    renderOutputs();
    renderAnalysis();
    $("run-status").textContent = "Calculation complete";
  } catch (e) {
    if (ticket === state.request) {
      $("run-status").textContent = "Calculation unavailable";
      notify(e.message, true);
    }
  }
}
$("input-form").addEventListener("submit", (e) => {
  e.preventDefault();
  state.overrides = readFields();
  calculate();
});
$("reset-values").onclick = () => {
  state.overrides = {};
  renderInputs();
  calculate();
};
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
        if (Math.abs(delta) > 1e-9)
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
}
function nodeKind(id, c) {
  if (state.inputs.has(id)) return "input";
  if (state.outputs.has(id)) return "output";
  return c?.isFormula ? "intermediate" : "constant";
}
const palette = {
  input: ["#D9EDDF", "#357751"],
  constant: ["#F4E9CF", "#A17A33"],
  intermediate: ["#E1ECF2", "#497A8C"],
  output: ["#84B69C", "#225F44"],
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
      "aria-label": node.c.label,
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
    text.textContent =
      node.c.label.length > 22 ? node.c.label.slice(0, 20) + "…" : node.c.label;
    const sub = svg("text", {
      x: p.x + 10,
      y: p.y + 36,
      fill: "#4b6856",
      "font-size": 9,
    });
    sub.textContent =
      node.id.length > 28 ? node.id.slice(0, 26) + "…" : node.id;
    g.append(rect, text, sub);
    const detail = () => {
      $("node-detail").textContent =
        node.id +
        " · " +
        node.c.label +
        "\n" +
        (node.c.formula || "Value: " + fmt(current(node.c), node.c.format)) +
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
  if (list.length < 2 || total <= 0) {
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
    "#306f53",
    "#7ea68d",
    "#B58C4B",
    "#5D8A9C",
    "#B4C5A3",
    "#CB7C50",
    "#79908C",
    "#8F7A9F",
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
  t.textContent = "SELECTED";
  const v = svg("text", {
    x: 86,
    y: 103,
    "text-anchor": "middle",
    "font-size": 14,
    "font-weight": 700,
    fill: "#285c43",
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
$("run-sensitivity").onclick = async () => {
  const input = $("sensitivity-input").value,
    output = $("sensitivity-output").value,
    c = state.records.get(input);
  if (!input || !output || !c)
    return notify("Select a numeric input and calculated output.", true);
  const original = Number(current(c));
  if (!Number.isFinite(original)) return;
  const btn = $("run-sensitivity");
  btn.disabled = true;
  try {
    const samples = [];
    for (const factor of [0.8, 0.9, 1, 1.1, 1.2]) {
      const val = original * factor;
      const r = await post(
        "/api/calculate/" + state.model.token,
        payload({ ...state.overrides, [input]: val }, [output]),
      );
      if (r.outputs[0]?.warnings?.length)
        throw Error(
          "Please check empty linked cells before charting this incomplete output.",
        );
      if (r.outputs[0]?.error || typeof r.outputs[0]?.value !== "number")
        throw Error(
          "Sensitivity output is not numeric or contains a formula error.",
        );
      samples.push([val, r.outputs[0].value]);
    }
    drawSensitivity(samples, c, state.records.get(output));
    notify("Sensitivity calculation completed across five scenarios.");
  } catch (e) {
    notify(e.message, true);
  } finally {
    btn.disabled = false;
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
      svg("line", { x1: left, y1: y, x2: w - right, y2: y, stroke: "#dce5da" }),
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
      stroke: "#326f50",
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
        fill: "#326f50",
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
      el("p", "footnote", fmt(x, i.format) + " → " + fmt(y, o.format)),
    );
  }
}
let activeAgentAction = "what_if",
  proposedAgentOverride = null,
  agentTicket = 0;
$("agent-demo").onclick = () =>
  document.querySelector('[data-demo="transport"]').click();
api("/health")
  .then((h) => {
    if (h.externalConfigured) {
      $("agent-mode").textContent = "Local tools · optional LLM";
      $("external-consent").hidden = false;
      $("agent-privacy").textContent =
        "External narration is optional; verified tool results remain visible.";
    }
  })
  .catch(() => {});
function showScenarioControls(action) {
  activeAgentAction = action;
  $("scenario-tools").hidden = false;
  $("agent-value").parentElement.hidden = action === "sensitivity";
  $("agent-run").textContent =
    action === "sensitivity" ? "Run 5 scenarios" : "Run calculation";
  $("agent-input").focus();
}
async function runAssistant(action = null, fromControls = false) {
  if (!state.model) return;
  const token = state.model.token,
    ticket = ++agentTicket;
  const question = $("question").value.trim(),
    input = $("agent-input").value,
    target = $("agent-target").value;
  const req = {
    ...payload(),
    inputs: [...state.inputs],
    question,
    allowExternal: $("allow-external").checked,
  };
  if (action) req.action = action;
  if (fromControls) {
    if (input) req.input = input;
    if (target) req.target = target;
    if (action === "what_if" && $("agent-value").value !== "")
      req.value = Number($("agent-value").value);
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
  try {
    const result = await post("/api/assistant/" + token, req);
    if (ticket !== agentTicket || state.model?.token !== token) return;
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
      row.append(
        el("span", "step-number", String(i + 1).padStart(2, "0")),
        el("div", "step-info"),
      );
      const info = row.lastChild;
      info.append(el("b", "", step.label), el("small", "", step.summary));
      steps.append(row);
    }
    if (result.needsInput || result.needsValue)
      showScenarioControls(
        action === "sensitivity" ? "sensitivity" : "what_if",
      );
    if (result.proposedOverride) {
      proposedAgentOverride = result.proposedOverride;
      $("agent-apply").hidden = false;
    }
  } catch (err) {
    if (ticket === agentTicket) output.textContent = err.message;
  }
}
document.querySelectorAll("[data-agent]").forEach(
  (b) =>
    (b.onclick = () => {
      const action = b.dataset.agent;
      if (action === "what_if" || action === "sensitivity")
        showScenarioControls(action);
      else {
        $("scenario-tools").hidden = true;
        runAssistant(action);
      }
    }),
);
$("assistant-form").onsubmit = (e) => {
  e.preventDefault();
  runAssistant();
};
$("agent-run").onclick = () => runAssistant(activeAgentAction, true);
$("agent-apply").onclick = () => {
  if (!proposedAgentOverride) return;
  Object.assign(state.overrides, proposedAgentOverride);
  $("agent-apply").hidden = true;
  show("calculator");
  renderInputs();
  calculate();
};
$("download").onclick = () => {
  if (!state.model) return;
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
