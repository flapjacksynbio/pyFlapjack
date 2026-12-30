"""Run each script with a local registry and record every attempted write."""

from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path
import runpy
from unittest.mock import Mock

import pytest

from flapjack import Flapjack, FlapjackError, Simulator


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
            offset = fields.pop("offset")
            matches = [row.copy() for row in rows
                       if all(row[k] == v for k, v in fields.items())]
            # Place same-name strains on separate pages.
            if model == "strain":
                return {"results": matches[offset:offset + 1], "next": offset + 1 < len(matches)}
            return {"results": matches, "next": None}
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

    api.rest = Mock(side_effect=rest)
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
    rest = Flapjack.from_env().rest
    rest.reset_mock()

    run(kind)
    assert not writes
    assert [call.args for call in rest.call_args_list] == [("GET", "study"), ("GET", "assay")]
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


def simulate(kind):
    if kind != "Simulator":
        return run(kind)
    api = Flapjack.from_env()
    simulator = Simulator(study_name="Simulation", assay_name="run", dna_name="pSIM1")
    simulator.create_meta_objects(api)
    simulator.create_data(api, lambda p, *_: p, n_samples=1, nt=1, dt=1, sim_steps=1)


@pytest.mark.parametrize("kind", ["inducer", "heatmap", "repressilator", "Simulator"])
@pytest.mark.parametrize("reverse", [False, True])
def test_ambiguous_strains_refuse_before_any_write(registry, kind, reverse, capsys):
    records, observations, writes = registry
    records["strain"] = [dict(id=i, name="Simulated strain", description="Gompertz growth model")
                         for i in (17, 42)]
    if reverse:
        records["strain"].reverse()
    if kind == "Simulator":
        with pytest.raises(FlapjackError) as error:
            simulate(kind)
        message = str(error.value)
    else:
        simulate(kind)
        message = capsys.readouterr().out
    assert not writes
    assert not observations
    assert "Multiple" in message and "Simulated strain" in message
    assert "17" in message and "42" in message


def test_ambiguous_strains_after_rename_leave_study_unchanged(registry, monkeypatch):
    records, _, writes = registry
    run("inducer")
    records["strain"].append(dict(records["strain"][0], id=2))
    writes.clear()
    monkeypatch.setattr("builtins.input", Mock(side_effect=["yes", "second"]))
    run("inducer")
    assert not writes
    assert [row["name"] for row in records["assay"]] == ["run"]


@pytest.mark.parametrize("kind", ["inducer", "heatmap", "repressilator", "Simulator"])
@pytest.mark.parametrize("descriptions, expected", [
    ([], 1),
    (["Other"], 2),
    (["Gompertz growth model"], 1),
    (["Other", "Gompertz growth model"], 2),
    (["Gompertz growth model", "Other"], 1),
])
def test_simulation_uses_exact_strain(registry, kind, descriptions, expected):
    records, observations, writes = registry
    records["strain"] = [dict(id=i, name="Simulated strain", description=description)
                         for i, description in enumerate(descriptions, 1)]
    simulate(kind)
    assert observations
    assert all(sample["strain"] == [expected] for sample in records["sample"])
    assert writes["POST", "strain"] == int(expected > len(descriptions))
    assert not writes["PATCH", "strain"]
