# OncoLens · Breast cancer progression research

**English** · [Русская документация](README.ru.md)

OncoLens uses measurements from the first 99 days of treatment to estimate the risk and timing of metastatic breast cancer progression. You can compare survival models, inspect individual predictions, and export risk rankings for a test cohort. The browser interface supports English and Russian. The application runs locally and starts with synthetic data.

> **Research use only. This software is not a medical device. Do not use it to guide treatment.** Clinical accuracy, calibration, and generalizability have not been established. Feature contributions explain the model's prediction and cannot establish the cause of an outcome.

[Installation](#installation) · [Browser guide](#browser-guide) · [CSV format](#csv-format) · [Command line](#command-line) · [Evaluation](#evaluation) · [Privacy](#privacy) · [Troubleshooting](#troubleshooting)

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

1. **Import data** opens a form for two de-identified CSV files. Expand **CSV format and samples** to download examples. Choose both files and select **Run analysis**. Reload the page to discard the imported session and restore the demo.
2. **Overview** shows the combined cohort size, the observed event fraction in training, the pooled Kaplan–Meier median, and the selected model's cross-validated C-index. The event fraction makes no adjustment for censoring. Change the time range or select a legend entry to inspect either training curve.
3. **Risk distribution** groups test predictions by estimated probability of progression by day 365. The display thresholds are below 33%, 33% to below 66%, and 66% or higher. They have no clinical validation. Select a group to see its members.
4. **Patients** supports filtering, sorting and searching by row number or the visible part of a masked ID. Open a row to see signed feature contributions. A higher risk score means earlier predicted progression. The estimated median is the first time the model's progression probability reaches 50%. “Not reached” means the estimate lies beyond observed follow-up.
5. **Models** compares Cox regression, Weibull AFT and their ensemble. Choosing a model updates the predictions, contributions and export. The checksums section lists SHA-256 digests for both inputs and the output.
6. **Download CSV** exports the entire test cohort, regardless of filters. **Validate CSV** checks a submission against the current test set or another reference file. The application does not send the submission to a competition service.

## CSV format

The repository includes a synthetic generator. Competition files are not bundled. Check any incoming dataset against the application schema before import.

Use two comma-separated UTF-8 files with a header, decimal points and one row per subject. Each file may contain up to 5 MiB, 10,000 data rows and 64 predictor columns.

| Column | Files | Requirements |
|---|---|---|
| `USUBJID` | Both | Unique string matching `[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}`. Leading zeros are preserved. Training and test IDs must be disjoint. |
| `STUDYTYPE` | Both | The UI labels 1 as clinical trials and 2 as observational studies. Each training stratum needs at least three observations and one comparable pair. |
| `PROGRESSDAY` | Training only | Positive day of progression or last observation, measured from treatment start. |
| `PROGRESS` | Training only | 1 for progression, 0 for right censoring. |
| Numeric predictors | Both | At least one matching predictor after filtering. Blank cells are allowed, but no training predictor may be entirely blank. |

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

Browser and CLI sessions are independent. The default [config.yaml](config.yaml) uses synthetic data and the ensemble.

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

Training writes `artifacts/report.json` with the configuration, scores, global importance, ordered test risks and input/output SHA-256 digests. Evaluation reads that report. Prediction reconstructs the most recent run's submission after verifying the test and output hashes. Train again to use a different test cohort. Preserve any previous results you need before reusing the same paths.

### Submission format

The UTF-8 header must be exactly `USUBJID,prediction`. Each test ID must appear once, in any order, with a finite numeric risk score. The validator rejects duplicates, extra or missing IDs, blanks, booleans, NaN and infinities. To check a submission without a training run, use an independent reference file.

```bash
bcp validate submission.csv --test data/test.csv
```

## Evaluation

The [metric](bcp/metrics.py) pools out-of-fold predictions and computes Harrell's concordance separately within each study type. The reference expression for each stratum is `lifelines.utils.concordance_index(PROGRESSDAY, -prediction, PROGRESS)`.

An observed event can be compared with a later observation or with a censored observation at the same time. Two events on the same day are excluded. A higher risk for the earlier event earns 1 point, a tie earns 0.5, and reversed order earns 0. Each stratum's C-index is its total points divided by the number of comparable pairs. A stratum with no comparable pairs prevents scoring. Both strata have equal weight in the final score, `(C1 + C2) / 2`.

### Synthetic benchmark

The demo uses seed 9907, 1,248 training observations, 844 observed events and 312 test predictions. These are local three-fold cross-validation results on synthetic data. There are no competition or clinical validation results.

| Model | STUDYTYPE 1 | STUDYTYPE 2 | CV score |
|---|---:|---:|---:|
| Cox | 0.737396 | 0.712918 | 0.725157 |
| Weibull AFT | 0.738023 | 0.713216 | 0.725620 |
| Ensemble | 0.737772 | 0.713026 | 0.725399 |

Concordance measures ranking. Check calibration and timing accuracy separately on independent cohorts, ideally separated by study or time. Beyond observed follow-up, the Cox curve stays flat and the Weibull model extrapolates.

### Implementation

- [Data loading](bcp/data.py) validates the schema with Pydantic. [Analysis](bcp/analysis.py) distributes events and censored cases across three folds by study type using seed 99. Each fold learns medians and scaling only from its training partition. Empty or constant columns in that partition contribute zero. IDs, study type and outcomes are excluded from the predictor matrix.
- [Models](bcp/models.py) implement `SurvivalModel` through a registry of factories. Cox uses Breslow ties. Weibull AFT uses the equivalent proportional hazards parameterization. Both use an L2 penalty of 0.05. The ensemble averages log-risk scores for ranking and survival curves for probabilities and medians.
- The [pipeline](bcp/pipeline.py) accepts interchangeable loading, evaluation and export functions. Signed contributions sum to the individual risk score. Global importance normalizes the training mean absolute contribution of each feature.
- [Submission handling](bcp/submission.py) and [file storage](bcp/storage.py) isolate validation and filesystem operations. The [server](bcp/server.py) serves the [local interface](bcp/web) and processes uploads in memory.

## Privacy

Run the application as a non-root user on a trusted single-user machine. Keep the server private. It binds to loopback, checks the host and request origin, and requires a custom header for POST requests. It has no user authentication. The application uses local assets, disables request logging, and has no external telemetry.

**Downloaded CSVs contain full identifiers.** The UI masks IDs, but the browser holds files and predictions in memory. Protect the download directory, disable synchronization, and restrict browser extensions. The operating system and browser determine download permissions.

On Linux, the CLI creates private files with mode 0600 and directories with mode 0700. Protect inputs, reports, risk scores and backups. Keep sensitive material outside Git. Review changes even when pre-commit hooks pass. The CLI uses safe YAML loading and never loads serialized model objects. Checksums detect changes but cannot prove authorship or protect against a compromised host.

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

The [CI workflow](.github/workflows/checks.yml) runs these checks, a CLI demonstration and a separate online audit of public dependencies with `pip-audit --strict --disable-pip --require-hashes -r requirements.lock`. Keep dependency maintenance separate from patient data. To refresh the lock on an approved build machine, use `uv pip compile --python 3.12 --only-binary :all: --generate-hashes requirements.in -o requirements.lock` and check the pins against [pyproject.toml](pyproject.toml).

## Troubleshooting

| Symptom | Action |
|---|---|
| `bcp` is unavailable | Activate the virtual environment and install the editable package, or use `python -m bcp` from the repository root. |
| An import fails | Compare both headers to the samples. Check IDs, numeric fields, valid follow-up and comparable pairs within each study type. |
| Prediction fails after replacing a file | Run training again with the intended configuration. Test file hashes must match the saved run. |
| The browser shows synthetic data after CLI training | The web session starts independently. Import de-identified files through the browser form. |
