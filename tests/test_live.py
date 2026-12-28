"""Opt in with FLAPJACK_TEST_API pointing at a disposable local /api/ URL."""
import json
import os
from secrets import token_hex
from urllib.parse import urlsplit

import pandas as pd
import pytest
import requests

from flapjack import Flapjack, FlapjackError, UploadError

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


def test_bulk_timeseries(tmp_path):
    api, _, _ = account()
    study = api.insert("study", name="Bulk", public=False, description="test")["id"]
    def make(name):
        return api.insert("assay", study=study, name=name, machine="test",
                          temperature=0, description="test")["id"]
    assay = make("A")
    signal = api.insert("signal", name="test", description="test")["id"]
    rows = [dict(row=1, time=i, value=i - 2, vector_name='A, "B"') for i in range(5)]
    response = api.bulk_import(assay, rows, signal=signal, batch_size=2)
    assert response["vectors_created"] == response["samples_created"] == 1
    assert response["measurements_created"] == 5
    data = api.bulk_export(assay=assay, batch_size=2)
    assert data.value.tolist() == [-2, -1, 0, 1, 2]
    assert data.vector_id.nunique() == 1
    for fmt in ("csv", "jsonl"):
        path = api.bulk_export(assay=assay, batch_size=2, filename=tmp_path / ("test." + fmt))
        table = pd.read_csv(path) if fmt == "csv" else pd.read_json(path, lines=True)
        assert table.vector_name.tolist() == data.vector_name.tolist()
        assert api.bulk_import(make(fmt), table)["measurements_created"] == 5
    with pytest.raises(requests.HTTPError):
        api.bulk_import(assay, data)


@pytest.mark.skipif(not os.getenv("FLAPJACK_TEST_MPRA"), reason="Requires the combined MPRA TSV")
def test_mpra_round_trip(tmp_path):
    source = pd.read_csv(os.environ["FLAPJACK_TEST_MPRA"], sep="\t", header=None,
                         usecols=[1, 4], names=["expression", "name"], keep_default_na=False,
                         float_precision="round_trip", quoting=3)
    assert len(source) == 119797 and source.name.nunique() == 118413
    api, _, _ = account()
    study = api.insert("study", name="MPRA", public=False, description="test")["id"]
    signal = api.insert("signal", name="MPRA standardized expression", description="test")["id"]
    strain = api.insert("strain", name=token_hex(8), description="test")["id"]
    source["strain_ids"] = [[strain]] * len(source)
    first, second = [api.insert("assay", study=study, name=name, temperature=0,
                                machine="test", description="test")["id"] for name in ("A", "B")]
    report = api.bulk_import(first, source, signal=signal, construct_column="name",
                             value_column="expression")
    assert report["batches"] == 24
    result = api.bulk_export(assay=first)
    assert result.vector_name.tolist() == source.name.tolist()
    assert result.value.tolist() == source.expression.tolist()
    assert result.row.tolist() == list(range(1, len(source) + 1))
    assert result.strain_ids.tolist() == source.strain_ids.tolist()
    assert result.vector_id.nunique() == len(source)
    assert api.bulk_import(second, result)["vectors_created"] == 0
    path = api.bulk_export(assay=second, filename=tmp_path / "round.csv")
    copy = pd.read_csv(path, keep_default_na=False, float_precision="round_trip")
    for col in ["value", "vector_name", "vector_id", "signal_id", "row", "col", "time"]:
        assert result[col].tolist() == copy[col].tolist(), col
    assert copy.assay_id.eq(second).all() and copy.measurement_id.is_unique
