"""Explore requests (design section 2.1).

An exploration has no contract to meet. One agent works in a copy of the trunk, the
copy is published as a scratch branch that never merges, and the owner gets the
findings and a proposed follow-up request as a reply on the issue. Nothing is asked of
the owner and nothing reaches the trunk.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from factory import intake
from factory import store as st
from factory.agents import BUILDER_TOOLS
from factory.prompts import EXPLORE_OUTCOMES, EXPLORE_SCHEMA, FOLLOWUP_KINDS, explore_prompt

EXPLORE_TIMEOUT_S = 2700
MAX_FINDINGS_CHARS = 12_000
MAX_SCRATCH_BYTES = 20_000_000  # more than this is not published


def _field(value, limit: int) -> str:
    return str(value or "").strip()[:limit]


def render_findings(detail: dict, branch: str, repo: str, published: bool, model: str) -> str:
    """The reply on the request issue."""
    lines = ["**Findings.** " + _field(detail.get("summary"), 1500), ""]
    findings = _field(detail.get("findings"), MAX_FINDINGS_CHARS)
    if findings:
        lines += [findings, ""]
    if published:
        lines += [f"The scripts and results are on the scratch branch [`{branch}`]"
                  f"(https://github.com/{repo}/tree/{branch}). It is never merged; delete it "
                  "when you are done with it.", ""]
    else:
        lines += ["The exploration changed no files, so there is no scratch branch.", ""]
    followup = detail.get("followup") if isinstance(detail.get("followup"), dict) else {}
    kind = followup.get("kind")
    if kind in FOLLOWUP_KINDS and kind != "none" and _field(followup.get("what"), 10):
        lines += ["**Proposed follow-up request.** Nothing is filed for you. To go ahead, open "
                  "a new factory request with these fields:", "",
                  f"- Kind: `{kind}`",
                  f"- Title: {_field(followup.get('title'), 200) or '(none given)'}", "",
                  "What:", "", _quote(_field(followup.get("what"), 3000)), ""]
        for label, key in (("Why", "why"), ("Constraints", "constraints")):
            if _field(followup.get(key), 10):
                lines += [f"{label}:", "", _quote(_field(followup.get(key), 2000)), ""]
    else:
        lines += ["**No follow-up is proposed.**", ""]
    lines += [f"This was written by {model} exploring on its own. No check, reviewer or gate "
              "confirmed any of it."]
    return "\n".join(lines)


def _quote(text: str) -> str:
    return "\n".join(f"> {line}".rstrip() for line in text.splitlines())


class ExploreSteps:
    """Mixed into the daemon."""

    def explore_result(self, request: st.RequestState) -> Path:
        return self.state_root / "explore" / request.target / f"{request.slug}.json"

    def explore_step(self, request: st.RequestState) -> bool:
        view = self.trunk_view(request)
        if view is None:
            return True
        target, workshop, hub, tip, contract = view
        kept = self.explore_result(request)
        if kept.exists():
            # An earlier step ran the agent and was stopped before it could reply.
            return self.explore_reply(request, json.loads(kept.read_text(encoding="utf-8")))
        issue = hub.issue(request.issue)
        if issue is None:
            self.stop_request(request, "The request issue could not be read.")
            return True
        if issue.get("state") == "closed":
            request.state, request.note = st.R_STOPPED, "the request was closed"
            self.store.save_request(request)
            self.note(request, request.note)
            return True
        asked = intake.parse_request(issue)
        branch = target.work_branch(request.slug, "explore")
        repo = workshop.repo
        scratch = Path(tempfile.mkdtemp(prefix="factory-explore-"))
        try:
            worktree = scratch / "work"
            repo.export(repo.tree(tip), worktree)
            env = {}
            if contract.environment.seed_env:
                env[contract.environment.seed_env] = str(int(self.clock()) % 2**31)
            result = self.run_agent(
                request.target, request.slug, "-", "explore",
                prompt=explore_prompt(contract, asked.text(), branch), schema=EXPLORE_SCHEMA,
                outcomes=EXPLORE_OUTCOMES, worktree=worktree,
                image=self._images(repo, contract, tip), attempt=request.failures + 1,
                tools=BUILDER_TOOLS, timeout_s=EXPLORE_TIMEOUT_S, env=env,
                cpus=contract.environment.cpus, memory_gb=contract.environment.memory_gb + 2,
                data=self.data_mounts(target, contract))
            if result is None:
                return False  # the vendor's queue is parked
            if not result.ok:
                return self.fail_request(request, "The exploration gave no result "
                                         f"({result.failure}): {result.summary}")
            if result.outcome == "cannot":
                self.stop_request(request, "The explorer says this cannot be explored here: "
                                  + result.summary[:2000])
                return True
            from factory.building import remove_placeholders

            commit = None
            # The empty files the agent's sandbox leaves at the top are not its work.
            remove_placeholders(worktree, set(repo.files(tip)), lambda path: "/" in path)
            tree = workshop.snapshot(worktree, repo.tree(tip))
            if tree != repo.tree(tip):
                commit = workshop.commit(tree, tip, f"Exploration for request #{request.issue}"
                                         f"\n\n{result.summary.strip()}\n\nWritten by "
                                         f"{result.model}. Never merged.\n")
        finally:
            self.discard(scratch)

        leaks = self.scanner.scan(result.text, "the explorer's answer")
        size = 0
        if commit:
            leaks += self.scanner.scan_commit(repo, tip, commit)
            size = sum(int(repo.text("cat-file", "-s", e.new_sha))
                       for e in repo.diff(tip, commit) if not e.deleted)
        if leaks:
            self.stop_request(request, "The exploration's output held a credential, so nothing "
                              "was published and the request was stopped.")
            return True
        note = ""
        if commit and size > MAX_SCRATCH_BYTES:
            commit, note = None, (f"\n\nThe exploration left {size // 1_000_000} MB of files, "
                                  "which is more than the factory publishes, so there is no "
                                  "scratch branch.")
        kept.parent.mkdir(parents=True, exist_ok=True)
        beside = kept.with_name(kept.name + ".new")
        beside.write_text(json.dumps({"detail": result.detail, "commit": commit,
                                      "model": result.model, "note": note}), encoding="utf-8")
        os.replace(beside, kept)
        return self.explore_reply(request, json.loads(kept.read_text(encoding="utf-8")))

    def explore_reply(self, request: st.RequestState, found: dict) -> bool:
        """Publish the scratch branch and reply. Both can be repeated: the push is of a
        commit the daemon already holds, and the reply is saved with the request's new
        state in one step."""
        target = self.config.target(request.target)
        workshop, _hub = self.sides(target)
        branch = target.work_branch(request.slug, "explore")
        commit = found.get("commit")
        if commit and workshop.has(commit):
            workshop.push(commit, branch)
        else:
            commit = None
        body = render_findings(found.get("detail") or {}, branch, target.repo, bool(commit),
                               str(found.get("model", "a model"))) + str(found.get("note", ""))
        request.state, request.failures = st.R_DONE, 0
        request.note = "explored" + (f"; scratch branch {branch}" if commit else "")
        with self.store.atomic():
            self.store.save_request(request)
            self.tell_owner(request, body, decision=False)
            self.store.queue(request.target, "close", request.issue)
        self.explore_result(request).unlink(missing_ok=True)
        self.note(request, request.note)
        return True
