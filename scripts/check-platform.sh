#!/usr/bin/env bash
# Exercise a private, disposable Compose project using only the built-in demo.
set -euo pipefail
umask 077
if [[ $# -gt 1 || ( $# == 1 && $1 != --wsl2 ) ]]; then
    echo "Usage: bash scripts/check-platform.sh [--wsl2]" >&2
    exit 2
fi
if [[ ${1:-} == --wsl2 ]]; then
    if ! uname -r | grep -qi 'microsoft.*WSL2' || ! command -v curl.exe >/dev/null; then
        echo "Run this check inside WSL2 with Windows curl.exe available." >&2
        exit 2
    fi
fi
cd "$(dirname "$0")/.."
docker image inspect oncolens:local --format 'Image {{.Os}}/{{.Architecture}}'
unset BCP_ARTIFACT_KEY BCP_SESSION_TOKEN COMPOSE_FILE COMPOSE_ENV_FILES
tmp=$(mktemp -d "${TMPDIR:-/tmp}/oncolens-test-XXXXXXXX")
project=$(basename "$tmp" | tr '[:upper:]' '[:lower:]')
mkdir "$tmp/data"
cp compose.yaml "$tmp/compose.yaml"
test_compose() {
    docker compose -p "$project" --env-file /dev/null -f "$tmp/compose.yaml" "$@"
}
cleanup_oncolens_test() {
    test_compose down --volumes --timeout 3
    rm -f "$tmp/compose.yaml"
    rmdir "$tmp/data" "$tmp"
}
trap cleanup_oncolens_test EXIT
test_compose up --detach --no-build --pull never
[[ $(test_compose port oncolens 3000) == 127.0.0.1:3000 ]]
container=$(test_compose ps -q oncolens)
network=$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$container")
[[ $(docker network inspect -f '{{.Driver}}' "$network") == bridge ]]
[[ $(docker inspect -f '{{.HostConfig.ReadonlyRootfs}} {{.Config.User}}' "$container") == 'true 10001:10001' ]]
[[ $(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/app/data"}}{{.RW}}{{end}}{{end}}' "$container") == false ]]
url=http://127.0.0.1:3000
check_oncolens_http() {
    local client=$1
    for _ in {1..60}; do
        if "$client" --noproxy 127.0.0.1 --max-time 5 -fs "$url/" | grep -F '<title>OncoLens</title>' >/dev/null; then
            "$client" --noproxy 127.0.0.1 --max-time 10 -fsS "$url/api/session" | grep -F '"authenticated": true' >/dev/null
            "$client" --noproxy 127.0.0.1 --max-time 15 -fsS "$url/test.csv" | awk 'NR==1 && /^USUBJID,STUDYTYPE,/ {ok=1} END {exit !(ok && NR==313)}'
            echo "Passed ($client) · loopback UI, guest session and 312 synthetic records"
            return 0
        fi
        sleep 1
    done
    echo "No response on the loopback port ($client)" >&2
    return 1
}
check_oncolens_http curl
if [[ ${1:-} == --wsl2 ]]; then
    check_oncolens_http curl.exe
fi
