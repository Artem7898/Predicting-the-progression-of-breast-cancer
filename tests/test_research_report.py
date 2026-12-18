"""Offline aggregate HTML report, independent of any private or public files."""

from base64 import b64encode
from hashlib import sha256
from typing import Any

import pytest

from bcp.calibration_plot import calibration_svg
from bcp.cohorts import PUBLIC_SHA
from bcp.research_report import research_html


@pytest.fixture
def report() -> dict[str, Any]:
    """Build aggregate fields plus private fields the renderer must never serialize."""
    stats = {
        "brier": {"mean": 0.12, "supported": 6},
        "auc": {"mean": 0.68, "supported": 5},
        "uno": {"mean": None, "supported": 0},
    }
    model = {
        "means": {"c1": 0.62, "c2": 0.76, "score": 0.69},
        "ci95": {"c1": [0.58, 0.66], "c2": [0.72, 0.81], "score": [0.64, 0.73]},
        "time_metrics": {"1": stats, "2": stats},
    }
    holdout = {
        "train": 45,
        "test": 35,
        "models": {"cox": {"c": 0.55, "brier": None, "auc": 0.52, "uno": None}},
    }
    return {
        "input_sha256": {"train": "SECRET"},
        "models": {"cox": model, "<script>SECRET</script>": {}},
        "patients": [{"id": "SECRET"}],
        "design": {"folds": 3, "repeats": 2, "inner": 2, "bootstrap": 100},
        "predictor_count": 4,
        "horizon": 365,
        "cohorts": {"1": {"n": 45, "events": 20}, "2": {"n": 35, "events": 14}},
        "holdouts": {"1_to_2": holdout, "SECRET": {}},
    }


def test_offline_private_report(report: dict[str, Any]) -> None:
    """Include only known models, numeric statistics and the exact generated plot."""
    plot = calibration_svg(report)
    html = research_html(report, plot).decode()
    style = html.split("<style>")[1].split("</style>")[0]
    style_digest = b64encode(sha256(style.encode()).digest()).decode()
    assert f"default-src 'none'; style-src 'sha256-{style_digest}'; img-src data:" in html
    assert "data:image/svg+xml;base64," + b64encode(plot).decode() in html
    assert all(word not in html for word in ("<script", "SECRET", "GBSG", "Calendar split"))
    assert "Локальный обучающий CSV" in html and "Local training CSV" in html
    assert "0.6900" in html and "0.6400–0.7300" in html
    assert "0.5800–0.6600" in html and "0.7200–0.8100" in html
    assert "0.6800<small>5/6" in html and "—<small>0/6" in html
    assert "STUDYTYPE 1 → 2" in html and "n = 45 → 35" in html


def test_public_report(report: dict[str, Any]) -> None:
    """Distinguish the named public cohorts and show only applicable transfer models."""
    report["input_sha256"] = PUBLIC_SHA.copy()
    report["holdouts"]["calendar"] = {"train": 20, "test": 15, "models": {}}
    report["cutoff_year"] = 1991
    html = research_html(report, calibration_svg(report)).decode()
    assert "GBSG" in html and "Rotterdam" in html and "Local training CSV" not in html
    assert "recurrence-free survival" in html and "Research use only" in html
    assert "Calendar split · test from 1991" in html and "No eligible models" in html


def test_reject_substitution(report: dict[str, Any]) -> None:
    """Reject arbitrary images and non-finite values rather than interpolating them."""
    with pytest.raises(ValueError):
        research_html(report, b"<svg>SECRET</svg>")
    report["models"]["cox"]["means"]["c1"] = float("inf")
    with pytest.raises(ValueError):
        research_html(report, calibration_svg(report))


def test_demo_and_early_follow_up(report: dict[str, Any]) -> None:
    report["demo"] = True
    report["eligibility"] = {"early": 8, "missing": 2}
    html = research_html(report, calibration_svg(report)).decode()
    assert "Synthetic demonstration" in html
    assert "before day 99 for 8 subjects" in html
    assert "Дата неизвестна у 2" in html
