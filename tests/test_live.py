"""Opt in with FLAPJACK_TEST_API pointing at a disposable local /api/ URL."""
import json
import os
from secrets import token_hex
from urllib.parse import urlsplit

import pandas as pd
import pytest
import requests

from flapjack import Flapjack, FlapjackError, Simulator, UploadError
from flapjack._simulation import prepare_run

URL = os.getenv("FLAPJACK_TEST_API")
pytestmark = pytest.mark.skipif(not URL, reason="Requires disposable Flapjack API")


def account():
    assert urlsplit(URL).hostname in {"localhost", "127.0.0.1"}
    client = Flapjack(URL, timeout=15)
    name, password = "test" + token_hex(6), token_hex(16)
    email = name + "@example.org"
    client.sign_up(name, password, email)
    return client, email, password


def test_account_and_sharing():
    api, email, password = account()
    other, address, _ = account()
    assert api.info()["http_api"].rstrip("/") == URL.rstrip("/")
    api.log_out()
    api.log_in(email, password)
    api.access_token = "expired"
    assert api.user_info()["email"] == email
    api.change_username(password, "new" + token_hex(6))
    api.change_email(password, "new" + email)
    api.change_password(password, token_hex(16))
    assert api.user_info()["username"] == api.username
    assert api.get("user", identifier=address).iloc[0].email == address
    study = api.insert("study", name="Shared", description="test")["id"]
    api.patch("study", study, shared_with=[address])
    assert other.get("study", id=study).iloc[0].is_shared_with_me
    with pytest.raises(requests.HTTPError):
        other.patch("study", study, name="Denied")
    other.leave_study(study)
    assert other.get("study", id=study).empty
    assert api.delete("study", study, confirm=False)
    api.log_out()
    other.log_out()


def test_registry_analysis_plot_and_file(tmp_path):
    api, _, _ = account()
    study = api.create("study", name="Demo", description="example").id[0]
    assay = api.insert("assay", name="A", study=study, machine="Reader", temperature=30,
                       description="test")["id"]
    dna = api.insert("dna", name="Insert")["id"]
    vector = api.insert("vector", name="V", dnas=[dna])["id"]
    assert api.get("vectorall").iloc[0].dnas[0]["id"] == dna
    strains = [api.insert("strain", name=token_hex(8), description="test")["id"]
               for _ in range(2)]
    chemical = api.insert("chemical", name="A", description="test")["id"]
    supplement = api.insert("supplement", chemical=chemical, concentration=0.001,
                            name="A 1mM")["id"]
    sample = api.create("sample", strain=strains, vector=vector, assay=assay,
                        supplements=[supplement], row=1, col=1).id[0]
    assert api.get("sample", id=sample).iloc[0].supplements == [supplement]
    for label in ["GFP", "OD"]:
        api.insert("signal", name=label, description="test")
    signals = api.get("signal", limit=1)
    assert len(signals) == 2
    for label, scale in [("GFP", 20), ("OD", 1)]:
        df = pd.DataFrame({"Time": range(6), "Measurement": [scale*i for i in range(1, 7)]})
        api.upload_measurements(df, signal=signals[signals.name == label].id, sample=[sample])
    assert len(api.get("strain_in_assay", id=assay)) == 2
    gfp = signals[signals.name == "GFP"].id.iloc[0]
    od = signals[signals.name == "OD"].id.iloc[0]
    query = dict(sample=sample, signal=[gfp])
    api.access_token = "expired"
    assert len(api.measurements(**query)) == 6
    assert api.analysis(type="Mean Expression", biomass_signal=od, **query).Expression[0] == 70
    assert api.plot(**query).data
    assert api.plot_json(analysis={"type": "Mean Expression", "biomass_signal": od},
                         **query)["data"][0]["y"] == [70]
    assert api.analysis(type="Velocity", sample=[999999999]).empty
    assert api.plot(sample=[999999999]) is None
    other, _, _ = account()
    with pytest.raises(FlapjackError, match="not writable"):
        other.upload_measurements(df, **query)
    path = tmp_path / "example.json"
    path.write_text(json.dumps({
        "Times": [0, 1, 2], "Selected colonies": [1], "dnas": {"1": ["Insert"]},
        "Radius": {"1": [1, 2, 3]}, "pos": {"1": [1, 1]},
        "Fluorescence Intensity": {"GFP": {"1": [9, 8, 7]}},
        "media": ["Demo"], "strain": [token_hex(8)]
    }))
    meta = dict(study=study, name="B", machine="FluoPi", description="example", temperature=30)
    imported = api.upload(meta, path, {"signal": {"GFP": gfp}, "dna": {"Insert": dna}})
    assert len(api.measurements(assay=imported)) == 6
    with pytest.raises(UploadError) as error:
        api.upload(meta, path, {})
    assert error.value.assay_id != imported


def test_multisample_analysis_and_reference_channel():
    import math

    api, _, _ = account()
    study = api.insert("study", name="Series", description="test")["id"]
    assay = api.insert("assay", study=study, name="series", machine="reader",
                       temperature=30, description="test")["id"]
    dna = api.insert("dna", name="Insert")["id"]
    vector = api.insert("vector", name="V", dnas=[dna])["id"]
    strain = api.insert("strain", name=token_hex(8), description="test")["id"]
    od, reference, reporter = [
        api.insert("signal", name=name, description="test")["id"]
        for name in ("OD", "Reference", "Reporter")
    ]
    for col in (1, 2):
        sample = api.insert("sample", assay=assay, row=1, col=col,
                            vector=vector, strain=strain)["id"]
        for signal, scale in [(od, 1), (reference, 5), (reporter, 10)]:
            api.upload_measurements([
                {"Time": i/4, "Measurement": scale*(0.1+0.8*math.exp(-math.exp(-0.7*(i/4-5))))}
                for i in range(60)
            ], sample=sample, signal=signal)
    frames = list(api.iter_analysis(assay=assay, signal=[reference, reporter],
                                    type="Rho", biomass_signal=od, ref_signal=reference))
    assert len(frames) == 2
    for frame in frames:
        assert frame.set_index("Signal_id").loc[reporter, "Rho"] == pytest.approx(2)


def test_create_normalized_signal_and_overwrite(monkeypatch, capsys):
    api, _, _ = account()
    writes = []
    rest = api.rest

    def track(method, path, **fields):
        if method != "GET":
            writes.append((method, path))
        return rest(method, path, **fields)

    monkeypatch.setattr(api, "rest", track)
    fields = dict(name=token_hex(8), description="reporter", confirm=False)
    ids = [api.create("signal", color=color, **fields).id.item()
           for color in ("RED", "red", "RED")]
    assert ids == [ids[0]] * 3 and writes == [("POST", "signal")]
    assert capsys.readouterr().out.lower().count("existing signal") == 2
    assert api.get("signal", name=fields["name"]).color.tolist() == ["red"]
    updated = api.create("signal", color="blue", overwrite=True, **fields)
    assert updated.id.tolist() == [ids[0]] and updated.color.tolist() == ["blue"]
    assert writes[1:] == [("PATCH", f"signal/{ids[0]}")]
    other = api.create("signal", color="blue", **dict(fields, description="distinct"))
    assert other.id.item() != ids[0]
    with pytest.raises(ValueError, match="Multiple matches"):
        api.create("signal", color="red", overwrite=True, **fields)
    assert writes[2:] == [("POST", "signal")]


def test_simulation_refuses_duplicate_visible_strains(monkeypatch, capsys):
    api, _, _ = account()
    other, _, _ = account()
    fields = dict(name="Simulated strain", description="Gompertz growth model")
    private = other.insert("strain", **fields)["id"]
    first = api.create("strain", confirm=False, **fields).id.item()
    assert first != private
    second = api.insert("strain", **fields)["id"]
    assert second != first
    rest = api.rest

    def read_only(method, path, **params):
        assert method == "GET"
        if path == "strain":
            params["limit"] = 1
        return rest(method, path, **params)

    monkeypatch.setattr(api, "rest", read_only)
    assert set(api.create("strain", confirm=False, **fields).id) == {first, second}
    assert prepare_run(api, "Study", "test", "run", "test") is None
    assert "Multiple exact matches" in capsys.readouterr().out
    with pytest.raises(FlapjackError, match="Multiple exact matches"):
        Simulator(study_name="Study").create_meta_objects(api)
    assert api.get("study", name="Study", is_owner=True).empty


def test_interrupted_sample_recovery(monkeypatch):
    api, _, _ = account()
    study = api.insert("study", name="Recovery", description="test")["id"]
    assay = api.insert("assay", study=study, name="A", machine="reader",
                       temperature=30, description="test")["id"]
    strain = api.insert("strain", name=token_hex(8), description="test")["id"]
    chemical = api.insert("chemical", name="B", description="test")["id"]
    supplement = api.insert("supplement", chemical=chemical, concentration=0.001,
                            name="B 1mM")["id"]
    well = dict(assay=assay, row=1, col=1)
    extra = dict(supplements=[supplement], sboluri="https://example.org/design")
    writes = []
    rest = api.rest

    def interrupt_first_patch(method, path, **fields):
        if method != "GET":
            writes.append((method, path))
            if method == "PATCH" and len(writes) == 2:
                raise requests.Timeout("interrupted before dispatch")
        return rest(method, path, **fields)

    monkeypatch.setattr(api, "rest", interrupt_first_patch)
    with pytest.raises(FlapjackError) as raised:
        api.create("sample", confirm=False, strain=strain, **well, **extra)
    sample_id = raised.value.sample_id
    target = f"sample/{sample_id}"
    row = api.rest("GET", target)
    assert all(row[k] == v for k, v in well.items())
    assert row["strain"] == [strain] and not row["supplements"] and not row["sboluri"]
    with pytest.raises(FlapjackError):
        api.create("sample", confirm=False, strain=strain, **well, **extra)
    assert writes == [("POST", "sample"), ("PATCH", target)]
    api.patch("sample", sample_id, **raised.value.pending)
    samples = api.get("sample", **well)
    assert samples.id.tolist() == [sample_id]
    assert samples.strain.item() == [strain]
    assert all(samples[k].item() == v for k, v in extra.items())
    assert api.create("sample", confirm=False, strain=strain, **well, **extra).id.item() == sample_id
    assert writes == [("POST", "sample"), ("PATCH", target), ("PATCH", target)]
