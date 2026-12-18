# Verifying an OncoLens release

[Русский](release.ru.md) · [Project overview](../README.md)

Use a clean directory on a trusted setup machine without research data. Download and verify the release **before** installing packages, opening the HTML file, or running a container. Verification uses the network to reach GitHub, GHCR and Sigstore. The research application operates offline.

## Release files

| Asset | Contents |
|---|---|
| `OncoLens-source.zip` | Tracked files from the tagged commit, including the Docker build instructions and dependency locks. Choose this ZIP for a complete checkout. GitHub’s automatically generated source links have separate hashes. |
| `bcp-*.whl`, `bcp-*.tar.gz` | Python wheel and source distribution. |
| `OncoLens-demo.html` | Standalone interactive demo using generated data only. |
| `requirements.lock`, `release.spdx.json` | Hash-pinned Python dependencies and their SPDX 2.3 software bill of materials (SBOM), including development dependencies. |
| `image.txt`, `image-linux-{amd64,arm64}.txt` | Immutable GHCR references for the multi-platform index and the two Linux images. |
| `image-linux-{amd64,arm64}.spdx.json` | Separate inventories of the detected packages in each final image, including OS and Python packages. Build-only tools can differ from the runtime inventory. |
| `SHA256SUMS`, `*.sigstore.json` | Checksums covering all payloads, a Sigstore bundle for the checksum manifest, and individual bundles for the ZIP, wheel, source distribution and HTML. |

## Verify before use

These commands require Bash, GitHub CLI, GNU coreutils and [Cosign](https://github.com/sigstore/cosign/releases) 3.1.7. For private repositories, authenticate GitHub CLI and Docker for read access first. Choose the expected release tag independently. The example uses `v0.1.0` as a placeholder and makes no claim that this release exists.

```bash
set -euo pipefail
repo=Artem7898/Predicting-the-progression-of-breast-cancer
tag=v0.1.0
mkdir "verified-$tag"
cd "verified-$tag"
gh release download "$tag" --repo "$repo"

identity="https://github.com/$repo/.github/workflows/release.yml@refs/tags/$tag"
policy=(--certificate-identity "$identity" --certificate-oidc-issuer https://token.actions.githubusercontent.com)
cosign verify-blob "${policy[@]}" --bundle SHA256SUMS.sigstore.json SHA256SUMS
sha256sum --check --strict SHA256SUMS

for file in OncoLens-source.zip OncoLens-demo.html "bcp-${tag#v}-py3-none-any.whl" "bcp-${tag#v}.tar.gz"; do
  cosign verify-blob "${policy[@]}" --bundle "$file.sigstore.json" "$file"
done
```

The policy binds the signature to this repository, workflow path, exact tag and GitHub Actions issuer. If you know the trusted commit SHA, add `--certificate-github-workflow-sha "$commit"` to `policy` before verification. Stop if any command fails or an expected file is absent. Use only the files listed in the verified manifest. A checksum alone cannot authenticate the publisher.

To verify the registry signatures and signed SPDX attestations, continue in the same shell.

```bash
cosign verify "${policy[@]}" "$(< image.txt)" > /dev/null
for arch in amd64 arm64; do
  ref=$(< "image-linux-$arch.txt")
  cosign verify "${policy[@]}" "$ref" > /dev/null
  cosign verify-attestation "${policy[@]}" --type spdxjson "$ref" > /dev/null
done
docker pull "$(< image.txt)"
```

Use the digest from `image.txt` to select the matching platform at pull time. A version tag may later point elsewhere. Authenticity and inventories are separate from vulnerability assessment and clinical validation.

## Build an inventory locally

Run from the repository root with Python 3.12, jq and Syft 1.58.0. Use a fresh destination each time. The second scan assumes an existing local image named `oncolens:local`. It also accepts an explicit Docker archive, for example `docker-archive:/secure/OncoLens-image.tar`.

```bash
umask 077
out=$(mktemp -d)
bash scripts/release-sbom.sh "$out/release.spdx.json"
bash scripts/release-sbom.sh "$out/image.spdx.json" docker:oncolens:local
jq -r '.name, (.packages | length)' "$out/"*.spdx.json
```

The [inventory script](../scripts/release-sbom.sh) scans an isolated copy of the lock file or the specified image. It checks the pinned package names and versions against the release inventory. It never scans the project directory. Local inventories may have different timestamps and identifiers. They carry no release signature.

## Maintainer procedure

1. Review the commit, data exclusions, dependency locks and release workflow. Protect release tags and workflow edits with repository rules. Restrict tag creation and prevent tag deletion or reuse. Confirm that the repository can publish to GHCR and that intended users can read the package. Set `project.version` in `pyproject.toml` to the intended stable version.
2. When publication is authorized, create and push **one new release tag** matching `vMAJOR.MINOR.PATCH` on the reviewed commit. The [release workflow](../.github/workflows/release.yml) requires a matching package version. Branch pushes, pull requests and changes to existing tags do not publish releases.
3. The read-only package job checks hashes, runs pre-commit and tests, and builds the packages and synthetic demo. Buildx pushes Linux amd64 and arm64 images by digest. Syft creates one release inventory and one inventory per platform. Only the isolated signing job requests a GitHub OIDC token. Cosign uses short-lived Sigstore certificates and a public transparency log. There is no long-lived signing key to store. The signing job verifies the results against the workflow identity and commit before applying the GHCR version tag and creating the GitHub release.
4. Check the run and independently verify the published assets. A failed run may leave untagged digests in GHCR or a signed image without a corresponding GitHub release. Review the failed step and registry state before retrying. Keep release data separate from research systems. Sigstore records signing metadata publicly even for private repositories.
