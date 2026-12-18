# Recurrence-free survival in two historical breast cancer cohorts

[Русская версия](validation.ru.md) · [OncoLens](../README.md)

Across 3,668 patients, the random survival forest (RSF) had the highest mean stratified Harrell C, **0.6729** (95% interval 0.6567–0.6887). XGBoost scored **0.6725** and led in two of five repeats. A gap of 0.0004 offers little basis for choosing between them. When trained on GBSG alone, RSF scored 0.635 in Rotterdam.

**Scope.** This retrospective benchmark measures how well seven baseline variables rank recurrence-free survival. Neither dataset tests the intended prediction of metastatic progression from the first 99 days of therapy. These results provide no evidence for a treatment decision, a causal explanation, an individual's progression date or a competition leaderboard score. OncoLens is a research tool.

## Cohorts and endpoint

| Study label | Source | Patients | Events | Censored |
| --- | --- | ---: | ---: | ---: |
| 1 | [German Breast Cancer Study Group trial][gbsg] | 686 | 299 | 387 |
| 2 | [Rotterdam tumour bank][rotterdam] | 2,982 | 1,670 | 1,312 |

The [cohort adapter](../bcp/cohorts.py) uses the published GBSG recurrence-free follow-up and event status (`rfstime`, `status`). Rotterdam follows the conservative example in R's **survival** package. A documented recurrence uses its recorded time. For 43 deaths recorded after recurrence follow-up ended without a known relapse, follow-up is censored at the last recurrence assessment. All remaining records use death follow-up and vital status. This avoids assuming recurrence-free survival through a gap in observation.

The common predictors are age, menopausal status, tumour size category (≤20, >20 to 50, >50 mm), grade, positive lymph node count and progesterone and oestrogen receptor measurements. Study labels identify these sources only. Patient identifiers, treatment, year of surgery and outcomes are excluded from the shared predictors. This sample supplies no serial measurements with which to assess temporal feature engineering.

## Ranking over all follow-up

Each table entry gives a mean and its 95% patient bootstrap interval. Higher risk should predict an earlier event. Within each study, Harrell C compares an observed event with a later observation or a same-day censoring. Two events on the same day are excluded. Tied risks receive half credit. **Score = (C1 + C2) / 2** gives both studies equal weight.

| Model | C1 · GBSG | C2 · Rotterdam | Score |
| --- | ---: | ---: | ---: |
| RSF | 0.6706 (0.6430–0.6995) | 0.6753 (0.6624–0.6881) | 0.6729 (0.6567–0.6887) |
| XGBoost | 0.6684 (0.6388–0.6991) | 0.6766 (0.6634–0.6896) | 0.6725 (0.6556–0.6889) |
| `cox_separate` | 0.6702 (0.6386–0.7014) | 0.6655 (0.6514–0.6786) | 0.6678 (0.6511–0.6849) |
| GBSA | 0.6555 (0.6260–0.6861) | 0.6731 (0.6599–0.6861) | 0.6643 (0.6466–0.6812) |
| `cox_ranked` | 0.6610 (0.6302–0.6931) | 0.6657 (0.6519–0.6788) | 0.6634 (0.6463–0.6807) |
| Cox PH | 0.6611 (0.6307–0.6933) | 0.6653 (0.6515–0.6785) | 0.6632 (0.6460–0.6804) |
| Cox + Weibull | 0.6609 (0.6303–0.6929) | 0.6653 (0.6515–0.6784) | 0.6631 (0.6459–0.6802) |
| `cox_adjusted` | 0.6607 (0.6304–0.6927) | 0.6651 (0.6513–0.6782) | 0.6629 (0.6458–0.6802) |
| Weibull AFT | 0.6604 (0.6294–0.6923) | 0.6651 (0.6513–0.6782) | 0.6627 (0.6455–0.6797) |
| Cox Elastic Net | 0.6564 (0.6252–0.6883) | 0.6674 (0.6541–0.6807) | 0.6619 (0.6449–0.6798) |

**How to read the estimates**

- [Repeated nested validation](../bcp/validation.py) used five repeats of five outer folds, stratified by study and event. In each outer training set two inner folds selected between two [settings per model](../bcp/competitors.py) by mean stratified C. Median imputation and standardisation used training partitions only. All candidates used the same splits.
- Each patient received one held-out prediction per repeat. We pooled the five outer folds within each repeat, computed C separately for each study, then averaged over repeats. The [bootstrap](../bcp/intervals.py) resampled patients within studies 1,000 times, keeping each patient's five predictions together. The 2.5th and 97.5th percentiles condition on fixed predictions. The intervals omit refitting and model-selection uncertainty. There is no interval for the difference between models.
- Cox PH and Weibull AFT use ridge penalties. Their ensemble averages log risks and survival curves separately. GBSA uses gradient boosting with Cox loss. XGBoost uses a Cox objective with a training-only Breslow baseline.
- Three Cox variants test sensitivity to study differences. `cox_adjusted` includes study as a covariate, `cox_separate` fits preprocessing and models separately in each cohort, and `cox_ranked` converts risks to percentiles within the training cohort for each study. This last transformation leaves the fitted probability curve unchanged.

Risk scales may differ across fitted models. For instance, each survival forest sums cumulative hazards over its own event-time grid. As a sensitivity check, we computed C within each of the 25 outer folds and then took the mean. The `within_fold_means` scores were **0.6752** for RSF and **0.6744** for XGBoost. The table above uses the pooled out-of-fold predictions for each repeat.

## Risk at 1,825 days

The [time-dependent metrics](../bcp/time_metrics.py) use inverse probability of censoring weighting (IPCW). Each outer training fold supplies a reverse Kaplan–Meier estimate of the censoring distribution for each study. Entries are unweighted means over all 25 outer test folds. Every fold supported every estimate. Columns 1 and 2 refer to GBSG and Rotterdam respectively.

| Model | Brier 1 ↓ | AUC 1 ↑ | Uno C 1 ↑ | Brier 2 ↓ | AUC 2 ↑ | Uno C 2 ↑ |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| RSF | 0.2222 | 0.6963 | 0.6578 | 0.2086 | 0.7271 | 0.6876 |
| XGBoost | 0.2233 | 0.6871 | 0.6536 | 0.2077 | 0.7259 | 0.6866 |
| `cox_separate` | 0.2218 | 0.7018 | 0.6562 | 0.2134 | 0.7122 | 0.6750 |
| GBSA | 0.2271 | 0.6697 | 0.6416 | 0.2113 | 0.7220 | 0.6839 |
| `cox_ranked` | 0.2243 | 0.7022 | 0.6473 | 0.2139 | 0.7121 | 0.6757 |
| Cox PH | 0.2243 | 0.7020 | 0.6474 | 0.2138 | 0.7121 | 0.6757 |
| Cox + Weibull | 0.2264 | 0.7021 | 0.6473 | 0.2138 | 0.7117 | 0.6754 |
| `cox_adjusted` | 0.2232 | 0.7016 | 0.6469 | 0.2142 | 0.7120 | 0.6755 |
| Weibull AFT | 0.2290 | 0.7023 | 0.6470 | 0.2143 | 0.7116 | 0.6753 |
| Cox Elastic Net | 0.2261 | 0.6935 | 0.6424 | 0.2147 | 0.7166 | 0.6785 |

The Brier score measures squared probability error. Cumulative/dynamic AUC compares events by day 1,825 with patients observed event-free beyond that day. Uno C weights comparable pairs with an event strictly before day 1,825. These metrics address different questions. A good risk ordering can still produce inaccurate probabilities.

### RSF calibration

Within each study, patients are grouped by the average of their five held-out probabilities. Q1 has the lowest predicted risk. Each pair shows **mean predicted risk → observed risk** from 1 − Kaplan–Meier at 1,825 days.

| RSF quintile | GBSG · n | GBSG | Rotterdam · n | Rotterdam |
| --- | ---: | ---: | ---: | ---: |
| Q1 | 138 | 29.0% → 29.7% | 597 | 25.9% → 20.1% |
| Q2 | 137 | 38.8% → 43.7% | 596 | 33.2% → 29.7% |
| Q3 | 137 | 45.6% → 46.1% | 597 | 40.0% → 38.0% |
| Q4 | 137 | 57.5% → 58.3% | 596 | 48.6% → 53.1% |
| Q5 | 137 | 72.5% → 77.2% | 596 | 69.0% → 74.2% |

RSF underestimated risk in the highest quintile by about five percentage points in both studies. In Rotterdam's lowest quintile it overestimated risk by about six points. These grouped estimates do not establish individual accuracy.

## Transfer across studies and years

Seven models used the first prespecified configuration in each grid. No tuning used destination outcomes. Each cell reports **Harrell C · Brier · AUC · Uno C**. C uses all available follow-up. The last three metrics use day 1,825.

| Model | GBSG → Rotterdam | Rotterdam → GBSG | By year |
| --- | ---: | ---: | ---: |
| RSF | 0.635 · 0.441 · 0.658 · 0.627 | 0.664 · 0.148 · 0.702 · 0.664 | 0.676 · 0.801 · 0.704 · 0.656 |
| XGBoost | 0.640 · 0.432 · 0.666 · 0.633 | 0.664 · 0.134 · 0.697 · 0.663 | 0.677 · 0.785 · 0.703 · 0.659 |
| GBSA | 0.640 · 0.447 · 0.670 · 0.635 | 0.650 · 0.138 · 0.679 · 0.648 | 0.642 · 0.851 · 0.659 · 0.621 |
| Cox PH | 0.642 · 0.459 · 0.670 · 0.637 | 0.659 · 0.150 · 0.719 · 0.659 | 0.683 · 0.770 · 0.705 · 0.658 |
| Cox + Weibull | 0.643 · 0.470 · 0.671 · 0.638 | 0.659 · 0.156 · 0.718 · 0.658 | 0.683 · 0.798 · 0.705 · 0.658 |
| Weibull AFT | 0.644 · 0.481 · 0.672 · 0.638 | 0.658 · 0.161 · 0.717 · 0.658 | 0.683 · 0.828 · 0.705 · 0.658 |
| Cox Elastic Net | 0.641 · 0.460 · 0.669 · 0.636 | 0.659 · 0.150 · 0.718 · 0.659 | 0.682 · 0.769 · 0.704 · 0.657 |

- **Across studies.** The source cohort supplied all training rows, and the other cohort supplied all test rows. Each column measures one destination study.
- **By year.** Only Rotterdam provides surgery years. Training used 1,557 patients from 1978–1988. The split omitted 361 operations in 1989 and held out 1,064 patients from 1990–1993. To prevent later outcomes from entering training, follow-up was capped at `(1989 − surgery year) × 365` days, censoring events beyond that limit. The year-only dates require this conservative approximation.
- **Why the large Brier scores matter.** The estimated probability of avoiding censoring through day 1,825 was 0.365 in GBSG and 0.925 in Rotterdam. In the calendar split it was 0.151 in training versus 0.837 in testing. The implementation applies the source censoring curve to the destination. Large, uncapped weights make the calendar Brier scores of 0.77–0.85 especially sensitive to that assumption. Treat transferred IPCW estimates as exploratory. Assess follow-up and calibration in the intended population before interpreting absolute risks.

## Reproducing the benchmark

Review the terms of each data source before use. Source records are excluded from the repository. If you have permission, provision the two files on a connected setup machine. This command requires a new destination and leaves any existing cohort in place.

```bash
(
  set -eu
  umask 077
  mkdir -p data
  mkdir data/public
  revision=1dcc2bf5f955cc1224a3e1307256e1fe86b68dae
  for cohort in gbsg rotterdam
  do
    curl -fsSL "https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/$revision/csv/survival/$cohort.csv" -o "data/public/$cohort.csv"
  done
)
```

With the environment activated, place the pinned [gbsg.csv] and [rotterdam.csv] mirrors in `data/public/`. The adapter checks their SHA-256 digests before analysis. From the repository root, run the offline benchmark with the default seed of 99.

```sh
bcp benchmark --public data/public --horizon 1825 --cutoff-year 1990 --jobs 4
```

The [report writer](../bcp/benchmark.py) saves an offline bilingual page at `artifacts/public.html`, aggregate JSON with fold settings and scores, an SVG calibration plot for the seven base models and a SHA-256 manifest. The tables here use the aggregate run saved locally as `artifacts/public.json`. Keep source CSVs and generated outputs outside Git.

[gbsg.csv]: https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/1dcc2bf5f955cc1224a3e1307256e1fe86b68dae/csv/survival/gbsg.csv
[rotterdam.csv]: https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/1dcc2bf5f955cc1224a3e1307256e1fe86b68dae/csv/survival/rotterdam.csv
[gbsg]: https://github.com/therneau/survival/blob/master/man/gbsg.Rd
[rotterdam]: https://github.com/therneau/survival/blob/master/man/rotterdam.Rd
