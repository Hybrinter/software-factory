"""From the last merged component to the trunk (design sections 2.3.1 and 2.5.1).

When every component of a feature has merged, the daemon brings the feature branch up
to date with the trunk if the trunk moved, and opens the acceptance pull request. The
gate runs every check on it and writes the evidence report into its body. That is
Gate 2: the owner approves, the gate merges, and the request is closed. A repository whose
contract says `landing: checks` has the gate merge without that approval.
"""

from __future__ import annotations

from factory import evidence
from factory import store as st
from factory.contract import ContractError
from factory.gate import read_contract
from factory.git import GitError
from factory.pipeline import DECISION_LABEL, MAX_FAILURES

ESCAPED_LABEL = "escaped"
ACCEPTANCE_PLACEHOLDER = ("The gate is running every check on this commit. It writes the "
                          "evidence report here when it has finished.\n")


class LandingSteps:
    """Mixed into the daemon."""

    @staticmethod
    def landing_mode(workshop, target) -> str:
        """What the trunk's contract says a finished feature needs to land."""
        trunk = workshop.tip(target.trunk)
        try:
            contract = read_contract(workshop.repo, trunk) if trunk else None
        except (ContractError, GitError):
            return "approve"
        return contract.landing if contract else "approve"

    def land(self, request: st.RequestState, feature) -> bool:
        """Every component has merged: sync with the trunk if it moved, then open the
        acceptance pull request."""
        target = feature.target
        workshop, hub = self.sides(target)
        repo = workshop.repo
        trunk = workshop.tip(target.trunk)
        if not repo.is_ancestor(trunk, feature.tip):
            merged = repo.merge_tree(feature.tip, trunk)
            if merged is None:
                self.stop_request(request, f"`{target.trunk}` changed while this feature was "
                                  "built, and the two no longer merge cleanly. Resolving that "
                                  "needs a builder, which the factory does not do yet.")
                return True
            commit = workshop.commit(
                merged, feature.tip,
                f"Sync {request.slug} with {target.trunk}\n\nMerges {trunk[:10]} into the "
                "feature branch. The gate accepts this only if the tree is the merge it "
                "computes itself.\n", trunk)
            branch = target.work_branch(request.slug, "sync")
            workshop.push(commit, branch)
            request.sync_pr = hub.ensure_pr(
                branch, feature.branch, f"Sync {request.slug} with {target.trunk}",
                f"`{target.trunk}` moved while `{request.slug}` was being built. This merges "
                "it into the feature branch so the finished feature is tested on top of it. "
                "The gate decides whether it merges.")
            request.state, request.head = st.R_SYNC, commit
            request.note = f"the trunk moved; sync opened as #{request.sync_pr}"
            self.store.save_request(request)
            self.note(request, request.note)
            return True

        title = feature.plan.title or request.slug
        number = hub.ensure_pr(feature.branch, target.trunk, f"Accept: {title}",
                               ACCEPTANCE_PLACEHOLDER)
        if number != request.acceptance_pr:
            request.seen = None  # a new pull request: nothing on it has been read yet
        request.acceptance_pr, request.state, request.head = number, st.R_ACCEPTANCE, None
        request.failures, request.note = 0, f"acceptance opened as #{number}"
        self.store.save_request(request)
        self.note(request, request.note)
        return True

    def sync_step(self, request: st.RequestState) -> bool:
        target = self.config.target(request.target)
        workshop, hub = self.sides(target)
        # Look before asking: the gate may have merged it just before the daemon stopped.
        pull = hub.pull(request.sync_pr)
        if pull and pull["state"] != "open" and not pull["merged"]:
            request.state, request.note = st.R_BUILDING, "the sync was closed; it is made again"
            request.failures += 1
            self.store.save_request(request)
            return True
        verdict = {"state": "green", "merged": True} if pull and pull["merged"] \
            else self._gate(target, request.sync_pr)
        state = verdict.get("state")
        reasons = "; ".join(str(r) for r in verdict.get("reasons") or [])
        if state == "green" and verdict.get("merged"):
            workshop.delete(target.work_branch(request.slug, "sync"))
            self.refresh_target(target, force=True)
            request.state, request.failures = st.R_BUILDING, 0
            request.note = f"synced with the trunk (#{request.sync_pr})"
            self.store.save_request(request)
            self.note(request, request.note)
            return True
        if state == "failed" and "must be made again" not in reasons:
            self.stop_request(request, f"After merging `{target.trunk}` into the feature "
                              f"branch, the gate refused the result: {reasons}")
            return True
        if state in ("failed", "pending"):
            # A branch moved under the sync. Make it again, a bounded number of times.
            request.failures += 1
            if request.failures >= MAX_FAILURES:
                self.stop_request(request, "The sync with the trunk could not be completed: "
                                  + reasons)
                return True
            request.state, request.note = st.R_BUILDING, "the sync is made again"
            self.store.save_request(request)
            return True
        request.note = f"the gate could not run: {reasons[:300]}"
        self.store.save_request(request)
        return False

    def acceptance_step(self, request: st.RequestState) -> bool:
        """Gate 2: keep the evidence report current, and wait for the owner to approve it or
        to ask for something different."""
        target = self.config.target(request.target)
        workshop, hub = self.sides(target)
        pull = hub.pull(request.acceptance_pr)
        if pull is None:
            return False
        if pull["merged"]:
            return self.landed(request, pull)
        if pull["state"] != "open":
            request.state = st.R_STOPPED
            request.note = "the acceptance pull request was closed without merging"
            self.store.save_request(request)
            self.note(request, request.note)
            return True
        if (change := self.change_of(request.target, request.slug)) is not None:
            return self.change_step(request, change)
        trunk, tip = workshop.tip(target.trunk), workshop.tip(target.feature_branch(request.slug))
        heard = self.heard(request, hub, request.acceptance_pr, request.seen, tip)
        if heard.issue and self.closed(request, heard.issue):
            return True
        if heard.words:
            return self.take_words(request, None, heard)
        if not workshop.repo.is_ancestor(trunk, tip):
            request.state, request.note = st.R_BUILDING, "the trunk moved before acceptance"
            self.store.save_request(request)
            self.note(request, request.note)
            return True
        # The gate runs every check, so it is called only when something changed: a new
        # commit, or the owner's approval of this one.
        approved = hub.approved(request.acceptance_pr, tip, target.owners)
        mark = f"{tip}:{int(bool(approved))}"
        if request.head == mark:
            return False
        first = request.head is None
        verdict = self._gate(target, request.acceptance_pr)
        state = verdict.get("state")
        reasons = "; ".join(str(r) for r in verdict.get("reasons") or [])
        if state == "green" and verdict.get("merged"):
            return self.landed(request, hub.pull(request.acceptance_pr) or pull)
        if state == "failed":
            self.stop_request(request, f"The gate refused the finished feature "
                              f"(#{request.acceptance_pr}): {reasons}")
            return True
        if state != "green":
            request.note = f"the gate has not decided: {reasons[:300]}"
            self.store.save_request(request)
            return False
        number, refused, hold = request.acceptance_pr, verdict.get("refused"), verdict.get("hold")
        # The status page shows a request whose note starts like this as the owner's to act on.
        request.head, request.note = mark, "every check passed; waiting for the owner"
        said = ("Every component has merged and every check passes. The evidence report is on "
                f"#{number}: approve it to land the work on `{target.trunk}`.")
        if refused:
            request.note = f"every check passed, but GitHub would not merge it: {refused[:200]}"
            said = (f"Every check of the gate's passes on #{number}, but GitHub would not merge "
                    f"it: {refused}\n\nWhen that is settled, merge #{number} on GitHub.")
        elif hold:
            said += f" It needs you because {hold.removesuffix(evidence.HELD)}."
        with self.store.atomic():
            self.store.save_request(request)
            if first or refused:
                self.tell_owner(request, said, decision=False)
        self.note(request, f"Gate 2: every check passed on {tip[:10]}; the evidence report is "
                  f"on #{number}" + (f"; GitHub would not merge it: {refused[:200]}"
                                     if refused else ""))
        return True

    def landed(self, request: st.RequestState, pull: dict) -> bool:
        target = self.config.target(request.target)
        workshop, hub = self.sides(target)
        number = request.acceptance_pr
        # The spot check: what the owner ticked for the sampled pull requests.
        answers = evidence.sample_answers(pull.get("body") or "")
        approved = hub.approved(number, pull["head"], target.owners)
        with self.store.atomic():
            if approved:
                self.store.touch(request.target, request.slug, "gate2", f"#{number}")
            for sampled, answer in sorted(answers.items()):
                self.store.sample(request.target, request.slug, sampled, answer)
                self.note(request, f"spot check of #{sampled}: {answer}")
                if answer == "problem":
                    self.store.queue(
                        request.target, "issue", None,
                        f"At Gate 2 of #{number}, the owner marked the sampled component pull "
                        f"request #{sampled} as a problem. It had passed every check and the "
                        f"reviewer, so this is a defect the factory let through. Request "
                        f"#{request.issue}.",
                        title=f"Spot check: a problem in #{sampled} ({request.slug})",
                        labels=[ESCAPED_LABEL])
            touches = self.store.touches(request.target, request.slug)
            kinds = ", ".join(touch["kind"] for touch in touches)
            request.state, request.note = st.R_DONE, f"landed on {target.trunk} as #{number}"
            self.store.save_request(request)
            if approved:
                said = f"Landed on `{target.trunk}` by #{number}."
            elif self.landing_mode(workshop, target) == "checks":
                said = (f"Landed on `{target.trunk}` by #{number}: every check passed, and you "
                        "had approved the brief (`landing: checks`).")
            else:
                said = (f"Landed on `{target.trunk}` by #{number} without your approval "
                        "(`landing: auto`).")
            self.tell_owner(request, f"{said} It took {len(touches)} action(s) from you: "
                            f"{kinds}.", decision=False)
            self.store.queue(request.target, "unlabel", request.issue, DECISION_LABEL)
            self.store.queue(request.target, "close", request.issue)
        self.refresh_target(target, force=True)
        self.note(request, f"Gate 2: accepted and landed (#{number}); {len(touches)} owner "
                  f"touch(es): {kinds}")
        return True
