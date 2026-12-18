"""Patient-level predictors from the validated Novartis day-99 tables."""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

_ID = "USUBJID"
_SITES = [f"METALOC{i}" for i in range(1, 7)]
_BASE = [
    "AGEGROUP",
    "STAGEINIT",
    "STAGEBSL",
    "META",
    "LOC",
    "HISTGRAD",
    *_SITES,
    *(f"RECSTATUS{i}" for i in range(1, 4)),
    *(f"THERAPY{i}" for i in range(1, 5)),
]

# Fixed labels are also safe to show in aggregate reports without user-provided headers.
FEATURE_NAMES = frozenset(
    {
        *_BASE,
        "years_since_staging",
        "menopause_post",
        "dose_action_recorded",
        "sites_recorded",
        *(f"log1p_{name}COUNT" for name in ("SAE", "CTC", "MH", "CM")),
        "bmi",
        "weight_relative_change",
        "vs_days",
        *(f"vs_median_{field}" for field in ("HRTRATE", "DIABP", "SYSBP")),
        "ecog_last",
        "ecog_worst",
        "ecog_delta",
        "ecog_days",
        *(f"ecg_median_{field}" for field in ("QTCFTIME", "QTINTERV", "EGHEARTRAT")),
        "qtcf_delta",
        *(f"SCORE{i}_{stat}" for i in range(1, 6) for stat in ("last", "delta")),
        "med_courses",
        "med_classes",
        "prior_documented_pd",
        "radiation_courses",
        "operations",
        "residual_disease",
    }
)


def _change(days: pd.DataFrame, column: str) -> pd.Series[float]:
    readings = days[column].groupby(level=_ID)
    return (readings.last() - readings.first()).where(readings.count() >= 2)


def _predictors(tables: Mapping[str, pd.DataFrame], split: str) -> pd.DataFrame:
    def daily(table: str, day: str) -> pd.DataFrame:
        # Give each visit day one vote, regardless of row order or repeated measurements.
        daily = tables[f"{split}/{table}.csv"].groupby([_ID, day], sort=True).median()
        return daily.reset_index(day, drop=True)

    # An explicit list prevents targets, study codes, ethnicity and study-specific
    # alias columns from entering either the model or its missingness handling.
    base = tables[split + ".csv"].set_index(_ID)
    x = base[_BASE].copy()
    x["HISTGRAD"] = x["HISTGRAD"].replace(99, np.nan)
    staging = base["STAGEINITDAY"]
    x["years_since_staging"] = -staging.where(staging <= 0) / 365.25
    x["menopause_post"] = base["MENOSTAT"].map({1: 0.0, 2: 1.0})
    x["dose_action_recorded"] = base["AEACNRIB"].isin([1, 2])
    x["sites_recorded"] = x[_SITES].sum(axis=1, min_count=1)
    for field in ("SAECOUNT", "CTCCOUNT", "MHCOUNT", "CMCOUNT"):
        x["log1p_" + field] = np.log1p(base[field])

    vs = daily("VS", "VSTESTDAY")
    vitals = vs.groupby(level=_ID)
    weight = vitals["WEIGHT"].first()
    height = vitals["HEIGHT"].median()
    x["bmi"] = weight.where(weight > 0) / (height.where(height > 0) / 100) ** 2
    x["weight_relative_change"] = _change(vs, "WEIGHT") / weight.where(weight > 0)
    for field in ("HRTRATE", "DIABP", "SYSBP"):
        x["vs_median_" + field] = vitals[field].median()
    x["vs_days"] = vitals.size().reindex(x.index, fill_value=0)

    ecog = daily("ECOG", "ECOGDAY")
    status = ecog["ECOG"].groupby(level=_ID)
    x["ecog_last"] = status.last()
    x["ecog_worst"] = status.max()
    x["ecog_delta"] = _change(ecog, "ECOG")
    x["ecog_days"] = status.count().reindex(x.index, fill_value=0)

    # QRSINTERV and PRINTERV are unavailable in the interventional trial.
    ecg = daily("ECG", "ECGDAY")
    for field in ("QTCFTIME", "QTINTERV", "EGHEARTRAT"):
        x["ecg_median_" + field] = ecg[field].groupby(level=_ID).median()
    x["qtcf_delta"] = _change(ecg, "QTCFTIME")
    for table, numbers in (("QS1", (1, 2, 3)), ("QS2", (4, 5))):
        survey = daily(table, "QSDAY")
        for number in numbers:
            field = f"SCORE{number}"
            x[field + "_last"] = survey[field].groupby(level=_ID).last()
            x[field + "_delta"] = _change(survey, field)

    med = tables[split + "/PriorMED.csv"]
    courses = med.groupby(_ID)
    x["med_courses"] = courses.size().reindex(x.index, fill_value=0)
    x["med_classes"] = courses["PTMEDNAM"].nunique().reindex(x.index, fill_value=0)
    pd_recorded = med["PTMEDBRESP"].eq(4).groupby(med[_ID]).max()
    x["prior_documented_pd"] = pd_recorded.reindex(x.index, fill_value=False)
    radiation = tables[split + "/PriorRAD.csv"].groupby(_ID)
    x["radiation_courses"] = radiation.size().reindex(x.index, fill_value=0)
    surgery = tables[split + "/PriorSUR.csv"]
    x["operations"] = surgery.groupby(_ID).size().reindex(x.index, fill_value=0)
    residual = surgery["SURGERYRESIDIS"]
    x["residual_disease"] = residual.where(residual.isin([0, 1])).groupby(surgery[_ID]).max()
    return x.astype(float)


def build_cohorts(
    tables: Mapping[str, pd.DataFrame],
) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """Align one row per subject to the training and current submission orders."""
    training = _predictors(tables, "train")
    testing = _predictors(tables, "test")
    features = training.columns.tolist()
    if set(features) != FEATURE_NAMES or not training.columns.equals(testing.columns):
        raise ValueError("Invalid Novartis predictor set")
    train = tables["train.csv"][[_ID, "STUDYTYPE", "PROGRESSDAY", "PROGRESS"]]
    test = tables["test.csv"][[_ID, "STUDYTYPE"]]
    order = tables["sample_submission.csv"][_ID]
    return (
        train.join(training, on=_ID, validate="1:1"),
        test.set_index(_ID).join(testing, validate="1:1").loc[order].reset_index(),
        features,
    )


def trial_only_codes(tables: Mapping[str, pd.DataFrame]) -> int:
    """Count codes observed in the trial but absent from training, for reporting only."""
    train, test = tables["train.csv"], tables["test.csv"]
    aliases = [name for name in train.columns.tolist() if "_" in name or name == "THERAPY5"]
    absent = train[aliases].fillna(0).eq(0).all()
    active = test.loc[test["STUDYTYPE"] == 1, aliases].gt(0).any()
    return int((absent & active).sum())
