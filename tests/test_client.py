import json
from unittest.mock import MagicMock, Mock

import numpy as np
import pandas as pd
import pytest
import requests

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
