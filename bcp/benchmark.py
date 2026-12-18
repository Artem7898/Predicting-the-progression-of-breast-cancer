"""Aggregate-only reports and explicitly held-out study and temporal validation."""

import argparse
import json
from collections.abc import Iterator
from dataclasses import asdict, replace
from hashlib import sha256
from typing import Any

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits  # type: ignore[import-untyped]

from .calibration_plot import calibration_svg
from .cohorts import Cohort, public_cohorts, training_cohort
from .competitors import grids
from .data import MAX_BYTES, _cohort, test_ids
from .intervals import intervals
from .metrics import concordance
from .research_report import research_html
from .storage import local_path, read_local, write_local
from .submission import make_submission, validate_submission
from .time_metrics import calibration, evaluate_time
from .validation import Design, Fold, _partitions, _score, _tune, _values, forecast, validate


def _mean_metrics(folds: list[Fold], name: str, group: str) -> dict[str, Any]:
    metrics = {}
    for key in ("brier", "auc", "uno"):
        values = [value for f in folds if (value := f.metrics[name][group][key]) is not None]
        metrics[key] = {
            "mean": float(np.mean(values)) if values else None,
            "supported": len(values),
        }
    return metrics


def summarize(cohort: Cohort, spec: Design, folds: list[Fold]) -> dict[str, Any]:
    """Compute per-repeat OOF scores, paired bootstrap CIs and held-out calibration."""
    frame = cohort.frame
    t, e, s = (_values(frame, k) for k in ("PROGRESSDAY", "PROGRESS", "STUDYTYPE"))
    coverage = np.zeros((spec.repeats, len(t)), dtype=int)
    for fold in folds:
        np.add.at(coverage[fold.repeat], fold.index, 1)
    if len(folds) != spec.repeats * spec.folds or not (coverage == 1).all():
        raise ValueError("Incomplete or overlapping outer folds")
    models = {}
    for name in spec.models:
        risks = np.empty_like(coverage, dtype=float)
        prob = np.empty_like(risks)
        for fold in folds:
            pred = fold.predictions[name]
            risks[fold.repeat, fold.index] = pred.risk
            prob[fold.repeat, fold.index] = pred.prob
        repeats = [_score(frame, risk) for risk in risks]
        # Fold-specific mortality scales need not agree, especially for RSF.
        within = [_score(frame.iloc[f.index], f.predictions[name].risk) for f in folds]
        models[name] = {
            "within_fold_means": {k: float(np.mean([r[k] for r in within])) for k in within[0]},
            "means": {k: float(np.mean([r[k] for r in repeats])) for k in repeats[0]},
            "repeats": repeats,
            "ci95": intervals(t, e, s, risks, spec.bootstrap, spec.seed),
            "time_metrics": {g: _mean_metrics(folds, name, g) for g in ("1", "2")},
            "calibration": {
                str(g): calibration(
                    t[s == g], e[s == g], prob[:, s == g].mean(axis=0), spec.horizon
                )
                for g in (1, 2)
            },
        }
    return {
        "design": asdict(spec),
        "horizon": spec.horizon,
        "input_sha256": cohort.hashes,
        "cohorts": {
            str(g): {"n": int((s == g).sum()), "events": int(e[s == g].sum())} for g in (1, 2)
        },
        "predictor_count": len(cohort.features),
        "models": models,
        "grids": grids(),
        "folds": [
            {
                "repeat": f.repeat + 1,
                "fold": i % spec.folds + 1,
                "n": len(f.index),
                "tuning": f.tuning,
                "time_metrics": f.metrics,
            }
            for i, f in enumerate(folds)
        ],
    }


def holdouts(
    frame: pd.DataFrame, cutoff: int | None
) -> Iterator[tuple[str, pd.DataFrame, pd.DataFrame]]:
    """Transfer in both directions and reserve calendar years from cutoff onwards."""
    for a, b in ((1, 2), (2, 1)):
        yield f"{a}_to_{b}", frame[frame.STUDYTYPE == a], frame[frame.STUDYTYPE == b]
    if cutoff is not None:
        # Dates are known to the year only. Conservatively assume surgery on
        # Dec 31. Exclude the preceding year and cap follow-up before cutoff.
        train = frame[frame.ENTRY_YEAR < cutoff - 1].copy()
        held = frame[frame.ENTRY_YEAR >= cutoff]
        if train.empty or held.empty:
            raise ValueError("Insufficient dated observations")
        available = (cutoff - 1 - train.ENTRY_YEAR) * 365
        train.loc[train.PROGRESSDAY > available, "PROGRESS"] = 0
        train["PROGRESSDAY"] = np.minimum(train.PROGRESSDAY, available)
        yield "calendar", train, held


def transfer(cohort: Cohort, spec: Design, cutoff: int | None) -> dict[str, Any]:
    """Use prespecified first-grid configurations without selecting on destination data."""
    results = {}
    for key, train, test in holdouts(cohort.frame, cutoff):
        parts = _partitions(train, test, cohort.features, spec.imputation, False)
        metrics = {}
        for name, grid in grids().items():
            if name not in spec.models:
                continue
            prediction = forecast(parts, name, grid[0], spec.seed, spec.horizon)
            c_by_study = {}
            for group in sorted(test.STUDYTYPE.unique()):
                mask = _values(test, "STUDYTYPE") == group
                c_by_study[str(group)] = concordance(
                    test.PROGRESSDAY[mask], test.PROGRESS[mask], prediction.risk[mask]
                )
            metrics[name] = {
                "params": grid[0],
                "c": float(np.mean(list(c_by_study.values()))),
                "c_by_study": c_by_study,
                **evaluate_time(
                    train.PROGRESSDAY,
                    train.PROGRESS,
                    test.PROGRESSDAY,
                    test.PROGRESS,
                    prediction.risk,
                    prediction.prob,
                    spec.horizon,
                ),
            }
        results[key] = {"train": len(train), "test": len(test), "models": metrics}
    return results


def finish(
    cohort: Cohort,
    spec: Design,
    folds: list[Fold],
    cutoff: int | None,
    prefix: str,
    export: tuple[str, pd.DataFrame, bytes] | None = None,
) -> dict[str, Any]:
    """Write aggregate report, plot and a separate SHA-256 output manifest."""
    report = summarize(cohort, spec, folds)
    report["cutoff_year"] = cutoff
    report["holdouts"] = transfer(cohort, spec, cutoff)
    if export is not None:
        name, test, raw = export
        # Retune on the complete training cohort. Test values never enter selection.
        settings = _tune(cohort.frame, cohort.features, replace(spec, models=(name,)), spec.seed)[
            name
        ]
        parts = _partitions(
            cohort.frame, test, cohort.features, spec.imputation, name == "cox_separate"
        )
        predictions = forecast(parts, name, settings["selected"], spec.seed, None)
        csv = make_submission(test.USUBJID.tolist(), predictions.risk.tolist())
        validate_submission(csv, test_ids(raw))
        report["export"] = {
            "model": name,
            "tuning": settings,
            "test_sha256": sha256(raw).hexdigest(),
            "submission_sha256": sha256(csv).hexdigest(),
        }
        write_local(prefix + ".csv", ".csv", csv)
    plot = calibration_svg(report)
    html = research_html(report, plot)
    blob = json.dumps(report, indent=2, allow_nan=False).encode()
    manifest = {
        "inputs": cohort.hashes,
        "json": sha256(blob).hexdigest(),
        "svg": sha256(plot).hexdigest(),
        "html": sha256(html).hexdigest(),
    }
    write_local(prefix + ".json", ".json", blob)
    write_local(prefix + ".svg", ".svg", plot)
    write_local(prefix + ".html", ".html", html)
    write_local(prefix + "-manifest.json", ".json", json.dumps(manifest, indent=2).encode())
    for name, row in report["models"].items():
        print(name, " ".join(f"{k}={v:.5f}" for k, v in row["means"].items()), flush=True)
    return report


def execute(args: argparse.Namespace) -> None:
    """Run the optional offline CLI workflow without changing the primary analysis."""
    spec = Design(
        args.folds,
        args.repeats,
        args.inner,
        args.horizon,
        args.bootstrap,
        imputation=args.imputation,
    )
    prefix = "artifacts/public" if args.public else "artifacts/benchmark"
    if bool(args.test) != bool(args.export_model) or (args.test and args.public):
        raise ValueError("Use --train and --test with --export-model")
    export = None
    if args.public:
        cohort = public_cohorts(args.public)
    else:
        source = read_local(args.train, ".csv", MAX_BYTES)
        cohort = training_cohort(source)
        if args.test:
            if args.export_model not in spec.models or local_path(prefix + ".csv", ".csv") in (
                local_path(args.train, ".csv"),
                local_path(args.test, ".csv"),
            ):
                raise ValueError("Invalid model or output path")
            raw = read_local(args.test, ".csv", MAX_BYTES)
            unseen, names = _cohort(raw, training=False)
            if set(names) != set(cohort.features) or set(test_ids(source)) & set(unseen.USUBJID):
                raise ValueError("Invalid test cohort")
            export = args.export_model, unseen, raw
    if args.cutoff_year is not None:
        list(holdouts(cohort.frame, args.cutoff_year))
    with threadpool_limits(limits=1):
        folds = []
        for fold in validate(cohort, spec, args.jobs):
            folds.append(fold)
            print(f"CV {len(folds)}/{spec.folds * spec.repeats}", flush=True)
        finish(cohort, spec, folds, args.cutoff_year, prefix, export)
