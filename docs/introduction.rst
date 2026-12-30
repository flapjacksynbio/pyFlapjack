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
the creation endpoint excludes those fields.

The notebook method ``create`` returns a DataFrame. With ``confirm=False,
overwrite=False`` it creates a missing record or prints the existing IDs
and reuses matching rows. It compares all supplied fields, trimming text,
comparing signal colors in lowercase and treating relationship lists as
sets. For example, ``RED`` and ``red`` match, while two signals with different
descriptions remain distinct. Measurement calls append. The lookup and
insert are separate requests, so serialize concurrent writers.
Explicit ``overwrite=True, confirm=False``
updates a unique match in place. Matching uses name, study and assay name,
assay and well coordinates, or chemical and concentration as applicable.
Use ``patch(model, id, **changes)`` to target a known record.
``delete(model, id, confirm=False)`` can cascade to dependent records.

Strain names can repeat, even for one owner. A call to
``create("strain", confirm=False, ...)`` can return several matching rows.
Check the IDs and pass the intended ID or consortium to the sample.
The simulation scripts and ``Simulator.create_meta_objects`` require a
single match for both ``Simulated strain`` and its description
``Gompertz growth model``. They create a missing match. Multiple exact
matches stop the run before any writes. The scripts print the IDs and
``Simulator`` raises ``FlapjackError``.

For sharing use ``get("user", identifier=email)``, check the exact match
and PATCH the full ``shared_with`` email list. A collaborator can call
``leave_study(study_id)``. Account methods include ``register``, ``refresh``,
``change_email``, ``change_username`` and ``change_password``.

Recover a sample after an interrupted update
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

If the sample POST succeeds but the subsequent PATCH fails, both
``insert`` and ``create`` raise ``SampleUpdateError``. The sample already
exists. Save its ID and inspect the server state before making another
write. A lost response can mean the update already took effect.

.. code-block:: python

   from flapjack import SampleUpdateError

   try:
       sample = api.create("sample", confirm=False, assay=assay_id,
                           row=1, col=1, strain=[strain_id],
                           supplements=[supplement_id])
   except SampleUpdateError as error:
       sample_id, pending = error.sample_id, error.pending
       cause = error.__cause__
       current = api.rest("GET", f"sample/{sample_id}")
       print(current, pending)

Verify the assay, well and strain and resolve the original error in
``cause``. If the requested fields
are present, no write is needed. If missing, check the intended values
before explicitly completing that sample. A supplements list replaces
the entire set. Resolve conflicting edits first.

.. code-block:: python

   sample = api.patch("sample", sample_id, **pending)

Never repeat ``insert`` to recover. It always creates a new row.
Without overwrite, ``create`` refuses to insert a sample when the well is
occupied and none of its samples match the supplied metadata.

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
