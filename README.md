# pycorr

Corrosion-rate prediction: a Python library, and (to come) a web app built on it.

| Path | What |
| --- | --- |
| [`packages/pycorr`](packages/pycorr) | The library: CO2 corrosion models (De Waard 1991 and 1995, NORSOK M-506), validation against published results, and a CLI. See its [README](packages/pycorr/README.md). |
| [`apps/web`](apps/web) | The web app (not started). |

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
```

## License

Apache-2.0; see [LICENSE](LICENSE).
