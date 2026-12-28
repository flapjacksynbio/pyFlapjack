import json
from unittest.mock import MagicMock, Mock

import numpy as np
import pandas as pd
import pytest
import requests

import flapjack
from flapjack import Flapjack, FlapjackError


def test_urls_and_environment(monkeypatch):
    monkeypatch.setenv("FLAPJACK_ACCESS_TOKEN", "access")
    monkeypatch.setenv("FLAPJACK_HTTP_API", "https://example.org/lab/api/")
    monkeypatch.delenv("FLAPJACK_WS_API", raising=False)
    api = Flapjack.from_env()
    assert api.http_url_base == "https://example.org/lab"
    assert api.ws_url_base == "wss://example.org/lab"
    assert Flapjack("localhost:8000").ws_url_base == "ws://localhost:8000"
    assert Flapjack(ws_url="wss://ws.example.org/ws/").ws_url_base == "wss://ws.example.org"


def test_pagination_no_forwarding(monkeypatch):
    first, last = Mock(is_redirect=False), Mock(is_redirect=False)
    first.json.return_value = {"results": [{"id": 1}], "next": "https://elsewhere.invalid"}
    last.json.return_value = {"results": [{"id": 2}], "next": None}
    request = Mock(side_effect=[first, last])
    monkeypatch.setattr(requests, "request", request)
    api = Flapjack()
    api.log_in_token("user", "access")
    assert api.get("study", limit=1, search="x").id.tolist() == [1, 2]
    call = request.call_args
    assert call.args[1] == "http://localhost:8000/api/study/"
    assert call.kwargs["params"] == {"limit": 1, "offset": 1, "search": "x"}


def test_secure_prefixed_requests(monkeypatch):
    request = Mock(return_value=Mock(is_redirect=True))
    connect = MagicMock()
    connect.return_value.__enter__.return_value.recv.return_value = json.dumps(
        {"type": "measurements", "data": "{}"})
    monkeypatch.setattr(requests, "request", request)
    monkeypatch.setattr("flapjack.flapjack.connect", connect)
    api = Flapjack("https://example.org/lab/api/")
    with pytest.raises(FlapjackError, match="Log in"):
        api.measurements(sample=1)
    connect.assert_not_called()
    api.log_in_token("user", "access")
    with pytest.raises(FlapjackError, match="canonical"):
        api.get("study")
    request.assert_called_once()
    assert request.call_args.args == ("GET", "https://example.org/lab/api/study/")
    assert request.call_args.kwargs["allow_redirects"] is False
    assert api.measurements(sample=1).empty
    connect.assert_called_once()
    assert connect.call_args.args[0].partition("?")[0] == (
        "wss://example.org/lab/ws/registry/measurements")


def test_update_does_not_delete_or_post_twice():
    api = Flapjack()
    api.rest = Mock(side_effect=[{"results": [{"id": 1, "name": "Demo"}], "next": None},
                                 {"id": 1, "name": "Demo"}])
    api.create("study", name="Demo", description="new", overwrite=True, confirm=False)
    assert [call.args[0] for call in api.rest.call_args_list] == ["GET", "PATCH"]


def test_notebook_filters():
    params = Flapjack().parse_params(study=pd.Series([1]), signal=np.array([3, 4]),
                                     type="Mean Expression", biomass_signal=pd.Series([5]))
    assert params["analysis"] == {"type": "Mean Expression", "biomass_signal": 5}
    assert params["study"] == [1]
    assert params["signal"] == [3, 4]
    assert params["plotOptions"]["plot"] == "Mean +/- std"
    json.dumps(params)


@pytest.mark.parametrize("query", [
    {"signal": [2]}, {"assay": []}, {"study": 1.2}, {"study": True},
    {"study": 1, "biomass_signal": [2, 3], "type": "Alpha"},
    {"study": 1, "type": "Heatmap", "analyte1": 2, "analyte2": 2},
    {"study": 1, "type": "Rho", "signal": [2], "ref_signal": 3, "biomass_signal": 4},
])
def test_bad_query(query):
    with pytest.raises(ValueError):
        Flapjack().parse_params(**query)


@pytest.mark.parametrize("data,sample", [
    ([], 1), ([{"Time": 0, "Measurement": np.nan}], 1),
    ([{"Time": 0, "Measurement": 2}], [1, 2]),
])
def test_bad_append(data, sample):
    with pytest.raises(ValueError):
        Flapjack().upload_measurements(data, sample=sample, signal=1)


def socket_client(*events):
    api = Flapjack()
    socket = MagicMock()
    socket.__enter__.return_value = socket
    socket.recv.side_effect = [json.dumps(event) for event in events]
    api._socket = Mock(return_value=socket)
    return api, socket


def test_analysis_collects_all_frames_even_at_100_percent():
    api, _ = socket_client(
        {"type": "progress_update", "progress": 50, "data": '{"Sample":{"0":2}}'},
        {"type": "progress_update", "progress": 100, "data": '{"Sample":{"0":4}}'},
        {"type": "finished"})
    assert api.analysis(assay=1, type="Velocity").Sample.tolist() == [2, 4]


def test_instrument_protocol():
    api, socket = socket_client(
        {"type": "ready_for_file", "data": {"assay_id": 2}},
        {"type": "input_requests", "data": {"dna": ["B", "A"], "signal": ["GFP"], "chemical": []}},
        {"type": "progress", "data": 1}, {"type": "creation_done"})
    result = api.upload(dict(study=1, machine="BMG", name="A", description="Test", temperature=37),
                        b"workbook", lambda names: {"dna": {"A": 1, "B": 2}, "signal": {"GFP": 3}})
    assert result == 2
    assert socket.send.call_args_list[1].args[0] == b"workbook"
    assert json.loads(socket.send.call_args.args[0])["data"] == {
        "dna": [2, 1], "chemical": [], "signal": [3]}
    assert socket.recv.call_count == 4


def test_unexpected_frame():
    api, _ = socket_client({"type": "unknown"})
    with pytest.raises(FlapjackError, match="Unexpected"):
        api.plot(study=1)


def test_reuse_notifies_without_changing_dataframe(capsys):
    api = Flapjack()
    row = {"id": 7, "name": "Demo", "description": "test", "public": False}
    api.rest = Mock(side_effect=[{"results": [], "next": None}, row,
                                 {"results": [row], "next": None}])
    fields = dict(name="Demo", description="test", confirm=False, overwrite=False)
    created = api.create("study", **fields)
    assert not capsys.readouterr().out
    existing = api.create("study", **fields)
    pd.testing.assert_frame_equal(created, existing)
    assert [call.args[0] for call in api.rest.call_args_list] == ["GET", "POST", "GET"]
    assert api.rest.call_args.kwargs["is_owner"] is True
    notice = capsys.readouterr().out.lower()
    assert "existing study" in notice and "7" in notice


def test_reuse_compares_normalized_signal_fields():
    api = Flapjack()
    rows = []

    def rest(method, model, **fields):
        assert model == "signal"
        if method == "GET":
            return {"results": [r for r in rows if r["name"] == fields["name"]], "next": None}
        assert method == "POST"
        # Mirror the server's text trimming and SignalSerializer.validate_color.
        row = {key: value.strip() for key, value in fields.items()}
        row.update(id=len(rows) + 1, color=row["color"].lower())
        rows.append(row)
        return row

    api.rest = rest

    def create(color, description="Reporter", name="GFP"):
        result = api.create("signal", name=name, color=color, description=description,
                            confirm=False, overwrite=False)
        return result.id.tolist()

    assert [create(c) for c in ("RED", "red", "RED")] == [[1], [1], [1]]
    assert create(" RED ", " Reporter ", " GFP ") == [1]
    assert len(rows) == 1
    assert create("blue") == [2]
    assert create("RED", "reporter") == [3]
    assert create("RED") == [1]


@pytest.mark.parametrize("model,fields", [
    ("sample", dict(assay=5, row=0, col=1, strain=[2, 1], supplements=[4, 3])),
    ("vector", dict(name="V", dnas=[1, 2])),
    ("study", dict(name="Demo", shared_with=["a@example.org", "b@example.org"])),
])
def test_reuse_ignores_relationship_order(model, fields):
    row = {k: v[::-1] if isinstance(v, list) else v for k, v in fields.items()}
    api = Flapjack()
    api.rest = Mock(side_effect=[{"results": [dict(row, id=1)], "next": None},
                                 dict(row, id=2), dict(row, id=2)])
    result = api.create(model, confirm=False, overwrite=False, **fields)
    assert [call.args[0] for call in api.rest.call_args_list] == ["GET"]
    assert result.id.tolist() == [1]


def test_ambiguous_overwrite_refused_across_pages():
    api = Flapjack()
    api.rest = Mock(side_effect=[
        {"results": [{"id": 1, "name": "Demo"}], "next": "another page"},
        {"results": [{"id": 2, "name": "Demo"}], "next": None},
    ])
    with pytest.raises(ValueError, match="Multiple matches"):
        api.create("study", name="Demo", description="new", overwrite=True, confirm=False)
    assert [call.args[0] for call in api.rest.call_args_list] == ["GET", "GET"]


def test_interrupted_sample_update_preserves_id_and_patch():
    api = Flapjack()
    fields = dict(assay=2, row=0, col=1, strain=[5])
    extra = dict(supplements=[8], sboluri="https://example.org/design")
    api.rest = Mock(side_effect=[{"results": [], "next": None}, dict(fields, id=9),
                                 requests.Timeout("interrupted")])
    with pytest.raises(FlapjackError, match="Sample 9") as raised:
        api.create("sample", confirm=False, **fields, **extra)
    assert [call.args[0] for call in api.rest.call_args_list] == ["GET", "POST", "PATCH"]
    assert isinstance(raised.value.__cause__, requests.Timeout)
    assert raised.value.sample_id == 9
    assert raised.value.pending == extra
    assert isinstance(raised.value, flapjack.SampleUpdateError)
    api.rest.side_effect = [dict(fields, id=9, **extra)]
    result = api.patch("sample", raised.value.sample_id, **raised.value.pending)
    api.rest.assert_called_with("PATCH", "sample/9", **extra)
    assert result.id.tolist() == [9]


def test_retry_refuses_duplicate_sample_at_occupied_well():
    api = Flapjack()
    fields = dict(assay=2, row=0, col=1, strain=[5])
    existing = dict(fields, id=9, supplements=[])
    api.rest = Mock(side_effect=[{"results": [existing], "next": None},
                                 dict(fields, id=10), dict(fields, id=10, supplements=[8])])
    with pytest.raises(FlapjackError, match="9"):
        api.create("sample", confirm=False, **fields, supplements=[8])
    assert [call.args[0] for call in api.rest.call_args_list] == ["GET"]
