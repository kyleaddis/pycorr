# Web app

A static site that runs pycorr in the browser. No web framework and no server:
[Pyodide](https://pyodide.org) runs Python in the page, and the files can be
hosted anywhere that serves static sites (GitHub Pages, Netlify, S3, ...).

```sh
uv run apps/web/build.py --serve   # build into apps/web/dist and serve on http://localhost:8000
uv run apps/web/build.py           # build only
```

Then deploy the contents of `apps/web/dist/`. Every push to `main` does this
for GitHub Pages (`.github/workflows/pages.yml`), after the web app's tests pass.

## How it works

| File | Role |
| --- | --- |
| `site/index.html` | The page. Loads Pyodide (pinned version, with an integrity hash) from the jsdelivr CDN. |
| `site/sources.html` | The papers, standards and software behind the models, linked from the footer. A test checks it links every source in the validation data. |
| `site/app.js` | Plain JavaScript. Builds each model's form from `describe()`, so new models appear with no changes here. |
| `site/style.css` | Responsive, with light and dark themes. |
| `py/bridge.py` | The only Python the page calls: `catalog()`, `run()`, `compare()` and `polarization()`, JSON text in and out. |
| `build.py` | Builds the pycorr wheel and copies everything into `dist/`, with a `config.json` naming the wheel. It adds a content hash to the pages' links to `style.css` and `app.js` (`style.css?v=...`), so browsers never mix a new page with old cached styles or script; the page itself fetches the wheel, `config.json` and `bridge.py` with `cache: "no-cache"` for the same reason. |
| `tests/` | Tests for the bridge, the build, and that the page, script and bridge agree. |

At start-up the page loads Pyodide (about 10 MB on the first visit, cached
after that), installs the pycorr wheel from the site itself, and loads
`bridge.py`.

Features:
- one form per model, with limits and recommended ranges shown as hints and
  errors shown next to the field;
- the fields start with a set of standard conditions (`STANDARD_CONDITIONS` in
  `py/bridge.py`) that every model runs on without warnings, so **Calculate**
  works straight away; **Clear** empties every field and **Standard
  conditions** puts them back. A test fails if a new model needs an input the
  standard conditions don't give;
- the result, its intermediate values and any warnings;
- **Compare all models** with the values entered so far;
- shareable links: the URL after a calculation (`#model=...&temperature_c=...`)
  reproduces it.

Two tabs:
- **Simple**: any model's rate, or every model compared.
- **Advanced**: polarization curves for models built from electrode kinetics
  (those whose `describe()` has `"polarization": true`; now FREECORP). It draws
  each reaction's current against potential as a hand-made SVG chart, with the
  total cathodic and net currents, the corrosion point, a hover or arrow-key
  readout, a table of values and a CSV download. The sweep range is optional;
  by default it runs from 0.7 V below to 0.3 V above the corrosion potential.
  Its links start with `#mode=advanced`.

## Updating Pyodide

The version appears in `site/index.html` (script URL and `integrity` hash) and
`site/app.js` (`PYODIDE_INDEX`); a test checks they match. For the new hash:

```sh
curl -s https://cdn.jsdelivr.net/pyodide/vVERSION/full/pyodide.js | openssl dgst -sha384 -binary | openssl base64 -A
```
