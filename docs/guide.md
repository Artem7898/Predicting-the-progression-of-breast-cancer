# OncoLens user and developer guide

[English project page](../README.md) · [Русский](guide.ru.md) · [Quick start](../QUICKSTART.md) · [Docker and WSL2](platforms.md) · [Local operation](local.md) · [Releases](release.md)

[Installation](#installation) · [Browser](#browser-guide) · [CSV format](#csv-format) · [CLI](#command-line) · [Extended analysis](#extended-analysis) · [Evaluation](#evaluation) · [Privacy](#privacy) · [Checks](#checks) · [Troubleshooting](#troubleshooting)

> **For research only. OncoLens is not a medical device.** Avoid treatment decisions based on these outputs. Associations in a prediction cannot identify what caused progression.

## Installation

Run commands from the repository root as a non-root user. The tested environment is Linux with Python 3.12 and uv 0.13.9.

### First installation

Install dependencies before placing any sensitive files on the machine. The following commands can access package registries on first use. The lock file pins the packages and their hashes.

```bash
umask 077
uv venv --python 3.12 .venv
. .venv/bin/activate
uv pip install --only-binary :all: --require-hashes -r requirements.lock
uv pip install --no-deps -e .
uv pip check
pre-commit install
```

The final command installs safeguards for a Git checkout. Skip it when working from a source archive without Git metadata.

For a **fully offline installation**, first provision Python, uv and a compatible uv cache with the required wheels on a trusted setup machine. On the offline host, set `UV_CACHE_DIR` to that cache and run the same steps with `export UV_OFFLINE=1` set before creating the virtual environment.

### Start an installed copy

```bash
umask 077
. .venv/bin/activate
bcp serve
```

Open `http://127.0.0.1:3000` in a browser **on the same machine**, then select **EN**. To choose another port, use `bcp serve --port 3010`. Press Ctrl+C in the terminal to stop the server.

To explore the demo without a running server, run `python -m bcp.report` and open `artifacts/OncoLens-demo.html`. This self-contained file includes the three models' precomputed synthetic results. Use the full application for uploads and validation.

## Browser guide

Guests can explore the built-in synthetic cohort. To import files or validate against your own test cohort, create a local account under **Account and data** and sign in. If the server uses `BCP_SESSION_TOKEN`, supply that token as well. See [local access and storage](local.md).

1. **Import data** opens a form for two de-identified CSV files. Expand **CSV format and samples** to download examples. Choose both files and select **Run analysis**. Reload the page to discard the imported session and restore the demo.
2. **Overview** shows the combined cohort size, the observed event fraction in training, the pooled Kaplan–Meier median, and the selected model's cross-validated C-index. The event fraction makes no adjustment for censoring. Change the time range or select a legend entry to inspect either training curve.
3. **Risk distribution** groups test predictions by estimated probability of progression by day 365. The display thresholds are below 33%, 33% to below 66%, and 66% or higher. They have no clinical validation. Select a group to see its members.
4. **Patients** supports filtering, sorting and searching by row number or the visible part of a masked ID. Open a row to see signed feature contributions. A higher risk score means earlier predicted progression. The estimated median is the first time the model's progression probability reaches 50%. “Not reached” means the estimate lies beyond observed follow-up.
5. **Models** compares Cox regression, Weibull AFT and their ensemble. Choosing a model updates the predictions, contributions and export. The checksums section lists SHA-256 digests for both inputs and the output. Use **Download HTML** to save a standalone summary of the study.
6. **Download CSV** exports the entire test cohort, regardless of filters. **Validate CSV** checks a submission against the current test set or another reference file. Use your account to specify another test file. The application does not send the submission to a competition service.
7. **Benchmark** compares research models on demo data or files from a signed-in session. Select Random Survival Forest (`rsf`), XGBoost (`xgb`), Cox Elastic Net (`elastic`) or all models. Follow queued runs, monitor progress, cancel work or compare completed runs. When comparing all models in the browser, the random survival forest supplies the CSV predictions. Web Benchmark runs save reports on disk. Other guests of this server can see guest demo runs. See [job history](local.md).

### Reading a prediction

| Quantity | Interpretation |
| --- | --- |
| Risk score | A ranking value that may be negative. A larger value predicts earlier progression. |
| Day-365 probability | Estimated progression by day 365, computed as `1 − S(365)`. The survival function `S(t)` estimates the probability of remaining progression-free through day `t`. |
| Median day | First time since treatment start when `S(t) ≤ 0.5`. A median beyond observed training follow-up is shown as “Not reached”. |
| Signed contribution | Change in score relative to the mean training profile. Contributions sum to the individual score before rounding. They do not establish a causal mechanism or treatment effect. |

## CSV format

For [Kaggle · Novartis](novartis.md), use the 19-file folder importer or `bcp novartis`. The following section describes the standard two-CSV format.

The repository includes a synthetic generator. Competition files are not bundled. Check any incoming dataset against the application schema before import.

Use two comma-separated UTF-8 files with a unique header for each column, decimal points and one row per subject. Each file may contain up to 5 MiB, 10,000 data rows and 64 predictor columns before day filtering. A UTF-8 byte order mark is allowed.

| Column | Files | Requirements |
|---|---|---|
| `USUBJID` | Both | Unique string matching `[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}`. Leading zeros are preserved. Training and test IDs must be disjoint. |
| `STUDYTYPE` | Both | The UI labels 1 as clinical trials and 2 as observational studies. Each training stratum needs at least three observations and one comparable pair. |
| `PROGRESSDAY` | Required in training, optional in test | Positive day of progression or last observation, measured from treatment start. |
| `PROGRESS` | Required in training, optional with test `PROGRESSDAY` | 1 for progression, 0 for right censoring. |
| Numeric predictors | Both | After filtering, both files must have the same nonempty set of predictor names in any order. Use finite numbers or blank cells. Every training predictor needs at least one observation. |

**Test eligibility.** When `PROGRESSDAY` is present, the report counts patients whose follow-up ended **before** day 99. Day 99 itself is outside that count. `PROGRESS` distinguishes observed events and censoring. If absent or blank, the reason for early follow-up ending is unknown. A blank day is counted separately. A status column without a day column is rejected. Test follow-up fields are excluded from predictors. The export retains every test subject.

The following demo headers correspond to `train.csv` and `test.csv`, respectively.

```csv
USUBJID,STUDYTYPE,AGE,ECOG,LESIONS,LDH_D30,ALBUMIN_D60,TUMOR_SIZE_D90,PROGRESSDAY,PROGRESS
```

```csv
USUBJID,STUDYTYPE,AGE,ECOG,LESIONS,LDH_D30,ALBUMIN_D60,TUMOR_SIZE_D90
```

**Baseline fields** may use the names `AGE`, `ECOG`, `LESIONS`, `LDH`, `ALBUMIN`, `TUMOR_SIZE`, `CA153`, `BMI`, `ER`, `PR`, and `HER2`.

**Dated fields** use a base name of up to 48 uppercase ASCII letters, digits or underscores, beginning with a letter. Append `_D` and one to six digits for the treatment day. The loader retains days 0 through 99 inclusive and drops later columns before processing measurement values. In training, a retained nonblank measurement on or after the event or censoring day causes rejection. Unknown undated predictors, reserved target fields and repeated day suffixes are rejected.

**Check for leakage before training.** Confirm actual availability dates, measurement units, coding, and unique subjects across both files. Column names cannot rule out mislabeled dates, indirect outcome information or repeated people under different IDs. Define the prediction time and eligibility criteria before analysis. For a day-99 cohort, check that participants were still under observation and progression-free at that point. The models estimate time from treatment start without conditioning on being progression-free at day 99.

## Command line

Browser and CLI sessions are independent. The default [config.yaml](../config.yaml) uses synthetic data and the ensemble.

```bash
bcp train --config config.yaml
bcp evaluate
bcp predict --out submission.csv
bcp validate submission.csv
```

For your own data, keep the configuration in an ignored location such as `data/run.yaml`. Choose `cox`, `aft` or `ensemble` for `model`.

```yaml
demo: false
model: ensemble
train: data/train.csv
test: data/test.csv
```

The CLI accepts up to 8 KiB of YAML and rejects unknown configuration keys.

```bash
bcp train --config data/run.yaml
bcp evaluate
bcp predict --out outputs/submission.csv
bcp validate outputs/submission.csv --test data/test.csv
```

All paths are relative to the working directory. Absolute paths, parent traversal and symbolic links are rejected.

Training writes a standalone summary to `artifacts/report.html` and a JSON report to `artifacts/report.json` with the configuration, scores, global importance, ordered test risks and input/output SHA-256 digests. Evaluation reads that report. Prediction reconstructs the most recent run's submission after verifying the test and output hashes. Train again to use a different test cohort. Preserve any previous results you need before reusing the same paths.

By default, `bcp train` and `bcp benchmark` keep dated copies under `artifacts/runs/<id>/`. The usual CLI paths refer to the latest run. Web Benchmark runs use this archive as well. See [local operation](local.md) for access controls, encryption and removal. Use `bcp compare <id1> <id2>` to compare two saved runs. Commands here assume encryption is off.

### Submission format

The UTF-8 header must be exactly `USUBJID,prediction`. Each test ID must appear once, in any order, with a finite numeric risk score. The validator rejects duplicates, extra or missing IDs, blanks, booleans, NaN and infinities. To check a submission without a training run, use an independent reference file.

```bash
bcp validate submission.csv --test data/test.csv
```

### Permutation check

```bash
bcp sanity --demo
bcp sanity --train data/train.csv --permutations 10 --seed 99
```

The [negative control](../bcp/sanity.py) compares the original Cox score with scores after shuffling `(PROGRESSDAY, PROGRESS)` together within each study type. It rebuilds three folds for every permutation. Each fit learns preprocessing on its training rows. As in the benchmark, all training subjects need follow-up beyond the last predictor day.

The default of ten permutations on the demo produces a combined score of 0.506756, down from 0.725157 with the original labels. Choose 1–100 permutations. A mean C outside 0.45–0.55 for either study or for the combined score triggers a warning and exit code `2`. Review sample size, splits and feature construction if that happens. Small cohorts can trigger a warning by chance. Scores near 0.5 cannot rule out a predictor derived from the original labels before shuffling.

## Extended analysis

Use the independent `benchmark` command for repeated nested validation. The browser’s **Models** tab and `train` use three models and three folds. The separate **Benchmark** tab offers an extended comparison. In [two historical breast cancer cohorts](validation.md), Random Survival Forest scored **0.6729** (95% bootstrap interval 0.6567–0.6887) and XGBoost scored **0.6725**. These figures describe recurrence-free survival from baseline. Metastatic progression and longitudinal response over 99 days remain unvalidated.

```bash
bcp benchmark --train data/train.csv --horizon 365 --jobs 4
bcp benchmark --train data/train.csv --model elastic
bcp benchmark --train data/train.csv --test data/test.csv --export-model xgb --imputation knn --jobs 4
bcp validate artifacts/benchmark.csv --test data/test.csv
```

- Choose `--model rsf`, `--model xgb` or `--model elastic` to run just one candidate. The default `--model all` runs the full comparison. Choose an `--export-model` from the selected candidates.
- The [model grid](../bcp/competitors.py) includes Cox, Weibull AFT, their ensemble, Cox Elastic Net, GBSA, Random Survival Forest and XGBoost with Cox loss. Three additional Cox variants use study type as a covariate, fit separate models, or rank predictions against the training distribution within each study. A monotone transformation within a single study cannot improve its ranking unless ties or ordering across folds change.
- [Validation](../bcp/validation.py) defaults to `--folds 5 --repeats 5 --inner 2 --bootstrap 1000` with seed 99. Each observed study/event combination needs enough rows for the outer and inner splits. Each validation stratum must have comparable pairs. Two settings per candidate are compared inside each outer training set. Use `--jobs 1` on memory-constrained systems.
- [Feature processing](../bcp/features.py) computes visit-to-visit and first-to-later absolute and relative changes, per-day slopes and missingness indicators. Try `TUMOR_SIZE_D30`, `TUMOR_SIZE_D60` and `TUMOR_SIZE_D90`. A zero denominator gives a missing change. Training partitions alone determine scaling and imputation by median or five nearest neighbours. To prevent early outcomes from determining which visits are missing, **every training subject must still be under observation without progression after the last retained predictor day**, even with blank cells. Review test eligibility independently, including cases with unknown dates. Set the horizon after that day, measured from baseline.
- The optional training-only column `ENTRY_YEAR` (four digits, 1800–2200) enables `--cutoff-year 1990` or another chosen year. The calendar evaluation omits the preceding year and censors training follow-up conservatively before the cutoff. Both directions of transfer between studies are always evaluated. Holdouts use prespecified settings.
- Open `artifacts/benchmark.html` offline. The JSON records settings and inner scores by fold, pooled out-of-fold C per repeat, the mean of within-fold C values, confidence intervals, Brier score, cumulative/dynamic AUC, Uno C and supported fold counts. Unsupported values are null. The SVG shows calibration for the base models in the run. A separate manifest records SHA-256 digests. The [public run](validation.md#reproducing-the-benchmark) uses the prefix `public`.
- With both `--test` and `--export-model`, the chosen estimator is tuned again on training data only. `artifacts/benchmark.csv` contains **full test IDs**. Check the latest JSON for `export` and its digest before using an existing CSV. Reusing a prefix replaces reports, and a run without export leaves any previous CSV in place.

## Evaluation

The [metric](../bcp/metrics.py) pools out-of-fold predictions and computes Harrell's concordance separately within each study type. The reference expression for each stratum is `lifelines.utils.concordance_index(PROGRESSDAY, -prediction, PROGRESS)`.

An observed event can be compared with a later observation or with a censored observation at the same time. Two events on the same day are excluded. A higher risk for the earlier event earns 1 point, a tie earns 0.5, and reversed order earns 0. Each stratum's C-index is its total points divided by the number of comparable pairs. A stratum with no comparable pairs prevents scoring. Both strata have equal weight in the final score, `(C1 + C2) / 2`.

### Synthetic benchmark

The demo uses seed 9907, 1,248 training observations, 844 observed events and 312 test predictions. These are local three-fold cross-validation results on synthetic data. No competition score or clinical validation is implied.

| Model | STUDYTYPE 1 | STUDYTYPE 2 | CV score |
|---|---:|---:|---:|
| Cox | 0.737396 | 0.712918 | 0.725157 |
| Weibull AFT | 0.738023 | 0.713216 | 0.725620 |
| Ensemble | 0.737772 | 0.713026 | 0.725399 |

Concordance measures ranking. Check calibration and timing accuracy separately on independent cohorts, ideally separated by study or time. Beyond observed follow-up, the Cox curve stays flat and the Weibull model extrapolates.

### Implementation

- [Data loading](../bcp/data.py) validates the schema with Pydantic. [Analysis](../bcp/analysis.py) distributes events and censored cases across three folds by study type using seed 99. Each fold learns medians and scaling only from its training partition. Empty or constant columns in that partition contribute zero. IDs, study type and outcomes are excluded from the predictor matrix.
- [Models](../bcp/models.py) implement `SurvivalModel` through a registry of factories. Cox uses Breslow ties. Weibull AFT uses the equivalent proportional hazards parameterization. Both use an L2 penalty of 0.05. The ensemble averages log-risk scores for ranking and survival curves for probabilities and medians.
- The [pipeline](../bcp/pipeline.py) accepts interchangeable loading, evaluation and export functions. Signed contributions sum to the individual risk score. Global importance normalizes the training mean absolute contribution of each feature.
- [Submission handling](../bcp/submission.py) and [file storage](../bcp/storage.py) isolate validation and filesystem operations. The [server](../bcp/server.py) serves the [local interface](../bcp/web) and processes uploads in memory. Benchmark reports and exports persist on disk.

## Privacy

Use a non-root account on a trusted single-user machine. The native server binds to loopback, validates Host, Origin and fetch metadata, and requires a custom POST header. CSP limits resources to the local app. Responses use `no-store`. Request logging and telemetry are disabled. Other local processes, browser extensions and privileged users are outside the protection of these controls.

1. **Account and data → Create account** sets a single local username and a password of 12–256 characters. Only the username, salt and scrypt verifier persist in `artifacts/web-account.json` (0600). A new sign-in replaces the previous 30-minute session. The session cookie is HttpOnly and SameSite=Strict. Five failed attempts trigger a temporary limit.
2. **Optional token.** Before starting the server or Compose, set `BCP_SESSION_TOKEN` in the environment with a secret manager, or use Bash below. If an account exists, both credentials and the token are required. Before registration the guest session is limited to built-in synthetic data. A token alone does not enable file uploads. Never put tokens in URLs or tracked files.
3. **Clear data** releases the selected files and results in tabs of this browser on the same origin. Clearing a session leaves saved files on disk. **Delete account** requires the current password and removes the account, its web Benchmark runs and the session. The server token remains in effect if configured. Source files, downloads, CLI reports and backups remain on disk. Keep those protected and remove them separately when appropriate.
4. **Download CSV** creates a competition file with original IDs. Choose `masked.csv` in the adjacent menu for row aliases. Aliases preserve the order of subjects and do not guarantee anonymity. Only the original IDs pass competition validation. The web app processes uploads in memory and retains references to the selected files for recomputation. Browser and OS settings control downloads.

```bash
read -rsp 'Local access token ' BCP_SESSION_TOKEN
export BCP_SESSION_TOKEN
bcp serve
unset BCP_SESSION_TOKEN
```

On Linux, the CLI creates private files with mode 0600 and directories with mode 0700. Protect inputs, reports, risk scores and backups. Keep sensitive material outside Git. Review changes even when pre-commit hooks pass. The CLI uses safe YAML loading and never loads serialized model objects. Checksums detect changes but cannot prove authorship or protect against a compromised host.

### Managing saved results

Set `BCP_ARTIFACT_KEY` through a secure environment binding before running commands that need encrypted storage. Keep the key separate from the files and preserve it for later access. `bcp decrypt <src> --out <destination>` creates a plaintext copy. Protect that copy and browser downloads separately.

Run `bcp wipe` to preview the number of files eligible for deletion. Review the scope before invoking `bcp wipe --confirm`. See [local operation](local.md) for the exact scope, key format and recovery considerations.

## Checks

```bash
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export PRE_COMMIT_HOME="$PWD/.cache/pre-commit"
python -m pytest --cov=bcp --cov-fail-under=85
ruff check .
mypy --strict bcp
bandit -q -r bcp
pre-commit run --all-files
```

The [test suite](../tests/) checks model and metric agreement with `lifelines`, the day-99 cutoff, missing values, model interchangeability, CLI results, the web server, portable reports and file handling. The minimum coverage is 85%. The pre-commit hooks block data files and run `detect-secrets` offline.

For the optional [browser test](../tests/browser/account.cjs), provide Node.js 18+, Playwright and Chromium, then run `CHROMIUM_PATH=/usr/bin/chromium node tests/browser/account.cjs` with the editable package installed.

The [CI workflow](../.github/workflows/checks.yml) runs the Python and pre-commit checks, a CLI demonstration and a separate online audit of public dependencies with `pip-audit --strict --disable-pip --require-hashes -r requirements.lock`. Keep dependency maintenance separate from patient data. To refresh the lock on an approved build machine, use `uv pip compile --python 3.12 --only-binary :all: --generate-hashes requirements.in -o requirements.lock` and check the pins against [pyproject.toml](../pyproject.toml).

## Troubleshooting

| Symptom | Action |
|---|---|
| `bcp` is unavailable | Activate the virtual environment and install the editable package, or use `python -m bcp` from the repository root. |
| The browser shows only demo options | Create a local account or sign in. Supply the session token if requested. |
| The server responds with 403 | Use the server's local port on the same computer, connecting directly to the loopback address. |
| The offline installation cannot find a package | Check the Python version, wheel platform and uv cache. Provision missing packages on a trusted setup machine and keep hash verification enabled. |
| An import fails | Compare both headers to the samples. Check IDs, numeric fields, valid follow-up and comparable pairs within each study type. |
| Prediction fails after replacing a file | Run training again with the intended configuration. Test file hashes must match the saved run. |
| The browser shows synthetic data after CLI training | Browser sessions start independently. Sign in and import de-identified files through the browser form. |
| Submission validation fails | Check header spelling, column order, preserved leading zeros and test subject membership. Specify `--test` for an independent reference. |

For help, reproduce the issue on synthetic inputs. Avoid sending patient data, credentials or private files.
