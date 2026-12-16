"""Create or update the sandbox rulesets (design.md section 2.4.2).

Run inside WSL with the owner's token in GH_OWNER_TOKEN:
    python3 ops/phase0/apply_rulesets.py --owner Hybrinter --repo software-factory

`sandbox/main` stands in for a target repository's `main`, and `sandbox/feature/**`
for its `feature/**`. Neither ruleset has a bypass actor. The required check is
pinned to the gate App, so no other source can satisfy it.
"""

from __future__ import annotations

import argparse
import os
import sys

from ghapp import App, call

CHECK = "factory/gate"


def required_check(gate_app_id: int) -> dict:
    return {
        "type": "required_status_checks",
        "parameters": {
            "strict_required_status_checks_policy": True,
            # Lets the daemon create a branch before any check has run on it.
            "do_not_enforce_on_create": True,
            "required_status_checks": [{"context": CHECK, "integration_id": gate_app_id}],
        },
    }


def pull_request(approvals: int, code_owner: bool) -> dict:
    return {
        "type": "pull_request",
        "parameters": {
            "required_approving_review_count": approvals,
            "require_code_owner_review": code_owner,
            # An approval counts only for the commit it was given on.
            "dismiss_stale_reviews_on_push": code_owner,
            "require_last_push_approval": code_owner,
            "required_review_thread_resolution": False,
        },
    }


def rulesets(gate_app_id: int) -> list[dict]:
    common = [{"type": "deletion"}, {"type": "non_fast_forward"}, required_check(gate_app_id)]
    return [
        {
            "name": "sandbox-feature",
            "target": "branch",
            "enforcement": "active",
            "bypass_actors": [],
            "conditions": {
                "ref_name": {"include": ["refs/heads/sandbox/feature/**"], "exclude": []}
            },
            # The gate merges here with no human review.
            "rules": [*common, pull_request(approvals=0, code_owner=False)],
        },
        {
            "name": "sandbox-main",
            "target": "branch",
            "enforcement": "active",
            "bypass_actors": [],
            "conditions": {"ref_name": {"include": ["refs/heads/sandbox/main"], "exclude": []}},
            # Nothing lands without the owner's code-owner review.
            "rules": [*common, pull_request(approvals=1, code_owner=True)],
        },
    ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner", required=True)
    parser.add_argument("--repo", required=True)
    args = parser.parse_args()
    token = os.environ.get("GH_OWNER_TOKEN")
    if not token:
        sys.exit("GH_OWNER_TOKEN is not set")

    gate_app_id = App("gate").record["id"]
    base = f"/repos/{args.owner}/{args.repo}/rulesets"
    status, existing = call("GET", base, token=token)
    if status != 200:
        sys.exit(f"cannot list rulesets ({status}): {existing}")
    by_name = {r["name"]: r["id"] for r in existing}

    failed = False
    for ruleset in rulesets(gate_app_id):
        if ruleset["name"] in by_name:
            status, data = call("PUT", f"{base}/{by_name[ruleset['name']]}", token=token, body=ruleset)
            verb = "updated"
        else:
            status, data = call("POST", base, token=token, body=ruleset)
            verb = "created"
        if status in (200, 201):
            print(f"{verb} {ruleset['name']} (id {data['id']}, enforcement {data['enforcement']})")
        else:
            failed = True
            print(f"FAILED {ruleset['name']} ({status}): {data}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
