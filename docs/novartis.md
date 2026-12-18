# Kaggle · Novartis in OncoLens

[Русский](novartis.ru.md) · [Setup](../QUICKSTART.md) · [Kaggle notebook](../notebooks/OncoLens-Novartis-Kaggle.ipynb) · [Data dictionary](https://www.kaggle.com/competitions/novartis-breastcancer/data)

**Research use only.** Clinical accuracy is unverified. Do not use the forecasts to guide treatment. The repository contains no competition records.

## Import a folder

1. Review the [Kaggle rules](https://www.kaggle.com/competitions/novartis-breastcancer/rules) and extract the competition files you have permission to use. Locate the directory containing all three top-level CSVs and both subdirectories.
2. Start the local server with `bcp serve`, open `http://127.0.0.1:3000` and sign into a local account. Guest access and the hosted demo use synthetic data only.
3. Choose **Import data → Kaggle · Novartis → Choose folder → Run analysis**. Use the CLI if your browser lacks directory selection.
4. Under **Models**, compare Cox PH, Weibull AFT and their equal-weight ensemble. Select a model and download the HTML summary. Expand “Columns and differences between studies” to inspect the current test set.
5. Use **Download CSV** to save the full `submission.csv` and **Validate CSV** to check it against the test set. Rows follow `sample_submission.csv` order. Different patients may have the same four-character ID suffix. The optional `masked.csv` uses row aliases and is for local analysis only.

**Two CSVs** remains the default. Choose **Reset to demo** to reload the original synthetic cohort. Standard analysis keeps its three folds. The separate **Benchmark** workflow requires labelled subjects from both study types.

| Directory | CSVs |
|---|---|
| Root | `train.csv` (295 columns), `test.csv` (293), `sample_submission.csv` (2) |
| `train/` and `test/` | Eight files in each directory — `VS.csv`, `ECOG.csv`, `ECG.csv`, `QS1.csv`, `QS2.csv`, `PriorMED.csv`, `PriorRAD.csv`, `PriorSUR.csv` |

The local application accepts UTF-8, up to 5 MiB per file and 32 MiB total, with up to 10,000 patients per main table and 100,000 rows per auxiliary table. All 19 files must have the expected headers. Auxiliary files may be header-only. Individual subjects may have no observations in a table. Do not fabricate missing measurements or subjects.

## Command line

Run from the project root with the environment activated. Use a relative directory path without symbolic links.

```bash
umask 077
bcp novartis --data data/novartis --model ensemble
```

The first output line identifies a new `artifacts/runs/<ID>` directory. It contains `submission.csv` with the original IDs, aggregate `report.json` and `report.html`, and `status.json` with settings and checksums. Use `cox` or `aft` to change the exported model. The most recent standard `bcp train` run remains available to `bcp predict`.

Replace `ID` with the run identifier.

```bash
bcp validate artifacts/runs/ID/submission.csv --test data/novartis/test.csv
```

When `BCP_ARTIFACT_KEY` is set, files receive the `.enc` suffix and commands read them using their logical names. [Encryption and cleanup](local.md) cover the run directory. Browser inputs are processed in local server memory. Secure and remove browser downloads separately.

## Interpreting results

- The published training cohort has 1,146 registry subjects (`STUDYTYPE=2`, `PROGRESSDAY > 99`). Each `USUBJID` is a 16-character lowercase hexadecimal string. Duplicate main-table IDs, overlapping splits and auxiliary IDs outside the corresponding cohort are rejected.
- The 57 predictors comprise 27 baseline and summary features, 6 vital-sign, 4 ECOG, 4 ECG, 10 questionnaire and 6 prior-treatment features. All columns are validated. Ethnicity, IDs, study type and outcomes are excluded from predictors. Detailed coded families, `THERAPY5`, `QRSINTERV` and `PRINTERV` are omitted due to differences in availability between studies.
- Measurements on days 0–99 are aggregated by subject and day using medians. Negative dates are allowed for prior treatment. Treatment response requires a known end date within the window. Imputation uses training-fold medians. Constant or entirely missing training features contribute zero.
- Survival time starts at day 99. Day 365 in the report corresponds to the following 266 days, conditional on remaining progression-free and under observation through day 99. Risk scores rank subjects. Model contributions cannot establish causes.
- Five folds with seed 99 give each patient one held-out prediction. At least five events and, if present, five censored observations are required. C₂ is Harrell’s concordance of pooled out-of-fold predictions. The 95% interval uses 300 patient bootstrap samples with predictions held fixed.
- **C₁ and the combined Score are unavailable locally.** No trial outcomes are labelled, so transfer performance remains unknown. Kaggle scores the hidden test using `Score = (C₁ + C₂) / 2`.

## Submit on Kaggle

Use **Download raw file** on the [notebook](../notebooks/OncoLens-Novartis-Kaggle.ipynb). Import it in [Kaggle Code](https://www.kaggle.com/competitions/novartis-breastcancer/code) and attach the competition through **Add Input**. Select CPU, disable internet access and choose **Save Version → Save & Run All**. Confirm that `/kaggle/working/submission.csv` was created with the header `USUBJID,prediction`. After a successful run, use **Submit to Competition** on the saved notebook version.

The six public test rows exercise the schema. Kaggle replaces `test.csv`, the files under `test/` and the template with a hidden cohort of about 920 on rerun. All inputs are read afresh for every run. OncoLens does not transmit records to Kaggle.
