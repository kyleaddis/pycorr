// pycorr web app: plain JavaScript, no framework.
//
// Python runs in the browser through Pyodide. The page talks to pycorr only
// through bridge.py, passing JSON text both ways. Forms are generated from each
// model's describe(), so new models need no changes here.

const PYODIDE_INDEX = "https://cdn.jsdelivr.net/pyodide/v314.0.7/full/";

const $ = (id) => document.getElementById(id);

let api; // { catalog, run, compare }, set once Python has loaded
let models = []; // each model's describe() output plus "validation"
const values = {}; // current form values by input name, shared between models

// ---------- start-up ----------

async function start() {
  try {
    setStatus("Loading Python… (first visit downloads about 10 MB)");
    // loadPyodide is defined by the pyodide.js script tag in index.html.
    const pyodide = await loadPyodide({ indexURL: PYODIDE_INDEX });

    setStatus("Loading pycorr…");
    const config = await fetchJSON("config.json");
    await pyodide.loadPackage(new URL(config.wheel, location.href).href);
    pyodide.FS.writeFile("/home/pyodide/bridge.py", await fetchText("bridge.py"));
    const bridge = pyodide.pyimport("bridge");
    api = {
      catalog: () => JSON.parse(bridge.catalog()),
      run: (id, inputs) => JSON.parse(bridge.run(id, JSON.stringify(inputs))),
      compare: (inputs) => JSON.parse(bridge.compare(JSON.stringify(inputs))),
    };

    const catalog = api.catalog();
    models = catalog.models;
    $("version").textContent = `pycorr ${catalog.version}`;
    setStatus("");
    $("app").hidden = false; // before setUp, so a shared link's result can scroll into view
    setUp(readHash());
  } catch (error) {
    console.error(error);
    setStatus(`Could not start: ${error.message}. Check your connection and reload the page.`, true);
  }
}

async function fetchText(path) {
  const response = await fetch(path);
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

function setUp(fromHash) {
  const select = $("model");
  for (const model of models) select.append(new Option(model.name, model.id));
  Object.assign(values, fromHash.values);
  if (models.some((m) => m.id === fromHash.model)) select.value = fromHash.model;

  select.addEventListener("change", () => {
    showModel();
    clearResults();
  });
  $("inputs").addEventListener("submit", (event) => {
    event.preventDefault();
    calculate();
  });
  $("compare").addEventListener("click", compareAll);

  showModel();
  if (fromHash.model) calculate(); // a shared link shows its result straight away
}

// ---------- the form ----------

function currentModel() {
  return models.find((m) => m.id === $("model").value);
}

function showModel() {
  const model = currentModel();
  $("model-description").textContent = model.description;
  $("model-reference").textContent = model.reference;
  $("model-validation").textContent = model.validation;
  $("fields").replaceChildren(...model.inputs.map(renderField));
  showFormError("");
}

function renderField(spec) {
  const id = `input-${spec.name}`;
  const wrapper = document.createElement("div");
  wrapper.className = "field";
  wrapper.dataset.name = spec.name;

  const label = document.createElement("label");
  label.htmlFor = id;
  const labelText = document.createElement("span");
  labelText.className = "field-label";
  labelText.textContent = spec.unit ? `${spec.label} (${spec.unit})` : spec.label;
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
    for (const choice of spec.choices) control.append(new Option(humanize(choice), choice));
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
  hint.textContent = describeLimits(spec);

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

function describeLimits(spec) {
  if (spec.type !== "number") return "";
  const parts = [];
  if (spec.above !== null) parts.push(`more than ${spec.above}`);
  if (spec.minimum !== null) parts.push(`at least ${spec.minimum}`);
  if (spec.maximum !== null) parts.push(`at most ${spec.maximum}`);
  let text = parts.length ? `Must be ${parts.join(" and ")}.` : "";
  if (spec.recommended) {
    const [low, high] = spec.recommended;
    text += `${text ? " " : ""}Recommended range: ${low} to ${high}.`;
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

function showFieldErrors(errors) {
  const unplaced = [];
  for (const wrapper of $("fields").children) {
    const message = errors[wrapper.dataset.name];
    const error = wrapper.querySelector(".field-error");
    const control = wrapper.querySelector("input, select");
    error.hidden = !message;
    error.textContent = message ? capitalize(message) + "." : "";
    control.toggleAttribute("aria-invalid", Boolean(message));
  }
  const fieldNames = new Set([...$("fields").children].map((w) => w.dataset.name));
  for (const [name, message] of Object.entries(errors)) {
    if (!fieldNames.has(name)) unplaced.push(`${name}: ${message}`);
  }
  showFormError(unplaced.join("; "));
  const first = $("fields").querySelector("[aria-invalid]");
  if (first) first.focus();
}

function showFormError(text) {
  $("form-error").textContent = text;
  $("form-error").hidden = !text;
}

// ---------- calculating ----------

function calculate() {
  const model = currentModel();
  const inputs = inputsFor(model.inputs);
  const response = api.run(model.id, inputs);
  clearResults();
  showFieldErrors(response.errors ?? {});
  if (!response.ok) {
    if (response.message) showFormError(response.message);
    return;
  }
  writeHash(model.id, inputs);
  showResult(response.result);
}

function compareAll() {
  // Every input of every model, first definition of each name winning.
  const specs = new Map();
  for (const model of models) for (const spec of model.inputs) if (!specs.has(spec.name)) specs.set(spec.name, spec);
  const response = api.compare(inputsFor([...specs.values()]));
  clearResults();
  showFieldErrors({});
  if (!response.ok) {
    showFieldErrors(response.errors);
    return;
  }
  const rows = models.map((model) => {
    const row = document.createElement("tr");
    const result = response.results[model.id];
    const notes = result ? result.warnings.join(" ") : `Not run: ${response.skipped[model.id]}`;
    row.append(cell(model.name, "th"), cell(result ? format(result.rate_mm_per_year) : "–"), cell(notes));
    if (!result) row.classList.add("skipped");
    return row;
  });
  $("comparison-rows").replaceChildren(...rows);
  $("results-empty").hidden = true;
  $("comparison").hidden = false;
  revealResults();
}

function showResult(result) {
  $("rate-mm").textContent = format(result.rate_mm_per_year);
  $("rate-mpy").textContent = format(result.rate_mpy);
  $("warnings").replaceChildren(
    ...result.warnings.map((text) => {
      const item = document.createElement("li");
      item.textContent = text;
      return item;
    }),
  );
  $("components").replaceChildren(
    ...Object.entries(result.components).map(([name, value]) => {
      const row = document.createElement("tr");
      row.append(cell(humanize(name), "th"), cell(format(value)));
      return row;
    }),
  );
  $("results-empty").hidden = true;
  $("result").hidden = false;
  revealResults();
}

// On a phone the results sit below the form; bring them into view.
function revealResults() {
  if (matchMedia("(max-width: 800px)").matches) {
    $("results-heading").scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

function clearResults() {
  $("result").hidden = true;
  $("comparison").hidden = true;
  $("results-empty").hidden = false;
}

// ---------- shareable links: #model=...&name=value ----------

function writeHash(modelId, inputs) {
  const params = new URLSearchParams({ model: modelId });
  for (const [name, value] of Object.entries(inputs)) params.set(name, String(value));
  history.replaceState(null, "", `#${params}`);
}

function readHash() {
  const params = new URLSearchParams(location.hash.slice(1));
  const result = { model: params.get("model"), values: {} };
  for (const [name, value] of params) {
    if (name === "model") continue;
    result.values[name] = value === "true" ? true : value === "false" ? false : value;
  }
  return result;
}

// ---------- formatting ----------

const UNITS = [
  ["_mm_per_year", "mm/year"],
  ["_bar", "bar"],
  ["_c", "°C"],
  ["_pa", "Pa"],
];
const WORDS = { co2: "CO₂", ph: "pH", st52: "St-52" };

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
  return text ? text[0].toUpperCase() + text.slice(1) : text;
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
