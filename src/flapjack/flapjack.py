"""Synchronous HTTP and WebSocket client for Flapjack."""

import json
import os
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import numpy as np
import pandas as pd
import requests
from plotly.io import from_json
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

__all__ = ["Flapjack", "FlapjackError", "UploadError"]

_SELECTORS = ("study", "assay", "sample", "vector", "media", "strain")
_ID_PARAMS = ("biomass_signal", "ref_signal", "analyte", "analyte1", "analyte2")
_PLOT = dict(normalize="None", subplots="Signal", markers="Plasmid", plot="Mean +/- std")


class FlapjackError(RuntimeError):
    """The server rejected an operation or returned an unexpected response."""


class UploadError(FlapjackError):
    """The assay already exists. Inspect assay_id before attempting another import."""

    def __init__(self, assay_id, message):
        self.assay_id = assay_id
        super().__init__(f"Inspect assay {assay_id} before retrying. {message}")


def _native(value):
    """Convert pandas and NumPy inputs before JSON serialization."""
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, dict):
        return {k: _native(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, np.ndarray, pd.Series, pd.Index)):
        return [_native(v) for v in value]
    return value


def _ids(value):
    values = _native(value)
    if not isinstance(values, list):
        values = [values]
    result = []
    for item in values:
        if isinstance(item, str) and item.isdecimal():
            item = int(item)
        if type(item) is not int or item < 1:
            raise ValueError("Expected positive integer IDs")
        result.append(item)
    return result


def _table(encoded):
    # WebSocket tables use pandas' columns orientation and string row keys.
    return pd.DataFrame(json.loads(encoded)).reset_index(drop=True)


def _one(value):
    ids = _ids(value)
    if len(ids) != 1:
        raise ValueError("Expected exactly one ID")
    return ids[0]


def _base(url, schemes, suffix):
    url = url.rstrip("/")
    parts = urlsplit(url)
    if (parts.scheme not in schemes or not parts.hostname or parts.username is not None
            or parts.query or parts.fragment):
        raise ValueError(f"Expected a {schemes[0]} or {schemes[1]} base URL")
    return url.removesuffix(suffix)


class Flapjack:
    """Connect to a host, deployment prefix or HTTP API root.

    The optional ws_url is the corresponding WebSocket root. The timeout
    applies to each HTTP request and each wait for a WebSocket frame.
    """

    models = ["study", "assay", "sample", "strain", "media", "vector", "dna",
              "signal", "chemical", "supplement", "measurement"]
    lookups = ["vectorall", "user", "assays_in_study", "vector_in_assay",
               "strain_in_assay", "media_in_assay", "signal_in_assay"]

    def __init__(self, url_base="localhost:8000", *, ws_url=None, timeout=120,
                 max_size=64 * 1024 * 1024):
        if "://" not in url_base:
            url_base = "http://" + url_base
        self.http_url_base = _base(url_base, ("http", "https"), "/api")
        self.ws_url_base = (_base(ws_url, ("ws", "wss"), "/ws") if ws_url
                            else "ws" + self.http_url_base[4:])
        self.timeout = timeout
        self.max_size = max_size
        self.username = self.access_token = self.refresh_token = None

    @classmethod
    def from_session(cls):
        """Read the local macOS Keychain session created by pyflapjack login."""
        from .session import load
        return load(cls)

    @classmethod
    def from_env(cls):
        """Use configured API roots and either a token pair or login credentials."""
        client = cls(os.getenv("FLAPJACK_HTTP_API", "localhost:8000"),
                     ws_url=os.getenv("FLAPJACK_WS_API"))
        if os.getenv("FLAPJACK_ACCESS_TOKEN"):
            client.log_in_token(os.getenv("FLAPJACK_USERNAME"),
                                os.environ["FLAPJACK_ACCESS_TOKEN"],
                                os.getenv("FLAPJACK_REFRESH_TOKEN"))
        else:
            client.log_in(os.environ["FLAPJACK_USERNAME"], os.environ["FLAPJACK_PASSWORD"])
        return client

    def rest(self, method, path, **fields):
        """Return decoded JSON (None for 204). HTTPError.response holds validation details."""
        response = self._request(method, path, **fields)
        return None if response.status_code == 204 else response.json()

    def _request(self, method, path, **fields):
        method = method.upper()
        path = path.strip("/")
        url = self.http_url_base + "/api/" + (path + "/" if path else "")
        public = path in ("info", "auth/register", "auth/log_in", "auth/refresh")
        args = {"params" if method == "GET" else "json": _native(fields)}
        for attempt in range(2):
            headers = {}
            if self.access_token and not public:
                headers["Authorization"] = "Bearer " + self.access_token
            response = requests.request(method, url, headers=headers, timeout=self.timeout,
                                        allow_redirects=False, **args)
            # Retry only a rejected authentication, never an ambiguous write.
            if response.status_code == 401 and headers and self.refresh_token and not attempt:
                self.refresh()
                continue
            if response.is_redirect:
                raise FlapjackError("Use the canonical API root")
            response.raise_for_status()
            return response

    def info(self):
        """Read the advertised API version and roots without forwarding credentials."""
        return self.rest("GET", "info")

    def sign_up(self, username, password, email):
        return self.register(username, password, password, email)

    def register(self, username, password, password2, email):
        pair = self.rest("POST", "auth/register", username=username, password=password,
                         password2=password2, email=email)
        self.log_in_token(username, pair["access"], pair["refresh"])

    def log_in_token(self, username, access_token, refresh_token=None):
        self.username = username
        self.access_token = access_token
        self.refresh_token = refresh_token

    def log_in(self, username, password):
        """Accept a username or email and retain the resolved username."""
        pair = self.rest("POST", "auth/log_in", username=username, password=password)
        self.log_in_token(pair["username"], pair["access"], pair["refresh"])

    def user_info(self):
        return self.rest("GET", "auth/user_info")

    def change_password(self, current_password, new_password):
        pair = self.rest("POST", "auth/change_password", current_password=current_password,
                         new_password=new_password, new_password2=new_password)
        self.log_in_token(self.username, pair["access"], pair["refresh"])

    def change_username(self, current_password, username):
        result = self.rest("POST", "auth/change_username", current_password=current_password,
                           username=username)
        self.username = result["username"]
        return result

    def change_email(self, current_password, email):
        return self.rest("POST", "auth/change_email", current_password=current_password,
                         email=email)

    def refresh(self):
        if not self.refresh_token:
            raise FlapjackError("A refresh token is required")
        pair = self.rest("POST", "auth/refresh", refresh=self.refresh_token)
        self.access_token = pair["access"]
        self.refresh_token = pair.get("refresh", self.refresh_token)

    def log_out(self):
        """Explicitly blacklist the refresh token and clear local credentials."""
        try:
            if self.refresh_token:
                self.rest("POST", "auth/log_out", refresh=self.refresh_token)
        finally:
            self.username = self.access_token = self.refresh_token = None

    def pages(self, model, **filters):
        """Yield individual records across pages, keeping credentials on the configured host."""
        if model not in self.models + self.lookups:
            raise ValueError(f"Unknown collection {model}")
        offset = filters.pop("offset", 0)
        while True:
            page = self.rest("GET", model, offset=offset, **filters)
            yield from page["results"]
            if not page["next"] or not page["results"]:
                break
            offset += len(page["results"])

    def get(self, model, **kwargs):
        """Return all matching records as a DataFrame. limit controls page size."""
        return pd.DataFrame(list(self.pages(model, **kwargs)))

    @staticmethod
    def _fields(model, fields):
        if model not in Flapjack.models:
            raise ValueError(f"Unknown writable collection {model}")
        fields = _native(fields)
        if model == "sample" and "strain" in fields:
            fields["strain"] = _ids(fields["strain"])
        return fields

    def patch(self, model, id, **kwargs):
        data = self.rest("PATCH", f"{model}/{_one(id)}", **self._fields(model, kwargs))
        return pd.DataFrame([data])

    def insert(self, model, **kwargs):
        """Create one record without matching existing rows or prompting. Return a dict."""
        fields = self._fields(model, kwargs)
        extra = {}
        if model == "study":
            fields.setdefault("public", False)
        if model == "sample":
            # The POST serializer omits these two fields.
            extra = {k: fields.pop(k) for k in ("supplements", "sboluri") if k in fields}
        record = self.rest("POST", model, **fields)
        if extra:
            try:
                record = self.rest("PATCH", f"sample/{record['id']}", **extra)
            except Exception as exc:
                raise FlapjackError(f"Sample {record['id']} created but PATCH failed") from exc
        return record

    def create(self, model, confirm=True, overwrite=False, **kwargs):
        """DataFrame interface. Reuse exact matches or update one match in place.

        Use insert for unconditional creation. Replacing by deletion would
        cascade through existing assays, samples and measurements.
        """
        if confirm and overwrite:
            raise ValueError("Cannot confirm and overwrite at the same time")
        fields = self._fields(model, kwargs)
        keys = {"assay": ("study", "name"), "sample": ("assay", "row", "col"),
                "supplement": ("chemical", "concentration")}.get(model, ("name",))
        if all(k in fields for k in keys):
            filters = {k: fields[k] for k in keys}
            if model == "study":
                filters["is_owner"] = True
            candidates = self.pages(model, **filters)
            matches = [row for row in candidates
                       if overwrite or all(row.get(k) == v for k, v in fields.items())]
            if matches:
                if confirm:
                    overwrite = input(f"Existing {model}. Type yes to update: ") == "yes"
                if not overwrite:
                    return pd.DataFrame(matches)
                if len(matches) != 1:
                    raise ValueError("Multiple matches. Use patch with an explicit ID.")
                return self.patch(model, matches[0]["id"], **fields)
        return pd.DataFrame([self.insert(model, **fields)])

    def delete(self, model, id, confirm=True):
        self._fields(model, {})
        id = _one(id)
        if confirm and input(f"Type yes to delete {model} {id} and its dependants: ") != "yes":
            return False
        self.rest("DELETE", f"{model}/{id}")
        return True

    def leave_study(self, id):
        return self.rest("POST", f"study/{_one(id)}/leave")

    def parse_params(self, **kwargs):
        """Accept notebook keywords or nested API analysis and plotOptions dictionaries."""
        params = {k: _ids(kwargs.pop(k)) for k in (*_SELECTORS, "signal") if k in kwargs}
        if not any(params.get(k) for k in _SELECTORS):
            raise ValueError("Select a study, assay, sample, vector, medium or strain")
        options = {**_PLOT, **kwargs.pop("plotOptions", {})}
        for key in _PLOT:
            if key in kwargs:
                options[key] = kwargs.pop(key)
        analysis = {**(kwargs.pop("analysis", None) or {}), **kwargs}
        for key in _ID_PARAMS:
            if key in analysis:
                analysis[key] = _one(analysis[key])
        kind = analysis.get("type")
        if kind == "Heatmap" and (
            not analysis.get("analyte1") or not analysis.get("analyte2")
            or analysis["analyte1"] == analysis["analyte2"]
        ):
            raise ValueError("Heatmap requires two distinct chemicals")
        if kind in ("Induction Curve", "Kymograph") and not analysis.get("analyte"):
            raise ValueError("Provide an analyte chemical ID")
        if kind in ("Heatmap", "Induction Curve", "Kymograph") and not analysis.get("function"):
            raise ValueError("A nested analysis requires function")
        method = analysis.get("function", kind)
        if method in ("Alpha", "Rho", "Expression Rate (direct)", "Expression Rate (indirect)",
                      "Expression Rate (inverse)") and not analysis.get("biomass_signal"):
            raise ValueError("Provide a biomass_signal ID")
        if method == "Rho":
            if not analysis.get("ref_signal") or (
                params.get("signal") and analysis["ref_signal"] not in params["signal"]
            ):
                raise ValueError("Include the Rho reference signal in the query")
        if analysis and not kind:
            raise ValueError("Analysis parameters require a type")
        params["plotOptions"] = options
        params["analysis"] = analysis
        return _native(params)

    def _socket(self, path):
        if not self.access_token:
            raise FlapjackError("Log in before opening a WebSocket")
        for attempt in range(2):
            # Never log this URL. Authentication happens during the handshake.
            url = self.ws_url_base + "/ws/" + path + "?" + urlencode({"token": self.access_token})
            try:
                return connect(url, open_timeout=self.timeout, max_size=self.max_size)
            except InvalidStatus as exc:
                if attempt or not self.refresh_token or exc.response.status_code not in (401, 403):
                    raise
                self.refresh()

    def _receive(self, ws, *expected):
        event = json.loads(ws.recv(timeout=self.timeout))
        if event["type"] == "error":
            raise FlapjackError(str(event["data"]))
        if event["type"] not in expected:
            raise FlapjackError(f"Unexpected WebSocket message: {event['type']}")
        return event

    def upload_measurements(self, df, *, sample, signal):
        """Append a DataFrame or records to exactly one sample and signal."""
        data = pd.DataFrame(df)
        if not {"Time", "Measurement"}.issubset(data.columns):
            raise ValueError("Expected Time and Measurement columns")
        data = data[["Time", "Measurement"]].astype(float)
        if data.empty or not np.isfinite(data.to_numpy()).all():
            raise ValueError("Provide nonempty, finite Time and Measurement columns")
        params = {"sample": [_one(sample)], "signal": [_one(signal)]}
        with self._socket("registry/measurements") as ws:
            ws.send(json.dumps(dict(type="upload", parameters=params,
                                    data=data.reset_index(drop=True).to_json(double_precision=15))))
            event = self._receive(ws, "upload")
            if event["data"] != "success":
                raise FlapjackError(event.get("error", "Append failed"))
            return True

    def iter_measurements(self, *, batch_size=5000, after=0, **filters):
        """Yield one DataFrame per page, ordered by measurement_id."""
        while True:
            page = self.rest("GET", "bulk_export", limit=batch_size, after=after, **filters)
            if not page["results"]:
                return
            yield pd.DataFrame(page["results"])
            after = page["next_after"]
            if after is None:
                return

    def bulk_export(self, *, filename=None, batch_size=5000, after=0, **filters):
        """Collect a DataFrame or download a new CSV/JSONL file one page at a time."""
        if filename is None:
            pages = list(self.iter_measurements(batch_size=batch_size, after=after, **filters))
            return pd.concat(pages, ignore_index=True) if pages else pd.DataFrame()
        path = Path(filename)
        fmt = path.suffix.lower().lstrip(".")
        if fmt not in ("csv", "jsonl"):
            raise ValueError("Use a .csv or .jsonl filename")
        with path.open("xb") as output:
            first = True
            while True:
                response = self._request("GET", "bulk_export", format=fmt, limit=batch_size,
                                         after=after, **filters)
                chunk = response.content
                if fmt == "csv" and not first:
                    chunk = chunk.partition(b"\n")[2]
                output.write(chunk)
                first = False
                after = response.headers.get("X-Next-After")
                if not after:
                    return path

    def bulk_import(self, assay, data, *, signal=None, construct_column=None, value_column="value",
                    batch_size=5000, dry_run=False, progress=None):
        """Import a DataFrame or records. Each batch commits independently.

        Missing row numbers default to 1-based input order. For time series,
        supply explicit row and col to group readings into the same sample.
        """
        if type(batch_size) is not int or not 1 <= batch_size <= 5000:
            raise ValueError("batch_size must be between 1 and 5000")
        frame = pd.DataFrame(data).copy()
        if frame.empty or value_column not in frame:
            raise ValueError("Provide a nonempty table with a value column")
        frame["value"] = frame[value_column]
        if construct_column is not None:
            frame["vector_name"] = frame[construct_column]
            frame = frame.drop(columns="vector_id", errors="ignore")
        if signal is not None:
            frame["signal_id"] = _one(signal)
        if "signal_id" not in frame:
            raise ValueError("Provide signal or a signal_id column")
        if "row" not in frame:
            frame["row"] = range(1, len(frame) + 1)
        if "col" not in frame:
            frame["col"] = 1
        if "time" not in frame:
            frame["time"] = 0
        if "sample_id" in frame and (frame.groupby(["row", "col"]).sample_id.nunique() > 1).any():
            raise ValueError("Multiple source samples share coordinates. Import one assay at a time.")
        if not np.isfinite(frame[["time", "value"]].to_numpy(dtype=float)).all():
            raise ValueError("Time and value must be finite")
        if frame.duplicated(["row", "col", "signal_id", "time"]).any():
            raise ValueError("Duplicate measurement coordinates, signal and time")
        fields = ["row", "col", "signal_id", "time", "value", "vector_id", "vector_name",
                  "media_id", "strain_ids", "supplement_ids"]
        frame = frame[[key for key in fields if key in frame]]
        for key in ("strain_ids", "supplement_ids"):
            if key in frame:
                frame[key] = frame[key].map(lambda x: json.loads(x) if isinstance(x, str) else x)
        summary = dict(batches=0, measurements_created=0, samples_created=0, vectors_created=0,
                       dry_run=dry_run)
        for start in range(0, len(frame), batch_size):
            part = frame.iloc[start:start + batch_size].astype(object)
            rows = part.where(part.notna(), None).to_dict("records")
            result = self.rest("POST", "bulk_import", assay=_one(assay), rows=rows, dry_run=dry_run)
            for key in ("samples_created", "measurements_created", "vectors_created"):
                summary[key] += result[key]
            summary["batches"] += 1
            if progress is not None:
                progress(start + len(rows), len(frame))
        return summary

    def measurements(self, **kwargs):
        """Read a filtered table. Sample and Signal_id are numeric IDs."""
        params = self.parse_params(**kwargs)
        if params.pop("analysis"):
            raise ValueError("Use analysis() for calculated results")
        params.pop("plotOptions")
        with self._socket("registry/measurements") as ws:
            ws.send(json.dumps(dict(type="measurements", parameters=params)))
            return _table(self._receive(ws, "measurements")["data"])

    def iter_analysis(self, **kwargs):
        """Yield one DataFrame per sample until the server sends finished."""
        params = self.parse_params(**kwargs)
        params.pop("plotOptions")
        if not params["analysis"]:
            raise ValueError("Provide an analysis type")
        with self._socket("analysis/analysis") as ws:
            ws.send(json.dumps(dict(type="analysis", parameters=params)))
            while True:
                event = self._receive(ws, "progress_update", "finished")
                if event["type"] == "finished":
                    return
                yield _table(event["data"])

    def analysis(self, **kwargs):
        frames = list(self.iter_analysis(**kwargs))
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def plot_json(self, **kwargs):
        """Return a Plotly figure dictionary, or None for an empty result."""
        params = self.parse_params(**kwargs)
        if not params["analysis"]:
            del params["analysis"]
        elif params["analysis"]["type"] == "Background Correct":
            raise ValueError("Background Correct is only available through analysis()")
        with self._socket("plot/plot") as ws:
            ws.send(json.dumps(dict(type="plot", parameters=params)))
            while True:
                event = self._receive(ws, "progress_update", "plot_data")
                if event["type"] == "plot_data":
                    figure = event["data"]["figure"]
                    return json.loads(figure) if figure else None

    def plot(self, **kwargs):
        """Return a Plotly Figure, or None when no data matches."""
        figure = self.plot_json(**kwargs)
        # Flapjack serializes older Plotly templates containing removed trace
        # defaults such as heatmapgl. Keep plot_json lossless for other renderers.
        return from_json(json.dumps(figure), skip_invalid=True) if figure else None

    def upload(self, assay, file, ids):
        """Import a FluoPi JSON or HTX Synergy/BMG workbook into a new assay.

        file accepts a path or bytes. ids maps category to label to ID, or
        is a callable receiving the requested labels and returning such a map.
        """
        data = file if isinstance(file, bytes) else Path(file).read_bytes()
        if not {"study", "name", "description", "temperature", "machine"}.issubset(assay):
            raise ValueError("Provide study, name, description, temperature and machine")
        assay = dict(assay, study=_one(assay["study"]))
        if not data:
            raise ValueError("File is empty")
        if assay.get("machine") not in ("FluoPi", "HTX Synergy", "BMG"):
            raise ValueError("Expected FluoPi, HTX Synergy or BMG")
        with self._socket("registry/upload") as ws:
            ws.send(json.dumps(dict(type="init_upload", data=_native(assay))))
            assay_id = self._receive(ws, "ready_for_file")["data"]["assay_id"]
            try:
                ws.send(data)
                names = self._receive(ws, "input_requests")["data"]
                mapping = ids(names) if callable(ids) else ids
                ordered = {k: [_one(mapping[k][name]) for name in labels]
                           for k, labels in names.items()}
                ws.send(json.dumps(dict(type="metadata", data=ordered)))
                while True:
                    if self._receive(ws, "progress", "creation_done")["type"] == "creation_done":
                        return assay_id
            except Exception as exc:
                raise UploadError(assay_id, str(exc)) from exc
