"""Harrell's concordance for right-censored, study-stratified observations."""

import numpy as np
from numpy.typing import ArrayLike


def concordance(time: ArrayLike, event: ArrayLike, risk: ArrayLike) -> float:
    """Score earlier observed progression higher, in O(n log n) time.

    Process times from late to early. At each day, censored observations join
    the comparison pool before scoring events. Events join only afterwards.
    """
    t, e, r = (np.asarray(v, dtype=float) for v in (time, event, risk))
    if (
        t.ndim != 1
        or t.shape != e.shape
        or t.shape != r.shape
        or not np.isfinite(t).all()
        or not np.isfinite(r).all()
        or not np.isin(e, (0, 1)).all()
    ):
        raise ValueError("Invalid observations")

    # A Fenwick tree stores counts by risk rank within the comparison pool.
    values, ranks = np.unique(r, return_inverse=True)
    tree = [0] * (values.size + 1)

    def prefix(rank: int) -> int:
        count = 0
        while rank:
            count += tree[rank]
            rank -= rank & -rank
        return count

    def insert(rank: int) -> None:
        while rank < len(tree):
            tree[rank] += 1
            rank += rank & -rank

    pool = pairs = twice_credit = 0
    order = np.argsort(-t)
    starts = np.flatnonzero(np.diff(t[order])) + 1
    for group in np.split(order, starts):
        events: list[int] = []
        for index in group:
            rank = int(ranks[index]) + 1
            if e[index]:
                events.append(rank)
            else:
                insert(rank)
                pool += 1
        for rank in events:
            pairs += pool
            # Count lower risks twice and tied risks once.
            twice_credit += prefix(rank - 1) + prefix(rank)
        for rank in events:
            insert(rank)
            pool += 1
    if not pairs:
        raise ValueError("No comparable pairs")
    return twice_credit / (2 * pairs)


def stratified_score(
    time: ArrayLike, event: ArrayLike, risk: ArrayLike, study: ArrayLike
) -> dict[str, float]:
    """Return each STUDYTYPE concordance and their equally weighted mean."""
    t, e, r, s = (np.asarray(v) for v in (time, event, risk, study))
    if s.ndim != 1 or any(v.shape != s.shape for v in (t, e, r)) or not np.isin(s, [1, 2]).all():
        raise ValueError("Invalid study groups")
    c1, c2 = (concordance(t[s == i], e[s == i], r[s == i]) for i in (1, 2))
    return {"c1": c1, "c2": c2, "score": (c1 + c2) / 2}
