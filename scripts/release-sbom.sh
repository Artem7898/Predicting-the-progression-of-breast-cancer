#!/usr/bin/env bash
# Run at the repository root with Syft and jq. Never scan the working directory.
set -euo pipefail
umask 077
if [[ $# -lt 1 || $# -gt 2 ]]; then
  echo "Usage: bash scripts/release-sbom.sh OUTPUT.spdx.json [IMAGE_SOURCE]" >&2
  exit 2
fi
output=$1
[[ $output == *.spdx.json && ! -e $output && ! -L $output ]] || {
  echo "Choose a new path ending in .spdx.json" >&2
  exit 2
}
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
export SYFT_CHECK_FOR_APP_UPDATE=false SYFT_FILE_METADATA_SELECTION=none
if [[ $# == 1 ]]; then
  # Syft recognizes the pip requirements filename. Preserve the exact locked bytes.
  mkdir "$work/deps"
  cp requirements.lock "$work/deps/requirements.txt"
  version=$(python3 -I -c 'import tomllib; print(tomllib.load(open("pyproject.toml","rb"))["project"]["version"])')
  syft scan "dir:$work/deps" --source-name OncoLens --source-version "$version" \
    -o "spdx-json=$work/bom"
  # Fail closed if a cataloger silently skips a pinned requirement.
  sed -nE 's/^([[:alnum:]_.-]+==[^[:space:]]+).*/\1/p' requirements.lock \
    | tr '[:upper:]_' '[:lower:]-' | LC_ALL=C sort > "$work/pins"
  jq -r '.packages[] | select(.name != "OncoLens") | .name + "==" + .versionInfo' "$work/bom" \
    | tr '[:upper:]_' '[:lower:]-' | LC_ALL=C sort > "$work/found"
  test -s "$work/pins"
  diff -u "$work/pins" "$work/found"
else
  case "$2" in
    docker:*|docker-archive:*|oci-archive:*|registry:*@sha256:*) ;;
    *) echo "Specify an explicit container source or registry digest" >&2; exit 2 ;;
  esac
  syft scan "$2" -o "spdx-json=$work/bom"
  jq -e 'any(.packages[]; .name == "numpy") and any(.packages[]; .name == "base-files")' \
    "$work/bom" > /dev/null
fi
jq -e '.spdxVersion == "SPDX-2.3" and (.packages | length > 1)' "$work/bom" > /dev/null
cp "$work/bom" "$output"
