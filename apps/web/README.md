# Web app

A static site that runs pycorr in the browser. No web framework and no server:
[Pyodide](https://pyodide.org) runs Python in the page, and the files can be
hosted anywhere that serves static sites (GitHub Pages, Netlify, S3, ...).

```sh
uv run apps/web/build.py --serve   # build into apps/web/dist and serve on http://localhost:8000
uv run apps/web/build.py           # build only
```

Then deploy the contents of `apps/web/dist/`.

## How it works

| File | Role |
| --- | --- |
| `site/index.html` | The page. Loads Pyodide (pinned version, with an integrity hash) from the jsdelivr CDN. |
| `site/app.js` | Plain JavaScript. Builds each model's form from `describe()`, so new models appear with no changes here. |
| `site/style.css` | Responsive, with light and dark themes. |
| `py/bridge.py` | The only Python the page calls: `catalog()`, `run()` and `compare()`, JSON text in and out. |
| `build.py` | Builds the pycorr wheel and copies everything into `dist/`, with a `config.json` naming the wheel. |
| `tests/` | Tests for the bridge, the build, and that the page, script and bridge agree. |

At start-up the page loads Pyodide (about 10 MB on the first visit, cached
after that), installs the pycorr wheel from the site itself, and loads
`bridge.py`.

Features:
- one form per model, with limits and recommended ranges shown as hints and
  errors shown next to the field;
- the result, its intermediate values and any warnings;
- **Compare all models** with the values entered so far;
- shareable links: the URL after a calculation (`#model=...&temperature_c=...`)
  reproduces it.

## Updating Pyodide

The version appears in `site/index.html` (script URL and `integrity` hash) and
`site/app.js` (`PYODIDE_INDEX`); a test checks they match. For the new hash:

```sh
curl -s https://cdn.jsdelivr.net/pyodide/vVERSION/full/pyodide.js | openssl dgst -sha384 -binary | openssl base64 -A
```
