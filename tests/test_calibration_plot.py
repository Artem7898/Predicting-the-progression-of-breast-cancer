"""Structural checks for offline, study-stratified calibration plots."""

import pytest
from defusedxml import ElementTree  # type: ignore[import-untyped]

from bcp.calibration_plot import calibration_svg


def test_calibration_svg() -> None:
    """Plot each supported model twice and avoid copying arbitrary report data."""
    points = [{"predicted": 0.2, "observed": 0.3, "n": 41}, {"predicted": 1, "observed": 1, "n": 5}]
    names = ("cox", "aft", "ensemble", "elastic", "gbsa", "rsf", "xgb", "cox_ranked")
    models = {name: {"calibration": {"1": points, "2": points}} for name in names}
    svg = calibration_svg({"models": models, "horizon": 180, "patients": [{"id": "PRIVATE"}]})
    doc = ElementTree.fromstring(svg)
    assert doc.tag == "{http://www.w3.org/2000/svg}svg"
    lines = doc.findall(".//{*}polyline")
    assert len(lines) == 14
    assert len({line.attrib["stroke"] for line in lines}) == 7
    assert lines[0].attrib["points"] == "100.00,350.00 500.00,0.00"
    assert svg.count(b"M0 500L500 0") == 2
    assert svg.count(b"STUDYTYPE = ") == 2
    assert b"180 days" in svg and b"n = 41" in svg
    assert b"PRIVATE" not in svg and b"cox_ranked" not in svg


def test_missing_support() -> None:
    """Keep the panel and a single supported group visible without inventing a line."""
    point = {"predicted": 0.4, "observed": 0.5, "n": 10}
    models = {"aft": {"calibration": {"1": [point], "2": []}}}
    svg = calibration_svg({"horizon": 365, "models": models})
    assert svg.count(b"Insufficient data") == 1
    assert b"n = 10" in svg and b"polyline" not in svg


def test_invalid_values() -> None:
    """Refuse to emit unplottable numbers or out-of-range coordinates."""
    with pytest.raises(ValueError):
        calibration_svg({"horizon": float("nan"), "models": {}})
    point = {"predicted": 1.2, "observed": 0.5, "n": 10}
    with pytest.raises(ValueError):
        calibration_svg({"horizon": 365, "models": {"cox": {"calibration": {"1": [point]}}}})
