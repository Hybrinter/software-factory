# A7

from __future__ import annotations

import base64
import json
import os

import pytest

from conftest import CONTRACT
from factory import rulesets
from factory.config import RepoConfig
from fakes import TARGET

DEFAULT_RULESETS = [
    {
        "name": f"{TARGET.name}-feature",
        "target": "branch",
        "enforcement": "active",
        "bypass_actors": [],
        "conditions": {
            "ref_name": {"include": [f"refs/heads/{TARGET.feature_prefix}**"], "exclude": []}
        },
        "rules": [
            {"type": "deletion"},
            {"type": "non_fast_forward"},
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": True,
                    "do_not_enforce_on_create": True,
                    "required_status_checks": [{"context": "factory/gate", "integration_id": 42}],
                },
            },
            {
                "type": "pull_request",
                "parameters": {
                    "required_approving_review_count": 0,
                    "require_code_owner_review": False,
                    "dismiss_stale_reviews_on_push": False,
                    "require_last_push_approval": False,
                    "required_review_thread_resolution": False,
                },
            },
        ],
    },
    {
        "name": f"{TARGET.name}-trunk",
        "target": "branch",
        "enforcement": "active",
        "bypass_actors": [],
        "conditions": {"ref_name": {"include": [f"refs/heads/{TARGET.trunk}"], "exclude": []}},
        "rules": [
            {"type": "deletion"},
            {"type": "non_fast_forward"},
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": True,
                    "do_not_enforce_on_create": True,
                    "required_status_checks": [{"context": "factory/gate", "integration_id": 42}],
                },
            },
            {
                "type": "pull_request",
                "parameters": {
                    "required_approving_review_count": 1,
                    "require_code_owner_review": True,
                    "dismiss_stale_reviews_on_push": True,
                    "require_last_push_approval": True,
                    "required_review_thread_resolution": False,
                },
            },
        ],
    },
]


def _record(name: str, value: int | float, limit: int | float, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    {
                        "row": "A7",
                        "name": name,
                        "value": value,
                        "limit": limit,
                        "relation": relation,
                    }
                )
                + "\n"
            )


class _RefClient:
    def __init__(
        self, responses: dict[str, tuple[int, dict]], default: tuple[int, dict]
    ) -> None:
        self._responses = responses
        self._default = default

    def request(self, method: str, path: str, body=None) -> tuple[int, dict]:
        if method != "GET":
            return 405, {"message": "Method Not Allowed"}
        return self._responses.get(path, self._default)


def _content(text: str) -> dict:
    return {"encoding": "base64", "content": base64.b64encode(text.encode()).decode()}


def _rule(ruleset: dict, rule_type: str) -> dict:
    return next(r for r in ruleset["rules"] if r["type"] == rule_type)


def test_a7_definitions() -> None:
    default = rulesets.definitions(TARGET, 42)
    approve = rulesets.definitions(TARGET, 42, landing="approve")
    auto = rulesets.definitions(TARGET, 42, landing="auto")

    assert default == DEFAULT_RULESETS
    assert approve == DEFAULT_RULESETS

    assert len(auto) == 2
    default_feature, default_trunk = default
    auto_feature, auto_trunk = auto

    assert auto_feature == default_feature
    assert auto_trunk["bypass_actors"] == []
    assert {k: v for k, v in auto_trunk.items() if k != "rules"} == {
        k: v for k, v in default_trunk.items() if k != "rules"
    }

    assert len(auto_trunk["rules"]) == len(default_trunk["rules"])
    assert [r for r in auto_trunk["rules"] if r["type"] != "pull_request"] == [
        r for r in default_trunk["rules"] if r["type"] != "pull_request"
    ]
    auto_status = _rule(auto_trunk, "required_status_checks")
    assert auto_status == _rule(default_trunk, "required_status_checks")
    assert auto_status["parameters"]["required_status_checks"] == [
        {"context": "factory/gate", "integration_id": 42}
    ]

    auto_pr = _rule(auto_trunk, "pull_request")["parameters"]
    _record("trunk approvals under auto", auto_pr["required_approving_review_count"], 0, "==")
    assert auto_pr["required_approving_review_count"] == 0
    assert auto_pr["require_code_owner_review"] is False


def test_a7_trunk_landing_auto() -> None:
    auto_contract = _content(CONTRACT + "landing: auto\n")
    approve_contract = _content(CONTRACT + "landing: approve\n")

    trunk_path = f"/contents/.factory/repo.yaml?ref={TARGET.trunk}"
    c_trunk = _RefClient({trunk_path: (200, auto_contract)}, default=(200, approve_contract))
    assert rulesets.trunk_landing(TARGET, c_trunk) == "auto"

    other = RepoConfig("alt", "o/r", "release", "feat/", "work/", ("owner",))
    release_path = f"/contents/.factory/repo.yaml?ref={other.trunk}"
    c_release = _RefClient({release_path: (200, auto_contract)}, default=(200, approve_contract))
    assert rulesets.trunk_landing(other, c_release) == "auto"


@pytest.mark.parametrize(
    "response",
    [
        (200, _content(CONTRACT + "landing: approve\n")),
        (404, {"message": "Not Found"}),
        (200, _content("version: 999\n")),
    ],
    ids=["approve", "missing", "invalid"],
)
def test_a7_trunk_landing_approve(response: tuple[int, dict]) -> None:
    trunk_path = f"/contents/.factory/repo.yaml?ref={TARGET.trunk}"
    auto_contract = _content(CONTRACT + "landing: auto\n")
    client = _RefClient({trunk_path: response}, default=(200, auto_contract))
    assert rulesets.trunk_landing(TARGET, client) == "approve"
