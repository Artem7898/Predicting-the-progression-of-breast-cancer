"""Explicit, offline adapters for survival benchmarks. No subject identifiers leave here."""

import io
from dataclasses import dataclass
from hashlib import sha256

import numpy as np
import pandas as pd

from .data import _DATED, MAX_BYTES, parse_cohort, read_table
from .storage import read_local

PUBLIC_SHA = {
    "gbsg": "9fa0fef0575d04d3273869be28405307f1b02993751498e8a0c844541cccd5d9",  # pragma: allowlist secret - public file SHA-256
    "rotterdam": "62703670d3be5d49c5476fb7131b020bdca9f1c25bb4522fd6abe8f9dab61f1b",  # pragma: allowlist secret - public file SHA-256
}


@dataclass(frozen=True)
class Cohort:
    """Validated rows and explicit predictor list, excluding all splitting variables."""

    frame: pd.DataFrame
    features: list[str]
    hashes: dict[str, str]


def public_cohorts(directory: str) -> Cohort:
    """Combine two pinned R survival datasets using conservative recurrence-free survival."""
    frames = []
    names = ["AGE", "MENO_D0", "SIZECLASS_D0", "GRADE_D0", "NODES_D0", "PR", "ER"]
    for group, (name, digest) in enumerate(PUBLIC_SHA.items(), start=1):
        raw = read_local(f"{directory}/{name}.csv", ".csv", MAX_BYTES)
        if sha256(raw).hexdigest() != digest:
            raise ValueError("Public file checksum mismatch")
        d = pd.read_csv(io.BytesIO(raw))
        if not d["pid"].is_unique or d.isna().any().any():
            raise ValueError("Invalid public data")
        if group == 1:
            size = np.digitize(d["size"], [20, 50], right=True)
            time, event = d["rfstime"].to_numpy(), d["status"].to_numpy()
        else:
            size = d["size"].map({"<=20": 0, "20-50": 1, ">50": 2}).to_numpy()
            # survival::rotterdam example, conservative endpoint. Later death
            # does not imply absence of relapse after follow-up stopped.
            use_recur = (d["recur"] == 1) | ((d["death"] == 1) & (d["rtime"] < d["dtime"]))
            time = np.where(use_recur, d["rtime"], d["dtime"])
            event = np.where(use_recur, d["recur"], d["death"])
        frame = pd.DataFrame(
            {
                "AGE": d["age"],
                "MENO_D0": d["meno"],
                "SIZECLASS_D0": size,
                "GRADE_D0": d["grade"],
                "NODES_D0": d["nodes"],
                "PR": d["pgr"],
                "ER": d["er"],
                "STUDYTYPE": group,
                "PROGRESSDAY": time,
                "PROGRESS": event,
                "ENTRY_YEAR": d["year"] if group == 2 else np.nan,
            }
        )
        frames.append(frame)
    return Cohort(pd.concat(frames, ignore_index=True), names, PUBLIC_SHA.copy())


def training_cohort(raw: bytes) -> Cohort:
    """Load a user training CSV, optionally including an integer ENTRY_YEAR for time splits."""
    header, rows = read_table(raw)
    years = []
    if "ENTRY_YEAR" in header:
        index = header.index("ENTRY_YEAR")
        header.pop(index)
        for row in rows:
            value = row.pop(index)
            if not (
                len(value) == 4
                and value.isascii()
                and value.isdigit()
                and 1800 <= int(value) <= 2200
            ):
                raise ValueError("Invalid entry year")
            years.append(int(value))
    frame, names = parse_cohort(header, rows, training=True)
    if frame[names].isna().all().any():
        raise ValueError("Empty predictor")
    # A visit missing because follow-up already ended would reveal an outcome.
    # Require eligibility through the last scheduled day, even for blank cells.
    landmark = max((int(m[2]) for n in names if (m := _DATED.fullmatch(n))), default=0)
    if (frame.PROGRESSDAY <= landmark).any():
        raise ValueError("Follow-up must extend beyond the last predictor day")
    frame = frame.drop(columns="USUBJID")
    frame["ENTRY_YEAR"] = years if years else np.nan
    return Cohort(frame, names, {"train": sha256(raw).hexdigest()})
