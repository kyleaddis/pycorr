# Web app

Not started. It will use the `pycorr` library from `packages/pycorr`.

When it gets code, give it a `pyproject.toml` that depends on `pycorr`
(resolved from the workspace) and add `"apps/*"` to the workspace members in the
root `pyproject.toml`. Keep the dependency one way: the app imports pycorr, and
pycorr never imports the app.

Two options discussed so far:

- **In the browser** with Pyodide: pycorr has no dependencies, so the site can be
  static files with no server. Forms can be generated from `Model.describe()`.
- **A small API** (for example FastAPI) with `/models`, `/models/{id}`,
  `/predict` and `/compare`, and a separate front end.
