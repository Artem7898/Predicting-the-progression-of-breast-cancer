# Local access, jobs and results

[Русский](local.ru.md) · [Five steps](../QUICKSTART.md) · [CSV and models](guide.md) · [Docker and WSL2](platforms.md)

Use OncoLens on a trusted, single-user computer. This research software cannot establish the cause of progression, validate a therapy or prescribe treatment.

## Account and test eligibility

Guests can work with the built-in synthetic pair and check a submission against the demo test IDs. Custom uploads require a signed-in account. The server verifies demo bytes independently of the browser. In **Account and data**, choose **Create account** before importing files. The first person with local access can register. Set an optional server token first if other people have access to the machine.

One account belongs to the working directory or Compose results volume. The file `artifacts/web-account.json` contains the username, salt and scrypt verifier. Signing in replaces the previous 30-minute session. If `BCP_SESSION_TOKEN` is set, enter the server token as well. A token alone gives access to the guest demo. A browser account does not restrict direct OS or CLI access. Keep the server on loopback.

A test CSV may include `PROGRESSDAY` and optionally `PROGRESS`. The app counts events, censorings and unknown outcomes **strictly before day 99** and flags missing follow-up dates. Day 99 itself does not trigger the early warning. Rows stay in the submission to preserve the complete test ID set. No test outcomes or their missingness enter preprocessing, tuning, training or prediction. Without follow-up the app cannot check eligibility. Verify whether each participant was still event-free and observable at the intended prediction time.

## Benchmark in the browser

1. Choose **Benchmark** and use the current pair, or select a separate pair while signed in. The regular analysis stays available during the run.
2. Select RSF, XGBoost, Cox Elastic Net or all ten variants. Set the number of folds, repeats, prediction horizon and imputation method. The browser starts at 3 folds × 1 repeat. Choose 5 × 5 for the full comparison. CLI defaults remain 5 × 5. The all-model setting exports RSF predictions by a fixed rule.
3. Start the run. One worker processes up to four jobs including the active one. Training and test uploads remain in memory. Each completed outer fold saves aggregate scores, tuning and time metrics. Cancelling a waiting job releases its inputs immediately. Work in progress can finish its current fold or reporting stage first.
4. Choose **View report** to inspect intervals, time metrics and calibration for each model. Download the standalone bilingual HTML, JSON or CSV as needed. By default, row aliases replace original IDs on disk. Enable the full-ID option **before launching** to save a competition export. A masked run cannot reconstruct full IDs. Downloaded files are plaintext, including when storage encryption is enabled.
5. Compare two runs to review parameters, input and output SHA-256 digests, study-specific scores and features added or removed. Compare like cohorts and endpoints. During fitting the displayed mean uses completed folds only. Final scores pool held-out estimates within each repeat. Partial scores do not establish model superiority.

Closing the tab leaves work running on the local server. A server restart keeps saved reports and checkpoints. Jobs interrupted by a restart appear cancelled. Reattach the inputs to run them again. No raw input files or executable model objects are saved for resumption. Demo jobs started as a guest are shared with guests of this server. Account runs are isolated from guest and CLI histories.

## CLI output locations

```bash
bcp sanity --demo
bcp train --config config.yaml
bcp benchmark --train data/train.csv --model xgb --test data/test.csv --export-model xgb
bcp validate artifacts/benchmark.csv --test data/test.csv
```

Every training or benchmark command prints its archive path under `artifacts/runs/`. A UTC timestamp and random suffix distinguish runs started close together. To compare two saved runs, pass the two directory names to `bcp compare RUN_ID_A RUN_ID_B`. Comparisons include feature names, so use a private terminal. The baseline pipeline uses three-fold validation. The [sanity check](guide.md) returns exit code 2 when an average permuted C-index deviates by more than 0.05 from 0.5. Review the sample size and possible leakage.

| File in each archive | Purpose |
|---|---|
| `status.json` | Configuration, progress, available scores, feature names and SHA-256 hashes |
| `checkpoint.json`, `checkpoint-even.json` | Alternating aggregate snapshots. Use the newest complete fold listed in status. |
| `report.json`, `report.html` | Main analysis replay data and a human-readable report with day-365 calibration, feature importance and limitations |
| `benchmark.json`, `benchmark.html`, `benchmark.svg`, `benchmark-manifest.json` | Model comparison, calibration, parameters and integrity metadata |
| `benchmark.csv` | Optional test predictions. CLI exports use original IDs. |

Legacy CLI paths such as `artifacts/report.json`, `artifacts/report.html`, `artifacts/benchmark.*` and `artifacts/public.*` still point to the latest corresponding output copies. The CLI `predict` command writes the destination requested with `--out`. A run without export leaves previous CSVs in place. Use each archive and its manifest for reproducible comparisons. The web [Models](guide.md) view also offers the main HTML report without storing a server copy.

## Encryption and cleanup

Supply `BCP_ARTIFACT_KEY` from a secret manager before starting the application. Use a random 32-byte key encoded as Base64. Keep a protected backup outside the project. Losing the key prevents recovery. Passwords and the optional access token serve different purposes and cannot restore reports.

In Bash, the following prompts accept an existing key without placing it in shell history. Use the same environment for the server and CLI.

```bash
read -rs -p 'Base64 artifact key ' BCP_ARTIFACT_KEY
export BCP_ARTIFACT_KEY
bcp serve
```

AES-256-GCM protects new managed report, checkpoint, index and export contents on disk. Each write uses a fresh nonce, and the original relative path is authenticated. Keep the directory structure and `.enc` suffix intact. Filenames, file lengths, timestamps and opaque ownership tags remain visible. Existing plaintext, inputs, the password verifier and browser downloads are outside this encryption boundary. Enabling encryption does not migrate old files. When both forms exist, the encrypted copy takes precedence.

Use logical paths with normal CLI commands. To deliberately export a plaintext copy, select a new destination with the same file type. For a key change, first recover files using the old key and keep the old key until verification.

```bash
bcp decrypt artifacts/report.html.enc --out outputs/review.html
unset BCP_ARTIFACT_KEY
```

- **Clear data** releases the browser workspace across tabs of the same origin. History and background jobs remain. **Delete account** requires the current password, cancels the account's web jobs, removes their registered results and deletes the verifier. The optional server token remains in effect. Guest demo history, independent CLI files and downloads are separate.
- Stop writers and make any necessary backups. Run `bcp wipe` to preview the count and `bcp wipe --confirm` to remove unchanged registered outputs under `artifacts/`, `outputs/` and the default `submission.csv`, including encrypted versions. With Docker use `docker compose run --rm oncolens wipe` and append `--confirm` only after review.
- Cleanup checks private `.bcp-*` stamps against paths, file identity and content. It skips unrelated, modified, unmarked and earlier-version files, symlinks, inputs, the account record and arbitrary custom paths. Keep the stamps intact. Verify remaining files separately. Unlinking cannot guarantee physical erasure from SSDs, snapshots or backups.
