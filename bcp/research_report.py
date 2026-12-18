"""Offline, bilingual HTML for aggregate survival benchmark results."""

from base64 import b64encode
from hashlib import sha256
from html import escape
from math import ceil, floor, isfinite
from typing import Any

from .calibration_plot import calibration_svg
from .cohorts import PUBLIC_SHA

_LABELS = {
    "cox": ("Cox PH", "Cox PH"),
    "aft": ("Weibull AFT", "Weibull AFT"),
    "ensemble": ("Ансамбль", "Ensemble"),
    "elastic": ("Cox · Elastic Net", "Cox · Elastic Net"),
    "gbsa": ("GBSA", "GBSA"),
    "rsf": ("Random Survival Forest", "Random Survival Forest"),
    "xgb": ("XGBoost · Cox", "XGBoost · Cox"),
    "cox_adjusted": ("Cox + STUDYTYPE", "Cox + STUDYTYPE"),
    "cox_separate": ("Cox по стратам", "Separate Cox models"),
    "cox_ranked": ("Cox · ранги внутри страт", "Cox · within-stratum ranks"),
}

_CSS = """
*{box-sizing:border-box}
body{margin:0;background:#f5f7fb;color:#171f38;font:15px/1.5 Inter,Arial,sans-serif;
font-variant-numeric:tabular-nums;--accent:#5749e6;--line:#dfe4f0;--text:#526078}
header{border-bottom:1px solid var(--line);background:#fff}
main,header>div{max-width:1152px;margin:auto;padding:0 28px}
header>div,.brand,.lang{display:flex;align-items:center}
header>div{height:68px;justify-content:space-between}
.brand{gap:10px;font-size:23px;letter-spacing:-.8px}
.lang{background:#eff1f8;border-radius:10px;padding:4px}
label{color:var(--text);font-weight:bold;font-size:13px;padding:5px 13px;border-radius:7px;cursor:pointer}
input{position:absolute;opacity:0;width:1px;height:1px}
#ru:checked~header [for=ru],#en:checked~header [for=en]{background:#fff;color:var(--accent);box-shadow:0 1px 5px #232d6619}
#ru:focus-visible~header [for=ru],#en:focus-visible~header [for=en]{outline:2px solid var(--accent)}
#ru:checked~main [lang=en],#en:checked~main [lang=ru]{display:none}
main{padding-bottom:46px}
h1,h2,h3,p{margin:0}
h1{font-size:clamp(28px,4vw,41px);letter-spacing:-.04em;line-height:1.16;margin:10px 0 14px}
h2{font-size:23px;letter-spacing:-.6px;margin:34px 0 5px}
h3{font-size:17px;margin-top:22px}
p{color:var(--text);max-width:920px}
.kicker{color:var(--accent);text-transform:uppercase;font-weight:bold;letter-spacing:1.45px;font-size:12px;margin-top:32px}
.note{font-size:13px;color:var(--text);margin-top:12px}
.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:22px 0 0}
article,.scroll{background:white;border:1px solid var(--line);border-radius:16px;overflow:hidden}
article{padding:18px 20px;font-size:13px;color:var(--text)}
article b{display:block;font-size:25px;letter-spacing:-.8px;color:#171f38;margin:3px 0}
article:first-child{background:#ebeaff;border-color:#dddcfb}
article:first-child b,h2 i{color:var(--accent)}
h2 i{font-size:14px;font-style:normal;margin-right:12px}
.scroll{overflow-x:auto;margin-top:15px}
table{width:100%;border-spacing:0;white-space:nowrap;text-align:right;font-size:14px}
th,td{padding:10px 19px}
th{background:#fafbfe;color:var(--text);font-size:13px}
th:first-child,td:first-child{text-align:left}
td{border-top:1px solid #e8ecf5;background:white}
td:first-child{font-weight:600}
tbody tr:hover td{background:#f6f8ff}
small{font-size:12px;font-weight:400;color:var(--text);margin-left:8px}
td strong{color:#473ccd}
svg.range{vertical-align:middle}
.axis{width:160px;margin-left:auto;display:flex;justify-content:space-between;align-items:center;gap:8px}
img{display:block;width:100%;min-width:930px}
.plot{margin-top:15px;overflow:auto}
aside{border-left:3px solid #16837c;background:#e7f5f3;color:#175852;padding:11px 16px;font-size:14px;margin-top:18px}
footer{margin-top:30px;padding-top:16px;border-top:1px solid var(--line);font-size:13px;color:var(--text)}
@media(max-width:1020px){
small{display:block;margin:0}th,td{padding:9px 13px}
.cards{grid-template-columns:repeat(2,1fr)}
}
@media(max-width:680px){
main,header>div{padding-left:15px;padding-right:15px}
.cards{gap:8px}article{padding:12px;font-size:12px}article b{font-size:21px}
h2{font-size:20px;line-height:1.3}.kicker{margin-top:22px}
table{white-space:normal;font-size:13px}th:first-child,td:first-child{position:sticky;left:0;min-width:117px}
th:not(:first-child),td:not(:first-child){white-space:nowrap}
}
@media print{
.lang{display:none}body{background:white;font-size:11px}
.scroll,.plot{overflow:visible}img{min-width:0}table,th,small{font-size:9px}
h2,h3,p,thead{break-after:avoid}tr,article,.plot{break-inside:avoid}
th,td{padding:4px}.cards{grid-template-columns:repeat(4,1fr)}
article{padding:6px;font-size:10px}article b{font-size:16px}
}
"""


def _tr(ru: str, en: str) -> str:
    return f'<span lang="ru">{escape(ru)}</span><span lang="en">{escape(en)}</span>'


def _number(value: Any) -> float:
    number = float(value)
    if not isfinite(number):
        raise ValueError("Non-finite report value")
    return number


def _metric(value: Any) -> str:
    return "—" if value is None else f"{_number(value):.4f}"


def _table(head: list[str], rows: list[list[str]]) -> str:
    headers = "".join(f'<th scope="col">{cell}</th>' for cell in head)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return (
        '<div class="scroll" tabindex="0"><table><thead><tr>'
        f"{headers}</tr></thead><tbody>{body}</tbody></table></div>"
    )


def _summary(report: dict[str, Any], public: bool) -> str:
    spec = report["design"]
    folds, repeats = int(spec["folds"]), int(spec["repeats"])
    inner, predictors = int(spec["inner"]), int(report["predictor_count"])
    cards = [
        (
            _tr("Внешняя CV", "Outer CV"),
            f"{folds} × {repeats}",
            _tr(f"Блоков внутренней CV · {inner}", f"Inner CV · {inner} folds"),
        ),
    ]
    for key, name in (("1", "GBSG"), ("2", "Rotterdam")):
        group = report["cohorts"][key]
        count, events = int(group["n"]), int(group["events"])
        label = f"STUDYTYPE {key}" + (f" · {name}" if public else "")
        cards.append((label, f"n = {count}", _tr(f"События · {events}", f"Events · {events}")))
    days = f"{_number(report['horizon']):g}"
    cards.append(
        (
            _tr("Горизонт", "Horizon"),
            _tr(f"{days} дн.", f"{days} days"),
            _tr(f"Исходные признаки · {predictors}", f"Input features · {predictors}"),
        )
    )
    return (
        '<div class="cards">'
        + "".join(f"<article>{label}<b>{value}</b>{sub}</article>" for label, value, sub in cards)
        + "</div>"
    )


def _comparison(models: dict[str, Any], order: list[str]) -> str:
    # A shared axis spans all confidence bounds and point estimates, even for small samples.
    scores = [
        _number(x)
        for name in order
        for x in (*models[name]["ci95"]["score"], models[name]["means"]["score"])
    ]
    low = floor(min(scores) * 20) / 20
    high = max(ceil(max(scores) * 20) / 20, low + 0.05)

    def x(value: Any) -> float:
        return 5 + 150 * (_number(value) - low) / (high - low)

    rows = []
    for name in order:
        model = models[name]
        row = [_tr(*_LABELS[name])]
        for key in ("c1", "c2", "score"):
            score = _metric(model["means"][key])
            lo, hi = model["ci95"][key]
            if key == "score":
                score = f"<strong>{score}</strong>"
            row.append(f"{score}<small>{_metric(lo)}–{_metric(hi)}</small>")
        left, right = map(x, model["ci95"]["score"])
        center = x(model["means"]["score"])
        row.append(
            '<svg class="range" width="160" height="18" aria-hidden="true">'
            '<path d="M5 9H155" stroke="#e4e8f1" stroke-width="2"/>'
            f'<path d="M{left:.2f} 9H{right:.2f}" stroke="#aba3ff" stroke-width="4"/>'
            f'<circle cx="{center:.2f}" cy="9" r="4.5" fill="#5749e6"/></svg>'
        )
        rows.append(row)
    axis = f'<div class="axis">{low:.2f}<span>Score · 95%</span>{high:.2f}</div>'
    return _table(
        [_tr("Модель", "Model"), "C · STUDYTYPE 1", "C · STUDYTYPE 2", "Score", axis], rows
    )


def _time_table(models: dict[str, Any], order: list[str], folds: int) -> str:
    rows = []
    headers = [_tr("Модель", "Model")]
    for group in ("1", "2"):
        headers.extend(f"{group} · {metric}" for metric in ("Brier ↓", "AUC ↑", "Uno C ↑"))
    for name in order:
        row = [_tr(*_LABELS[name])]
        for group in ("1", "2"):
            for key in ("brier", "auc", "uno"):
                metric = models[name]["time_metrics"][group][key]
                used = int(metric["supported"])
                row.append(f"{_metric(metric['mean'])}<small>{used}/{folds}</small>")
        rows.append(row)
    return _table(headers, rows)


def _holdouts(report: dict[str, Any], order: list[str]) -> str:
    parts = []
    for key, label in (
        ("1_to_2", "STUDYTYPE 1 → 2"),
        ("2_to_1", "STUDYTYPE 2 → 1"),
        ("calendar", ""),
    ):
        if key not in report["holdouts"]:
            continue
        if key == "calendar":
            year = int(report["cutoff_year"])
            label = _tr(f"По времени · проверка с {year} г.", f"Calendar split · test from {year}")
        result = report["holdouts"][key]
        n, m = int(result["train"]), int(result["test"])
        parts.append(f"<h3>{label}<small>n = {n} → {m}</small></h3>")
        rows = []
        for name in order:
            if name in result["models"]:
                values = result["models"][name]
                row = [_tr(*_LABELS[name])]
                row.extend(_metric(values[k]) for k in ("c", "brier", "auc", "uno"))
                rows.append(row)
        if rows:
            parts.append(
                _table([_tr("Модель", "Model"), "Harrell C ↑", "Brier ↓", "AUC ↑", "Uno C ↑"], rows)
            )
        else:
            parts.append("<p>" + _tr("Нет применимых моделей.", "No eligible models.") + "</p>")
    return "".join(parts)


def research_html(report: dict[str, Any], plot: bytes) -> bytes:
    """Render a self-contained aggregate report with a CSS-only language switch."""
    if plot != calibration_svg(report):
        raise ValueError("Expected the calibration plot generated from this report")
    image = b64encode(plot).decode("ascii")
    digest = b64encode(sha256(_CSS.encode()).digest()).decode("ascii")
    public = report["input_sha256"] == PUBLIC_SHA
    source = (
        _tr(
            "Открытые когорты GBSG и Rotterdam. Здесь оценивается безрецидивная выживаемость. Конечные точки и состав групп отличаются от задачи прогрессирования метастатического рака в соревновании.",
            "Public GBSG and Rotterdam cohorts measure recurrence-free survival. Their endpoints and populations differ from the metastatic progression task in the competition.",
        )
        if public
        else _tr(
            "Локальный обучающий CSV. События и время наблюдения заданы полями PROGRESS и PROGRESSDAY. Оценки относятся только к этой выборке.",
            "Local training CSV. PROGRESS and PROGRESSDAY define the event and follow-up time. Estimates apply only to this sample.",
        )
    )
    if report.get("demo"):
        source = _tr(
            "Синтетическое демо. Все участники вымышлены.",
            "Synthetic demonstration. All records are fictional.",
        )
    follow_up = report.get("eligibility")
    if follow_up and (follow_up["early"] or follow_up["missing"]):
        early, missing = int(follow_up["early"]), int(follow_up["missing"])
        source += "</p><p>" + _tr(
            f"В тестовой выборке наблюдение закончилось до дня 99 у {early} человек. Дата неизвестна у {missing}. Проверьте критерии включения.",
            f"Test follow-up ended before day 99 for {early} subjects. The date is missing for {missing}. Review eligibility.",
        )
    models = report["models"]
    order = sorted(
        (name for name in _LABELS if name in models),
        key=lambda name: _number(models[name]["means"]["score"]),
        reverse=True,
    )
    spec = report["design"]
    samples, folds = int(spec["bootstrap"]), int(spec["folds"]) * int(spec["repeats"])
    petals = "".join(
        f'<ellipse cy="-9" rx="7.7" ry="12.4" transform="rotate({angle})"/>'
        for angle in range(0, 360, 60)
    )
    return f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'sha256-{digest}'; img-src data:; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OncoLens · Сравнение моделей / Model comparison</title>
<style>{_CSS}</style></head><body>
<input type="radio" id="ru" name="language" aria-label="Русский" checked>
<input type="radio" id="en" name="language" aria-label="English">
<header><div><b class="brand"><svg width="34" height="34" viewBox="-24 -24 48 48" aria-hidden="true">
<g fill="none" stroke="#5c50ed" stroke-width="3.2">{petals}</g><circle r="4.8" fill="#5446ed"/></svg>OncoLens</b>
<div class="lang"><label for="ru">RU</label><label for="en">EN</label></div></div></header>
<main><div class="kicker">{_tr("Рак молочной железы · исследовательский отчёт", "Breast cancer · research report")}</div>
<h1>{_tr("Сравнение моделей выживаемости", "Survival model comparison")}</h1>
<p>{source}</p>
{_summary(report, public)}
<aside>{_tr("Только для исследований. Эти результаты не определяют выбор лечения и не являются оценкой на тестовой выборке соревнования.", "Research use only. These results cannot guide treatment and do not measure performance on the competition test set.")}</aside>
<h2><i>01</i>{_tr("Согласованность прогнозов", "Risk concordance")}</h2>
<p>{_tr("Score поровну учитывает C-индексы Харрелла в двух стратах. Таблица показывает средние по повторам вложенной CV и 95% доверительные интервалы.", "Score weights both study-specific Harrell C-indices equally. Values are means across nested CV repeats with 95% confidence intervals.")}</p>
{_comparison(models, order)}
<p class="note">{_tr(f"Бутстреп внутри страт по пациентам, число выборок — {samples}. Прогнозы на отложенных блоках фиксированы. Интервалы не учитывают вариативность повторного обучения. Порядок строк не доказывает превосходства модели.", f"Patient bootstrap within strata, {samples} resamples. Intervals hold out-of-fold predictions fixed and exclude refitting variability. Ranking alone does not establish superiority.")}</p>
<h2><i>02</i>{_tr("Метрики на заданном горизонте", "Performance at the chosen horizon")}</h2>
<p>{_tr("Цифры 1 и 2 обозначают STUDYTYPE. Рядом со средним указано число пригодных внешних блоков из общего числа. Прочерк означает недостаток данных.", "Columns 1 and 2 refer to STUDYTYPE. Each mean shows the number of supported outer folds over the total. A dash indicates insufficient support.")}</p>
{_time_table(models, order, folds)}
<p class="note">{_tr("Для Brier лучше меньшие значения, для зависящей от времени AUC и C-индекса Уно — большие. Оценки учитывают цензурирование с помощью весов IPCW.", "Lower Brier scores and higher time-dependent AUC and Uno C are preferable. Inverse probability of censoring weights (IPCW) account for censoring.")}</p>
<h2><i>03</i>{_tr("Калибровка", "Calibration")}</h2>
<p>{_tr("Показаны базовые модели. Выше диагонали наблюдаемый риск превышает прогноз. Скрыты группы менее пяти человек и оценки без достаточного срока наблюдения.", "Base models only. Above the diagonal, observed risk exceeds the prediction. Groups below five subjects or with insufficient follow-up are omitted.")}</p>
<div class="plot" tabindex="0"><img alt="Калибровка / Calibration · STUDYTYPE 1, 2" src="data:image/svg+xml;base64,{image}"></div>
<h2><i>04</i>{_tr("Проверка переноса моделей", "Held-out validation")}</h2>
<p>{_tr("Стрелка показывает направление от обучения к проверке. Использована первая конфигурация каждой базовой модели без подбора на целевой выборке. Различия в цензурировании между группами могут искажать оценки IPCW.", "Arrows run from training to testing. Each base model uses its first grid configuration without tuning on the destination cohort. Different censoring patterns can distort IPCW estimates.")}</p>
{_holdouts(report, order)}
<footer>OncoLens · {_tr("Сводные результаты. Параметры по блокам и контрольные суммы доступны в отдельных JSON-файлах.", "Aggregate results. Separate JSON files contain fold-level settings and checksums.")}</footer>
</main></body></html>""".encode("utf-8")
