#!/usr/bin/env bash
# Run as the unprivileged CI user inside the imported Ubuntu distribution.
set -euo pipefail
umask 077
trap 'echo "::error::WSL2 verification failed at scripts/check-wsl.sh line $LINENO (exit $?)." >&2' ERR
uname -r
uname -r | grep -qi 'microsoft.*WSL2'
test "$(id -u)" -ne 0
test "$(id -un)" = oncolens
source /etc/os-release
test "$ID" = ubuntu
test "$VERSION_ID" = 24.04
# Extract into the Linux filesystem so POSIX permissions are meaningful.
mkdir "$HOME/oncolens"
tar -xf wsl-source.tar -C "$HOME/oncolens"
cd "$HOME/oncolens"
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --only-binary=:all: --require-hashes -r requirements.lock
python -m pip check
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python -m pytest --cov=bcp --cov-fail-under=85
python -m bcp train --config config.yaml
python -m bcp evaluate
python -m bcp predict --out submission.csv
python -m bcp validate submission.csv
python -m bcp serve --port 3000 &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
for client in curl curl.exe; do
  "$client" --noproxy 127.0.0.1 --retry 25 --retry-connrefused --retry-delay 1 \
    --max-time 10 -fsS http://127.0.0.1:3000/ | grep -F '<title>OncoLens</title>' >/dev/null
  "$client" --noproxy 127.0.0.1 --max-time 10 -fsS http://127.0.0.1:3000/test.csv \
    | awk 'NR == 1 && /^USUBJID,STUDYTYPE,/ {ok=1} END {exit !(ok && NR == 313)}'
  echo "Passed $client loopback check with 312 synthetic records."
done
