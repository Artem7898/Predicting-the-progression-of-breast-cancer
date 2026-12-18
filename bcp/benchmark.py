"""Aggregate-only reports and explicitly held-out study and temporal validation."""

import argparse
import json
from collections.abc import Callable, Iterator
from dataclasses import asdict, replace
from hashlib import sha256
from typing import Any

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits  # type: ignore[import-untyped]

from .analysis import MIN_BIN_SIZE
from .calibration_plot import calibration_svg
from .cohorts import Cohort, public_cohorts, training_cohort
from .competitors import grids
from .data import MAX_BYTES, InputError, _cohort, test_eligibility, test_ids
from .demo import demo_data
from .intervals import intervals
from .metrics import concordance
from .research_report import research_html
from .runs import Run, directory
from .storage import local_path, read_local, write_local
from .submission import make_submission, masked_submission, validate_submission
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
                str(g): [
                    point
                    for point in calibration(
                        t[s == g], e[s == g], prob[:, s == g].mean(axis=0), spec.horizon
                    )
                    if point["n"] >= MIN_BIN_SIZE
                ]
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


Export = tuple[str, pd.DataFrame, bytes]


class Cancelled(Exception):
    """A run stopped between work units. Its aggregate checkpoints remain readable."""


def export_cohort(cohort: Cohort, source: bytes, raw: bytes, name: str) -> Export:
    """Validate the held-out CSV without admitting any test outcomes to fitting."""
    unseen, names = _cohort(raw, training=False)
    if set(names) != set(cohort.features):
        raise InputError("features")
    if set(test_ids(source)) & set(unseen.USUBJID):
        raise InputError("overlap")
    return name, unseen, raw


def _refit(
    cohort: Cohort, spec: Design, export: Export, masked: bool, report: dict[str, Any]
) -> bytes:
    name, test, raw = export
    settings = _tune(cohort.frame, cohort.features, replace(spec, models=(name,)), spec.seed)[name]
    parts = _partitions(
        cohort.frame, test, cohort.features, spec.imputation, name == "cox_separate"
    )
    predictions = forecast(parts, name, settings["selected"], spec.seed, None)
    csv = make_submission(test.USUBJID.tolist(), predictions.risk.tolist())
    validate_submission(csv, test_ids(raw))
    if masked:
        csv = masked_submission(csv)
    report["export"] = {
        "model": name,
        "tuning": settings,
        "test_sha256": sha256(raw).hexdigest(),
        "submission_sha256": sha256(csv).hexdigest(),
        "masked": masked,
    }
    return csv


def _json(data: Any) -> bytes:
    return json.dumps(data, indent=2, allow_nan=False).encode()


def _finish(
    cohort: Cohort,
    spec: Design,
    folds: list[Fold],
    cutoff: int | None,
    run: Run,
    export: Export | None,
    stop: Callable[[], None],
) -> None:
    report = summarize(cohort, spec, folds)
    stop()
    report["cutoff_year"] = cutoff
    report["eligibility"] = run.eligibility
    report["demo"] = run.demo
    report["holdouts"] = transfer(cohort, spec, cutoff)
    stop()
    files = {}
    if export is not None:
        files[".csv"] = _refit(cohort, spec, export, bool(run.config.get("masked")), report)
    plot = calibration_svg(report)
    files.update({".json": _json(report), ".svg": plot, ".html": research_html(report, plot)})
    manifest: dict[str, Any] = {"inputs": run.hashes}
    manifest.update({ext[1:]: sha256(blob).hexdigest() for ext, blob in files.items()})
    files["-manifest.json"] = _json(manifest)
    stop()
    for suffix, blob in files.items():
        run.record("benchmark" + suffix, blob)
    run.metrics = {name: row["means"] for name, row in report["models"].items()}


def run_benchmark(
    cohort: Cohort,
    spec: Design,
    run: Run,
    export: Export | None,
    *,
    jobs: int = 1,
    cutoff: int | None = None,
    cancelled: Callable[[], bool] = lambda: False,
) -> None:
    """Run the identical CLI/web analysis and save only aggregate fold checkpoints."""

    def stop() -> None:
        if cancelled():
            raise Cancelled()

    run.status = "running"
    run.save()
    folds: list[Fold] = []
    partial: list[dict[str, Any]] = []
    try:
        with threadpool_limits(limits=1):
            iterator = validate(cohort, spec, jobs)
            while len(folds) < run.total:
                stop()
                fold = next(iterator)
                folds.append(fold)
                scores = {
                    name: _score(cohort.frame.iloc[fold.index], pred.risk)
                    for name, pred in fold.predictions.items()
                }
                partial.append(
                    {
                        "repeat": fold.repeat + 1,
                        "fold": run.done % spec.folds + 1,
                        "scores": scores,
                        "tuning": fold.tuning,
                        "time_metrics": fold.metrics,
                    }
                )
                run.done = len(folds)
                run.metrics = {
                    name: {
                        k: float(np.mean([p["scores"][name][k] for p in partial]))
                        for k in ("c1", "c2", "score")
                    }
                    for name in spec.models
                }
                run.record(
                    run.checkpoint,
                    _json(
                        {
                            "id": run.id,
                            "design": asdict(spec),
                            "hashes": run.hashes,
                            "partial": True,
                            "completed_folds": partial,
                        }
                    ),
                )
                run.save()
                if run.source == "cli":
                    print(f"CV {run.done}/{run.total}", flush=True)
            stop()
            _finish(cohort, spec, folds, cutoff, run, export, stop)
        run.status = "completed"
    except (Cancelled, KeyboardInterrupt):
        run.status = "cancelled"
        raise
    except Exception:
        run.status = "failed"
        raise
    finally:
        run.save()


def execute(args: argparse.Namespace) -> None:
    """Run a versioned comparison, retaining legacy aliases for the latest CLI result."""
    spec = Design(
        args.folds,
        args.repeats,
        args.inner,
        args.horizon,
        args.bootstrap,
        imputation=args.imputation,
    )
    if args.model != "all":
        spec = replace(spec, models=(args.model,))
    prefix = "artifacts/public" if args.public else "artifacts/benchmark"
    if bool(args.test) != bool(args.export_model) or (args.test and args.public):
        raise ValueError("Use --train and --test with --export-model")
    export = None
    eligibility = None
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
            export = export_cohort(cohort, source, raw, args.export_model)
            eligibility = test_eligibility(raw)
    if args.cutoff_year is not None:
        list(holdouts(cohort.frame, args.cutoff_year))
    hashes = dict(cohort.hashes)
    if export is not None:
        hashes["test"] = sha256(export[2]).hexdigest()
    config = asdict(spec)
    config.pop("models")
    config.update(model=args.model, cutoff_year=args.cutoff_year, masked=False)
    run = Run.create(
        source="cli",
        demo=hashes.get("train") == sha256(demo_data()[0]).hexdigest(),
        total=spec.folds * spec.repeats,
        config=config,
        hashes=hashes,
        features=cohort.features,
        export_model=args.export_model or "",
        eligibility=eligibility,
    )
    print(directory(run.id), flush=True)
    if eligibility and eligibility["early"]:
        print("WARNING / Внимание: PROGRESSDAY < 99", eligibility["early"])
    run_benchmark(cohort, spec, run, export, jobs=args.jobs, cutoff=args.cutoff_year)
    for name in run.outputs:
        if name.startswith("benchmark"):
            target = prefix + name.removeprefix("benchmark")
            write_local(target, "." + name.rsplit(".", 1)[1], run.read(name))
    for model, metrics in run.metrics.items():
        print(model, " ".join(f"{k}={v:.5f}" for k, v in metrics.items()), flush=True)
