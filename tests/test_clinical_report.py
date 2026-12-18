"""Validate standard report provenance, held-out calibration and privacy."""

from base64 import b64encode
from hashlib import sha256

import numpy as np
import pytest
from numpy.testing import assert_allclose

from bcp.analysis import _folds, standardize
from bcp.clinical_report import clinical_html
from bcp.data import load_data
from bcp.demo import demo_data
from bcp.models import registry
from bcp.pipeline import Pipeline
from bcp.time_metrics import calibration


@pytest.mark.parametrize("name", ["cox", "aft", "ensemble"])
def test_calibration_uses_held_out_predictions(name: str) -> None:
    """Reconstruct day-365 groups with the selected model on each training split."""
    train, test = demo_data()
    report, _ = Pipeline().run(train, test, name)
    training, _, features = load_data(train, test)
    x = training[features].to_numpy(dtype=float)
    time, event, study = (
        training[key].to_numpy(dtype=float) for key in ("PROGRESSDAY", "PROGRESS", "STUDYTYPE")
    )
    folds = _folds(study, event)
    predictions = np.full(len(time), np.nan)
    for fold in range(3):
        held = folds == fold
        fit_x, held_x = standardize(x[~held], x[held])
        fitted = registry()[name]()
        fitted.fit(fit_x, time[~held], event[~held])
        predictions[held] = 1 - fitted.survival(held_x, np.full(len(held_x), 365.0))
    for group in (1, 2):
        mask = study == group
        expected = calibration(time[mask], event[mask], predictions[mask], 365)
        actual = report["calibration"][str(group)]
        assert len(actual) == len(expected) == 5
        assert sum(point["n"] for point in actual) == int(mask.sum())
        for point, target in zip(actual, expected, strict=True):
            assert_allclose([point[k] for k in target], list(target.values()))


def test_private_bilingual_html() -> None:
    """Use aggregate fields only, including when inputs have unsafe labels."""
    train, test = demo_data()
    report, _ = Pipeline().run(train, test)
    report["patients"][0].update({"id": "PRIVATE-ID", "effects": {"AGE": 1234567.89}})
    report["curves"] = [["PRIVATE-CURVE"]]
    report["importance"] = {"AGE": 0.7, "<script>PRIVATE</script>": 0.3}
    data = clinical_html(report, train)
    assert data == clinical_html(report, train)
    html = data.decode()
    style = html.split("<style>")[1].split("</style>")[0]
    digest = b64encode(sha256(style.encode()).digest()).decode()
    assert f"default-src 'none'; style-src 'sha256-{digest}'" in html
    assert "PRIVATE" not in html and "••••" not in html and "1234567.89" not in html
    assert "<script" not in html and "http:" not in html and "https:" not in html
    assert "Важность признаков" in html and "Feature importance" in html
    assert "Синтетические данные" in html and "Research use only" in html
    assert "Ограничения" in html and "Limitations" in html
    assert "AGE" in html and "Feature 2" in html and "70.0%" in html
    assert html.count('<svg class="chart"') == 2
    assert "Day 365 risk calibration" in html
    point = report["calibration"]["1"][0]
    assert f"{point['predicted']:.1%}" in html and f"{point['observed']:.1%}" in html
    for row in report["scores"]:
        for key in ("c1", "c2", "score"):
            assert f"{row[key]:.4f}" in html


@pytest.mark.parametrize("last_day", [250, 500])
def test_insufficient_follow_up_or_size(last_day: int) -> None:
    """Omit extrapolated estimates and risk groups with fewer than five people."""
    train = (
        "USUBJID,STUDYTYPE,AGE,PROGRESSDAY,PROGRESS\n"
        "TR001,1,52,110,1\nTR002,1,58,110,0\nTR003,1,49,140,1\n"
        f"TR004,1,61,{last_day},0\nTR005,2,38,125,0\n"
        f"TR006,2,51,190,1\nTR007,2,62,190,1\nTR008,2,68,{last_day},0\n"
    ).encode()
    test = b"USUBJID,STUDYTYPE,AGE,PROGRESSDAY\nPRIVATE1234,1,55,92\nPRIVATE8888,2,40,\n"
    report, _ = Pipeline().run(train, test)
    assert report["calibration"] == {"1": [], "2": []}
    html = clinical_html(report, train).decode()
    assert html.count("Insufficient follow-up") == 2
    assert "Local training cohort" in html and "PRIVATE" not in html and "TR001" not in html
    assert "before day 99 for 1" in html and "unknown for 1" in html
    report["eligibility"] = {"early": 0, "missing": 0}
    assert b"Test eligibility check" not in clinical_html(report, train)


def test_invalid_aggregate_rejected() -> None:
    """Fail closed on mismatched inputs and impossible or disclosive points."""
    train, test = demo_data()
    report, _ = Pipeline().run(train, test)
    with pytest.raises(ValueError, match="Training input"):
        clinical_html(report, test)
    point = report["calibration"]["1"][0]
    point["n"] = 4
    with pytest.raises(ValueError, match="Small calibration group"):
        clinical_html(report, train)
    point["n"] = 100
    for value in (-0.1, 1.01, float("nan")):
        point["observed"] = value
        with pytest.raises(ValueError):
            clinical_html(report, train)
