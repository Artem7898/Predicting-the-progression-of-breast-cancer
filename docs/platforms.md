# OncoLens in Docker on Linux, Apple Silicon and Windows

[Русский](platforms.ru.md) · [Project](../README.md) · [Local operation](local.md)

Use Docker Engine 28 or later with BuildKit and Compose v2, or a current Docker Desktop configured for Linux containers. Use a trusted local Docker daemon. Docker Desktop on Apple Silicon builds Linux ARM64 by default. Windows users can run the same commands in an integrated WSL2 distribution.

## Build, verify and launch

Work in a fresh checkout with no patient files. Provision the base images and packages while online. Run the following in Bash from the project root.

```bash
umask 077
docker version --format '{{.Server.Version}} {{.Server.Os}}/{{.Server.Arch}}'
docker compose version
docker build -t oncolens:local .
bash scripts/check-platform.sh
```

The [check](../scripts/check-platform.sh) requires a free TCP port 3000 and curl. It starts a temporary Compose project with empty data, an isolated results volume and guest access. It verifies bridge networking, the loopback mapping, UID/GID, read-only mounts, the UI, the session response and all 312 synthetic test rows. It removes its own test stack and volume on exit. Its HTTP requests stay on the local machine.

For regular use, configure any [access token or artifact key](local.md) first, then start the service with the existing image.

```bash
mkdir -p data
docker compose up --no-build --pull never -d
docker compose port oncolens 3000
```

Expect `127.0.0.1:3000`. Open **http://127.0.0.1:3000** locally and select **EN**. Try the demo first. To stop, use `docker compose down`. The project’s named `results` volume persists across restarts. Keep the same project name and encryption key to access previous runs.

## Architecture and package integrity

BuildKit selects the target architecture from the pinned Python 3.12 image indexes. To request a native Apple Silicon build explicitly, run the following on an ARM64 builder.

```bash
docker buildx build --platform linux/arm64 --load -t oncolens:local .
docker image inspect oncolens:local --format '{{.Os}}/{{.Architecture}}'
bash scripts/check-platform.sh
```

Expect `linux/arm64`. For x86-64 use `linux/amd64`. To keep both tags, choose a distinct tag per architecture and tag the native one as `oncolens:local` before using Compose. Cross-building requires a builder with the requested architecture or emulation support. Check `docker buildx inspect` before starting a cross-build.

The Linux AMD64 image installs hashed wheels from [requirements.lock](../requirements.lock). Linux ARM64 lacks CPython 3.12 wheels for the pinned ECOS and scikit-survival releases. The ARM64 stage builds those extensions from the locked sources with [pinned build dependencies](../docker/arm64-build.lock), then copies the extensions into a slim runtime. The remaining packages use hashed wheels. Both paths run `pip check`. Allow extra time and memory for ARM64 compilation, especially under emulation.

If the approved package proxy requires a private certificate bundle, replace the first build command with the command below. BuildKit mounts the CA for installation only.

```bash
docker build --secret id=proxy_ca,src=/path/to/approved-ca-bundle.pem -t oncolens:local .
```

## Windows through WSL2

1. In PowerShell, run `wsl.exe --list --verbose`. Verify your Ubuntu distribution shows version **2**. In Docker Desktop enable **Use the WSL 2 based engine** and the distribution under **Resources → WSL Integration**.
2. Open Ubuntu, use a checkout under your Linux home directory to preserve POSIX permissions, and confirm `docker compose version`, `curl --version` and `curl.exe --version` all work. Use LF line endings for shell scripts.
3. Build the image inside Ubuntu, then run `bash scripts/check-platform.sh --wsl2`. This mode requires a WSL2 kernel and tests both Linux curl and Windows curl.exe against the same loopback service. Look for two **Passed** messages.
4. Start the regular service in Ubuntu and open the loopback URL in a Windows browser. If only Linux can reach it, check Docker Desktop integration, Windows localhost forwarding and port conflicts. Keep the loopback binding.

The [Windows workflow](../.github/workflows/wsl.yml) separately checks Python, the CLI and loopback requests inside WSL2 and from Windows. Docker Desktop integration requires the additional check above.

### If WSL2 setup stalls in CI

A Windows Server 2025 [runner VM can freeze during WSL2 startup](https://github.com/actions/runner-images/issues/14938#issuecomment-7313690393). The last log line alone cannot identify the cause. CI verifies the Ubuntu 24.04 image against the SHA-256 from a [pinned Microsoft distribution catalog](https://github.com/microsoft/WSL/blob/5901a8a6d052a28795484495a1803fa6d62ee646/distributions/DistributionInfo.json), then imports it as an isolated `OncoLensCI` distribution using `wsl.exe --import … --version 2`. You can leave the default distribution on your computer unchanged.

Each Windows VM has a 12-minute job timeout. If provisioning fails or the runner stops reporting, `retry` makes one attempt on a fresh VM. To exercise that path, select **Actions → Windows WSL2 → Run workflow → Skip the first VM**. A skipped retry is expected when the first run passes. For a test failure, inspect **Test a non-root Linux install, CLI and Windows loopback access**. The final `ubuntu-on-windows` check requires this step to pass. Reported test failures do not trigger a retry.

## Isolation and storage

- [Compose](../compose.yaml) publishes only `127.0.0.1:3000:3000` on the project bridge. It sets `BCP_CONTAINER_NETWORK=1` so the web server can accept traffic on the container interface. Leave that setting unset for native `bcp serve`. Do not enable host networking or attach untrusted containers to the bridge.
- The bridge permits outbound traffic. OncoLens performs local analysis without external services. For enforced offline operation, disconnect the machine after provisioning or use approved host egress controls. An internal-only Docker network can disable published ports.
- The process runs as `10001:10001` with a read-only root filesystem, a temporary `/tmp`, all Linux capabilities dropped and privilege escalation disabled. The `data/` bind mount is read-only. If using CLI files, grant the mapped identity only the necessary read and traversal permissions. Browser uploads do not require a populated data mount.
- The named volume at `/app/artifacts` holds the account verifier and saved outputs. Compose forwards `BCP_SESSION_TOKEN` and `BCP_ARTIFACT_KEY` if configured. Administrators with Docker access can inspect container settings. Keep secrets outside the repository and image, and avoid printing resolved Compose configurations.

## Verification scope

| Environment | Evidence |
|---|---|
| Native Linux AMD64 and ARM64 | [GitHub Actions run 50310790514](https://github.com/Artem7898/Predicting-the-progression-of-breast-cancer/actions/runs/50310790514) passed both native builds, offline model imports and the Compose loopback test. |
| Local Linux AMD64 | Rootless Docker 29.9.2 and Compose 2.40.3 passed the loopback, UI and API checks. The synthetic analysis used 1,248 training rows and produced 312 validated predictions. |
| Linux ARM64 under QEMU | The offline core ran with Python 3.12 in an ARM64 container, 90 hash-checked binary packages and a read-only application mount. Cox, Weibull AFT and the ensemble ran on the same demo. All 312 predictions passed validation, with an ensemble score of 0.725399. This check covers the core separately from the complete image. |
| Windows Server 2025 and WSL2 | [GitHub Actions](https://github.com/Artem7898/Predicting-the-progression-of-breast-cancer/actions/runs/50310790516) passed on Ubuntu 24.04. Verified non-root execution, tests, training and validation commands, and loopback access using Windows curl.exe. |
| Apple Silicon and Windows | The development host has neither Apple hardware nor Windows. Native Apple Silicon and Windows Docker Desktop integration require checks on those systems. |

The [container workflow](../.github/workflows/containers.yml) builds the complete images on native AMD64 and ARM64 Linux runners, checks model imports without networking and runs the Compose test. Check its result for the specific revision you plan to use.
