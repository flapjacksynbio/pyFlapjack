"""Run each script with a local registry and record every attempted write."""

from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path
import runpy
from unittest.mock import Mock

import pytest

from flapjack import Flapjack


@pytest.fixture
def registry(monkeypatch):
    api = Flapjack()
    records = defaultdict(list)
    observations = []
    writes = Counter()

    def rest(method, path, **fields):
        model, _, pk = path.partition("/")
        rows = records[model]
        if method == "GET":
            fields.pop("offset")
            return {"results": [row.copy() for row in rows
                                if all(row[k] == v for k, v in fields.items())], "next": None}
        writes[method, model] += 1
        if method == "POST":
            if model == "study":
                fields["is_owner"] = True
            rows.append(dict(id=len(rows) + 1, **fields))
            return rows[-1].copy()
        assert method == "PATCH"
        row = rows[int(pk) - 1]
        row.update(fields)
        return row.copy()

    def append(df, *, sample, signal):
        writes["append", "measurement"] += len(df["Time"])
        observations.extend((sample, signal, t, value)
                            for t, value in zip(df["Time"], df["Measurement"]))
        return True

    api.rest = rest
    api.upload_measurements = append
    monkeypatch.setattr(Flapjack, "from_env", lambda: api)
    return records, observations, writes


def run(kind, description="test"):
    path = Path(__file__).resolve().parents[1] / "scripts" / f"simulate_{kind}.py"
    runpy.run_path(str(path))["main"]([str(path), "run", description])


@pytest.mark.parametrize("kind, samples, points", [
    ("inducer", 12, 2400), ("heatmap", 144, 28800), ("repressilator", 5, 2000),
])
def test_decline_before_any_writes(registry, monkeypatch, kind, samples, points):
    records, observations, writes = registry
    prompt = Mock(return_value="no")
    monkeypatch.setattr("builtins.input", prompt)
    run(kind)
    prompt.assert_not_called()
    assert len(records["sample"]) == samples
    assert len(observations) == len({obs[:3] for obs in observations}) == points
    before = deepcopy(records), observations.copy()
    writes.clear()

    run(kind)
    assert not writes
    prompt.assert_called_once()
    assert (records, observations) == before


def test_repeated_name_requires_a_fresh_destination(registry, monkeypatch):
    records, observations, writes = registry
    run("inducer")
    before = deepcopy(records["sample"]), observations.copy()
    writes.clear()

    # Changing the description must not bypass the destination check.
    monkeypatch.setattr("builtins.input", Mock(side_effect=["yes", " run "]))
    run("inducer", description="changed")
    assert not writes

    monkeypatch.setattr("builtins.input", Mock(side_effect=["yes", "second"]))
    run("inducer")
    assert writes == {
        ("POST", "assay"): 1, ("POST", "sample"): 12, ("PATCH", "sample"): 12,
        ("append", "measurement"): 2400,
    }
    assert [row["name"] for row in records["assay"]] == ["run", "second"]
    assert (records["sample"][:12], observations[:2400]) == before
    assert len(observations) == len({obs[:3] for obs in observations}) == 4800
    assert {row["assay"] for row in records["sample"][12:]} == {2}


def test_ambiguous_study_refuses_to_write(registry):
    records, _, writes = registry
    records["study"] = [dict(id=i, name="Repressilator simulation", is_owner=True)
                        for i in (1, 2)]
    run("repressilator")
    assert not writes
