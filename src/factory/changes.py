"""What the owner asks for after approving the brief (design section 2.3.3).

The request's issue is listened to until the work lands. After Gate 1 the brief is a
contract, so words do not change it by themselves: the planner says what they come to.

    new      -> the planner reads them beside the approved plan and what has merged, and
                replies on the issue or writes the plan as it would then be
    amending -> each new or changed row gets its check, written, tried and read back as
                before Gate 1; rows that stand keep theirs
    open     -> one pull request changes the plan, and waits for the owner's approval

No component is started and nothing lands while this goes on, because it would be built to
a brief that is about to change. A change is a decision whose component is `-`. When it
merges, the components it touches go back to a builder. One that had merged is built again:
the pull request takes away the promoted check of a row that changed, so the new check has
to be promoted, red before and green after, like any other.
"""

from __future__ import annotations

import hashlib

from factory import intake
from factory import store as st
from factory.asking import EDITED, Heard, is_retry
from factory.brief import brief_path, decisions_path, plan_document, render_brief
from factory.config import judge_job
from factory.decisions import quoted, tree_with
from factory.pipeline import DECISION_LABEL, MAX_FAILURES, Job
from factory.plan import Plan, PlanError, acceptance_dir, load_plan, plan_path
from factory.planning import (
    Draft,
    check_draft,
    draft_class,
    draft_from_plan,
    normalise,
    unchanged_rows,
    without_card,
)
from factory.prompts import CHANGE_OUTCOMES, CHANGE_SCHEMA, CHANGED, planner_prompt

WHOLE = "-"  # the component of a decision that is about the whole feature
CAUSE = "asked"
OUTDATED = "Building again to the changed brief. The evidence report is written here once more " \
           "when it has finished.\n"


def change_problems(approved: dict, plan: dict, merged: set[str], rebuild: list[str]) -> list[str]:
    """What is wrong with a changed plan, given which components have merged, beyond what
    is wrong with it as a plan."""
    problems = []
    names = {c["name"] for c in plan["components"]}
    owner = {row["id"]: row["component"] for row in approved["rows"]}
    same = unchanged_rows(approved, plan)
    for name in sorted(merged - names):
        problems.append(f"Component `{name}` has merged, so it has to stay in the plan. To change "
                        "what it does, change its rows.")
    for row in plan["rows"]:
        was = owner.get(row["id"])
        if row["id"] in same and was in merged and row["component"] != was:
            problems.append(f"Row `{row['id']}` did not change and `{was}` has already met it, so "
                            "it stays there.")
    for name in rebuild:
        if name not in merged or name in owner.values():
            problems.append(f"`rebuild` names `{name}`. It is only for a merged component that "
                            "owns no row. For another, change a row or add one.")
    rows = {row["id"] for row in plan["rows"]}
    if without_card(normalise(plan)) == without_card(normalise(approved)) and not rebuild:
        problems.append("This is the plan as it was approved. Change what the owner asked for, or "
                        "use `outcome: reply`.")
    elif names <= merged and rows == set(owner) == same and not rebuild:
        problems.append("Nothing would be built: every component has merged and no row changed. "
                        "Change or add the row that says what will be different, name a merged "
                        "component that owns no row in `rebuild`, or use `outcome: reply`.")
    return problems


def touched(old: Plan, new: Plan, merged: set[str], rebuild: list[str], contract) -> dict[str, str]:
    """What becomes of each component of both plans that a change touches. `reopen`: it has
    merged and is built again. `restart`: what was written so far no longer fits. `again`: it
    goes on from what was written."""
    found = {}
    for component in new.components:
        name, before = component.name, old.component(component.name)
        if before is None:
            continue
        had = {(a.row, a.statement, a.threshold, a.sha256, a.final) for a in old.promoted_by(name)}
        has = {(a.row, a.statement, a.threshold, a.sha256, a.final) for a in new.promoted_by(name)}
        if name in merged:
            if has - had or name in rebuild:
                found[name] = "reopen"
        elif {a[-1] for a in had} - {a[-1] for a in has} \
                or old.component_class(name, contract) != new.component_class(name, contract):
            found[name] = "restart"
        elif had != has or before != component or old.interfaces != new.interfaces:
            found[name] = "again"
    return found


def _line(value, limit: int = 600) -> str:
    return " ".join(str(value or "").split())[:limit].replace("|", "\\|") or "-"


def row_changes(old: Plan, new: Plan) -> list[tuple[str, str, str]]:
    """Each row that differs, as (row, before, after)."""
    def say(row) -> str:
        return f"{_line(row.statement)} (threshold: {_line(row.threshold)})"

    def key(row) -> tuple:
        return row.statement, row.kind, row.threshold, row.check, row.final, row.sha256

    found = []
    for row in new.acceptance:
        before = old.row(row.row)
        if before is None or key(before) != key(row):
            found.append((row.row, say(before) if before else "-", say(row)))
    return found + [(row.row, say(row), "removed") for row in old.acceptance
                    if new.row(row.row) is None]


def change_text(change: st.Decision, old: Plan, new: Plan, who: str) -> list[str]:
    """What differs, as the owner reads it on the pull request and later in the record."""
    proposal = change.proposal
    words = change.detail.replace(EDITED, "(an edit of the request)")
    lines = [f"{who} wrote:", "", quoted(words), ""]
    if rows := row_changes(old, new):
        lines += ["| Row | Before | After | What the new check asserts |",
                  "| --- | --- | --- | --- |"]
        lines += [f"| {row} | {before} | {after} | "
                  f"{_line(new.row(row).asserts) if new.row(row) else '-'} |"
                  for row, before, after in rows]
        lines.append("")
        lines += [f"**Known gap.** {row}: {_line(new.row(row).gap)}\n" for row, _b, _a in rows
                  if new.row(row) and new.row(row).gap.strip()]
    if old.interfaces.strip() != new.interfaces.strip():
        lines += ["The interfaces change too: see the brief.", ""]
    again = sorted(name for name, how in proposal["components"].items() if how == "reopen")
    fresh = [c.name for c in new.components if old.component(c.name) is None]
    for names, what in ((again, "Built again, after having merged"), (fresh, "New"),
                        (proposal["dropped"], "No longer built")):
        if names:
            lines.append(f"- {what}: {', '.join(f'`{name}`' for name in names)}")
    return lines + ([""] if again or fresh or proposal["dropped"] else [])


class ChangeSteps:
    """Mixed into the daemon."""

    def change_of(self, target: str, slug: str) -> st.Decision | None:
        """The change the owner asked for that is being worked out, if there is one."""
        return self.store.active_decision(target, slug, WHOLE)

    # -- hearing the owner ---------------------------------------------------------------
    def heard(self, request: st.RequestState, hub, pull: int | None, since: str | None,
              head: str | None) -> Heard:
        """What the owner wrote on the request, and on `pull` since `since`. Nothing, if
        they have approved `head` after it: the last word counts."""
        owners = self.config.target(request.target).owners
        issue = hub.issue(request.issue)
        asked = intake.parse_request(issue) if issue else None
        on_issue, mark = self.new_words(request, hub, asked) if asked else ([], None)
        on_pull = hub.owner_words(pull, since, owners) if pull else []
        words = sorted([*on_pull, *on_issue])
        if words and head:
            approved = hub.approved(pull, head, owners)
            if approved and words[-1][0] <= approved:
                words = []
        return Heard(issue, asked, words, mark if on_issue else None, pull,
                     on_pull[-1][0] if on_pull else since)

    def listen_step(self, request: st.RequestState) -> bool:
        """While a feature is built, act on what the owner writes on its request."""
        change = self.change_of(request.target, request.slug)
        if change is not None:
            return self.change_step(request, change)
        _workshop, hub = self.sides(self.config.target(request.target))
        heard = self.heard(request, hub, None, None, None)
        if heard.issue and self.closed(request, heard.issue):
            return True
        return bool(heard.words) and self.take_words(request, None, heard)

    def take_words(self, request: st.RequestState, change: st.Decision | None, heard: Heard,
                   started: bool = False) -> bool:
        """Hand the owner's words to the planner: a new change, or more on the open one.
        `started` if they also start a stopped request again."""
        news = [body for _at, body in heard.words if not is_retry(body)]
        said = []
        if news:
            said.append("Working out what this changes. The build waits for it.")
            text = "\n\n".join(news)
            if change is None:
                number = len(self.store.decisions(request.target, request.slug)) + 1
                change = st.Decision(request.target, request.slug, WHOLE, number, CAUSE, text)
                self.amendment(change).unlink(missing_ok=True)
            else:
                draft = Draft(self.amendment(change))
                if draft.plan is not None:
                    draft.previous, draft.plan = draft.plan, None
                draft.problems, draft.attempted = [], None
                draft.save()
                change.detail = f"{change.detail}\n\n{text}"
                change.state, change.failures = st.D_NEW, 0
        with self.store.atomic():
            if len(news) < len(heard.words):
                started = self.release(request) or started
                said.insert(0, "Started again." if started else "Nothing is stopped.")
            if heard.pull and change and heard.pull == change.pr:
                change.seen = heard.seen
            elif heard.pull:
                request.seen = heard.seen
            if change:
                self.store.save_decision(change)
            self.store.save_request(request)
            if heard.mark:
                self.store.set_mark(self.heard_key(request), heard.mark)
            self.store.touch(request.target, request.slug, "change" if news else "reply",
                             f"#{request.issue}@{heard.words[-1][0]}")
            self.tell_owner(request, " ".join(said), decision=False)
        self.note(request, "the owner asked for a change" if news else "the owner started it again")
        return True

    def release(self, request: st.RequestState) -> bool:
        """Put back in the queue each component that waits for the owner with nothing to
        approve. Call it inside the `atomic()` block that saves why."""
        found = False
        for state in self.store.components(request.target, request.slug):
            if state.state != st.DECISION:
                continue
            decision = self.store.active_decision(state.target, state.slug, state.component)
            if decision is not None:
                if decision.state != st.D_MANUAL:
                    continue
                decision.state = st.D_REPLACED
                self.store.save_decision(decision)
            state.state, state.attempts, state.blocks, state.review_failures = st.READY, 0, 0, 0
            state.note, found = "put back in the queue by the owner", True
            self.store.save(state)
        return found

    # -- the steps -----------------------------------------------------------------------
    def change_step(self, request: st.RequestState, change: st.Decision) -> bool:
        target = self.config.target(request.target)
        _workshop, hub = self.sides(target)
        feature = self.load_feature(target, request.slug)
        if feature is None:
            return False
        shown = change.state == st.D_OPEN
        if shown:
            pull = hub.pull(change.pr)
            if pull is None:
                return False
            if pull["merged"]:
                return self.change_taken(request, change, feature)
            if pull["state"] != "open":
                return self.end_change(request, change, "The change was not taken. The brief "
                                       "stays as it was.")
        heard = self.heard(request, hub, change.pr if shown else None, change.seen,
                           change.head if shown else None)
        if heard.issue and self.closed(request, heard.issue):
            return True
        if heard.words:
            return self.take_words(request, change, heard)
        draft = Draft(self.amendment(change))
        if change.state != st.D_NEW and (
                draft.plan is None or change.proposal["base"] != self.plan_digest(feature)):
            # The draft was lost, or a decision that was in hand changed the plan under it.
            draft.previous, draft.plan = draft.plan or draft.previous, None
            draft.save()
            change.state = st.D_NEW
            self.store.save_decision(change)
            return True
        if change.state == st.D_NEW:
            return self.plan_change(request, change, feature, draft, heard.asked)
        if change.state == st.D_AMENDING:
            return self.write_change(request, change, feature, draft)
        if not self.sides(target)[0].repo.is_ancestor(feature.tip, change.head):
            return self.open_change(request, change, feature, draft, announce=False)
        if not hub.approved(change.pr, change.head, target.owners):
            return False
        verdict = self._gate(target, change.pr)
        if verdict.get("state") == "green" and verdict.get("merged"):
            return self.change_taken(request, change, feature)
        if verdict.get("state") == "failed":
            return self.give_up(request, change, "the gate refused it: "
                                + "; ".join(str(r) for r in verdict.get("reasons") or []))
        return False

    def plan_digest(self, feature) -> str:
        text = self.sides(feature.target)[0].repo.read(feature.tip, plan_path(feature.slug)) or b""
        return hashlib.sha256(text).hexdigest()

    def merged_components(self, feature) -> set[str]:
        """The components the feature branch holds. One that owns no row leaves no check
        there to find it by, so for that the daemon's own record counts."""
        return {c.name for c in feature.plan.components if self.promoted(feature, c.name) or (
            not c.rows and self.store.component(
                feature.target.name, feature.slug, c.name).state == st.MERGED)}

    def plan_change(self, request: st.RequestState, change: st.Decision, feature, draft: Draft,
                    asked: intake.Request | None) -> bool:
        """The planner says what the owner's words come to."""
        target, plan, contract = feature.target, feature.plan, feature.contract
        workshop, hub = self.sides(target)
        approved, merged = draft_from_plan(plan), self.merged_components(feature)
        whole = self.draft(request)  # what the brief was written from
        waiting = {d.number: d for d in self.store.decisions(request.target, request.slug)
                   if d.component != WHOLE and d.state in (st.D_OPEN, st.D_MANUAL)}
        text = asked.text() if asked else whole.request or ""
        prompt = planner_prompt(
            contract, plan.kind, text, said=[body for _at, body in whole.said],
            others=self.other_plans(request) or None, problems=draft.problems or None,
            attempted=draft.attempted,
            change={"approved": approved, "merged": sorted(merged), "words": change.detail,
                    "rowless": sorted(n for n in merged if not plan.component(n).rows),
                    "stopped": [self.stopped_line(d) for d in waiting.values()],
                    "earlier": self.earlier(change), "proposal": draft.previous})
        view = (target, workshop, hub, feature.tip, contract)
        result = self.planner_run(request, view, "plan", "plan", prompt=prompt,
                                  schema=CHANGE_SCHEMA, outcomes=CHANGE_OUTCOMES)
        if result is None:
            return False  # the vendor's queue is parked
        if not result.ok:
            return self.fail_change(request, change, f"The planner gave no answer "
                                    f"({result.failure}): {result.summary}")
        if self.scanner.scan(result.text, "the planner's answer"):
            return self.give_up(request, change, "the planner's output held a credential, so it "
                                "was discarded.")
        answer = result.detail
        if answer["outcome"] == "reply" and str(answer.get("reply") or "").strip():
            change.proposal = {"summary": str(answer["reply"]).strip()[:3000]}
            return self.end_change(request, change, change.proposal["summary"], st.D_DISMISSED)
        if answer["outcome"] == "decision" and answer.get("decision") in waiting:
            return self.pass_on(request, change, waiting[answer["decision"]])
        if answer["outcome"] != "change":
            return self.again(request, change, draft, None, [
                "`reply` is empty." if answer["outcome"] == "reply" else
                "`decision` must be the number of a decision that waits for the owner."])

        wanted = normalise(answer)
        # The factory replaces the plan's own checks, so listing one there says nothing.
        own = {a.final for a in plan.acceptance} | {row["final"] for row in wanted["rows"]}
        blast = wanted["blast_radius"]
        blast["changed_tests"] = [p for p in blast["changed_tests"] if p not in own]
        rebuild = [str(name).strip() for name in answer.get("rebuild") or []]
        existing = set(workshop.repo.files(feature.tip)) - {a.final for a in plan.acceptance}
        problems = [*check_draft(wanted, plan.kind, contract, existing),
                    *change_problems(approved, wanted, merged, rebuild)]
        what = " ".join(str(answer.get("what") or "").split())[:200]
        if not what:
            problems.append("`what` is empty.")
        if problems:
            return self.again(request, change, draft, wanted, problems)
        wanted["set_aside"] = approved["set_aside"]
        draft.adopt(wanted, text)
        draft.answers = approved["answers"]
        self.keep_checks(draft, feature, approved, merged, what)
        draft.save()
        change.proposal = {"summary": what, "base": self.plan_digest(feature), "rebuild": rebuild,
                           "instruction": str(answer.get("instruction") or "").strip()[:3000],
                           "components": {}, "dropped": []}
        change.state, change.failures = st.D_AMENDING, 0
        self.store.save_decision(change)
        self.note(request, f"decision D{change.number}: {what}")
        return True

    def keep_checks(self, draft: Draft, feature, approved: dict, merged: set[str],
                    what: str) -> None:
        """Give each row that stands its approved check, and the author of a check that has
        to change the old one to start from."""
        repo, same = self.sides(feature.target)[0].repo, unchanged_rows(approved, draft.plan)
        for acceptance in feature.plan.acceptance:
            row = acceptance.row
            if row in same:
                self.keep_check(draft, repo, feature.tip, acceptance)
                if acceptance.component not in merged:
                    # Written for the vendor that would build it. If that changes, so must it.
                    draft.authors[row] = self.check_author(approved, acceptance.component,
                                                           feature.contract)
            elif row not in draft.checks and row not in draft.rejected \
                    and any(r["id"] == row for r in draft.plan["rows"]):
                draft.rejected[row] = (repo.read(feature.tip, acceptance.staged)
                                       or b"").decode("utf-8", "replace")
                draft.feedback[row] = (
                    f"It was right for the row as it was: {acceptance.statement} (threshold: "
                    f"{acceptance.threshold}). The owner has changed that: {what}")

    def check_author(self, plan: dict, component: str, contract) -> str:
        """The vendor that writes a component's checks under a plan."""
        builder = self.config.routes[f"build.{draft_class(plan, component, contract)}"].harness
        return self.config.routes[judge_job("acceptance", builder)].harness

    def write_change(self, request: st.RequestState, change: st.Decision, feature,
                     draft: Draft) -> bool:
        """Have the checks the change needs written, tried and read back."""
        def progress(text: str) -> None:
            change.failures = 0
            self.store.save_decision(change)
            self.note(request, f"decision D{change.number}: {text}")

        job = Job(feature.target, request.slug, WHOLE, feature.tip, feature.contract, draft,
                  fail=lambda what: self.fail_change(request, change, what),
                  stop=lambda why: self.give_up(request, change, why),
                  progress=progress, log=lambda text: self.note(request, text),
                  replan=lambda problems: self.again(request, change, draft, draft.plan, problems),
                  change=change.proposal["summary"])
        moved = self.check_step(job)
        return self.open_change(request, change, feature, draft) if moved is None else moved

    def open_change(self, request: st.RequestState, change: st.Decision, feature, draft: Draft,
                    announce: bool = True) -> bool:
        """Open, or bring up to date, the pull request that makes the change."""
        workshop, hub = self.sides(feature.target)
        repo, plan, slug, proposal = workshop.repo, feature.plan, request.slug, change.proposal
        merged = self.merged_components(feature)
        problems = change_problems(draft_from_plan(plan), draft.plan, merged, proposal["rebuild"])
        text = plan_document(draft.with_translations(), slug, plan.request, plan.kind, draft.checks)
        try:
            wanted = load_plan(text, slug, feature.contract)
        except PlanError as err:
            problems += err.problems
        if problems:  # a component that was in hand may have merged since it was planned
            return self.again(request, change, draft, draft.plan, problems)
        proposal["components"] = touched(plan, wanted, merged, proposal["rebuild"],
                                         feature.contract)
        proposal["dropped"] = [c.name for c in plan.components if wanted.component(c.name) is None]

        files = {plan_path(slug): text, brief_path(slug): render_brief(wanted)}
        files |= {a.staged: draft.checks[a.row] for a in wanted.acceptance}
        existing = repo.files(feature.tip)
        removed = [path for path in existing
                   if path.startswith(acceptance_dir(slug)) and path not in files]
        stands = {a.final for a in wanted.acceptance
                  if (old := plan.row(a.row)) and (old.final, old.sha256) == (a.final, a.sha256)}
        removed += [a.final for a in plan.acceptance if a.final in existing
                    and a.final not in stands]
        log = repo.read(feature.tip, decisions_path(slug))
        files[decisions_path(slug)] = "\n".join([
            (log.decode("utf-8", "replace") if log else f"# Decisions: {plan.title or slug}\n")
            .rstrip("\n"), "", f"### D{change.number}: {proposal['summary']}", "",
            *change_text(change, plan, wanted, "The owner"),
            "Taken by the owner's approval of the pull request that added this entry."]) + "\n"
        body = "\n".join([
            f"**{proposal['summary']}**", "", *change_text(change, plan, wanted, "You"),
            "**Approve this pull request to make the change.** To alter it, comment here or on "
            "the request. To leave the brief as it was, close it. The build waits until then.", "",
            f"The brief as it will be is `{brief_path(slug)}` here."]) + "\n"
        title = f"Change D{change.number}: {proposal['summary']}"[:140]
        commit = workshop.commit(tree_with(repo, feature.tip, files, removed), feature.tip,
                                 f"{title}\n\nRequest #{request.issue}.\n")
        if self.scanner.scan_commit(repo, feature.tip, commit) \
                or self.scanner.scan(body, "the change"):
            return self.give_up(request, change, "it held a credential, so nothing was pushed.")
        branch = feature.target.work_branch(slug, f"decision-{change.number}")
        workshop.push(commit, branch)
        number = hub.ensure_pr(branch, feature.branch, title, body)
        hub.update_pr(number, body, title)
        if number != change.pr:
            change.seen = None
        change.pr, change.head, change.state = number, commit, st.D_OPEN
        with self.store.atomic():
            self.store.save_decision(change)
            if announce:
                self.tell_owner(request, f"{proposal['summary']}\n\nApprove #{number} to make "
                                "this change. The build waits for you.")
        self._gate(feature.target, number)  # reports the check; it cannot merge yet
        self.note(request, f"change D{change.number} is open as #{number}")
        return True

    # -- how one ends --------------------------------------------------------------------
    def again(self, request: st.RequestState, change: st.Decision, draft: Draft,
              attempted: dict | None, problems: list[str]) -> bool:
        """Back to the planner with what was wrong with its answer."""
        draft.attempted, draft.problems, draft.plan = attempted, problems, None
        draft.save()
        change.state = st.D_NEW
        return self.fail_change(request, change, "The change cannot be used: " + " ".join(problems))

    def fail_change(self, request: st.RequestState, change: st.Decision, what: str) -> bool:
        change.failures += 1
        self.note(request, f"decision D{change.number}: {what[:300]}")
        if change.failures >= MAX_FAILURES:
            return self.give_up(request, change, what[:1500])
        self.store.save_decision(change)
        return True

    def give_up(self, request: st.RequestState, change: st.Decision, why: str) -> bool:
        return self.end_change(request, change, "The factory could not make this change, and goes "
                               f"on with the brief as approved. To try again, comment.\n\n{why}")

    def end_change(self, request: st.RequestState, change: st.Decision, said: str,
                   state: str = st.D_REPLACED) -> bool:
        """Go on with the brief as it was."""
        workshop, _hub = self.sides(self.config.target(request.target))
        change.state = state
        if change.pr:
            workshop.delete(self.config.target(request.target).work_branch(
                request.slug, f"decision-{change.number}"))
        with self.store.atomic():
            self.store.save_decision(change)
            if change.pr:
                self.store.queue(request.target, "close", change.pr)
                self.store.queue(request.target, "unlabel", request.issue, DECISION_LABEL)
            self.tell_owner(request, said, decision=False)
        self.note(request, f"decision D{change.number} ended with the brief as it was")
        return True

    def pass_on(self, request: st.RequestState, change: st.Decision,
                decision: st.Decision) -> bool:
        """The owner's words answer a decision a component waits on: it is taken up again."""
        self.amendment(decision).unlink(missing_ok=True)
        if decision.proposal:
            decision.reply = change.detail
        else:
            decision.detail += f"\n\nThe owner then wrote:\n\n{change.detail}"
        decision.state, decision.failures = st.D_NEW, 0
        change.proposal = {"summary": f"It answered decision D{decision.number}."}
        with self.store.atomic():
            self.store.save_decision(decision)
            self.end_change(request, change, f"Taken as your answer to decision "
                            f"D{decision.number}.", st.D_DISMISSED)
        return True

    def change_taken(self, request: st.RequestState, change: st.Decision, feature) -> bool:
        """The owner approved the change and it has merged."""
        target, proposal = feature.target, change.proposal
        workshop, hub = self.sides(target)
        workshop.delete(target.work_branch(request.slug, f"decision-{change.number}"))
        if request.acceptance_pr and request.state == st.R_ACCEPTANCE:
            hub.update_pr(request.acceptance_pr, OUTDATED)
        for name in proposal["dropped"]:
            workshop.delete(target.work_branch(request.slug, name))
        whole, draft = self.draft(request), Draft(self.amendment(change))
        if draft.request and whole.request != draft.request:
            whole.request = draft.request  # what the builders are shown from now on
            whole.save()
        self.refresh_target(target, force=True)
        change.state = st.D_MERGED
        request.state, request.head = st.R_BUILDING, None
        request.failures, request.note = 0, f"the brief was changed (#{change.pr})"
        with self.store.atomic():
            self.store.save_decision(change)
            self.store.save_request(request)
            self.store.touch(request.target, request.slug, "change", f"#{change.pr}")
            self.store.queue(request.target, "unlabel", request.issue, DECISION_LABEL)
            for state in self.store.components(request.target, request.slug):
                how = "drop" if state.component in proposal["dropped"] \
                    else proposal["components"].get(state.component)
                self.settle_decision(state, how)
                if how == "drop":
                    if state.pr:
                        self.store.queue(request.target, "close", state.pr)
                    self.store.drop_component(state)
                elif how:
                    self.send_to_builder(state, how, proposal)
        self.note(request, f"the owner took change D{change.number} (#{change.pr})")
        return True

    def settle_decision(self, state: st.ComponentState, how: str | None) -> None:
        """A decision a component waited on was about the brief as it was. It is over if the
        change touches the component, and otherwise is recommended again on the new brief."""
        decision = self.store.active_decision(state.target, state.slug, state.component)
        if decision is None:
            return
        if how:
            if decision.pr:
                self.store.queue(state.target, "close", decision.pr)
            decision.state = st.D_REPLACED
        elif decision.state in (st.D_AMENDING, st.D_OPEN):
            self.amendment(decision).unlink(missing_ok=True)
            decision.state, decision.proposal, decision.reply = st.D_NEW, None, None
        self.store.save_decision(decision)

    def send_to_builder(self, state: st.ComponentState, how: str, proposal: dict) -> None:
        started = state.state != st.READY or state.attempts or state.head
        if how == "reopen":
            state.pr, state.head = None, None
            where = ("This component had merged and is built again for it. Its code is in the "
                     "working directory. Change only what this needs.")
        elif how == "again" and state.head:
            where = "What was written for this component so far is in the working directory."
        else:
            state.head, where = None, "The component starts again from the feature branch."
        state.state, state.attempts, state.blocks, state.review_failures = st.READY, 0, 0, 0
        state.note = "the owner changed the brief"
        if started:
            state.feedback = "\n\n".join(x for x in (
                f"{CHANGED}: {proposal['summary']}", proposal["instruction"], where) if x)
        self.store.save(state)

    # -- for the planner -----------------------------------------------------------------
    def stopped_line(self, decision: st.Decision) -> str:
        proposal = decision.proposal or {}
        options = "; ".join(f"{n}. {option['label']}" for n, option
                            in enumerate(proposal.get("options") or [], 1))
        return (f"D{decision.number}, component `{decision.component}`: "
                f"{proposal.get('summary') or decision.detail[:600]}"
                + (f" Options: {options}. The recommended one is "
                   f"{proposal['recommendation'] + 1}." if options else ""))

    def earlier(self, change: st.Decision) -> list[str]:
        """What the owner asked for before on this feature, and what came of it."""
        found = []
        for other in self.store.decisions(change.target, change.slug):
            if other.component != WHOLE or other.id == change.id:
                continue
            what = (other.proposal or {}).get("summary") or "it could not be worked out"
            came = {st.D_DISMISSED: "You replied", st.D_MERGED: "The plan was changed"}.get(
                other.state, "Not made")
            found.append(f"They wrote:\n\n{quoted(other.detail)}\n\n{came}: {what}")
        return found
