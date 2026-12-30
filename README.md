# pyFlapjack

Python client for [Flapjack](https://github.com/flapjacksynbio/flapjack). Use
pandas tables and Plotly figures in notebooks, or native dictionaries in agents.

## Get started

Install this checkout with Python 3.9 or newer.

```sh
python -m pip install -e .
export FLAPJACK_HTTP_API=http://localhost:8000/api/
export FLAPJACK_WS_API=ws://localhost:8000/ws/
```

Set `FLAPJACK_USERNAME` and `FLAPJACK_PASSWORD` through your environment or
secret store. Alternatively set `FLAPJACK_ACCESS_TOKEN` and optionally
`FLAPJACK_REFRESH_TOKEN`. Use HTTPS and WSS for remote servers.

```python
from flapjack import Flapjack

api = Flapjack.from_env()
print(api.info())
for study in api.pages("study"):
    print(study["id"], study["name"])
```

For public reads use `Flapjack("localhost:8000").get("study")`. Login is
required for sockets. Use `api.log_out()` to revoke a refresh token explicitly.

## Choosing a method

| Task | Method |
| --- | --- |
| Search and paginate | `get` for a DataFrame, `pages` for individual records |
| Create, edit, remove | `insert` creates without prompting, `patch`, `delete` |
| Raw JSON HTTP call | `rest("GET", "study/12")` |
| Query or append observations | `measurements`, `upload_measurements` |
| Import a FluoPi, BMG or HTX Synergy file | `upload` |
| Run an analysis | `analysis` or `iter_analysis` for one sample at a time |
| Render or export | `plot` for a Plotly Figure, `plot_json` for JSON-compatible data |

See the [usage guide](docs/introduction.rst) for complete calling conventions,
error handling and upload mappings. The [server API guide and machine-readable contracts](https://github.com/flapjacksynbio/flapjack/tree/HEAD/docs/api)
describe requests and available analyses.

## Simulation runs

The inducer, heatmap and repressilator scripts read the same environment
variables and write to the configured server. Give each run a fresh assay
name, for example `python scripts/simulate_inducer.py run-1 "First run"`.

If your simulation study already contains that assay name, press Enter to
cancel before any registry or measurement writes. Type `yes` and supply an
unused name to run in a separate assay. The scripts reuse matching metadata
but never append to an existing assay. If a run fails partway through,
inspect its assay and samples before starting another run.

The scripts and `Simulator.create_meta_objects` look for a visible strain
named `Simulated strain` with description `Gompertz growth model`. They
reuse a single exact match or create a strain if none matches. This changes
`Simulator`'s earlier name-only lookup. A different description now leaves
that strain unused. If several records match both fields, the scripts
print the IDs and stop, and `Simulator` raises `FlapjackError`. No study,
assay or other record is written in that case. Inspect the IDs before retrying.
Run simulations sequentially because lookup and creation are separate requests.

## Notebook compatibility

Existing notebook calls still accept flat options and pandas IDs. Errors now
raise exceptions. Explicit overwrite updates a single record in place to
avoid cascading deletes. Importing the package no longer changes the host
event loop.

## Tests

```sh
python -m pip install -e '.[test]'
python -m pytest
# Only with a disposable local database. Creates users and persisted records.
FLAPJACK_TEST_API=http://localhost:8000/api/ python -m pytest
```

## Reference this paper

Please reference our Flapjack's paper–available [here](https://pubs.acs.org/doi/10.1021/acssynbio.0c00554), using the following reference:
> Guillermo Yáñez Feliú, Benjamín Earle Gómez, Verner Codoceo Berrocal, Macarena Muñoz Silva, Isaac N. Nuñez, Tamara F. Matute, Anibal Arce Medina, Gonzalo Vidal, Carlos Vidal Céspedes, Jonathan Dahlin, Fernán Federici, and Timothy J. Rudge
_ACS Synthetic Biology_ **2021 10** (1), 183-191
DOI: 10.1021/acssynbio.0c00554
