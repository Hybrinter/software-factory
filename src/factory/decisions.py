"""Decisions: when work stops for the owner between the two gates (design sections
2.3.2 and 2.5.1).

A component stops when its builder says an acceptance check is wrong or that it cannot
finish, when its attempts run out, when the reviewer blocks it twice, or when its
change lands where the repository's checks do not reach. For the first four the
planner writes the decision: what happened, the options and a recommendation. The
daemon opens a small pull request that enacts the recommendation. Approving that pull
request takes it; a reply sends the planner back to recommend again.

A recommendation that changes an acceptance check comes with the amended check, written
by the acceptance author and put through the same steps as at Gate 1: it must fail
before the component exists, and its back-translation is compared with the row.
"""

from __future__ import annotations

from pathlib import Path

from factory import store as st
from factory.brief import brief_path, decisions_path, plan_document, render_brief
from factory.pipeline import DECISION_LABEL, MAX_FAILURES, Job
from factory.plan import PlanError, load_plan, plan_path
from factory.planning import Draft, draft_from_plan
from factory.prompts import DECISION_ACTIONS, DECISION_SCHEMA, decision_prompt

# Why work stopped, as the owner reads it.
CAUSES = {
    "check_wrong": "The builder reports that an acceptance check is wrong.",
    "blocked": "The builder could not finish inside the component's limits.",
    "exhausted": "The builder's attempts ran out without passing the gate.",
    "blocked_twice": "The reviewer blocked the component twice.",
    "review_mode": "Every check passed, but the change touches paths the repository's checks "
                   "do not cover well enough to merge alone.",
    "credential": "An agent's output held a credential, so it was discarded.",
    "reviewer_failed": "The reviewer could not complete.",
}
# The causes the planner writes a recommendation for.
PLANNED = ("check_wrong", "blocked", "exhausted", "blocked_twice")
AMENDS = ("amend_check", "amend_row")
EFFECT = {
    "retry": "Approving changes no approved file. It records the decision and sends the "
             "component back to a builder with the guidance above.",
    "stop": "Approving changes no approved file. It records the decision and stops this "
            "request.",
}


def _line(value, limit: int = 300) -> str:
    return " ".join(str(value or "").split())[:limit]


def _cell(value) -> str:
    return _line(value, 600).replace("|", "\\|") or "-"


def quoted(text: str) -> str:
    return "> " + text.strip().replace("\n", "\n> ")


def tree_with(repo, tip: str, files: dict[str, str], removed=()) -> str:
    """The tree of a commit with these files written and those removed."""
    entries: list = list(removed)
    for path, content in files.items():
        blob = repo.run("hash-object", "-w", "--stdin", stdin=content.encode()).stdout
        entries.append(("100644", blob.decode().strip(), path))
    return repo.build_tree(repo.tree(tip), entries)


def clean_proposal(raw: dict) -> dict:
    """The planner's answer with every field present and of the expected shape."""
    options = [{"label": _line(o.get("label"), 120), "effect": _line(o.get("effect"), 400)}
               for o in raw.get("options") or [] if isinstance(o, dict)]
    recommendation = raw.get("recommendation")
    return {
        "summary": _line(raw.get("summary"), 200),
        "explanation": str(raw.get("explanation") or "").strip()[:3000],
        "options": [o for o in options if o["label"]],
        "recommendation": recommendation if isinstance(recommendation, int)
        and not isinstance(recommendation, bool) else -1,
        "action": str(raw.get("action") or ""),
        "row": str(raw.get("row") or "").strip(),
        "new_statement": _line(raw.get("new_statement"), 600),
        "new_threshold": _line(raw.get("new_threshold"), 200),
        "instruction": str(raw.get("instruction") or "").strip()[:3000],
    }


def decision_entry(decision: st.Decision, changed=None) -> str:
    """The record of a decision, appended to `specs/<slug>/decisions.md`. `changed` is
    the row before and after, when the decision amends one."""
    proposal = decision.proposal
    lines = [f"### D{decision.number}: {proposal['summary']}", "",
             f"Component `{decision.component}`. {CAUSES[decision.cause]}", "",
             proposal["explanation"], "", "Options:", ""]
    for index, option in enumerate(proposal["options"]):
        text = f"{option['label']}: {option['effect']}"
        lines.append(f"{index + 1}. **{text}** (recommended)"
                     if index == proposal["recommendation"] else f"{index + 1}. {text}")
    if changed:
        old, new = changed
        lines += ["", f"Row {new.row} before: {_line(old.statement, 600)} (threshold: "
                  f"{_line(old.threshold)}). After: {_line(new.statement, 600)} (threshold: "
                  f"{_line(new.threshold)}). The amended check asserts: {_line(new.asserts, 600)}"]
    lines += ["", f"Taken: option {proposal['recommendation'] + 1}, by the owner's approval of "
              "the pull request that added this entry."]
    return "\n".join(lines) + "\n"


def decision_body(decision: st.Decision, changed=None) -> str:
    """What the owner reads on the decision pull request."""
    proposal = decision.proposal
    lines = [f"**Decision D{decision.number}** for component `{decision.component}` of "
             f"`{decision.slug}`. {CAUSES[decision.cause]}", "", f"**{proposal['summary']}**", "",
             proposal["explanation"], "", "| | Option | What it does |", "| --- | --- | --- |"]
    for index, option in enumerate(proposal["options"]):
        mark = " (recommended)" if index == proposal["recommendation"] else ""
        lines.append(f"| {index + 1}{mark} | {_cell(option['label'])} | "
                     f"{_cell(option['effect'])} |")
    if changed:
        old, new = changed
        lines += ["", "### What approving changes", "",
                  f"| Row {new.row} | Before | After |", "| --- | --- | --- |",
                  f"| Statement | {_cell(old.statement)} | {_cell(new.statement)} |",
                  f"| Threshold | {_cell(old.threshold)} | {_cell(new.threshold)} |",
                  f"| What the check asserts | {_cell(old.asserts)} | {_cell(new.asserts)} |"]
        if new.gap.strip():
            lines += ["", f"**Known gap.** The amended check does not say the same thing as "
                      f"its row: {_line(new.gap, 600)}"]
        lines += ["", "The amended check replaces the approved one, the brief is rendered again "
                  "from the amended plan, and the component is then built against it."]
    else:
        if proposal["action"] == "retry" and proposal["instruction"]:
            lines += ["", "Guidance for the builder: " + _line(proposal["instruction"], 1500)]
        lines += ["", EFFECT.get(proposal["action"], "")]
    lines += ["", "**Approve this pull request to take the recommended option.** To choose "
              "another, reply with a comment here and the planner recommends again.", "",
              "<details><summary>What was reported</summary>", "",
              quoted(decision.detail.strip()[:4000]), "", "</details>"]
    return "\n".join(lines) + "\n"


class DecisionSteps:
    """Mixed into the daemon."""

    # -- raising one ----------------------------------------------------------------
    def decide(self, feature, state: st.ComponentState, cause: str, note: str,
               agent_text: str = "") -> None:
        """Stop work on a component and hand it to the owner."""
        said = agent_text.strip()
        if said and self.scanner.scan(said, "agent text"):
            said = ""
        detail = note + (f"\n\nWhat the agent said:\n\n{said}" if said else "")
        number = len(self.store.decisions(state.target, state.slug)) + 1
        decision = st.Decision(state.target, state.slug, state.component, number, cause, detail)
        review = cause == "review_mode" and state.pr is not None
        state.state, state.note = st.DECISION, note
        with self.store.atomic():
            self.store.save(state)
            if cause in PLANNED:
                self.store.save_decision(decision)  # the planner writes it up on a later step
            else:
                decision.state = st.D_REVIEW if review else st.D_MANUAL
                self.store.save_decision(decision)
                self.tell(feature, state, note + (
                    "\n\nApprove this pull request to merge it as it is, or reply with a "
                    "comment to send it back to the builder." if review else ""), said)
        self.say(f"needs a decision ({cause}): {note[:300]}", state)

    def tell(self, feature, state: st.ComponentState, note: str, said: str = "") -> None:
        """Have a decision the factory cannot prepare a pull request for posted. Call it
        inside the `atomic()` block that saves the decision."""
        body = (f"**{DECISION_LABEL}**: component `{state.component}` of `{state.slug}` is "
                f"waiting for the owner.\n\n{note}")
        if said:
            body += "\n\nWhat the agent said:\n\n> " + said.replace("\n", "\n> ")
        if self.scanner.scan(body, "the decision comment"):
            return
        target = feature.target.name
        request = feature.plan.request
        number = state.pr or request
        with self.store.atomic():
            if number:
                self.store.queue(target, "comment", number, body)
                self.store.queue(target, "label", number, DECISION_LABEL)
            if state.pr and request:
                self.store.queue(target, "comment", request, f"**{DECISION_LABEL}**: component "
                                 f"`{state.component}` is waiting for you on #{state.pr}.")
                self.store.queue(target, "label", request, DECISION_LABEL)

    def manual(self, feature, state: st.ComponentState, decision: st.Decision, why: str) -> None:
        decision.state = st.D_MANUAL
        with self.store.atomic():
            self.store.save_decision(decision)
            self.tell(feature, state, f"{CAUSES[decision.cause]} The factory could not "
                      f"prepare a recommendation: {why}\n\n{decision.detail}")
        self.say(f"decision D{decision.number} is left to the owner: {why[:300]}", state)

    def fail_decision(self, feature, state: st.ComponentState, decision: st.Decision,
                      what: str) -> bool:
        decision.failures += 1
        self.say(f"decision D{decision.number}: {what[:300]}", state)
        if decision.failures >= MAX_FAILURES:
            self.manual(feature, state, decision, what[:1500])
        else:
            self.store.save_decision(decision)
        return True

    # -- the steps --------------------------------------------------------------------
    def decision_step(self, feature, state: st.ComponentState, decision: st.Decision) -> bool:
        handler = {st.D_NEW: self.propose, st.D_AMENDING: self.amend,
                   st.D_OPEN: self.await_decision, st.D_REVIEW: self.await_review
                   }.get(decision.state)
        return handler(feature, state, decision) if handler else False

    def amendment(self, decision: st.Decision) -> Path:
        return (self.state_root / "drafts" / decision.target / decision.slug
                / f"decision-{decision.number}.json")

    def proposal_problems(self, feature, decision: st.Decision, proposal: dict) -> list[str]:
        problems = []
        plan, repo = feature.plan, self.sides(feature.target)[0].repo
        if not proposal["summary"] or not proposal["explanation"]:
            problems.append("`summary` and `explanation` are both needed.")
        if not 2 <= len(proposal["options"]) <= 4:
            problems.append("Give two or three options, each with a label and its effect.")
        if not 0 <= proposal["recommendation"] < len(proposal["options"]):
            problems.append("`recommendation` must be the index of one of the options, "
                            "counting from 0.")
        action = proposal["action"]
        if action not in DECISION_ACTIONS:
            problems.append(f"`action` must be one of {', '.join(DECISION_ACTIONS)}.")
        if action == "dismiss" and (decision.cause != "check_wrong" or decision.reply):
            problems.append("`dismiss` is only for a builder's report that a check is wrong, "
                            "and only before the owner has been asked.")
        if action in ("retry", "dismiss", *AMENDS) and not proposal["instruction"]:
            problems.append(f"`{action}` needs an `instruction`.")
        if action in AMENDS:
            row = plan.row(proposal["row"])
            if row is None:
                names = ", ".join(a.row for a in plan.acceptance) or "none: this is a refactor"
                problems.append(f"`row` must name one of the plan's rows ({names}).")
            elif repo.entry_at(feature.tip, row.final) is not None:
                problems.append(f"Row {row.row}'s check was promoted when its component "
                                "merged, and the factory cannot amend a promoted check. "
                                "Recommend something else.")
            if action == "amend_row" and not (proposal["new_statement"]
                                              and proposal["new_threshold"]):
                problems.append("`amend_row` needs `new_statement` and `new_threshold`.")
        return problems

    def propose(self, feature, state: st.ComponentState, decision: st.Decision) -> bool:
        """The planner writes the decision: what happened, the options, a recommendation."""
        plan, repo = feature.plan, self.sides(feature.target)[0].repo
        checks = {a.row: (repo.read(feature.tip, a.staged) or b"").decode("utf-8", "replace")
                  for a in plan.promoted_by(state.component)}
        earlier = dict(decision.proposal or {})
        problems = earlier.pop("problems", None)
        prompt = decision_prompt(
            plan, state.component, feature.brief, CAUSES[decision.cause], decision.detail,
            checks, reply=decision.reply, previous=earlier or None, problems=problems)
        result = self.run_agent(state.target, state.slug, state.component, "decide",
                                prompt=prompt, schema=DECISION_SCHEMA,
                                attempt=decision.failures + 1)
        if result is None:
            return False  # the vendor's queue is parked
        if not result.ok:
            return self.fail_decision(feature, state, decision, "The planner gave no decision "
                                      f"({result.failure}): {result.summary}")
        if self.scanner.scan(result.text, "the planner's answer"):
            self.manual(feature, state, decision, "the planner's output held a credential and "
                        "was discarded.")
            return True
        proposal = clean_proposal(result.detail)
        problems = self.proposal_problems(feature, decision, proposal)
        if problems:
            decision.proposal = {**proposal, "problems": problems}
            return self.fail_decision(feature, state, decision,
                                      "The recommendation cannot be used: " + " ".join(problems))
        decision.proposal, decision.failures = proposal, 0
        self.say(f"decision D{decision.number}: {proposal['action']}: {proposal['summary']}",
                 state)

        if proposal["action"] == "dismiss":
            # The builder objected and the planner disagrees. The builder is told why and
            # tries again; its attempts still count, so this cannot go round for ever.
            decision.state = st.D_DISMISSED
            state.state, state.note = st.READY, "the planner dismissed the builder's objection"
            state.feedback = (
                "You reported an acceptance check as wrong. The planner looked at the report "
                f"and disagrees: {proposal['explanation']}\n\n{proposal['instruction']}\n\n"
                "The check stands. Build to it.")
            with self.store.atomic():
                self.store.save_decision(decision)
                self.store.save(state)
            return True
        if proposal["action"] in AMENDS:
            self.start_amendment(feature, decision)
            decision.state = st.D_AMENDING
            self.store.save_decision(decision)
            return True
        return self.open_decision(feature, state, decision, None, announce=True)

    @staticmethod
    def keep_check(draft: Draft, repo, tip: str, acceptance) -> None:
        """Carry an approved check into a draft as it stands, with all that was found of it."""
        row = acceptance.row
        draft.forget(row)
        draft.checks[row] = (repo.read(tip, acceptance.staged) or b"").decode("utf-8", "replace")
        draft.preflight[row], draft.asserts[row] = "kept", acceptance.asserts
        draft.verdicts[row] = {"same": not acceptance.gap, "difference": ""}
        if acceptance.gap:
            draft.gaps[row] = acceptance.gap

    def start_amendment(self, feature, decision: st.Decision) -> None:
        """Set up the draft the amended check is written in: the approved plan, with
        every other row's check kept as it is."""
        path = self.amendment(decision)
        path.unlink(missing_ok=True)
        draft, plan, proposal = Draft(path), feature.plan, decision.proposal
        repo = self.sides(feature.target)[0].repo
        draft.plan = draft_from_plan(plan)
        for acceptance in plan.acceptance:
            if acceptance.row == proposal["row"]:
                draft.rejected[acceptance.row] = (repo.read(feature.tip, acceptance.staged)
                                                  or b"").decode("utf-8", "replace")
                draft.feedback[acceptance.row] = (
                    "This check was approved, and work on its component then stopped. "
                    f"{CAUSES[decision.cause]} The planner recommends changing the check: "
                    f"{proposal['explanation']}\n\n  What to change: {proposal['instruction']}")
                continue
            self.keep_check(draft, repo, feature.tip, acceptance)
        if proposal["action"] == "amend_row":
            row = next(r for r in draft.plan["rows"] if r["id"] == proposal["row"])
            row["statement"], row["threshold"] = proposal["new_statement"], \
                proposal["new_threshold"]
            row["source"] = f"decision D{decision.number}: {proposal['summary']}"
        draft.save()

    def amend(self, feature, state: st.ComponentState, decision: st.Decision) -> bool:
        """Have the amended check written, tried and back-translated, one step at a time."""
        draft = Draft(self.amendment(decision))
        if draft.plan is None:  # the draft was lost; set it up again
            self.start_amendment(feature, decision)
            return True

        def progress(text: str) -> None:
            decision.failures = 0
            self.store.save_decision(decision)
            self.say(f"decision D{decision.number}: {text}", state)

        job = Job(feature.target, state.slug, state.component, feature.tip, feature.contract,
                  draft, fail=lambda what: self.fail_decision(feature, state, decision, what),
                  stop=lambda why: self.manual(feature, state, decision, why),
                  progress=progress, log=lambda text: self.say(text, state))
        moved = self.check_step(job)
        if moved is not None:
            return moved
        return self.open_decision(feature, state, decision, draft, announce=True)

    def open_decision(self, feature, state: st.ComponentState, decision: st.Decision,
                      draft: Draft | None, announce: bool) -> bool:
        """Open, or bring up to date, the pull request that enacts the recommendation."""
        workshop, hub = self.sides(feature.target)
        repo, plan, slug, proposal = workshop.repo, feature.plan, state.slug, decision.proposal
        files, changed = {}, None
        if draft is not None:
            text = plan_document(draft.with_translations(), slug, plan.request, plan.kind,
                                 draft.checks)
            try:
                amended = load_plan(text, slug, feature.contract)
            except PlanError as err:
                return self.fail_decision(feature, state, decision, "The amended plan is not "
                                          "valid: " + " ".join(err.problems))
            row = amended.row(proposal["row"])
            files[plan_path(slug)] = text
            files[brief_path(slug)] = render_brief(amended)
            files[row.staged] = draft.checks[row.row]
            changed = (plan.row(row.row), row)
        existing = repo.read(feature.tip, decisions_path(slug))
        log = existing.decode("utf-8", "replace") if existing \
            else f"# Decisions: {plan.title or slug}\n"
        files[decisions_path(slug)] = log.rstrip("\n") + "\n\n" + decision_entry(decision, changed)

        title = f"Decision D{decision.number}: {proposal['summary']}"[:140]
        commit = workshop.commit(tree_with(repo, feature.tip, files), feature.tip,
                                 f"{title}\n\nComponent {state.component} of {slug}.\n")
        body = decision_body(decision, changed)
        if self.scanner.scan_commit(repo, feature.tip, commit) \
                or self.scanner.scan(body, "the decision"):
            self.manual(feature, state, decision, "the decision held a credential, so nothing "
                        "was pushed.")
            return True
        branch = feature.target.work_branch(slug, f"decision-{decision.number}")
        workshop.push(commit, branch)
        number = hub.ensure_pr(branch, feature.branch, title, body)
        hub.update_pr(number, body, title)
        if number != decision.pr:
            decision.seen = None
        decision.pr, decision.head, decision.state = number, commit, st.D_OPEN
        target = feature.target.name
        with self.store.atomic():
            self.store.save_decision(decision)
            if announce:
                self.store.queue(target, "label", number, DECISION_LABEL)
                if plan.request:
                    self.store.queue(
                        target, "comment", plan.request, f"**{DECISION_LABEL}**: "
                        f"{proposal['summary']} Approve #{number} to take the recommended "
                        "option, or reply there to choose another.")
                    self.store.queue(target, "label", plan.request, DECISION_LABEL)
        self._gate(feature.target, number)  # reports the check; it cannot merge yet
        self.say(f"decision D{decision.number} is open as #{number}", state)
        return True

    def await_decision(self, feature, state: st.ComponentState, decision: st.Decision) -> bool:
        """Wait for the owner to approve the decision, or to say what to do instead."""
        workshop, hub = self.sides(feature.target)
        owners = feature.target.owners
        pull = hub.pull(decision.pr)
        if pull is None:
            return False
        if pull["merged"]:
            return self.decision_taken(feature, state, decision)
        if pull["state"] != "open":
            decision.state = st.D_MANUAL
            self.store.save_decision(decision)
            self.say(f"decision D{decision.number} was closed without being taken", state)
            return True
        words = hub.owner_words(decision.pr, decision.seen, owners)
        if words:
            decision.reply = "\n\n".join(body for _at, body in words)
            decision.seen = max(at for at, _body in words)
            decision.state, decision.failures = st.D_NEW, 0
            self.amendment(decision).unlink(missing_ok=True)
            with self.store.atomic():
                self.store.save_decision(decision)
                self.store.touch(state.target, state.slug, "reply",
                                 f"#{decision.pr}@{decision.seen}")
            self.say(f"the owner replied to decision D{decision.number}", state)
            return True
        draft = Draft(self.amendment(decision)) if decision.proposal["action"] in AMENDS else None
        if not workshop.repo.is_ancestor(feature.tip, decision.head):
            # Other components merged meanwhile. The decision is made again on top of them,
            # so that what the owner approves is what merges.
            return self.open_decision(feature, state, decision, draft, announce=False)
        if not hub.approved(decision.pr, decision.head, owners):
            return False
        verdict = self._gate(feature.target, decision.pr)
        if verdict.get("state") == "green" and verdict.get("merged"):
            return self.decision_taken(feature, state, decision)
        if verdict.get("state") == "failed":
            self.manual(feature, state, decision, "the gate refused the decision: "
                        + "; ".join(str(r) for r in verdict.get("reasons") or []))
            return True
        return False

    def decision_taken(self, feature, state: st.ComponentState, decision: st.Decision) -> bool:
        workshop, _hub = self.sides(feature.target)
        proposal = decision.proposal
        decision.state = st.D_MERGED
        workshop.delete(feature.target.work_branch(state.slug, f"decision-{decision.number}"))
        self.refresh_target(feature.target, force=True)
        with self.store.atomic():
            self.store.save_decision(decision)
            self.store.touch(state.target, state.slug, "decision", f"#{decision.pr}")
            if feature.plan.request:
                self.store.queue(state.target, "unlabel", feature.plan.request, DECISION_LABEL)
            if proposal["action"] == "stop":
                request = self.store.request_for(state.target, state.slug)
                if request:
                    request.state = st.R_STOPPED
                    request.note = (f"stopped by decision D{decision.number}: "
                                    f"{proposal['summary']}")
                    self.store.save_request(request)
                state.note = f"stopped by decision D{decision.number}"
            else:
                what = (f"Row {proposal['row']}'s acceptance check was amended by the owner's "
                        f"decision D{decision.number}: {proposal['summary']}. The amended "
                        "check is in place." if proposal["action"] in AMENDS else
                        f"The owner's decision D{decision.number}: {proposal['summary']}.")
                state.state, state.attempts, state.blocks, state.review_failures = \
                    st.READY, 0, 0, 0
                state.feedback = f"{what}\n\n{proposal['instruction']}".strip()
                state.note = f"decision D{decision.number} taken; back to the builder"
            self.store.save(state)
        self.say(f"the owner took decision D{decision.number} (#{decision.pr}): "
                 f"{proposal['action']}", state)
        return True

    def await_review(self, feature, state: st.ComponentState, decision: st.Decision) -> bool:
        """A change in review mode: only the owner's review of the component's own pull
        request can merge it."""
        workshop, hub = self.sides(feature.target)
        owners = feature.target.owners
        pull = hub.pull(state.pr)
        if pull and pull["merged"]:  # merged just before the daemon stopped
            return self.reviewed(feature, state, decision)
        if not workshop.repo.is_ancestor(feature.tip, state.head):
            moved = self.resync(feature, state)  # the review must be of what will merge
            if state.state != st.DECISION:  # it conflicted and went back to the builder
                decision.state = st.D_REPLACED
                self.store.save_decision(decision)
            return moved
        words = hub.owner_words(state.pr, decision.seen, owners)
        if words:
            decision.state = st.D_REPLACED
            decision.seen = max(at for at, _body in words)
            state.state, state.attempts, state.blocks = st.READY, 0, 0
            state.feedback = ("Every check passed, but the owner reviewed the change and asks "
                              "for this:\n\n" + "\n\n".join(body for _at, body in words))
            state.note = "the owner sent the change back"
            with self.store.atomic():
                self.store.save_decision(decision)
                self.store.touch(state.target, state.slug, "reply",
                                 f"#{state.pr}@{decision.seen}")
                self.store.save(state)
            self.say(state.note, state)
            return True
        if not hub.approved(state.pr, state.head, owners):
            return False
        verdict = self._gate(feature.target, state.pr)
        if verdict.get("state") == "green" and verdict.get("merged"):
            return self.reviewed(feature, state, decision)
        if verdict.get("state") == "failed":
            decision.state = st.D_REPLACED
            state.state, state.note = st.GATE, "approved, but the gate refused it"
            with self.store.atomic():
                self.store.save_decision(decision)
                self.store.save(state)
            return True
        return False

    def reviewed(self, feature, state: st.ComponentState, decision: st.Decision) -> bool:
        """The owner approved a change in review mode and the gate merged it."""
        workshop, _hub = self.sides(feature.target)
        decision.state = st.D_MERGED
        state.state, state.note = st.MERGED, f"merged as #{state.pr} on the owner's review"
        workshop.delete(feature.target.work_branch(state.slug, state.component))
        with self.store.atomic():
            self.store.save_decision(decision)
            self.store.touch(state.target, state.slug, "decision", f"#{state.pr}")
            self.store.save(state)
            if feature.plan.request:
                self.store.queue(state.target, "unlabel", feature.plan.request, DECISION_LABEL)
        self.say(state.note, state)
        return True
