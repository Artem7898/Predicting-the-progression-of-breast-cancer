"""Deterministic, fictional cohorts for demonstration and integration tests."""

import csv
import io
from functools import lru_cache

import numpy as np


@lru_cache(maxsize=1)
def demo_data() -> tuple[bytes, bytes]:
    """Generate synthetic CSVs without using or retaining any imported records."""
    rng = np.random.default_rng(9907)

    def cohort(count: int, training: bool) -> bytes:
        output = io.StringIO()
        writer = csv.writer(output)
        target = ["PROGRESSDAY", "PROGRESS"] if training else []
        writer.writerow(
            [
                "USUBJID",
                "STUDYTYPE",
                "AGE",
                "ECOG",
                "LESIONS",
                "LDH_D30",
                "ALBUMIN_D60",
                "TUMOR_SIZE_D90",
                *target,
            ]
        )
        for i in range(count):
            study = (i % 2) + 1
            age = int(rng.integers(32, 84))
            ecog = int(rng.choice([0, 1, 2], p=[0.49, 0.4, 0.11]))
            lesions = int(1 + rng.poisson(1.7))
            ldh = round(rng.lognormal(5.45, 0.36), 1)
            albumin = round(rng.normal(4.0, 0.45), 2)
            size = round(rng.lognormal(3.25, 0.52), 1)
            outcome: list[int] = []
            if training:
                # A latent event and an independent censoring mechanism.
                risk = (
                    0.013 * (age - 58)
                    + 0.54 * (ecog - 0.6)
                    + 0.25 * (lesions - 3)
                    + 0.005 * (ldh - 245)
                    - 0.7 * (albumin - 4)
                    + 0.036 * (size - 30)
                    + 0.48 * (study - 1.5)
                )
                event_time = 100 + 372 * rng.weibull(1.3) * np.exp(-risk / 1.3)
                censor_time = int(rng.integers(180, 1250))
                outcome = [int(min(event_time, censor_time)), int(event_time <= censor_time)]
            uid = f"{'TR' if training else 'PT'}{i + 1:08d}"
            writer.writerow([uid, study, age, ecog, lesions, ldh, albumin, size, *outcome])
        return output.getvalue().encode("utf-8")

    return cohort(1248, True), cohort(312, False)
