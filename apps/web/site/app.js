// pycorr web app: plain JavaScript, no framework.
//
// Python runs in the browser through Pyodide. The page talks to pycorr only
// through bridge.py, passing JSON text both ways. Forms are generated from each
// model's describe(), so new models need no changes here.
//
// Two tabs: Simple (any model's rate, or all models compared) and Advanced
// (polarization curves, for models built from electrode kinetics).

const PYODIDE_INDEX = "https://cdn.jsdelivr.net/pyodide/v314.0.7/full/";

const $ = (id) => document.getElementById(id);

let api; // { catalog, run, compare, polarization }, set once Python has loaded
let models = []; // each model's describe() output plus "validation"
let standardConditions = {}; // what the fields start with (bridge.STANDARD_CONDITIONS)
const values = {}; // current form values by input name, shared between models and tabs

// The Advanced tab's own inputs, rendered like a model's.
const SWEEP_SPECS = [
  {
    name: "low_v",
    type: "number",
    required: false,
    label: "Lowest potential",
    unit: "V vs SHE",
    hint: "Leave blank to start 0.7 V below the corrosion potential.",
  },
  {
    name: "high_v",
    type: "number",
    required: false,
    label: "Highest potential",
    unit: "V vs SHE",
    hint: "Leave blank to end 0.3 V above the corrosion potential.",
  },
];

// ---------- start-up ----------

async function start() {
  try {
    setStatus("Loading Python… (about 10 MB the first time; cached after that)");
    // loadPyodide is defined by the pyodide.js script tag in index.html.
    const pyodide = await loadPyodide({ indexURL: PYODIDE_INDEX });

    setStatus("Loading pycorr…");
    const config = await fetchJSON("config.json");
    // The wheel's name stays the same between deploys, so fetch it ourselves,
    // checking for a newer copy, rather than let the browser reuse an old one.
    const wheel = await fetch(config.wheel, { cache: "no-cache" });
    if (!wheel.ok) throw new Error(`${config.wheel}: HTTP ${wheel.status}`);
    pyodide.unpackArchive(await wheel.arrayBuffer(), "wheel");
    pyodide.FS.writeFile("/home/pyodide/bridge.py", await fetchText("bridge.py"));
    const bridge = pyodide.pyimport("bridge");
    api = {
      catalog: () => JSON.parse(bridge.catalog()),
      run: (id, inputs) => JSON.parse(bridge.run(id, JSON.stringify(inputs))),
      compare: (inputs) => JSON.parse(bridge.compare(JSON.stringify(inputs))),
      polarization: (id, inputs, sweep) =>
        JSON.parse(bridge.polarization(id, JSON.stringify(inputs), JSON.stringify(sweep))),
    };

    const catalog = api.catalog();
    models = catalog.models;
    standardConditions = catalog.standard_conditions;
    $("version").textContent = `pycorr ${catalog.version}`;
    setStatus("");
    $("app").hidden = false; // before setUp, so a shared link's result can scroll into view
    setUp(readHash());
  } catch (error) {
    console.error(error);
    setStatus(`Couldn't start: ${error.message}. Check your internet connection and reload the page.`, true);
  }
}

// "no-cache" still uses the browser's copy, but only after the server confirms
// it is current, so a new deploy is never mixed with old files.
async function fetchText(path) {
  const response = await fetch(path, { cache: "no-cache" });
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  return response.text();
}

async function fetchJSON(path) {
  return JSON.parse(await fetchText(path));
}

function setStatus(text, isError = false) {
  const status = $("status");
  status.textContent = text;
  status.hidden = !text;
  status.classList.toggle("error", isError);
}

// One model form: a model dropdown, its description, its fields and an error line.
function modelForm(prefix, choices, extraSpecs = []) {
  const ids = (name) => $(`${prefix}${name}`);
  const form = {
    select: ids("model"),
    fields: ids("fields"),
    error: ids("form-error"),
    choices,
    model: () => choices.find((m) => m.id === form.select.value),
    specs: () => [...form.model().inputs, ...extraSpecs],
    show() {
      const model = form.model();
      ids("model-description").textContent = chem(model.description);
      ids("model-reference").textContent = chem(model.reference);
      ids("model-validation").textContent = `${model.validation}.`;
      form.fields.replaceChildren(...form.specs().map((spec) => renderField(spec, prefix)));
      showFieldErrors(form, {});
    },
  };
  for (const model of choices) form.select.append(new Option(model.name, model.id));
  return form;
}

let simple;
let advanced;

function setUp(fromHash) {
  simple = modelForm("", models);
  advanced = modelForm("adv-", models.filter((m) => m.polarization), SWEEP_SPECS);
  // A shared link restores exactly what was shared; otherwise start from the standard conditions,
  // so Calculate works straight away.
  Object.assign(values, fromHash.model ? fromHash.values : standardConditions);
  const tab = fromHash.mode === "advanced" ? "advanced" : "simple";
  const form = tab === "advanced" ? advanced : simple;
  if (form.choices.some((m) => m.id === fromHash.model)) form.select.value = fromHash.model;

  simple.select.addEventListener("change", () => {
    simple.show();
    clearResults();
  });
  advanced.select.addEventListener("change", () => {
    advanced.show();
    clearCurves();
  });
  $("inputs").addEventListener("submit", (event) => {
    event.preventDefault();
    calculate();
  });
  $("compare").addEventListener("click", compareAll);
  $("adv-inputs").addEventListener("submit", (event) => {
    event.preventDefault();
    plotCurves();
  });
  $("adv-download").addEventListener("click", downloadCSV);
  for (const prefix of ["", "adv-"]) {
    $(`${prefix}clear`).addEventListener("click", () => resetValues({}));
    $(`${prefix}standard`).addEventListener("click", () => resetValues(standardConditions));
  }
  setUpTabs();

  simple.show();
  if (advanced.choices.length) advanced.show();
  showTab(tab, false);
  if (fromHash.model) (tab === "advanced" ? plotCurves : calculate)(); // a shared link shows its result
}

// ---------- tabs ----------

const TABS = ["simple", "advanced"];

function setUpTabs() {
  for (const name of TABS) {
    const tab = $(`tab-${name}`);
    tab.addEventListener("click", () => showTab(name));
    tab.addEventListener("keydown", (event) => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
      if (!step) return;
      const next = TABS[(TABS.indexOf(name) + step + TABS.length) % TABS.length];
      showTab(next);
      $(`tab-${next}`).focus();
    });
  }
}

function showTab(name, updateHash = true) {
  for (const other of TABS) {
    const selected = other === name;
    const tab = $(`tab-${other}`);
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    $(`view-${other}`).hidden = !selected;
  }
  // Values typed on one tab carry over: redraw the fields from them.
  if (name === "advanced" && advanced.choices.length) advanced.show();
  if (name === "simple") simple.show();
  if (updateHash) history.replaceState(null, "", name === "advanced" ? "#mode=advanced" : "#");
}

// Clear every field (or fill in the standard conditions) on both tabs, and the results.
function resetValues(start) {
  for (const name of Object.keys(values)) delete values[name];
  Object.assign(values, start);
  clearResults();
  clearCurves();
  const advancedTab = $("tab-advanced").getAttribute("aria-selected") === "true";
  showTab(advancedTab ? "advanced" : "simple");
  const form = advancedTab ? advanced : simple;
  form.fields.querySelector("input, select")?.focus();
}

// ---------- the form ----------

function renderField(spec, prefix) {
  const id = `${prefix}input-${spec.name}`;
  const wrapper = document.createElement("div");
  wrapper.className = "field";
  wrapper.dataset.name = spec.name;

  const label = document.createElement("label");
  label.htmlFor = id;
  const labelText = document.createElement("span");
  labelText.className = "field-label";
  const { name, explanation } = splitLabel(spec.label);
  labelText.textContent = chem(spec.unit ? `${name} (${spec.unit})` : name);
  label.append(labelText);
  if (!spec.required && spec.type === "number") {
    const optional = document.createElement("span");
    optional.className = "optional";
    optional.textContent = "optional";
    label.append(" ", optional);
  }

  let control;
  if (spec.type === "boolean") {
    control = document.createElement("input");
    control.type = "checkbox";
    control.checked = values[spec.name] ?? spec.default ?? false;
    control.addEventListener("change", () => (values[spec.name] = control.checked));
    wrapper.classList.add("checkbox");
  } else if (spec.type === "choice") {
    control = document.createElement("select");
    for (const choice of spec.choices) control.append(new Option(CHOICE_LABELS[choice] ?? humanize(choice), choice));
    control.value = values[spec.name] ?? spec.default ?? spec.choices[0];
    control.addEventListener("change", () => (values[spec.name] = control.value));
  } else {
    control = document.createElement("input");
    control.type = "text"; // not "number": browsers silently discard text they can't parse
    control.inputMode = "decimal";
    control.autocomplete = "off";
    control.value = values[spec.name] ?? spec.default ?? "";
    control.required = spec.required;
    control.addEventListener("input", () => (values[spec.name] = control.value));
  }
  control.id = id;
  control.name = spec.name;

  const hint = document.createElement("p");
  hint.className = "hint";
  hint.id = `${id}-hint`;
  hint.textContent = chem(spec.hint ?? [explanation, describeLimits(spec)].filter(Boolean).join(" "));

  const error = document.createElement("p");
  error.className = "field-error";
  error.id = `${id}-error`;
  error.hidden = true;

  control.setAttribute("aria-describedby", `${hint.id} ${error.id}`);
  if (spec.type === "boolean") {
    label.prepend(control, " ");
    wrapper.append(label, hint, error);
  } else {
    wrapper.append(label, control, hint, error);
  }
  return wrapper;
}

// "pH (leave blank to ...)" -> name "pH", explanation "Leave blank to ...."
function splitLabel(label) {
  const match = label.match(/^(.*?) \((.*)\)$/);
  if (!match) return { name: label, explanation: "" };
  return { name: match[1], explanation: sentence(match[2]) };
}

function describeLimits(spec) {
  if (spec.type !== "number") return "";
  const parts = [];
  if (spec.above != null) parts.push(`above ${spec.above}`);
  if (spec.minimum != null) parts.push(`at least ${spec.minimum}`);
  if (spec.maximum != null) parts.push(`no more than ${spec.maximum}`);
  let text = parts.length ? `Must be ${parts.join(" and ")}.` : "";
  if (spec.recommended) {
    const [low, high] = spec.recommended;
    text += `${text ? " " : ""}Recommended: ${low} to ${high}.`;
  }
  return text;
}

// Inputs for one model, from the stored values, in the types pycorr expects.
function inputsFor(specs) {
  const inputs = {};
  for (const spec of specs) {
    const value = values[spec.name] ?? spec.default;
    if (value === undefined || value === null) continue;
    if (spec.type === "number") {
      const text = String(value).trim();
      if (text === "") continue;
      const number = Number(text);
      inputs[spec.name] = Number.isFinite(number) ? number : text; // pycorr reports non-numbers
    } else {
      inputs[spec.name] = value;
    }
  }
  return inputs;
}

function showFieldErrors(form, errors) {
  const unplaced = [];
  for (const wrapper of form.fields.children) {
    const message = errors[wrapper.dataset.name];
    const error = wrapper.querySelector(".field-error");
    const control = wrapper.querySelector("input, select");
    error.hidden = !message;
    error.textContent = message ? capitalize(message) + "." : "";
    control.toggleAttribute("aria-invalid", Boolean(message));
  }
  const fieldNames = new Set([...form.fields.children].map((w) => w.dataset.name));
  for (const [name, message] of Object.entries(errors)) {
    if (!fieldNames.has(name)) unplaced.push(`${name}: ${message}`);
  }
  showFormError(form, unplaced.join("; "));
  const first = form.fields.querySelector("[aria-invalid]");
  if (first) first.focus();
}

function showFormError(form, text) {
  form.error.textContent = text;
  form.error.hidden = !text;
}

// ---------- Simple tab ----------

function calculate() {
  const model = simple.model();
  const inputs = inputsFor(model.inputs);
  const response = api.run(model.id, inputs);
  clearResults();
  showFieldErrors(simple, response.errors ?? {});
  if (!response.ok) {
    if (response.message) showFormError(simple, response.message);
    return;
  }
  writeHash({ model: model.id, ...inputs });
  showResult(response.result);
}

function compareAll() {
  // Every input of every model, first definition of each name winning.
  const specs = new Map();
  for (const model of models) for (const spec of model.inputs) if (!specs.has(spec.name)) specs.set(spec.name, spec);
  const response = api.compare(inputsFor([...specs.values()]));
  clearResults();
  showFieldErrors(simple, {});
  if (!response.ok) {
    showFieldErrors(simple, response.errors);
    return;
  }
  const rows = models.map((model) => {
    const row = document.createElement("tr");
    const result = response.results[model.id];
    const notes = result ? result.warnings.map(sentence).join(" ") : sentence(response.skipped[model.id]);
    row.append(cell(model.name, "th"), cell(result ? format(result.rate_mm_per_year) : "–"), cell(notes));
    if (!result) row.classList.add("skipped");
    return row;
  });
  $("comparison-rows").replaceChildren(...rows);
  $("results-empty").hidden = true;
  $("comparison").hidden = false;
  revealResults("results-heading");
}

function showResult(result) {
  $("rate-mm").textContent = format(result.rate_mm_per_year);
  $("rate-mpy").textContent = format(result.rate_mpy);
  showWarnings($("warnings"), result.warnings);
  $("components").replaceChildren(
    ...Object.entries(result.components).map(([name, value]) => {
      const row = document.createElement("tr");
      row.append(cell(humanize(name), "th"), cell(format(value)));
      return row;
    }),
  );
  $("results-empty").hidden = true;
  $("result").hidden = false;
  revealResults("results-heading");
}

function showWarnings(list, warnings) {
  list.replaceChildren(
    ...warnings.map((text) => {
      const item = document.createElement("li");
      item.textContent = sentence(text);
      return item;
    }),
  );
}

// On a phone the results sit below the form; bring them into view.
function revealResults(headingId) {
  if (matchMedia("(max-width: 800px)").matches) {
    $(headingId).scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

function clearResults() {
  $("result").hidden = true;
  $("comparison").hidden = true;
  $("results-empty").hidden = false;
}

// ---------- Advanced tab: polarization curves ----------

let curves = null; // the last plotted result, for the chart, table and CSV

function plotCurves() {
  const model = advanced.model();
  const inputs = inputsFor(model.inputs);
  const sweep = inputsFor(SWEEP_SPECS);
  clearCurves();
  // Sweep values are checked here: they are not model inputs, so pycorr never sees text.
  const sweepErrors = {};
  for (const [name, value] of Object.entries(sweep)) {
    if (typeof value !== "number") sweepErrors[name] = "must be a number";
  }
  const response = Object.keys(sweepErrors).length
    ? { ok: false, errors: sweepErrors }
    : api.polarization(model.id, inputs, sweep);
  showFieldErrors(advanced, response.errors ?? {});
  if (!response.ok) {
    if (response.message) showFormError(advanced, response.message);
    return;
  }
  const rate = api.run(model.id, inputs).result;
  writeHash({ mode: "advanced", model: model.id, ...inputs, ...sweep });
  curves = { ...response.result, model, rate };
  showCurves();
}

function clearCurves() {
  curves = null;
  $("adv-result").hidden = true;
  $("adv-empty").hidden = false;
}

// Each reaction keeps its colour whichever others are present (H₂S reduction
// appears only with H₂S). Unknown reactions take the free slots in order.
const REACTION_SLOTS = {
  h_reduction_a_m2: 1,
  h2co3_reduction_a_m2: 2,
  h2o_reduction_a_m2: 3,
  iron_dissolution_a_m2: 4,
  h2s_reduction_a_m2: 5,
};
const SLOT_COUNT = 5;
const slotColour = (slot) => (slot <= SLOT_COUNT ? `var(--series-${slot})` : "var(--muted)");

// Every plotted line: the reactions, then the totals. Reactions take the
// categorical colours by name; the totals are drawn in ink.
function seriesOf(result) {
  const taken = new Set(Object.values(REACTION_SLOTS));
  let nextFree = 1;
  const slotOf = (name) => {
    if (REACTION_SLOTS[name]) return REACTION_SLOTS[name];
    while (taken.has(nextFree)) nextFree += 1;
    taken.add(nextFree);
    return nextFree;
  };
  const reactions = [
    ...Object.entries(result.cathodic).map(([name, current]) => ({ name, current, kind: "cathodic" })),
    ...Object.entries(result.anodic).map(([name, current]) => ({ name, current, kind: "anodic" })),
  ].map((s) => ({
    ...s,
    label: humanize(s.name.replace(/_a_m2$/, "")),
    colour: slotColour(slotOf(s.name)),
    dashed: true,
  }));
  return [
    ...reactions,
    {
      name: "total_cathodic_a_m2",
      label: "Total cathodic",
      current: result.total_cathodic_a_m2,
      colour: "var(--muted)",
    },
    {
      name: "net_a_m2",
      label: "Net current",
      current: result.net_a_m2.map(Math.abs),
      colour: "var(--text)",
      wide: true,
    },
  ];
}

function showCurves() {
  const result = curves;
  const series = seriesOf(result);
  $("adv-ecorr").textContent = format(result.corrosion_potential_v);
  $("adv-icorr").textContent = format(result.corrosion_current_a_m2);
  $("adv-rate").textContent = format(result.rate.rate_mm_per_year);
  showWarnings($("adv-warnings"), result.warnings);

  $("adv-legend").replaceChildren(
    ...series.map((s) => {
      const item = document.createElement("li");
      item.append(lineKey(s), document.createTextNode(s.label));
      return item;
    }),
  );
  renderTable(result, series);
  $("adv-empty").hidden = true;
  $("adv-result").hidden = false; // before drawing, so the chart can measure its width
  drawChart();
  revealResults("adv-results-heading");
}

function lineKey(s) {
  const svg = svgElement("svg", { width: 28, height: 10, "aria-hidden": "true", class: "line-key" });
  svg.append(svgElement("line", lineStyle(s, { x1: 1, y1: 5, x2: 27, y2: 5 })));
  return svg;
}

function lineStyle(s, attributes = {}) {
  return {
    ...attributes,
    stroke: s.colour,
    "stroke-width": s.wide ? 2.5 : 2,
    "stroke-dasharray": s.dashed ? "5 4" : "none",
    "stroke-linecap": "round",
    fill: "none",
  };
}

function renderTable(result, series) {
  const head = document.createElement("tr");
  head.append(colHeader("Potential (V vs SHE)"));
  for (const s of series) head.append(colHeader(s.name === "net_a_m2" ? "Net current, signed (A/m²)" : `${s.label} (A/m²)`));
  $("adv-table-head").replaceChildren(head);
  $("adv-table-rows").replaceChildren(
    ...result.potentials_v.map((e, k) => {
      const row = document.createElement("tr");
      row.append(cell(format(e), "th"));
      for (const s of series) row.append(cell(format(s.name === "net_a_m2" ? result.net_a_m2[k] : s.current[k])));
      return row;
    }),
  );
}

function colHeader(text) {
  const th = document.createElement("th");
  th.scope = "col";
  th.textContent = text;
  return th;
}

function downloadCSV() {
  if (!curves) return;
  const series = seriesOf(curves);
  const header = ["potential_v_she", ...series.map((s) => (s.name === "net_a_m2" ? "net_signed_a_m2" : s.name))];
  const lines = [header.join(",")];
  curves.potentials_v.forEach((e, k) => {
    const row = [e, ...series.map((s) => (s.name === "net_a_m2" ? curves.net_a_m2[k] : s.current[k]))];
    lines.push(row.map((v) => String(v)).join(","));
  });
  const blob = new Blob([lines.join("\n") + "\n"], { type: "text/csv" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = `pycorr-${curves.model.id}-polarization.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 0);
}

// ---------- the chart: potential (y) against log current density (x) ----------

const SVG_NS = "http://www.w3.org/2000/svg";

function svgElement(tag, attributes = {}) {
  const element = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
  return element;
}

// Decades shown: from 3 below the corrosion current to where the cathodic total ends, at most 9.
function currentDomain(result) {
  const icorr = Math.log10(result.corrosion_current_a_m2);
  const low = Math.floor(icorr) - 3;
  const top = Math.ceil(Math.log10(Math.max(...result.total_cathodic_a_m2)));
  const high = Math.min(Math.max(top, Math.ceil(icorr) + 2, low + 4), low + 9);
  return [low, high];
}

function potentialTicks(low, high) {
  const step = [0.05, 0.1, 0.2, 0.25, 0.5, 1].find((s) => (high - low) / s <= 8) ?? 1;
  const ticks = [];
  for (let t = Math.ceil(low / step - 1e-9) * step; t <= high + 1e-9; t += step) ticks.push(Number(t.toFixed(3)));
  return ticks;
}

function decadeLabel(k) {
  return k >= -3 && k <= 4 ? format(10 ** k) : `1e${k}`;
}

function drawChart() {
  const result = curves;
  const series = seriesOf(result);
  const box = $("adv-chart");
  const width = Math.max(box.clientWidth, 280);
  const height = Math.round(Math.min(Math.max(width * 0.72, 300), 480));
  const m = { left: 56, right: 12, top: 12, bottom: 44 };
  const plotW = width - m.left - m.right;
  const plotH = height - m.top - m.bottom;
  const [xLow, xHigh] = currentDomain(result);
  const potentials = result.potentials_v;
  const eLow = potentials[0];
  const eHigh = potentials[potentials.length - 1];
  const x = (logI) => m.left + ((logI - xLow) / (xHigh - xLow)) * plotW;
  const y = (e) => m.top + ((eHigh - e) / (eHigh - eLow)) * plotH;

  const svg = svgElement("svg", {
    width,
    height,
    viewBox: `0 0 ${width} ${height}`,
    role: "img",
    "aria-label": `Polarization curves from ${format(eLow)} to ${format(eHigh)} V vs SHE; corrosion point at ${format(result.corrosion_potential_v)} V and ${format(result.corrosion_current_a_m2)} A/m². The table below lists every value.`,
  });
  const clip = svgElement("clipPath", { id: "plot-area" });
  clip.append(svgElement("rect", { x: m.left, y: m.top, width: plotW, height: plotH }));
  svg.append(clip);

  // Grid and axes, recessive.
  const grid = svgElement("g", { class: "grid" });
  // Label every decade if they fit (about 44 px each), else every second or third.
  const labelEvery = Math.ceil(44 / (plotW / (xHigh - xLow)));
  for (let k = xLow; k <= xHigh; k++) {
    grid.append(svgElement("line", { x1: x(k), x2: x(k), y1: m.top, y2: m.top + plotH }));
    if ((k - xLow) % labelEvery) continue;
    const label = svgElement("text", { x: x(k), y: m.top + plotH + 16, "text-anchor": "middle", class: "tick" });
    label.textContent = decadeLabel(k);
    svg.append(label);
  }
  for (const t of potentialTicks(eLow, eHigh)) {
    grid.append(svgElement("line", { x1: m.left, x2: m.left + plotW, y1: y(t), y2: y(t) }));
    const label = svgElement("text", { x: m.left - 6, y: y(t) + 4, "text-anchor": "end", class: "tick" });
    label.textContent = t.toFixed(2);
    svg.append(label);
  }
  svg.prepend(grid);
  svg.append(svgElement("rect", { x: m.left, y: m.top, width: plotW, height: plotH, class: "frame" }));
  const xTitle = svgElement("text", { x: m.left + plotW / 2, y: height - 6, "text-anchor": "middle", class: "axis-title" });
  xTitle.textContent = "Current density (A/m², log scale)";
  const yTitle = svgElement("text", {
    x: -(m.top + plotH / 2),
    y: 14,
    transform: "rotate(-90)",
    "text-anchor": "middle",
    class: "axis-title",
  });
  yTitle.textContent = "Potential (V vs SHE)";
  svg.append(xTitle, yTitle);

  // Lines: a gap wherever a current is too small for a log axis.
  const lines = svgElement("g", { "clip-path": "url(#plot-area)" });
  const floor = 10 ** (xLow - 2);
  for (const s of series) {
    let d = "";
    let pen = "M";
    s.current.forEach((i, k) => {
      if (!(i > floor)) {
        pen = "M";
        return;
      }
      d += `${pen}${x(Math.log10(i)).toFixed(1)},${y(potentials[k]).toFixed(1)}`;
      pen = "L";
    });
    lines.append(svgElement("path", { d, ...lineStyle(s) }));
  }
  svg.append(lines);

  // The corrosion point, ringed in the surface colour so it reads over the lines.
  const cx = x(Math.log10(result.corrosion_current_a_m2));
  const cy = y(result.corrosion_potential_v);
  svg.append(svgElement("circle", { cx, cy, r: 5, class: "corrosion-point" }));
  // Below and right of the point is clear: the anodic line rises and the cathodic lines fall away.
  const tag = svgElement("text", { x: cx + 10, y: cy + 20, "text-anchor": "start", class: "point-label" });
  tag.textContent = "Corrosion point";
  svg.append(tag);

  // Hover and keyboard readout: a horizontal hairline at the nearest potential.
  const hair = svgElement("line", { x1: m.left, x2: m.left + plotW, class: "hairline", visibility: "hidden" });
  svg.append(hair);
  const tip = $("adv-tooltip");
  let index = null;
  // pointerX: where the reader is looking, so the tooltip goes to the other side.
  const show = (k, pointerX = cx) => {
    index = Math.max(0, Math.min(potentials.length - 1, k));
    const e = potentials[index];
    hair.setAttribute("y1", y(e));
    hair.setAttribute("y2", y(e));
    hair.setAttribute("visibility", "visible");
    const title = document.createElement("p");
    title.className = "tooltip-title";
    title.textContent = `${format(e)} V vs SHE`;
    const rows = series.map((s) => {
      const row = document.createElement("p");
      const value = document.createElement("strong");
      value.textContent = format(s.name === "net_a_m2" ? result.net_a_m2[index] : s.current[index]);
      row.append(lineKey(s), value, document.createTextNode(` ${s.label}`));
      return row;
    });
    const unit = document.createElement("p");
    unit.className = "tooltip-unit";
    unit.textContent = "A/m²";
    tip.replaceChildren(title, ...rows, unit);
    tip.hidden = false;
    const top = Math.min(Math.max(y(e) - tip.offsetHeight / 2, 0), height - tip.offsetHeight);
    const left = pointerX > m.left + plotW / 2 ? pointerX - tip.offsetWidth - 16 : pointerX + 16;
    tip.style.top = `${top}px`;
    tip.style.left = `${Math.min(Math.max(left, 0), width - tip.offsetWidth)}px`;
  };
  const hide = () => {
    hair.setAttribute("visibility", "hidden");
    tip.hidden = true;
  };
  const nearest = (clientY) => {
    const rect = svg.getBoundingClientRect();
    const e = eHigh - ((clientY - rect.top - m.top) / plotH) * (eHigh - eLow);
    return Math.round(((e - eLow) / (eHigh - eLow)) * (potentials.length - 1));
  };
  svg.addEventListener("pointermove", (event) => {
    show(nearest(event.clientY), event.clientX - svg.getBoundingClientRect().left);
  });
  svg.addEventListener("pointerleave", hide);
  svg.tabIndex = 0;
  svg.addEventListener("focus", () => show(index ?? potentials.indexOf(closestTo(potentials, result.corrosion_potential_v))));
  svg.addEventListener("blur", hide);
  svg.addEventListener("keydown", (event) => {
    const step = { ArrowUp: 1, ArrowDown: -1, PageUp: 10, PageDown: -10 }[event.key];
    if (step === undefined) return;
    event.preventDefault();
    show((index ?? 0) + step);
  });

  box.replaceChildren(svg, tip);
  hide();
}

function closestTo(list, target) {
  return list.reduce((best, v) => (Math.abs(v - target) < Math.abs(best - target) ? v : best));
}

// Redraw at the new width (text stays its real size, unlike a scaled image).
let lastWidth = 0;
new ResizeObserver((entries) => {
  const width = Math.round(entries[0].contentRect.width);
  if (curves && width !== lastWidth && !$("adv-result").hidden) {
    lastWidth = width;
    drawChart();
  }
}).observe($("adv-chart"));

// ---------- shareable links: #model=...&name=value ----------

function writeHash(entries) {
  const params = new URLSearchParams();
  for (const [name, value] of Object.entries(entries)) params.set(name, String(value));
  history.replaceState(null, "", `#${params}`);
}

function readHash() {
  const params = new URLSearchParams(location.hash.slice(1));
  const result = { model: params.get("model"), mode: params.get("mode"), values: {} };
  for (const [name, value] of params) {
    if (name === "model" || name === "mode") continue;
    result.values[name] = value === "true" ? true : value === "false" ? false : value;
  }
  return result;
}

// ---------- formatting ----------

const UNITS = [
  ["_mm_per_year", "mm/year"],
  ["_a_m2", "A/m²"],
  ["_v_she", "V vs SHE"],
  ["_mol_l", "mol/L"],
  ["_bar", "bar"],
  ["_c", "°C"],
  ["_pa", "Pa"],
];
const WORDS = { co2: "CO₂", ph: "pH", st52: "St-52", h: "H⁺", h2co3: "H₂CO₃", h2o: "H₂O", h2s: "H₂S" };

const CHOICE_LABELS = {
  st52: "St-52",
  quenched_tempered: "Quenched and tempered",
  rotating_cylinder: "Rotating cylinder",
};

const SUBSCRIPTS = "₀₁₂₃₄₅₆₇₈₉";

// Chemical formulas with real subscripts: "H2CO3" -> "H₂CO₃", "H+" -> "H⁺".
function chem(text) {
  return text
    .replace(/H2CO3|FeCO3|Fe3O4|H2S|H2O|CO2/g, (formula) => formula.replace(/\d/g, (d) => SUBSCRIPTS[d]))
    .replace(/\bH\+/g, "H⁺");
}

// Capitalized, with a full stop, and formulas subscripted.
function sentence(text) {
  const trimmed = text.trim();
  if (!trimmed) return "";
  return chem(capitalize(trimmed) + (/[.!?]$/.test(trimmed) ? "" : "."));
}

// "co2_fugacity_bar" -> "CO₂ fugacity (bar)"; "quenched_tempered" -> "Quenched tempered"
function humanize(name) {
  let unit = "";
  for (const [suffix, label] of UNITS) {
    if (name.endsWith(suffix)) {
      name = name.slice(0, -suffix.length);
      unit = ` (${label})`;
      break;
    }
  }
  const [first, ...rest] = name.split("_");
  // Words with fixed spelling (pH, CO₂) are never capitalized.
  const words = [WORDS[first] ?? capitalize(first), ...rest.map((word) => WORDS[word] ?? word)];
  return words.join(" ") + unit;
}

function capitalize(text) {
  if (!text || text.startsWith("pH")) return text; // pH is never capitalized
  return text[0].toUpperCase() + text.slice(1);
}

function format(value) {
  if (value === 0) return "0";
  const size = Math.abs(value);
  if (size >= 1e5 || size < 1e-3) return value.toExponential(3);
  return String(Number(value.toPrecision(4)));
}

function cell(text, tag = "td") {
  const element = document.createElement(tag);
  if (tag === "th") element.scope = "row";
  element.textContent = text;
  return element;
}

start();
