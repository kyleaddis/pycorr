# pycorr

Corrosion-rate prediction: a Python library, and a web app that runs it in the browser.

| Path | What |
| --- | --- |
| [`packages/pycorr`](packages/pycorr) | The library: CO2 corrosion models (De Waard 1991 and 1995, NORSOK M-506) and a CO2 and H2S model (FREECORP 2.0), validation against published results, and a CLI. See its [README](packages/pycorr/README.md). |
| [`apps/web`](apps/web) | The web app: a static site that runs pycorr in the browser with Pyodide. See its [README](apps/web/README.md). |

The library never depends on the apps, so it can be split into its own
repository or published on its own later.

## Develop

This is a [uv workspace](https://docs.astral.sh/uv/concepts/projects/workspaces/).
From the repository root:

```sh
uv sync                                  # install everything
uv run pytest                            # all tests
uv run ruff check && uv run ruff format --check
uv run mypy
uv run pycorr validate                   # compare models with published results
uv run apps/web/build.py --serve         # build the web app and serve it on localhost:8000
```

## License

Apache-2.0; see [LICENSE](LICENSE). Every model is written from published
papers and equations; no third-party code is included. FREECORP is a trademark
of Ohio University, which does not endorse this project. See the library's
[README](packages/pycorr/README.md#license) for the sources.
