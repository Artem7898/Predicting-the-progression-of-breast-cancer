# OncoLens · Breast cancer progression research

**English** · [Русский](README.ru.md) · [Quick start in five steps](QUICKSTART.md)

OncoLens estimates the risk and timing of metastatic breast cancer progression from measurements available through day 99 of treatment. Explore a synthetic cohort, compare survival models, inspect the contribution of each predictor and validate a competition CSV. The application runs locally in English and Russian.

> **Research use only. OncoLens is not a medical device. Do not use it to guide treatment.** Clinical accuracy remains unverified. Feature contributions explain model scores and cannot establish why an outcome occurred.

## Interactive demo and video guides

**[Open the interactive demo in English](https://artem7898.github.io/Predicting-the-progression-of-breast-cancer/?lang=en)** · No download, installation or account required.

Explore survival curves, inspect a synthetic patient record, switch between three models and export 312 sample predictions. To use the demo offline, open [OncoLens-demo.html](docs/media/OncoLens-demo.html) on GitHub, click **Download raw file** and open the saved file in your browser.

The videos walk through the [full local app](QUICKSTART.md), from importing CSV files to comparing benchmark runs and validating `submission.csv`. These steps require the local server. Both guides include [synthesized narration](docs/media/VOICES.md), on-screen captions and highlighted controls in Full HD (1920 × 1080).

| Language | Video | Captions |
| --- | --- | --- |
| English | [Download MP4 · 4:37](https://raw.githubusercontent.com/Artem7898/Predicting-the-progression-of-breast-cancer/04766b51a28269d60a28795bf62e95bc3965aa41/docs/media/OncoLens-EN.mp4) | [English SRT](docs/media/OncoLens-EN.srt) |
| Русский | [Скачать MP4 · 4:15](https://raw.githubusercontent.com/Artem7898/Predicting-the-progression-of-breast-cancer/04766b51a28269d60a28795bf62e95bc3965aa41/docs/media/OncoLens-RU.mp4) | [Русские SRT](docs/media/OncoLens-RU.srt) |

## Where to start

| Task | Guide |
| --- | --- |
| Run the synthetic demo on Linux | [Five steps](QUICKSTART.md) |
| Use Docker Compose or WSL2 | [Platform setup](docs/platforms.md) |
| Prepare CSVs, interpret scores or train from the terminal | [User and developer guide](docs/guide.md) |
| Import 19 Novartis CSVs, estimate C₂ and prepare a submission | [Kaggle · Novartis](docs/novartis.md) · [Notebook](notebooks/OncoLens-Novartis-Kaggle.ipynb) |
| Manage access, benchmark jobs, run history and encryption | [Local operation](docs/local.md) |
| Review the historical cohorts, estimates and limitations | [Validation report](docs/validation.md) |
| Prepare a release | [Release guide](docs/release.md) |
| Protect the repository or report a security concern | [Security](SECURITY.md) |

## Data flow

```mermaid
flowchart TD
    A["Synthetic data or local CSVs"] --> B["Check IDs and schema · retain days 0–99"]
    N["Kaggle · Novartis · 19 CSV"] --> M["57 predictors · 5 folds · C₂ only"]
    M --> F
    N --> G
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
