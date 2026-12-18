"""The GitHub rulesets a target needs (design section 2.4.2).

Two rulesets per target, neither with a bypass actor. The required `factory/gate`
check is pinned to the gate App, so no other source can satisfy it. Applying them
needs the owner's token: the factory's own Apps hold no administration permission
and can never change them.
"""

from __future__ import annotations

import base64

from factory.config import RepoConfig
from factory.contract import load_contract
from factory.github import App, Client, GitHubError

CHECK = "factory/gate"


def _required_check(gate_app_id: int) -> dict:
    return {
        "type": "required_status_checks",
        "parameters": {
            "strict_required_status_checks_policy": True,
            # Lets the daemon create a feature branch before any check has run on it.
            "do_not_enforce_on_create": True,
            "required_status_checks": [{"context": CHECK, "integration_id": gate_app_id}],
        },
    }


def _pull_request(owner_review: bool) -> dict:
    return {
        "type": "pull_request",
        "parameters": {
            "required_approving_review_count": 1 if owner_review else 0,
            # A plain approval is not enough: an App can post one. Only a code owner's
            # review, on the commit that merges, lets anything reach the trunk.
            "require_code_owner_review": owner_review,
            "dismiss_stale_reviews_on_push": owner_review,
            "require_last_push_approval": owner_review,
            "required_review_thread_resolution": False,
        },
    }


def definitions(target: RepoConfig, gate_app_id: int, landing: str = "approve") -> list[dict]:
    common = [{"type": "deletion"}, {"type": "non_fast_forward"}, _required_check(gate_app_id)]

    def ruleset(suffix: str, include: str, owner_review: bool) -> dict:
        return {
            "name": f"{target.name}-{suffix}",
            "target": "branch",
            "enforcement": "active",
            "bypass_actors": [],
            "conditions": {"ref_name": {"include": [include], "exclude": []}},
            "rules": [*common, _pull_request(owner_review)],
        }

    return [
        ruleset("feature", f"refs/heads/{target.feature_prefix}**", owner_review=False),
        ruleset("trunk", f"refs/heads/{target.trunk}", owner_review=landing != "auto"),
    ]


def trunk_landing(target: RepoConfig, client) -> str:
    """`auto` only when the contract on the trunk says so; `approve` otherwise."""
    try:
        status, data = client.request("GET", f"/contents/.factory/repo.yaml?ref={target.trunk}")
        if status != 200:
            return "approve"
        text = base64.b64decode(data["content"])
        return "auto" if load_contract(text).landing == "auto" else "approve"
    except Exception:
        return "approve"


def apply(target: RepoConfig, owner_token: str) -> list[str]:
    """Create or update the target's rulesets. Returns one line per ruleset."""
    client = Client(target.repo, owner_token)
    landing = trunk_landing(target, client)
    wanted = definitions(target, App("gate").record["id"], landing)
    existing = client.get("/rulesets")
    # Rulesets made before targets had names, for the first sandbox.
    legacy = {"sandbox-feature": "quadlab-feature", "sandbox-main": "quadlab-trunk"}
    by_name = {legacy.get(r["name"], r["name"]): r["id"] for r in existing}
    lines = []
    for ruleset in wanted:
        if ruleset["name"] in by_name:
            status, data = client.request("PUT", f"/rulesets/{by_name[ruleset['name']]}", ruleset)
            verb = "updated"
        else:
            status, data = client.request("POST", "/rulesets", ruleset)
            verb = "created"
        if status not in (200, 201):
            raise GitHubError(status, f"ruleset {ruleset['name']}: {data}")
        lines.append(f"{verb} {ruleset['name']} (enforcement {data['enforcement']})")
    if landing == "auto":
        lines.append(
            f"landing: auto on {target.trunk}: "
            "the trunk ruleset does not require the owner's review"
        )
    else:
        lines.append(
            f"landing: approve on {target.trunk}: "
            "the trunk ruleset requires the owner's review"
        )
    return lines
