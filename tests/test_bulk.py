from unittest.mock import Mock

import pandas as pd
import pytest
import requests

from flapjack import Flapjack


def test_export_cursor_and_file(tmp_path, monkeypatch):
    api = Flapjack()
    api.rest = Mock(side_effect=[{"results": [{"value": 2}], "next_after": 12},
                                 {"results": [{"value": 3}], "next_after": None}])
    assert api.bulk_export(assay=7, batch_size=1).value.tolist() == [2, 3]
    api.rest.assert_called_with("GET", "bulk_export", assay=7, limit=1, after=12)
    pages = [Mock(is_redirect=False, headers={"X-Next-After": "12"}, content=b"value\r\n2\r\n"),
             Mock(is_redirect=False, headers={}, content=b"value\r\n3\r\n")]
    monkeypatch.setattr(requests, "request", Mock(side_effect=pages))
    path = api.bulk_export(assay=7, filename=tmp_path / "test.csv")
    assert path.read_bytes() == b"value\r\n2\r\n3\r\n"
    with pytest.raises(FileExistsError):
        api.bulk_export(filename=path)


def test_mapped_batches_and_progress():
    api = Flapjack()
    api.rest = Mock(return_value=dict(samples_created=1, measurements_created=1, vectors_created=1))
    progress = Mock()
    df = pd.DataFrame({"name": ["x", "x"], "score": [-1., 2.]})
    result = api.bulk_import(2, df, construct_column="name", value_column="score", signal=3,
                             batch_size=1, dry_run=True, progress=progress)
    assert result["samples_created"] == result["batches"] == 2
    assert api.rest.call_args.kwargs["rows"] == [
        dict(row=2, col=1, time=0, vector_name="x", signal_id=3, value=2.)]
    assert api.rest.call_args.kwargs["dry_run"]
    progress.assert_called_with(2, 2)
    assert list(df) == ["name", "score"]


def test_bad_import_never_sends():
    api = Flapjack()
    api.rest = Mock()
    with pytest.raises(ValueError):
        api.bulk_import(1, [{"value": float("inf")}], signal=1)
    with pytest.raises(ValueError):
        api.bulk_import(1, [{"row": 1, "value": 2}] * 2, signal=1, batch_size=1)
    api.rest.assert_not_called()
