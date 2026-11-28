# pycorr

A Python library for predicting corrosion rates. Currently covers $CO_2$
corrosion of carbon steel, and is built so new models are easy to add.

| Model id | Model |
| --- | --- |
| `dewaard-1991` | De Waard, Lotz & Milliams (1991) |
| `dewaard-1995` | De Waard, Lotz & Dugstad (1995) |
| `norsok-m506` | NORSOK M-506 Rev. 2 (2005) |
| `freecorp` | FREECORP 2.0 (Ohio University ICMT, 2018), steady-state CO2 and H2S model |

Pure Python (3.11+), no runtime dependencies.

## Install

```sh
uv add "pycorr @ git+https://github.com/kyleaddis/pycorr#subdirectory=packages/pycorr"
```

## Use

```python
import pycorr

conditions = dict(temperature_c=60, pressure_bar=10, co2_mol_percent=5, ph=5.0)

result = pycorr.predict("dewaard-1991", **conditions)
result.rate_mm_per_year, result.rate_mpy
result.components  # fugacity, pH factor, ...
result.warnings  # e.g. outside the recommended range

# Run every model that has the inputs it needs
comparison = pycorr.compare(**conditions, velocity_m_s=2, diameter_m=0.2)
comparison.results, comparison.skipped
```

Models built from electrode kinetics (now FREECORP) also give polarization
curves: each reaction's current density against potential, as in an Evans
diagram.

```python
curves = pycorr.polarization(
    "freecorp",
    temperature_c=60,
    pressure_bar=10,
    co2_mol_percent=100,
    velocity_m_s=1,
    diameter_m=0.1,
    ph=5,
)  # or pass potentials (V vs SHE) as the second argument
curves.potentials_v, curves.cathodic, curves.anodic  # A/m2 per reaction
curves.total_cathodic, curves.net  # net = anodic - cathodic, as a potentiostat measures
curves.corrosion_potential_v, curves.corrosion_current_a_m2
```

Invalid inputs raise `pycorr.InputError`, whose `.errors` maps each input to its
problem. `Model.describe()` and `result.to_dict()` return JSON-ready data, so a
web front end can generate its forms from the models.

```sh
pycorr list
pycorr describe dewaard-1995
pycorr run dewaard-1991 temperature_c=60 pressure_bar=10 co2_mol_percent=5 --json
pycorr compare temperature_c=60 pressure_bar=10 co2_mol_percent=5 velocity_m_s=2 diameter_m=0.2
```

## Adding a model

Add one file to `src/pycorr/models/` (paths in this README are relative to
`packages/pycorr`). It is discovered automatically, and
validation, `compare`, the CLI and JSON output all work with no other changes.

```python
from dataclasses import dataclass

from pycorr.core import CorrosionModel, Rate, param
from pycorr.registry import register


@register
class MyModel(CorrosionModel):
    id = "my-model"
    name = "My model"
    reference = "Author, Journal (year)"

    @dataclass(frozen=True)
    class Inputs:
        temperature_c: float = param("Temperature", "°C", above=0, recommended=(5, 90))
        ph: float = param("pH", default=7.0, minimum=0, maximum=14)

    def calculate(self, inputs):
        return Rate(0.01 * inputs.temperature_c, components={"ph_used": inputs.ph})
```

A model built from electrode kinetics can also override
`polarization_curves(inputs, potentials)` and return a `pycorr.Polarization`;
`describe()` then reports `"polarization": true` and the web app's Advanced tab
offers it.

Reuse existing input names (`temperature_c`, `pressure_bar`, ...) where the
quantity is the same, so models can be compared. A separate package can supply
models through an entry point:

```toml
[project.entry-points."pycorr.models"]
my-model = "my_package:MyModel"
```

## Validation

`pycorr validate` compares the models with published results. Each target is
taken from a cited source, with an accepted range set by that source's
precision. The tests and [docs/VALIDATION.md](docs/VALIDATION.md) use the same
cases.

| Model | Status |
| --- | --- |
| dewaard-1991 | Implemented from the paper (Corrosion 47(12), 1991). Reproduces the paper's nomogram examples and scaling temperature, and its once-through pH factors to within 4% |
| dewaard-1995 | Implemented from the paper (CORROSION/95 no. 128), including its steel-composition options. Compared with six measured rates from the paper's Figure 6 (shown, not judged); no worked examples exist to reproduce |
| norsok-m506 | Matches NeqSim's implementation to 1e-12 at every table temperature. The standard itself has not been consulted; the coefficients agree with three other open implementations and pass a continuity check |
| freecorp | Implemented from the FREECORP 2.0 manual (CO2 and H2S; no acetic acid, and no iron carbonate or iron sulfide layers). Reproduces the manual's limiting currents and corrosion potentials (Figures 11-12) to within 3% and 4 mV, and its H+ reduction and iron dissolution lines to within 15%. Its H2CO3 reduction line is 20-33% below the figures' and its water reduction line 4-5 times below, although it uses the manual's printed equations and constants (shown, not judged). Its rates at 60 °C are 10-16% below the manual's Figure 13 curve, and like FREECORP 2.0 it falls well short of the measured rates there (shown, not judged). With H2S: matches the manual's H2S solubility (Table 5) and its Figure 15 rates at 0.1 and 1 mbar H2S within 4%; 9-32% above at 10-100 mbar and about 30% below Figure 33 (H2S in CO2), shown, not judged |

Each equation in `src/pycorr/models/dewaard.py` is labelled with its number in
the paper. See [docs/VALIDATION.md](docs/VALIDATION.md) for the details and
known gaps.

To add a case, append to `src/pycorr/data/validation.toml`, for example:

```toml
[[case]]
id = "dewaard-1995-table-2-row-1"
model = "dewaard-1995"
kind = "measured"
source = "de Waard, Lotz & Dugstad (1995)"
locator = "Table 2, row 1"
url = "https://..."
inputs = { temperature_c = 40, pressure_bar = 1, co2_mol_percent = 100, velocity_m_s = 3, diameter_m = 0.1, ph = 4 }
expect = [{ quantity = "rate_mm_per_year", printed = 1.0, low = 0.9, high = 1.1, basis = "..." }]
```

(The numbers above are placeholders.) For a point on a polarization curve, add
`potential_v` (V vs SHE) and name a reaction, such as
`{ quantity = "h_reduction_a_m2", potential_v = -0.3, ... }`. Then run
`uv run pycorr validate --markdown > packages/pycorr/docs/VALIDATION.md`
from the repository root.

Not implemented: the 1975 and 1993 models, the 1991 condensation, oil and glycol
factors, activity corrections for brines (FREECORP takes ionic strength in its
equilibrium constants only), and FREECORP's acetic acid and transient scale
models (iron carbonate and iron sulfide layers). With H2S, FREECORP's
steady-state rate is for a clean surface and can be far above long-term rates.
The other models are for CO2 only and take no H2S input.

## License

Apache-2.0; see [LICENSE](LICENSE). The NORSOK M-506 coefficients follow
[NeqSim](https://github.com/equinor/neqsim) (Equinor, Apache-2.0). The FREECORP
model is written from Ohio University's published equations, not from
FREECORP's (GPL) source code, so no GPL code is included. FREECORP is a
trademark of Ohio University; pycorr is not affiliated with or endorsed by Ohio
University or its Institute for Corrosion and Multiphase Technology (ICMT).

## Develop

This package lives in a uv workspace; run these from the repository root:

```sh
uv sync
uv run pytest
uv run ruff check && uv run ruff format --check
uv run mypy
```
