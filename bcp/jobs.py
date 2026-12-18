"""Bounded single-worker queue. Training and test uploads stay in memory."""

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from hashlib import sha256
from threading import Event, Lock
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .auth import AccountError
from .benchmark import Cancelled, Export, export_cohort, run_benchmark
from .cohorts import Cohort, training_cohort
from .data import InputError, test_eligibility
from .demo import demo_data
from .runs import Run, RunID, directory, history, run_ids
from .storage import encryption_enabled, exists_local, write_local
from .submission import masked_submission
from .validation import Design
from .wipe import wipe_run


class Options(BaseModel):
    """Small, explicit web grid. No shell arguments or filesystem paths are accepted."""

    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)
    model: Literal["all", "rsf", "elastic", "xgb"] = "rsf"
    folds: int = Field(default=3, ge=2, le=5)
    repeats: int = Field(default=1, ge=1, le=5)
    horizon: int = Field(default=365, ge=100, le=3650)
    imputation: Literal["median", "knn"] = "median"
    masked: bool = True


class Choice(BaseModel):
    """Select a known run and optional output format."""

    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)
    id: RunID
    kind: Literal["csv", "masked", "html", "json"] | None = None


@dataclass
class _Job:
    run: Run
    cohort: Cohort
    design: Design
    export: Export
    stop: Event = field(default_factory=Event)
    future: Future[None] | None = None


def _prepare(owner: str, train: bytes, test: bytes, options: str) -> _Job:
    try:
        opt = Options.model_validate_json(options)
    except ValidationError:
        raise InputError("benchmark_config") from None
    cohort = training_cohort(train)
    model = "rsf" if opt.model == "all" else opt.model
    export = export_cohort(cohort, train, test, model)
    spec = Design(
        folds=opt.folds,
        repeats=opt.repeats,
        horizon=opt.horizon,
        imputation=opt.imputation,
        models=Design().models if opt.model == "all" else (model,),
    )
    run = Run.create(
        source="web",
        owner=owner,
        demo=(train, test) == demo_data(),
        config={
            **opt.model_dump(),
            "inner": spec.inner,
            "seed": spec.seed,
            "bootstrap": spec.bootstrap,
        },
        hashes={**cohort.hashes, "test": sha256(test).hexdigest()},
        features=cohort.features,
        total=spec.folds * spec.repeats,
        export_model=model,
        eligibility=test_eligibility(test),
    )
    return _Job(run, cohort, spec, export)


def _tag(owner: str) -> str:
    # The hash is derived from a random per-account namespace, never a username.
    # This empty ownership tag also works if a former encryption key was lost.
    return "owner-" + sha256(owner.encode()).hexdigest() + ".tag"


class RunQueue:
    """Keep one active benchmark plus at most three waiting uploads per server."""

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="benchmark")
        self._jobs: dict[str, _Job] = {}
        self._lock = Lock()

    def submit(self, owner: str, train: bytes, test: bytes, options: str) -> str:
        """Validate and enqueue one upload after account authorization."""
        with self._lock:
            if len(self._jobs) >= 4:
                raise AccountError("queue_full", 429)
            job = _prepare(owner, train, test, options)
            write_local(job.run.path(_tag(owner)), ".tag", b"")
            job.run.save()
            key = job.run.id
            self._jobs[key] = job
            job.future = self._executor.submit(self._work, key)
            return key

    def _work(self, key: str) -> None:
        with self._lock:
            job = self._jobs[key]
        try:
            run_benchmark(job.cohort, job.design, job.run, job.export, cancelled=job.stop.is_set)
        except Cancelled:
            pass
        except Exception:
            # Third-party fitting exceptions may contain data. Only a fixed
            # failure state is public, including when storage itself fails.
            job.run.status = "failed"
            job.run.save()
        finally:
            with self._lock:
                self._jobs.pop(key, None)

    def cancel(self, owner: str, key: str) -> None:
        """Drop waiting data immediately or cooperatively stop after a work unit."""
        with self._lock:
            job = self._jobs.get(key)
            if job is None or job.run.owner != owner:
                raise AccountError("run_missing", 404)
            job.stop.set()
            if job.future is not None and job.future.cancel():
                del self._jobs[key]
                job.run.status = "cancelled"
                job.run.save()

    def listing(self, owner: str) -> dict[str, Any]:
        """List only the caller's web records. Interrupted jobs cannot resume raw uploads."""
        records = []
        encrypted = encryption_enabled()
        for run in history():
            if run.source != "web" or run.owner != owner:
                continue
            with self._lock:
                if run.status in ("running", "queued") and run.id not in self._jobs:
                    # Reload after a possible concurrent transition to completed.
                    run = Run.load(run.id)
                    if run.status in ("running", "queued"):
                        run.status = "cancelled"
            records.append(run.model_dump(exclude={"owner", "source"}))
        return {"runs": records, "encrypted": encrypted}

    def download(self, owner: str, choice: Choice) -> tuple[bytes, str, str]:
        """Return a verified report, a masked export, or an aggregate partial report."""
        try:
            run = Run.load(choice.id)
        except (OSError, ValueError):
            raise AccountError("run_missing", 404) from None
        if run.owner != owner or run.source != "web":
            raise AccountError("run_missing", 404)
        if run.status != "completed":
            if choice.kind == "json" and run.done:
                return run.read(run.checkpoint), "application/json", "checkpoint.json"
            raise AccountError("run_unavailable", 409)
        if choice.kind in ("html", "json"):
            filename = "benchmark." + choice.kind
            mime = "text/html" if choice.kind == "html" else "application/json"
            return run.read(filename), mime, filename
        if choice.kind == "masked":
            body = run.read("benchmark.csv")
            if not run.config.get("masked"):
                body = masked_submission(body)
            return body, "text/csv", "masked.csv"
        if choice.kind == "csv" and run.config.get("masked") is False:
            return run.read("benchmark.csv"), "text/csv", "submission.csv"
        raise AccountError("run_unavailable", 409)

    def forget(self, owner: str) -> None:
        """Revoke an account's work, wait for writers, then erase its web artifacts."""
        with self._lock:
            matching = [job for job in self._jobs.values() if job.run.owner == owner]
            for job in matching:
                job.stop.set()
                if job.future is not None and job.future.cancel():
                    del self._jobs[job.run.id]
        for job in matching:
            if job.future is not None and not job.future.cancelled():
                job.future.result()
        for key in run_ids():
            if exists_local(directory(key) + "/" + _tag(owner), ".tag"):
                wipe_run(key, strict=True)

    def close(self) -> None:
        """Stop the local worker without retaining uploads after server shutdown."""
        with self._lock:
            for job in self._jobs.values():
                job.stop.set()
        self._executor.shutdown(wait=True)
