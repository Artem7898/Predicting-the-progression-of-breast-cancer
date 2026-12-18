# Start OncoLens in five steps

[Русский](QUICKSTART.ru.md) · [Project](README.md) · [Docker and WSL2](docs/platforms.md)

This demo uses synthetic data. OncoLens is for research only. It is not a medical device.

### 1. Check the environment

Use a fresh copy of the project on Linux x86-64. Open its root directory as a non-root user. First installation may contact package registries. Keep patient files off this machine during setup.

```bash
umask 077
python3.12 --version
uv --version
```

The tested versions are Python 3.12 and uv 0.13.9.

### 2. Create the environment

```bash
uv venv --python 3.12 .venv
. .venv/bin/activate
```

### 3. Install the locked packages

```bash
uv pip install --only-binary :all: --require-hashes -r requirements.lock
uv pip install --no-deps -e .
uv pip check
```

### 4. Start the local app

```bash
bcp serve
```

Open `http://127.0.0.1:3000` on the same computer. Select **EN**. A fresh install opens the guest demo.

### 5. Verify the demo

Select **Models** and choose the ensemble. Its synthetic **CV Score** should read **0.725399**. Open **Patients** to explore the **312** test predictions. Stop the server with **Ctrl+C**.

For later sessions, activate `.venv` again and run `bcp serve`. Read the [CSV guide](docs/guide.md#csv-format) and [local access instructions](docs/local.md) before importing your own data.
