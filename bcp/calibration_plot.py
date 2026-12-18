"""Offline bilingual SVG panels for the two held-out study groups."""

from math import isfinite
from typing import Any

# Fixed labels and distinct shapes keep the legend legible without colour.
_SERIES = (
    ("cox", "Cox PH", "#5846db", "M-5 0a5 5 0 1 0 10 0a5 5 0 1 0 -10 0"),
    ("aft", "Weibull AFT", "#008478", "M-5 -5h10v10h-10z"),
    ("ensemble", "Ensemble", "#d26009", "M0 -7L6 5H-6z"),
    ("elastic", "Elastic Net", "#1771be", "M0 -7L7 0L0 7L-7 0z"),
    ("gbsa", "GBSA", "#c73069", "M-6 -2h4v-4h4v4h4v4h-4v4h-4v-4h-4z"),
    ("rsf", "RSF", "#3d751f", "M-6 -5H6L0 7z"),
    ("xgb", "XGBoost", "#8e42a2", "M-6 0L-3 -5H3L6 0L3 5H-3z"),
)


def _marker(x: float, y: float, color: str, path: str, title: str) -> str:
    return (
        f'<path transform="translate({x:.2f} {y:.2f})" d="{path}" fill="{color}" '
        f'stroke="white" stroke-width="1.3"><title>{title}</title></path>'
    )


def _panel(models: dict[str, Any], group: str, x: int) -> str:
    parts = [
        f'<g transform="translate({x} 160)">',
        '<rect width="630" height="640" rx="16" fill="#fff" stroke="#e0e5ef"/>',
        f'<text x="32" y="40" font-size="20" font-weight="700">STUDYTYPE = {group}</text>',
        '<g transform="translate(98 72)" text-anchor="middle" fill="#526078">',
        '<text x="250" y="552">Средний прогноз / Mean predicted risk</text>',
        '<text transform="translate(-65 250) rotate(-90)">'
        "Наблюдаемая доля / Observed risk (1 − KM)</text>",
    ]
    for tick in range(6):
        d = tick * 100
        parts.append(
            f'<path d="M{d} 0v500M0 {d}h500" stroke="#e1e6ef"/>'
            f'<text x="{d}" y="524">{tick * 20}%</text>'
            f'<text x="-13" y="{505 - d}" text-anchor="end">{tick * 20}%</text>'
        )
    parts.extend(["</g>", '<g transform="translate(98 72)">'])
    lines, markers = [], []
    for name, label, color, path in _SERIES:
        bins = models.get(name, {}).get("calibration", {}).get(group, [])
        coords = []
        for point in bins:
            p, o, n = float(point["predicted"]), float(point["observed"]), int(point["n"])
            if not (0 <= p <= 1 and 0 <= o <= 1 and n > 0):
                raise ValueError("Invalid calibration point")
            px, py = 500 * p, 500 * (1 - o)
            coords.append(f"{px:.2f},{py:.2f}")
            tip = f"{label} · {p:.1%} → {o:.1%} · n = {n}"
            markers.append(_marker(px, py, color, path, tip))
        if len(coords) >= 2:
            lines.append(
                f'<polyline points="{" ".join(coords)}" fill="none" stroke="{color}" '
                'stroke-opacity=".78" stroke-linejoin="round" stroke-width="2.3"/>'
            )
    parts.extend(lines)
    parts.append(
        '<path d="M0 500L500 0" stroke="#68758d" stroke-width="2" stroke-dasharray="7 6"/>'
    )
    parts.extend(markers)
    if not markers:
        parts.append(
            '<rect x="80" y="227" width="340" height="46" rx="8" fill="#f5f7fb"/>'
            '<text x="250" y="255" text-anchor="middle">Недостаточно данных / Insufficient data</text>'
        )
    parts.append("</g></g>")
    return "".join(parts)


def calibration_svg(report: dict[str, Any]) -> bytes:
    """Export the known models' aggregate calibration bins without row-level data."""
    horizon = float(report["horizon"])
    if not isfinite(horizon) or horizon <= 0:
        raise ValueError("Invalid calibration horizon")
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1360" height="892" '
        'viewBox="0 0 1360 892" font-family="Inter,Arial,sans-serif" font-size="15" '
        'fill="#171f38" role="img" aria-labelledby="title">',
        f'<title id="title">OncoLens · Progression calibration at {horizon:g} days</title>',
        '<rect width="1360" height="892" fill="#f5f7fb"/>',
        '<text x="42" y="36" fill="#5749e6" font-weight="700" letter-spacing="1.6">ONCOLENS</text>',
        '<text x="40" y="80" font-size="29" font-weight="700">'
        "Калибровка риска прогрессирования / Progression risk calibration</text>",
        f'<text x="1319" y="80" text-anchor="end" font-size="22" font-weight="700" '
        f'fill="#5749e6">{horizon:g} дней / days</text>',
    ]
    for i, (_, label, color, shape) in enumerate(_SERIES):
        x = 57 + i * 158
        parts.extend(
            [
                f'<path d="M{x - 16} 125h32" stroke="{color}" stroke-width="2"/>',
                _marker(x, 125, color, shape, label),
                f'<text x="{x + 24}" y="130" font-weight="600">{label}</text>',
            ]
        )
    parts.extend(
        [
            '<path d="M1144 125h38" stroke="#68758d" stroke-width="2" stroke-dasharray="7 6"/>',
            '<text x="1190" y="130" fill="#526078">Идеал / Ideal</text>',
            _panel(report["models"], "1", 40),
            _panel(report["models"], "2", 690),
            '<g fill="#526078">'
            '<text x="42" y="837">Точки показывают группы по прогнозу на отложенных данных. '
            "Наблюдаемый риск оценён методом Каплана–Майера.</text>"
            '<text x="42" y="862">Points group out-of-fold predictions. Observed risk uses '
            "the Kaplan–Meier estimate. Unsupported groups are omitted.</text>"
            "</g></svg>",
        ]
    )
    return "".join(parts).encode("utf-8")
