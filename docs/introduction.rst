Using the client
================

Install the checkout with ``python -m pip install -e .`` in its own environment.
The distribution name is ``pyflapjack`` and its import name is ``flapjack``.
The examples below use the current checkout.

Connect
-------

Set ``FLAPJACK_HTTP_API`` to a trusted HTTP API root ending in ``/api/``.
Set ``FLAPJACK_WS_API`` for a separate socket root ending in ``/ws/``.
The default is local port 8000. Use HTTPS and WSS for remote deployments.
Set ``FLAPJACK_USERNAME`` and ``FLAPJACK_PASSWORD`` in the environment, or
supply ``FLAPJACK_ACCESS_TOKEN`` and optionally ``FLAPJACK_REFRESH_TOKEN``.
Tokens take precedence. Keep authenticated socket URLs out of logs.

.. code-block:: python

   from flapjack import Flapjack

   api = Flapjack.from_env()
   print(api.info())
   print(api.user_info()["username"])
   for study in api.pages("study", is_owner=True):
       print(study["id"], study["name"])

For public HTTP reads use ``Flapjack("localhost:8000")`` without login.
You can call ``log_in(username, password)`` or
``log_in_token(username, access_token, refresh_token)`` later. The client
refreshes once on HTTP 401 or handshake 401/403 when a refresh token exists.
A live connection is never replayed after a failure. Use ``log_out()``
explicitly to blacklist the refresh token and discard credentials.

Bulk measurement transfers
---------------------------

Use HTTP for large tables. Both endpoints require authentication. The
server returns one record per measurement and includes the original sample
coordinates, signal, vector, medium, strain IDs and supplement IDs.
Transfer tables between assays on the same server as follows.

.. code-block:: python

   for frame in api.iter_measurements(assay=source_id, batch_size=5000):
       report = api.bulk_import(assay=destination_id, data=frame)
       print(report["measurements_created"])

   df = api.bulk_export(assay=destination_id)
   api.bulk_export(assay=destination_id, filename="copy.csv")
   api.bulk_export(assay=destination_id, filename="copy.jsonl")

Pass any combination of scalar study, assay, sample, strain, vector and signal
IDs, plus inclusive time_min and time_max in hours. Pages are ordered by
measurement_id. Use after with the last processed measurement ID to resume
a download. File downloads create a new file without overwriting an existing
one. If interrupted, the file may be incomplete.

For an endpoint dataset, provide a DataFrame or records. Use an owned assay
and signal. In the absence of coordinates the client assigns consecutive rows
starting at one, column one, and time zero.

.. code-block:: python

   import pandas as pd

   table = pd.DataFrame({"name": ["A", "B"], "score": [1.3, -0.4]})
   options = dict(assay=destination_id, signal=signal_id,
                  construct_column="name", value_column="score")
   print(api.bulk_import(data=table, dry_run=True, **options))
   api.bulk_import(data=table, progress=lambda done, total: print(done, total),
                   **options)

For time series supply row, col, time, value and signal_id. Each sample is
identified by its coordinates in the destination. Keep metadata consistent
for repeated coordinates. A vector_name creates a new DNA and vector per new
sample. A vector_id reuses the referenced vector. Passing construct_column
explicitly selects name-based creation. Incoming sample and measurement IDs
are ignored. Remap all reference IDs when transferring between servers.
Use owned references for new samples. CSV list columns contain JSON arrays.
When reading CSV, preserve names such as NA and use round-trip float precision.

A request contains at most 5000 measurements. The server commits each request
separately and rejects duplicate sample, signal and time combinations. Dry
runs validate each batch against current server state. Predicted sample and
vector counts may count the same new sample twice across batch boundaries.
On failure check which batches committed before retrying. Keep explicit
coordinates when resuming a partial upload. The optional progress callback
receives the completed and total row counts after each successful batch.

Registry
--------

``get(model, **filters)`` returns all pages as a DataFrame. ``pages`` yields
individual dictionaries. ``limit`` sets the page size. Use ``rest`` for
individual HTTP calls, including detail GETs, PUT and custom actions.
A successful DELETE returns no JSON. HTTP errors raise
``requests.HTTPError``. Inspect ``error.response`` for field errors.

.. code-block:: python

   studies = api.get("study", search="Demo")
   study_id = int(studies.id.iloc[0])  # Check the intended study first.
   assays = api.get("assays_in_study", id=study_id)
   signals = api.get("signal_in_assay", id=assays.id.iloc[0])
   study = api.rest("GET", f"study/{study_id}")

Use ``insert(model, **fields)`` to create a new row unconditionally. It returns
a dictionary. Explicitly set ``public=True`` to publish a study. For sample
creation pass strain IDs as a list. A scalar becomes a one-member list.
The client applies supplements and sboluri in a second request because
the creation endpoint excludes those fields. Inspect the returned sample
ID in the error message if that update fails.

The notebook method ``create`` returns a DataFrame. With ``confirm=False``
it reuses exact matches for named resources, wells and supplements.
Measurement calls append. Explicit ``overwrite=True, confirm=False``
updates a unique match in place. Matching uses name, study and assay name,
assay and well coordinates, or chemical and concentration as applicable.
Use ``patch(model, id, **changes)`` to target a known record.
``delete(model, id, confirm=False)`` can cascade to dependent records.

For sharing use ``get("user", identifier=email)``, check the exact match
and PATCH the full ``shared_with`` email list. A collaborator can call
``leave_study(study_id)``. Account methods include ``register``, ``refresh``,
``change_email``, ``change_username`` and ``change_password``.

Measurements and analysis
-------------------------

Select at least one study, assay, sample, vector, strain or medium with
``study``, ``assay``, ``sample``, ``vector``, ``strain`` or ``media``.
Add ``signal`` to restrict channels. Use integer IDs, lists or pandas ID
series. Filters intersect across fields and match any ID within a field.
Empty arrays place no restriction on that dimension. Check IDs before
submitting broad queries.

.. code-block:: python

   query = dict(assay=assays.id.iloc[0], signal=signals.id)
   raw = api.measurements(**query)
   means = api.analysis(type="Mean Expression", **query)
   for frame in api.iter_analysis(analysis={"type": "Mean Expression"}, **query):
       print(len(frame))
   figure = api.plot(subplots="Signal", markers="Plasmid", **query)
   if figure is not None:
       figure.show()
   payload = api.plot_json(**query)  # Plain Plotly dictionary for another tool

The client accepts flat notebook options or nested ``analysis`` and
``plotOptions`` dictionaries. Empty queries return empty tables or
``None`` for plots. Time is measured in hours, temperature in degrees Celsius
and concentration in mol/L. Summary analyses require vector-bearing samples.
See the `server guide <https://github.com/flapjacksynbio/flapjack/tree/HEAD/docs/api>`_
for exact analysis names, required channels and smoothing limits.

Uploads
-------

Append to one existing sample and signal using a DataFrame or records with
finite Time and Measurement columns. Each call writes immediately.

.. code-block:: python

   api.upload_measurements(
       [{"Time": 0, "Measurement": 1.5}, {"Time": 1, "Measurement": 2.5}],
       sample=sample_id, signal=signal_id,
   )

To create an assay, supply a file path or bytes. Choose ``FluoPi`` for JSON,
or ``HTX Synergy`` or ``BMG`` for the corresponding instrument workbook.
The following example assumes the named DNA and signal exist. Substitute
IDs discovered in your own registry.

.. code-block:: python

   assay_id = api.upload(
       dict(study=study_id, name="Plate B", description="Run 2",
            machine="FluoPi", temperature=30),
       "run.json",
       {"dna": {"Insert": dna_id}, "signal": {"GFP": signal_id}, "chemical": {}},
   )

A callable may replace the final dictionary. It receives the server's label
lists by category and returns a label-to-ID mapping for each category.
The client transmits IDs in the requested order. Resolve ambiguous names
explicitly. The server creates the assay before reading the file.
If ``flapjack.UploadError`` is raised, inspect ``error.assay_id`` and the
original exception in ``error.__cause__`` before retrying. Neither append nor
instrument import is idempotent.

Calls block the current thread. Use ``asyncio.to_thread`` in async applications.
The constructor accepts ``timeout`` in seconds per HTTP request or frame
(default 120) and ``max_size`` in bytes per received frame (default 64 MiB).

Local agent sessions on macOS
-----------------------------

Install with ``python -m pip install -e '.[session]'``, then run
``pyflapjack login`` in Terminal. Add ``--remember`` to also save the refresh
token in Keychain. Run ``pyflapjack status`` to verify access. Agents running
as the same user can use ``api = Flapjack.from_session()`` for all examples
above. This connection always targets 127.0.0.1 on port 8000. It uses the
account's full permissions, so use a separate account for limited access.
Run ``pyflapjack logout`` to remove the saved session and request revocation
of the saved refresh token. Access tokens expire independently.
