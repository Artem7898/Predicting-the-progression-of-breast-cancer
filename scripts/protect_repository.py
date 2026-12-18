"""Check, export or apply the OncoLens owner's GitHub safeguards with GitHub CLI."""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REPOSITORY = "Artem7898/Predicting-the-progression-of-breast-cancer"
REPOSITORY_ID = 1502011139
CHECK = {"context": "tests", "integration_id": 15368}  # GitHub Actions, checks.yml
MAIN = {
    "name": "OncoLens - main",
    "target": "branch",
    "enforcement": "active",
    "bypass_actors": [],
    "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
    "rules": [
        {"type": "deletion"},
        {"type": "non_fast_forward"},
        {
            "type": "pull_request",
            "parameters": {
                "required_approving_review_count": 0,
                "dismiss_stale_reviews_on_push": True,
                "require_code_owner_review": False,
                "require_last_push_approval": False,
                "required_review_thread_resolution": True,
            },
        },
        {
            "type": "required_status_checks",
            "parameters": {
                "strict_required_status_checks_policy": True,
                "required_status_checks": [CHECK],
            },
        },
    ],
}
TAGS = {
    "name": "OncoLens - immutable releases",
    "target": "tag",
    "enforcement": "active",
    "bypass_actors": [],
    "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
    "rules": [{"type": "update"}, {"type": "deletion"}],
}
TAG_CREATION = {
    **TAGS,
    "name": "OncoLens - release managers",
    # GitHub's built-in repository administrator role. Only bypass tag creation.
    "bypass_actors": [{"actor_type": "RepositoryRole", "actor_id": 5, "bypass_mode": "always"}],
    "rules": [{"type": "creation"}],
}
POLICIES: dict[str, dict[str, Any]] = {
    "main.json": MAIN,
    "release-tags.json": TAGS,
    "release-managers.json": TAG_CREATION,
}
SETTINGS: dict[str, dict[str, Any]] = {
    "actions/permissions/workflow": {
        "default_workflow_permissions": "read",
        "can_approve_pull_request_reviews": False,
    },
    "actions/permissions/fork-pr-contributor-approval": {
        "approval_policy": "all_external_contributors",
    },
}


def api(path: str = "", method: str = "GET", payload: dict[str, Any] | None = None) -> Any:
    """Contact only this GitHub.com repository through the user's existing CLI login."""
    gh = shutil.which("gh")
    if not gh:
        raise RuntimeError("Install GitHub CLI before checking live settings.")
    endpoint = f"repos/{REPOSITORY}" + (f"/{path}" if path else "")
    cmd = [gh, "api", "--hostname", "github.com", "--method", method, endpoint]
    if payload is not None:
        cmd.extend(["--input", "-"])
    result = subprocess.run(  # noqa: S603 - fixed CLI and target without a shell
        cmd,
        input=json.dumps(payload) if payload is not None else "",
        text=True,
        capture_output=True,
        timeout=45,
    )
    if result.returncode:
        if path == "vulnerability-alerts" and method == "GET" and "HTTP 404" in result.stderr:
            return False
        status = next((s for s in ("403", "401", "404", "422") if f"HTTP {s}" in result.stderr), "")
        raise RuntimeError(
            f"GitHub {method} {endpoint} failed {status}. Check CLI access and policy."
        )
    return json.loads(result.stdout) if result.stdout.strip() else True


def matches(actual: Any, expected: Any) -> bool:
    """Ignore server metadata and order while preserving restrictions and empty bypass lists."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and matches(actual[key], value) for key, value in expected.items()
        )
    if isinstance(expected, list):
        return (
            isinstance(actual, list)
            and len(actual) == len(expected)
            and all(any(matches(item, required) for item in actual) for required in expected)
        )
    return bool(actual == expected)


def ensure_ruleset(desired: dict[str, Any], apply: bool) -> bool:
    """Only add missing policies. Never rewrite a pre-existing ruleset."""
    existing = api("rulesets?per_page=100")
    candidates = [r for r in existing if r["name"] == desired["name"]]
    if len(existing) >= 100 or len(candidates) > 1:
        raise RuntimeError("Ambiguous ruleset list. Review GitHub settings manually.")
    if not candidates:
        if not apply:
            return False
        candidates = [api("rulesets", "POST", desired)]
    rule_id = int(candidates[0]["id"])
    actual = api(f"rulesets/{rule_id}")
    if not matches(actual, desired):
        raise RuntimeError(f"Review {desired['name']} in GitHub. Existing policy left intact.")
    if desired["target"] == "branch":
        active = [r for r in api("rules/branches/main") if r.get("ruleset_id") == rule_id]
        return matches(active, desired["rules"])
    return True


def configure(apply: bool) -> bool:
    """Check live protections. Changes require --apply and repository administration rights."""
    meta = api()
    if meta.get("id") != REPOSITORY_ID or meta.get("default_branch") != "main":
        raise RuntimeError("Unexpected repository ID or default branch. Stopped.")
    if apply:
        if not meta.get("permissions", {}).get("admin"):
            raise RuntimeError("This operation requires a repository administrator.")
        # Distinguish the account's role from the narrower permissions of an integration.
        api("actions/permissions/workflow")
        runs = api("commits/main/check-runs?check_name=tests&per_page=100")["check_runs"]
        if not any(
            r["app"]["id"] == CHECK["integration_id"] and r["conclusion"] == "success" for r in runs
        ):
            raise RuntimeError("Wait for a successful GitHub Actions tests check on main.")

    results: list[bool] = []

    def report(name: str, enabled: bool) -> None:
        print("OK" if enabled else "CHECK", name, flush=True)
        results.append(enabled)

    for policy in POLICIES.values():
        report(str(policy["name"]), ensure_ruleset(policy, apply))
    for path, expected in SETTINGS.items():
        if apply and not matches(api(path), expected):
            api(path, "PUT", expected)
        report(path, matches(api(path), expected))
    for path in ("private-vulnerability-reporting", "vulnerability-alerts"):
        state = api(path)
        if apply and not (state is True or matches(state, {"enabled": True})):
            api(path, "PUT")
            state = api(path)
        report(path, state is True or matches(state, {"enabled": True}))
    for feature in ("secret_scanning", "secret_scanning_push_protection"):
        desired = {"security_and_analysis": {feature: {"status": "enabled"}}}
        if apply and not matches(api(), desired):
            api("", "PATCH", desired)
        report(feature, matches(api(), desired))
    return all(results)


def main() -> int:
    """Export JSON without network access or run the owner-only administration command."""
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true", help=f"Enable protection on {REPOSITORY}")
    group.add_argument("--export", type=Path, help="Write import files to a new directory offline")
    args = parser.parse_args()
    if args.export:
        args.export.mkdir(mode=0o700)
        for name, policy in POLICIES.items():
            (args.export / name).write_text(json.dumps(policy, indent=2) + "\n", encoding="utf-8")
        return 0
    print(f"{REPOSITORY} / main", "apply and verify" if args.apply else "check only")
    return 0 if configure(args.apply) else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        sys.exit(str(exc))
