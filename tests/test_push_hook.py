"""Exercise the local pre-push protocol without contacting a remote."""

import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / "scripts" / "pre-push"
ZERO = "0" * 40
OLD = "a" * 40
NEW = "b" * 40
FEATURE = f"refs/heads/private-name {NEW} refs/heads/feature {ZERO}\n"


@pytest.mark.parametrize(
    "update",
    [
        f"refs/heads/private-name {NEW} refs/heads/main {ZERO}",
        f"HEAD {NEW} refs/heads/main {OLD}",
        f"HEAD@{{1 hour ago}} {NEW} refs/heads/main {OLD}",
        f"(delete) {ZERO} refs/heads/main {OLD}",
        f"refs/tags/v1 {NEW} refs/tags/v1 {OLD}",
        f"(delete) {ZERO} refs/tags/v1.0.0 {OLD}",
    ],
)
def test_block_entire_push_without_logging_refs(update: str) -> None:
    """A protected destination invalidates the entire batch."""
    result = subprocess.run(  # noqa: S603
        [HOOK], input=FEATURE + update + "\n", text=True, capture_output=True, check=False
    )
    assert result.returncode == 1
    assert "Push blocked" in result.stderr
    assert not result.stdout
    assert "private-name" not in result.stderr
    assert NEW not in result.stderr


@pytest.mark.parametrize("length", [40, 64])
def test_allow_feature_refs_and_new_tags(length: int) -> None:
    """New version tags are permitted with either Git object format."""
    new, zero = "c" * length, "0" * length
    updates = (
        FEATURE
        + f"refs/heads/main {new} refs/heads/main-fix {zero}\n"
        + f"refs/tags/v1 {new} refs/tags/v1 {zero}\n"
        + f"(delete) {zero} refs/tags/preview {new}\n"
    )
    result = subprocess.run(  # noqa: S603
        [HOOK], input=updates, text=True, capture_output=True, check=True
    )
    assert not result.stdout and not result.stderr
