"""Offline contract checks for the administrator tool and the required GitHub Actions job."""

import re
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
import yaml

from scripts import protect_repository as policy


def test_required_check() -> None:
    """The branch gate must exist on every PR, with read-only access and pinned actions."""
    workflows = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    ci = yaml.safe_load((workflows / "checks.yml").read_text())
    # PyYAML parses an unquoted YAML 1.1 "on" key as True.
    events = ci.get("on", ci.get(True))
    assert isinstance(events, list) and "pull_request" in events
    assert ci["permissions"] == {"contents": "read"}
    assert policy.CHECK == {"context": "tests", "integration_id": 15368}
    job = ci["jobs"]["tests"]
    assert not {"name", "if", "continue-on-error"} & job.keys()
    for path in workflows.glob("*.yml"):
        actions = yaml.safe_load(path.read_text())
        for definition in actions["jobs"].values():
            for step in definition["steps"]:
                if "uses" in step:
                    assert re.fullmatch(r"[^@]+@[a-f0-9]{40}", step["uses"])


def test_ruleset_boundaries() -> None:
    """Only admins can create release tags. Their exemption cannot alter existing tags."""
    assert policy.MAIN["conditions"]["ref_name"]["include"] == ["refs/heads/main"]
    assert not policy.MAIN["bypass_actors"]
    rules = {r["type"]: r.get("parameters") for r in policy.MAIN["rules"]}
    assert "deletion" in rules and "non_fast_forward" in rules
    assert rules["pull_request"]["required_review_thread_resolution"]
    assert rules["pull_request"]["required_approving_review_count"] == 0
    assert rules["required_status_checks"]["strict_required_status_checks_policy"]
    assert rules["required_status_checks"]["required_status_checks"] == [policy.CHECK]
    assert policy.TAGS["conditions"]["ref_name"]["include"] == ["refs/tags/v*"]
    assert not policy.TAGS["bypass_actors"]
    assert {r["type"] for r in policy.TAGS["rules"]} == {"deletion", "update"}
    assert policy.TAG_CREATION["rules"] == [{"type": "creation"}]
    assert policy.TAG_CREATION["bypass_actors"][0]["actor_id"] == 5


def test_apply_check_and_preserve_existing_policies(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify readback, idempotence and fail-closed behavior using only a fake repository."""
    meta: dict[str, Any] = {
        "id": policy.REPOSITORY_ID,
        "default_branch": "main",
        "permissions": {"admin": True},
        "security_and_analysis": {},
    }
    settings: dict[str, Any] = {
        **dict.fromkeys(policy.SETTINGS, {}),
        "private-vulnerability-reporting": {"enabled": False},
        "vulnerability-alerts": False,
    }
    policies: list[dict[str, Any]] = []
    writes: list[str] = []
    success = True

    def api(path: str = "", method: str = "GET", payload: Any = None) -> Any:
        if method != "GET":
            writes.append(path)
        if method == "POST" and path == "rulesets":
            policies.append({"id": len(policies) + 1, **deepcopy(payload)})
            return policies[-1]
        if method == "PUT":
            settings[path] = deepcopy(payload) if payload else True
            return True
        if method == "PATCH" and not path:
            meta["security_and_analysis"].update(payload["security_and_analysis"])
            return meta
        assert method == "GET"
        if not path:
            return meta
        if path.startswith("commits/main/check-runs?check_name=tests"):
            checks = [{"app": {"id": 15368}, "conclusion": "success"}]
            return {"check_runs": checks if success else []}
        if path.startswith("rulesets?"):
            return list(policies)
        if path.startswith("rulesets/"):
            return policies[int(path.split("/")[1]) - 1]
        if path == "rules/branches/main":
            return [{"ruleset_id": 1, **rule} for rule in reversed(policies[0]["rules"])]
        return settings[path]

    monkeypatch.setattr(policy, "api", api)
    assert not policy.configure(False)
    success = False
    with pytest.raises(RuntimeError, match="successful"):
        policy.configure(True)
    assert not writes
    success = True
    assert policy.configure(True)
    assert len(policies) == 3
    assert settings["actions/permissions/workflow"]["default_workflow_permissions"] == "read"
    assert settings["vulnerability-alerts"]
    writes.clear()
    assert policy.configure(False)
    assert policy.configure(True)
    policies[0]["bypass_actors"] = [{"actor_type": "RepositoryRole", "actor_id": 5}]
    with pytest.raises(RuntimeError, match="left intact"):
        policy.configure(True)
    assert not writes
