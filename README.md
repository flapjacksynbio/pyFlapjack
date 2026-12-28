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

## Local sessions for agents on macOS

Run these commands from the pyFlapjack checkout. Use a dedicated Flapjack
account with only the studies the agent needs shared to it. The agent
inherits the account's permissions, including any permission to write.
A prompt asking an agent to stick to reads is not an access control.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[session]'
.venv/bin/pyflapjack login --remember
.venv/bin/pyflapjack status
```

Enter credentials in Terminal. Only tokens and the username go into macOS
Keychain. Omit `--remember` to store only the short-lived access token.
With `--remember`, the client can renew access until the refresh token expires.
The local defaults are five minutes and one day respectively. To change
accounts or sign in again, run `.venv/bin/pyflapjack logout` first. Logout
clears the Keychain item and attempts to revoke the saved refresh token.
Already issued access tokens remain valid until expiry.

Give a trusted local coding agent the path to the checkout's `.venv/bin/python`
and this starting instruction.

> Use pyFlapjack with Flapjack.from_session() to access my local data.
> List the study IDs and names first. Ask before uploading, editing, deleting
> or sharing data. Keep data local. Never print credentials, sockets or raw
> request headers. If authentication fails, ask me to sign in in Terminal.

The agent must run as the same macOS user with access to Keychain and
loopback. A hosted agent cannot reach this session directly. The saved
session always uses 127.0.0.1 port 8000, ignoring environment overrides.
For remote servers or other operating systems use `Flapjack.from_env()`.

```python
from flapjack import Flapjack

api = Flapjack.from_session()
for study in api.pages("study"):
    print(study["id"], study["name"])
```

Use the same client for the analysis, plotting and upload examples below
and in the usage guide. Do not pass the agent your password or paste tokens
into prompts.

## Choosing a method

| Task | Method |
| --- | --- |
| Search and paginate | `get` for a DataFrame, `pages` for individual records |
| Create, edit, remove | `insert` creates without prompting, `patch`, `delete` |
| Raw JSON HTTP call | `rest("GET", "study/12")` |
| Transfer large measurement tables | `bulk_import`, `bulk_export`, `iter_measurements` (up to 5,000 rows per request) |
| Query or append observations | `measurements`, `upload_measurements` |
| Import a FluoPi, BMG or HTX Synergy file | `upload` |
| Run an analysis | `analysis` or `iter_analysis` for one sample at a time |
| Render or export | `plot` for a Plotly Figure, `plot_json` for JSON-compatible data |

See the [usage guide](docs/introduction.rst) for complete calling conventions,
error handling and upload mappings. The [server API guide and machine-readable contracts](https://github.com/flapjacksynbio/flapjack/tree/HEAD/docs/api)
describe requests and available analyses. The simulation scripts read the
same environment variables and write to the configured server.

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

For the full round-trip regression, set `FLAPJACK_TEST_API` to a disposable
local server and `FLAPJACK_TEST_MPRA` to the path of the original
[combined MPRA file](https://github.com/KosuriLab/ecoli_promoter_mpra/blob/484abdb6ba2d398501009ee6eb25ca7f190d3b4c/processed_data/combined/tss_scramble_peak_expression_model_format.txt).
Run `python -m pytest tests/test_live.py -k mpra`. This writes two assays
of 119,797 measurements each. See the [bulk transfer guide](docs/introduction.rst)
for column mapping, validation and recovery.

## Reference this paper

Please reference our Flapjack's paper–available [here](https://pubs.acs.org/doi/10.1021/acssynbio.0c00554), using the following reference:
> Guillermo Yáñez Feliú, Benjamín Earle Gómez, Verner Codoceo Berrocal, Macarena Muñoz Silva, Isaac N. Nuñez, Tamara F. Matute, Anibal Arce Medina, Gonzalo Vidal, Carlos Vidal Céspedes, Jonathan Dahlin, Fernán Federici, and Timothy J. Rudge
_ACS Synthetic Biology_ **2021 10** (1), 183-191
DOI: 10.1021/acssynbio.0c00554
