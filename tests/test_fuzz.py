"""Seeded CSV mutations and independent checks of comparable survival pairs."""

import csv
import io
from itertools import permutations
from random import Random

import pytest

from bcp.data import InputError, load_data
from bcp.metrics import concordance
from bcp.submission import validate_submission


def _encode(rng: Random, rows: list[dict[str, str]], *, reorder: bool = True) -> bytes:
    fields = list(rows[0])
    if reorder:
        rng.shuffle(fields)
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(
        stream,
        fieldnames=fields,
        quoting=rng.choice([csv.QUOTE_ALL, csv.QUOTE_MINIMAL]),
        lineterminator=rng.choice(["\n", "\r\n"]),
    )
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode(rng.choice(["utf-8", "utf-8-sig"]))


@pytest.mark.parametrize("seed", range(12))
def test_csv_mutations(seed: int) -> None:
    """Preserve IDs across CSV dialects and reject malformed or repeated patients."""
    rng = Random(seed)  # noqa: S311 - deterministic synthetic inputs
    size = rng.randint(3, 15)
    early = f"LDH_D{rng.randint(0, 99)}"
    late = f"LDH_D{rng.randint(100, 999)}"
    rows = [
        {
            "USUBJID": f"{i:08d}",
            "STUDYTYPE": str(rng.randint(1, 2)),
            early: f"{rng.uniform(100, 600):.2e}",
            late: str(rng.randint(100, 600)),
        }
        for i in rng.sample(range(10000), size * 2)
    ]
    observed = [
        dict(row, PROGRESSDAY=str(rng.randint(101, 500)), PROGRESS=str(rng.randrange(2)))
        for row in rows[:size]
    ]
    sample = rows[size:]
    train, test = _encode(rng, observed), _encode(rng, sample)
    before, after, features = load_data(train, test)
    ids = [row["USUBJID"] for row in sample]
    assert features == [early] and late not in before and late not in after
    assert after["USUBJID"].tolist() == ids
    assert after[early].tolist() == pytest.approx([float(row[early]) for row in sample])

    with pytest.raises(InputError, match="^csv$"):
        pos = rng.randrange(len(train))
        load_data(train[:pos] + b"\xff" + train[pos:], test)
    with pytest.raises(InputError, match="^duplicate$"):
        load_data(_encode(rng, [*observed, rng.choice(observed)]), test)
    first, second = rng.sample(sample, 2)
    first["USUBJID"] = second["USUBJID"]
    with pytest.raises(InputError, match="^duplicate$"):
        load_data(train, _encode(rng, sample))
    first["USUBJID"] = rng.choice(observed)["USUBJID"]
    with pytest.raises(InputError, match="^overlap$"):
        load_data(train, _encode(rng, sample))

    scores = [dict(USUBJID=uid, prediction=f"{rng.uniform(-5, 5):+.8e}") for uid in ids]
    rng.shuffle(scores)
    validate_submission(_encode(rng, scores, reorder=False), ids)
    rng.choice(scores)["prediction"] = rng.choice(["NaN", "Inf", "True", "", "1e900", "1,2"])
    with pytest.raises(InputError, match="^prediction$"):
        validate_submission(_encode(rng, scores, reorder=False), ids)


def test_same_day_pair_oracle_and_permutation_invariance() -> None:
    """Count same-day event/censor pairs once and exclude tied event/event pairs."""
    rng = Random(830)  # noqa: S311 - repeatable permutations
    for _ in range(40):
        rows = [(2, 1, 1), (2, 0, 1), (2, 1, 0)]
        rows.extend((rng.randint(1, 3), rng.randrange(2), rng.randrange(3)) for _ in range(12))
        credits = [
            0.5 if a == b else float(a > b)
            for (t, event, a), (u, other_event, b) in permutations(rows, 2)
            if event and (t < u or (t == u and not other_event))
        ]
        expected = sum(credits) / len(credits)
        for _ in range(3):
            rng.shuffle(rows)
            days, events, risks = zip(*rows, strict=True)
            assert concordance(days, events, risks) == expected
