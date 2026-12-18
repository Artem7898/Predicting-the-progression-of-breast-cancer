"""Command line entry points for the offline research workflow."""

import argparse
import json
import os
import sys
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Final

import yaml
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from bcp.data import MAX_BYTES, test_ids
from bcp.demo import demo_data
from bcp.runs import Run, comparison, directory
from bcp.storage import export_plaintext, local_path, read_local, write_local
from bcp.submission import make_submission, reference_ids, validate_submission

_REPORT: Final = "artifacts/report.json"
_ModelName = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
_Hash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
_Index = Annotated[float, Field(ge=0, le=1)]


class _Config(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    demo: bool = False
    model: _ModelName = "ensemble"
    train: str = "data/train.csv"
    test: str = "data/test.csv"


class _Score(BaseModel):
    model: _ModelName
    c1: _Index
    c2: _Index
    score: _Index


class _Manifest(BaseModel):
    train: _Hash
    test: _Hash
    submission: _Hash


class _Report(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    config: _Config
    manifest: _Manifest
    scores: list[_Score]
    importance: dict[str, FiniteFloat]
    risks: list[FiniteFloat]


def _train(config_path: str) -> _Report:
    from bcp.clinical_report import clinical_html
    from bcp.pipeline import Pipeline

    config = _Config.model_validate(yaml.safe_load(read_local(config_path, ".yaml", 8192)))
    if config.demo:
        train, test = demo_data()
    else:
        train = read_local(config.train, ".csv", MAX_BYTES)
        test = read_local(config.test, ".csv", MAX_BYTES)
    result, submission = Pipeline().run(train, test, config.model)
    validate_submission(submission, test_ids(test))
    # Store scores in test order. Neither raw identifiers nor covariates are saved.
    report = _Report(
        config=config,
        manifest=result["manifest"],
        scores=result["scores"],
        importance=result["importance"],
        risks=[row["risk"] for row in result["patients"]],
    )
    run = Run.create(
        source="train",
        status="completed",
        done=3,
        total=3,
        demo=config.demo,
        config={"model": config.model, "folds": 3, "seed": 99, "horizon": 365},
        hashes=result["manifest"],
        features=list(report.importance),
        metrics={row.model: row.model_dump(exclude={"model"}) for row in report.scores},
        eligibility=result["eligibility"],
    )
    if run.eligibility and run.eligibility["early"]:
        print("WARNING / Внимание: PROGRESSDAY < 99", run.eligibility["early"])
    html = clinical_html(result, train)
    blob = report.model_dump_json(indent=2).encode()
    run.record("report.json", blob)
    run.record("report.html", html)
    run.save()
    print(directory(run.id))
    write_local("artifacts/report.html", ".html", html)
    write_local(_REPORT, ".json", blob)
    return report


def _read_report() -> _Report:
    return _Report.model_validate_json(read_local(_REPORT, ".json", MAX_BYTES))


def _novartis(folder: str, model: str) -> None:
    """Keep competition results in their own versioned, optionally encrypted run."""
    from bcp.clinical_report import clinical_html
    from bcp.novartis import BOOTSTRAP, FOLDS, SEED, run_novartis
    from bcp.novartis_schema import FILES, MAX_TOTAL_BYTES

    remaining = MAX_TOTAL_BYTES
    files = {}
    for name in FILES:
        raw = read_local(str(Path(folder) / name), ".csv", min(MAX_BYTES, remaining))
        files[name] = raw
        remaining -= len(raw)
    report, submission = run_novartis(files, model)
    html = clinical_html(report, files["train.csv"])
    count = len(report["patients"])
    run = Run.create(
        source="cli",
        status="completed",
        done=FOLDS,
        total=FOLDS,
        demo=False,
        config={
            "format": "novartis",
            "model": model,
            "folds": FOLDS,
            "seed": SEED,
            "landmark": 99,
            "horizon": 365,
            "bootstrap": BOOTSTRAP,
        },
        hashes=report["manifest"],
        features=list(report["importance"]),
        metrics={row["model"]: {"c2": row["c2"]} for row in report["scores"]},
        export_model=model,
    )
    summary = {
        key: report[key]
        for key in (
            "novartis",
            "count",
            "events",
            "median",
            "model",
            "scores",
            "importance",
            "calibration",
            "manifest",
        )
    }
    summary["config"] = run.config
    run.record("report.json", json.dumps(summary, indent=2, allow_nan=False).encode())
    run.record("report.html", html)
    run.record("submission.csv", submission)
    run.save()
    print(directory(run.id))
    print(f"Novartis | {FOLDS}-fold | n={count} | C1=n/a | Score=n/a")
    for row in report["scores"]:
        print(
            f"{row['model']} C2={row['c2']:.6f} 95% CI [{row['c2_low']:.6f}, {row['c2_high']:.6f}]"
        )


def _print_scores(report: _Report) -> None:
    source = "DEMO" if report.config.demo else "CSV"
    print(f"{source} | CV | {report.config.model} | {_REPORT}")
    print("model\tSTUDYTYPE=1\tSTUDYTYPE=2\tScore")
    for row in report.scores:
        print(f"{row.model}\t{row.c1:.6f}\t{row.c2:.6f}\t{row.score:.6f}")


def _verified_ids(report: _Report) -> list[str]:
    config = report.config
    test = demo_data()[1] if config.demo else read_local(config.test, ".csv", MAX_BYTES)
    if sha256(test).hexdigest() != report.manifest.test:
        raise ValueError("Test input changed")
    return test_ids(test)


def _predict(output: str) -> None:
    report = _read_report()
    config = report.config
    target = local_path(output, ".csv")
    if target in {local_path(config.train, ".csv"), local_path(config.test, ".csv")}:
        raise ValueError("Input overwrite")
    ids = _verified_ids(report)
    submission = make_submission(ids, report.risks)
    if sha256(submission).hexdigest() != report.manifest.submission:
        raise ValueError("Output mismatch")
    validate_submission(submission, ids)
    write_local(output, ".csv", submission)
    print(f"OK | {'DEMO' if config.demo else 'CSV'} | n={len(ids)}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bcp", description="Offline survival analysis")
    commands = parser.add_subparsers(required=True, dest="action")
    train = commands.add_parser("train", help="Fit models and save a research report")
    train.add_argument("--config", default="config.yaml")
    commands.add_parser("evaluate", help="Show cross-validation results")
    predict = commands.add_parser("predict", help="Export the fitted run's risk scores")
    predict.add_argument("--out", default="submission.csv")
    validate = commands.add_parser("validate", help="Check a submission against test IDs")
    validate.add_argument("submission")
    validate.add_argument("--test", help="Override the last run's test file")
    novartis = commands.add_parser("novartis", help="Run the 19-CSV Novartis competition workflow")
    novartis.add_argument("--data", required=True, help="Relative path to the extracted folder")
    novartis.add_argument("--model", choices=("cox", "aft", "ensemble"), default="ensemble")
    bench = commands.add_parser("benchmark", help="Nested survival CV and calibration")
    source = bench.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--public", metavar="DIRECTORY", help="Directory with pinned gbsg.csv and rotterdam.csv"
    )
    source.add_argument("--train", help="Training CSV with optional ENTRY_YEAR")
    bench.add_argument(
        "--model",
        choices=("all", "rsf", "xgb", "elastic"),
        default="all",
        help="Run all candidates or just one",
    )
    bench.add_argument("--folds", type=int, default=5)
    bench.add_argument("--repeats", type=int, default=5)
    bench.add_argument("--inner", type=int, default=2)
    bench.add_argument("--jobs", type=int, choices=range(1, 5), default=1)
    bench.add_argument("--bootstrap", type=int, default=1000)
    bench.add_argument("--horizon", type=float, default=365, help="Days since baseline")
    bench.add_argument("--cutoff-year", type=int, help="First calendar year in holdout")
    bench.add_argument("--imputation", choices=("median", "knn"), default="median")
    bench.add_argument("--test", help="Optional test CSV for a refit and submission")
    bench.add_argument(
        "--export-model",
        help="Select cox, aft, ensemble, elastic, gbsa, rsf, xgb, cox_adjusted, cox_separate or cox_ranked",
    )
    check = commands.add_parser("sanity", help="Permutation negative control for leakage")
    check_source = check.add_mutually_exclusive_group(required=True)
    check_source.add_argument("--train")
    check_source.add_argument("--demo", action="store_true")
    check.add_argument("--permutations", type=int, default=10)
    check.add_argument("--seed", type=int, default=99)
    wipe = commands.add_parser("wipe", help="Preview deletion of managed output files")
    wipe.add_argument("--confirm", action="store_true", help="Delete unchanged managed outputs")
    decrypt = commands.add_parser("decrypt", help="Decrypt one artifact into a new file")
    decrypt.add_argument("source")
    decrypt.add_argument("--out", required=True)
    compare = commands.add_parser("compare", help="Compare two saved run IDs")
    compare.add_argument("first")
    compare.add_argument("second")
    serve = commands.add_parser("serve", help="Start the local web app")
    serve.add_argument("--port", type=int, default=3000)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Execute one CLI operation without logging patient data or paths."""
    args = _parser().parse_args(argv)
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        print("Use a non-root account. / Нужна учётная запись без прав root.", file=sys.stderr)
        return 1
    try:
        if args.action == "serve":
            from bcp.server import serve

            if not 1 <= args.port <= 65535:
                raise ValueError("Invalid port")
            serve(args.port)
        elif args.action == "novartis":
            _novartis(args.data, args.model)
        elif args.action == "benchmark":
            from bcp.benchmark import execute

            execute(args)
        elif args.action == "sanity":
            from bcp.sanity import sanity

            raw = demo_data()[0] if args.demo else read_local(args.train, ".csv", MAX_BYTES)
            result = sanity(raw, args.permutations, args.seed)
            print(f"Observed Score={result['observed']['score']:.6f}")
            print(
                f"Permutations={args.permutations} seed={args.seed} "
                f"C1={result['c1']:.6f} C2={result['c2']:.6f} Score={result['score']:.6f}"
            )
            if result["warning"]:
                print(
                    "WARNING | Inspect leakage and sample size / Проверьте утечки и размер выборки"
                )
                return 2
        elif args.action == "wipe":
            from bcp.wipe import wipe

            count = len(wipe(confirm=args.confirm))
            label = "Deleted / Удалено" if args.confirm else "Preview / Предпросмотр (--confirm)"
            print(f"{label} | files={count}")
        elif args.action == "decrypt":
            export_plaintext(args.source, args.out)
            print("OK")
        elif args.action == "compare":
            print(comparison(Run.load(args.first), Run.load(args.second)))
        elif args.action == "train":
            _print_scores(_train(args.config))
        elif args.action == "evaluate":
            _print_scores(_read_report())
        elif args.action == "predict":
            _predict(args.out)
        else:
            ids = (
                reference_ids(read_local(args.test, ".csv", MAX_BYTES))
                if args.test is not None
                else _verified_ids(_read_report())
            )
            validate_submission(read_local(args.submission, ".csv", MAX_BYTES), ids)
            print(f"OK | n={len(ids)}")
    except KeyboardInterrupt:
        print("Cancelled / Отменено", file=sys.stderr)
        return 130
    except (ValueError, OSError, yaml.YAMLError, ArithmeticError, RuntimeError):
        # Parser and OS errors can contain paths, identifiers, and feature values.
        print(
            f"{args.action} failed. Check inputs, paths and run status.\n"
            "Проверьте входные данные, пути и наличие отчёта об обучении.",
            file=sys.stderr,
        )
        return 1
    return 0
