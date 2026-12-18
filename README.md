# OncoLens · Breast cancer progression research

**English** · [Русский](README.ru.md) · [Quick start in five steps](QUICKSTART.md)

OncoLens estimates the risk and timing of metastatic breast cancer progression from measurements available through day 99 of treatment. Explore a synthetic cohort, compare survival models, inspect the contribution of each predictor and validate a competition CSV. The application runs locally in English and Russian.

> **Research use only. OncoLens is not a medical device. Do not use it to guide treatment.** Clinical accuracy remains unverified. Feature contributions explain model scores and cannot establish why an outcome occurred.

## Where to start

| Task | Guide |
| --- | --- |
| Run the synthetic demo on Linux | [Five steps](QUICKSTART.md) |
| Use Docker Compose or WSL2 | [Platform setup](docs/platforms.md) |
| Prepare CSVs, interpret scores or train from the terminal | [User and developer guide](docs/guide.md) |
| Manage access, benchmark jobs, run history and encryption | [Local operation](docs/local.md) |
| Review the historical cohorts, estimates and limitations | [Validation report](docs/validation.md) |
| Prepare a release | [Release guide](docs/release.md) |
| Protect the repository or report a security concern | [Security](SECURITY.md) |

## Data flow

```mermaid
flowchart TD
    A["Synthetic data or local CSVs"] --> B["Check IDs and schema · retain days 0–99"]
    B --> C["Training rows with time and event status"]
    C --> D["Fit preprocessing and models inside each fold"]
    D --> E["Held-out C by study type · equal-weight score"]
    D --> F["Refit the selected model on all training rows"]
    B --> G["Test predictors only"]
    B --> H["Optional test follow-up → aggregate warning"]
    F --> I["Predict test risks"]
    G --> I
    I --> J["Check IDs and finite scores → submission.csv"]
```

**Before importing data**, create a local account and review [the CSV requirements](docs/guide.md#csv-format). Guests can explore the built-in demo. Keep private data and exported identifiers outside Git. The repository contains no competition files.

The [historical benchmark](docs/validation.md) covers 3,668 patients and measures recurrence-free survival from baseline. Predicting metastatic progression from 99 days of longitudinal data still requires independent validation.
