"""Offline aggregate HTML for a standard or Novartis analysis."""

from base64 import b64encode
from hashlib import sha256
from typing import Any

from .analysis import HORIZON_DAYS, MIN_BIN_SIZE
from .data import _DATED, BASELINE
from .demo import demo_data
from .novartis_features import FEATURE_NAMES
from .research_report import _CSS, _LABELS, _metric, _number, _table, _tr

_STYLE = (
    _CSS
    + """
.panels{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:15px;margin-top:18px}
figure{margin:0;border-radius:16px;background:white;padding:16px;border:1px solid var(--line)}
figcaption{font-size:16px;font-weight:bold}
.chart{display:block;width:100%;max-width:340px;margin:6px auto}
.axis-label{font-size:13px;color:var(--text);text-align:center}
figure .scroll{border-radius:10px}
figure table,figure th{font-size:13px}
figure th,figure td{padding:6px 8px}
.warning{border-color:#bf6b14;background:#fff2df;color:#864807}
section h3{font-size:15px;margin-top:14px}
.bar{width:100%;height:10px;vertical-align:middle}
.importance td:nth-child(2){width:45%}
@media(max-width:760px){
.panels{grid-template-columns:1fr}
figure{padding:12px}
figure th:first-child,figure td:first-child{min-width:0}
figure th,figure td{padding:5px}
.importance td:first-child{overflow-wrap:anywhere}
.importance td:nth-child(2){width:29%}
}
@media screen and (max-width:480px){
main>.scroll th,main>.scroll td,.importance th,.importance td{padding:8px 4px}
main>.scroll th:first-child,main>.scroll td:first-child{min-width:0}
main>.scroll th,.importance th{font-size:11px}
}
@media print{
.panels{grid-template-columns:repeat(2,minmax(0,1fr));break-inside:avoid}
header>div{height:45px}
.kicker,.scroll,aside{margin-top:10px}
h1{font-size:25px;margin:5px 0}
aside,.note,.axis-label{font-size:11px}
aside{padding:8px 10px}
section,p{break-inside:avoid}
figure{break-inside:avoid;padding:6px}
.chart{width:190px}
figure table,figure th,figure td{font-size:10px;padding:3px}
h2{margin-top:16px}
.cards,.panels{gap:8px;margin-top:8px}
footer{font-size:10px}
}
"""
)


def _fraction(value: Any) -> float:
    result = _number(value)
    if not 0 <= result <= 1:
        raise ValueError("Invalid fraction")
    return result


def _chart(group: str, bins: list[dict[str, float]]) -> str:
    """Plot aggregate probabilities and provide the same values as a table."""
    caption = f"<figcaption>STUDYTYPE {group}</figcaption>"
    if not bins:
        return (
            f'<figure>{caption}<aside class="warning">'
            + _tr(
                "Недостаточно наблюдений для оценки калибровки.",
                "Insufficient follow-up or group size to estimate calibration.",
            )
            + "</aside></figure>"
        )
    color = "#5749e6" if group == "1" else "#008478"
    svg = [
        '<svg class="chart" viewBox="0 0 336 263" aria-hidden="true">',
        '<g stroke="#e4e8f1" font-size="12" fill="#526078">',
    ]
    for tick in range(5):
        x, y = 67.0 + 60 * tick, 230.0 - 54 * tick
        svg.append(
            f'<path d="M{x} 14V230 M67 {y}H307"/>'
            f'<text x="{x}" y="251" stroke="none" text-anchor="middle">{tick * 25}%</text>'
            f'<text x="59" y="{y + 4}" stroke="none" text-anchor="end">{tick * 25}%</text>'
        )
    svg.append(
        '<text transform="translate(14 122) rotate(-90)" stroke="none" text-anchor="middle">'
        '1 − KM</text></g><path d="M67 230L307 14" stroke="#68758d" stroke-dasharray="6 5"/>'
    )
    rows, coords = [], []
    for point in bins:
        x, y = _fraction(point["predicted"]), _fraction(point["observed"])
        n = int(point["n"])
        if n < MIN_BIN_SIZE:
            raise ValueError("Small calibration group")
        rows.append([str(n), f"{x:.1%}", f"{y:.1%}"])
        coords.append((67 + 240 * x, 230 - 216 * y))
    points = " ".join(f"{a:.2f},{b:.2f}" for a, b in coords)
    svg.append(f'<polyline fill="none" stroke="{color}" stroke-width="2.5" points="{points}"/>')
    svg.extend(
        f'<circle cx="{a:.2f}" cy="{b:.2f}" r="5" fill="{color}" stroke="white"/>'
        for a, b in coords
    )
    table = _table(["n", _tr("Прогноз", "Predicted"), _tr("Наблюдение", "Observed")], rows)
    axis = _tr("Средний прогноз риска", "Mean predicted risk")
    return (
        f'<figure>{caption}{"".join(svg)}</svg><div class="axis-label">{axis}</div>{table}</figure>'
    )


def _importance(values: dict[str, float], *, novartis: bool) -> str:
    # Custom column names can themselves contain private information. Use the
    # original feature position, never infer a safe label from user-supplied text.
    ordered = sorted(enumerate(values.items(), 1), key=lambda row: -_fraction(row[1][1]))
    rows = []
    for index, (name, value) in ordered:
        weight = _fraction(value)
        match = _DATED.fullmatch(name)
        if (
            name in BASELINE
            or (match and match[1] in BASELINE)
            or (novartis and name in FEATURE_NAMES)
        ):
            label = _tr(name, name)
        else:
            label = _tr(f"Признак {index}", f"Feature {index}")
        bar = (
            '<svg class="bar" aria-hidden="true">'
            '<rect width="100%" height="10" rx="5" fill="#eeeff8"/>'
            f'<rect width="{100 * weight:.3f}%" height="10" rx="5" fill="#5749e6"/></svg>'
        )
        rows.append([label, bar, f"{weight:.1%}"])
    return _table(
        [_tr("Признак", "Feature"), _tr("Шкала 0–100%", "Scale 0–100%"), _tr("Доля", "Share")],
        rows,
    )


def _eligibility(report: dict[str, Any]) -> str:
    info = report.get("eligibility")
    if not info:
        return ""
    early, missing = int(info["early"]), int(info["missing"])
    if not early and not missing:
        return ""
    return (
        '<aside class="warning">'
        + _tr(
            f"Проверка тестовой выборки. Наблюдение завершилось до дня 99 у {early} человек. Срок неизвестен у {missing}. Эти поля не используются при прогнозировании. Проверьте критерии включения.",
            f"Test eligibility check. Follow-up ended before day 99 for {early} subjects and is unknown for {missing}. These fields do not enter the prediction. Check cohort eligibility.",
        )
        + "</aside>"
    )


def clinical_html(report: dict[str, Any], train: bytes) -> bytes:
    """Render the standard pipeline's aggregate results, without individual rows."""
    if sha256(train).hexdigest() != report["manifest"]["train"]:
        raise ValueError("Training input does not match report")
    model = report["model"]
    scores = {row["model"]: row for row in report["scores"]}
    selected = scores[model]
    source = (
        _tr("Синтетические данные", "Synthetic data")
        if train == demo_data()[0]
        else _tr("Локальная обучающая выборка", "Local training cohort")
    )
    name = _tr(*_LABELS[model])
    novartis = "novartis" in report
    if novartis:
        source = "Kaggle · Novartis"
    cards = [
        ("C₂ · STUDYTYPE 2", _metric(selected["c2"]), name)
        if novartis
        else (_tr("Итоговая оценка", "CV score"), _metric(selected["score"]), name),
        (_tr("Обучающая выборка", "Training cohort"), int(report["count"]), source),
        (_tr("События", "Events"), int(report["events"]), "PROGRESS = 1"),
        (
            _tr("Тестовая выборка", "Test cohort"),
            len(report["patients"]),
            _tr("Прогнозы", "Predictions"),
        ),
    ]
    summary = "".join(
        f"<article>{title}<b>{value}</b>{note}</article>" for title, value, note in cards
    )
    rows = []
    for key in ("cox", "aft", "ensemble"):
        row = scores[key]
        label = _tr(*_LABELS[key])
        if model == key:
            label = f"<strong>{label} ✓</strong>"
        cells = [label, *(_metric(row[k]) for k in ("c1", "c2", "score"))]
        if novartis:
            cells.append(f"{_metric(row['c2_low'])} – {_metric(row['c2_high'])}")
        rows.append(cells)
    headers = [_tr("Модель", "Model"), "STUDYTYPE 1", "STUDYTYPE 2", "Score"]
    if novartis:
        headers.append(_tr("95% ДИ для C₂", "95% CI for C₂"))
    comparison = _table(headers, rows)
    plots = "".join(_chart(group, report["calibration"][group]) for group in ("1", "2"))
    digest = b64encode(sha256(_STYLE.encode()).digest()).decode("ascii")
    petals = "".join(
        f'<ellipse cy="-9" rx="7.7" ry="12.4" transform="rotate({a})"/>' for a in range(0, 360, 60)
    )
    method = _tr(
        "Для каждого из трёх блоков модель обучалась на двух других. Score усредняет два C-индекса Харрелла с равным весом. Значение 0,5 соответствует случайному ранжированию, 1 — безошибочному для всех сравнимых пар. Галочка отмечает выбранную модель.",
        "Each of three folds is scored by a model fitted to the other two. Score averages both Harrell C-indices with equal weights. A value of 0.5 indicates chance-level ranking and 1 indicates correct ordering of every comparable pair. A check mark identifies the selected model.",
    )
    origin = _tr(
        "Отсчёт ведётся от начала лечения. Риск оценивается без условия, что к 99-му дню прогрессирования ещё не было. Проверьте доступность признаков до события и единицы измерений.",
        "Time starts at treatment initiation. The estimates do not condition on being progression-free at day 99. Verify predictor availability before each event and check measurement units.",
    )
    if novartis:
        method = _tr(
            "Пять разбиений по пациентам. C₂ рассчитан по всем отложенным прогнозам для реестра. "
            "95% ДИ получен бутстрэпом при фиксированных прогнозах. "
            "Для STUDYTYPE 1 нет размеченных данных, поэтому C₁ и общий Score недоступны. "
            "Переносимость на клиническое исследование не проверена.",
            "Five patient-level folds. C₂ uses pooled out-of-fold registry predictions. "
            "The 95% bootstrap interval holds predictions fixed. "
            "No trial labels are available, so C₁ and the combined Score are unavailable. "
            "Performance in the trial is unknown.",
        )
        origin = _tr(
            "Модели оценивают время после 99-го дня при условии отсутствия прогрессирования и цензурирования к этому дню. Дни в отчёте отсчитываются от начала лечения.",
            "Models estimate time after day 99 conditional on remaining progression-free and under observation through day 99. Days in this report are measured from treatment initiation.",
        )
    day = int(HORIZON_DAYS)
    return f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'sha256-{digest}'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OncoLens · Анализ прогрессирования / Progression analysis</title>
<style>{_STYLE}</style></head><body>
<input type="radio" id="ru" name="language" aria-label="Русский" checked>
<input type="radio" id="en" name="language" aria-label="English">
<header><div><b class="brand"><svg width="34" height="34" viewBox="-24 -24 48 48" aria-hidden="true">
<g fill="none" stroke="#5c50ed" stroke-width="3.2">{petals}</g><circle r="4.8" fill="#5446ed"/></svg>OncoLens</b>
<div class="lang"><label for="ru">RU</label><label for="en">EN</label></div></div></header>
<main><div class="kicker">{source} · {name}</div>
<h1>{_tr("Анализ прогрессирования", "Progression analysis")}</h1>
<p>{_tr("Признаки первых 99 дней лечения. Качество оценено внутри обучающей выборки.", "Features from the first 99 days of treatment. Performance is assessed within the training cohort.")}</p>
<div class="cards">{summary}</div>
<aside>{_tr("Только для исследований. Приложение не является медицинским изделием. Не используйте результаты для выбора лечения.", "Research use only. This software is not a medical device. Do not use these estimates to guide treatment.")}</aside>
{_eligibility(report)}
<h2><i>01</i>{_tr("Согласованность прогнозов", "Risk concordance")}</h2>
<p>{method}</p>
{comparison}
<h2><i>02</i>{_tr(f"Калибровка риска к дню {day}", f"Day {day} risk calibration")}</h2>
<p>{_tr("Для каждой группы сравниваются средний прогноз на отложенных данных и доля событий с поправкой на цензурирование по Каплану — Мейеру. Точки выше диагонали означают недооценку риска, ниже — переоценку.", "Each group compares the mean out-of-fold probability with the Kaplan–Meier event estimate adjusted for censoring. Points above the diagonal indicate underestimation of risk and points below indicate overestimation.")}</p>
<div class="panels">{plots}</div>
<p class="note">{_tr(f"В каждой страте до пяти групп по прогнозу. Скрыты группы менее чем из {MIN_BIN_SIZE} человек и оценки с недостаточным сроком наблюдения.", f"Up to five risk groups per stratum. Groups with fewer than {MIN_BIN_SIZE} participants and estimates with insufficient follow-up are omitted.")}</p>
<section class="importance"><h2><i>03</i>{_tr("Важность признаков", "Feature importance")}</h2>
<p>{_tr("Каждый процент показывает долю среднего абсолютного вклада в балл риска на всей обучающей выборке. Нестандартные названия заменены порядковыми номерами признаков.", "Percentages show each feature’s share of mean absolute contributions to risk scores across the full training cohort. Custom feature names are replaced with feature numbers in input order.")}</p>
{_importance(report["importance"], novartis=novartis)}</section>
<section><h2><i>04</i>{_tr("Ограничения", "Limitations")}</h2>
<h3>{_tr("Временное окно", "Time origin")}</h3>
<p>{origin}</p>
<h3>{_tr("Применимость", "Generalizability")}</h3>
<p>{_tr("C-индекс измеряет качество ранжирования. Малые группы и зависимое цензурирование могут искажать оценку калибровки. Вклад признака не доказывает причинную связь. Для оценки переносимости нужна независимая выборка.", "Concordance measures ranking accuracy. Small groups and informative censoring can distort calibration estimates. Feature contributions cannot establish causality. Assess generalizability in an independent cohort.")}</p></section>
<footer>OncoLens · {_tr("Сводный отчёт. Храните его в защищённом месте.", "Aggregate report. Store this file securely.")}</footer>
</main></body></html>""".encode()
