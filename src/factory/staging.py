"""Staged requests: a design, and then one ordinary request after another (section 2.1.1).

The owner approves the design once and a short brief for each stage. A stage is filed as a
request of its own when the one before it has landed, so it is planned from the code as it
then is and with what the earlier stages taught. Whatever holds for a request holds for it:
the owner can comment on it, change it, call a council on it or close it.

    drafting -> brief (the design pull request) -> building (one stage after another) -> done
                  ^------------- the owner comments, or a stage's planner ------------'
                                 finds that the design has to change
"""

from __future__ import annotations

import json

from factory import intake
from factory import store as st
from factory.brief import fold
from factory.design import (
    check_design,
    design_card,
    design_path,
    keep_begun,
    normalise_design,
    render_design,
    stage_request,
)
from factory.intake import STAGED
from factory.planning import Draft, check_draft, normalise
from factory.prompts import DESIGN_SCHEMA, PLAN_SCHEMA, with_outcome

WITHDRAWN = "its design is being revised"  # the note of a stage whose planner asked for that
OPEN, LANDED, CLOSED, DROPPED = "open", "landed", "closed", "dropped"  # a stage that was filed
MAX_BODY = 60_000  # GitHub allows 65,536 characters
DESIGN_FOOTER = ("**Approve this pull request to accept the design.** Nothing is built from it "
                 "alone: each stage gets a short brief to approve when its turn comes. To change "
                 "anything, or to ask about it, comment here or on the request.\n\n")


class StagingSteps:
    """Mixed into the daemon."""

    # -- what a planner is asked for, by kind ----------------------------------------------
    def plan_schema(self, request: st.RequestState, draft: Draft | None = None) -> dict:
        """The shape of a planner's answer. With `draft` it may also reply to the owner, if
        there is a design they wrote about, or find that a stage's design has to change."""
        if request.kind == STAGED:
            return with_outcome(DESIGN_SCHEMA, "reply") if draft and draft.previous \
                else DESIGN_SCHEMA
        return with_outcome(PLAN_SCHEMA, "redesign") if draft and self.may_withdraw(request) \
            else PLAN_SCHEMA

    def may_withdraw(self, request: st.RequestState) -> bool:
        """Whether a stage's planner may ask for another design. It may once: if the stage
        came back as it was, whoever revised the design has answered it."""
        found = self.stage_of(request)
        return found is not None and not any(
            e.get("withdrawn") and e["stage"] == found[1]["stage"] for e in self.filed(found[0]))

    def shaped(self, request: st.RequestState, answer: dict) -> dict:
        if request.kind != STAGED:
            return normalise(answer)
        return keep_begun(normalise_design(answer), self.begun(request))

    def plan_problems(self, request: st.RequestState, view, plan: dict) -> list[str]:
        _target, workshop, _hub, tip, contract = view
        if request.kind == STAGED:
            return check_design(plan, contract, self.begun(request))
        return check_draft(plan, request.kind, contract, set(workshop.repo.files(tip)))

    @staticmethod
    def size_of(plan: dict) -> str:
        if "stages" in plan:
            return f"{len(plan['stages'])} stage(s)"
        return f"{len(plan['components'])} component(s), {len(plan['rows'])} row(s)"

    # -- where the stages stand ------------------------------------------------------------
    @staticmethod
    def _stages_key(request: st.RequestState) -> str:
        return f"stages:{request.target}/{request.slug}"

    def filed(self, request: st.RequestState) -> list[dict]:
        """Every stage filed so far, oldest first: its `stage`, `issue`, `slug` and `state`."""
        return json.loads(self.store.mark(self._stages_key(request)) or "[]")

    def save_filed(self, request: st.RequestState, filed: list[dict]) -> None:
        self.store.set_mark(self._stages_key(request), json.dumps(filed))

    def begun(self, request: st.RequestState) -> list[dict]:
        """The stages that have landed or are being built, which a new design has to keep."""
        return [entry["stage"] for entry in self.filed(request)
                if entry["state"] in (LANDED, OPEN)]

    def stage_of(self, request: st.RequestState) -> tuple[st.RequestState, dict] | None:
        """The staged request that a request is a stage of, and its entry there."""
        parent = self.store.mark(f"stage-of:{request.target}/{request.issue}")
        whole = self.store.request(request.target, int(parent)) if parent else None
        entry = next((e for e in self.filed(whole) if e["issue"] == request.issue), None) \
            if whole else None
        return (whole, entry) if entry else None

    def stage_note(self, request: st.RequestState) -> str:
        """What a planner is told of the stages, on the whole request or on one of them."""
        if request.kind == STAGED:
            lines = [f"- `{e['stage']['name']}` (#{e['issue']}): " + (
                        f"landed. Its brief and decisions are in `specs/{e['slug']}/`."
                        if e["state"] == LANDED else "being built now.")
                     for e in self.filed(request) if e["state"] in (LANDED, OPEN)]
            return "\n".join(lines)
        found = self.stage_of(request)
        if found is None:
            return ""
        whole, entry = found
        stages = self.draft(whole).plan or self.draft(whole).previous or {"stages": []}
        names = [stage["name"] for stage in stages["stages"]]
        at = names.index(entry["stage"]["name"]) + 1 if entry["stage"]["name"] in names else 1
        landed = [f"`specs/{e['slug']}/`" for e in self.filed(whole) if e["state"] == LANDED]
        return (f"This request is stage {at} of {len(names) or at} of a larger work. The owner "
                f"approved its design: `{design_path(whole.slug)}`. Read it before anything else."
                + (" Then read the briefs and decisions of the stages that have landed, and the "
                   f"code they left: {', '.join(landed)}." if landed else ""))

    # -- the design pull request -----------------------------------------------------------
    def reply_on_design(self, request: st.RequestState, draft: Draft, reply: str) -> bool:
        """The owner asked something that changes nothing: the design stands."""
        if not reply:
            draft.problems, draft.attempted = ["`reply` is empty."], None
            draft.save()
            return self.fail_request(request, "The planner's reply was empty.")
        draft.plan, draft.previous = draft.previous, None
        draft.said, draft.comments = draft.said + draft.comments, []
        draft.problems, draft.attempted, draft.reply = [], None, reply
        draft.save()
        return self.post_reply(request, draft)

    def post_reply(self, request: st.RequestState, draft: Draft) -> bool:
        """Say it, and go back to where the design stood before the owner asked."""
        _workshop, hub = self.sides(self.config.target(request.target))
        pull = hub.pull(request.brief_pr) if request.brief_pr else None
        if pull is not None and (pull["merged"] or pull["state"] == "open"):
            request.state = st.R_BUILDING if pull["merged"] else st.R_BRIEF
        request.failures, request.note = 0, "the planner answered the owner"
        with self.store.atomic():
            self.store.save_request(request)
            self.tell_owner(request, draft.reply[:3000], decision=False)
        self.note(request, request.note)
        return True

    def open_design(self, request: st.RequestState, draft: Draft) -> bool:
        """Offer the design as it stands, on top of the trunk as it stands. Safe to repeat."""
        view = self.trunk_view(request)
        if view is None:
            return True
        target, workshop, hub, tip, _contract = view
        repo, path = workshop.repo, design_path(request.slug)
        plan = draft.with_translations()
        text = render_design(plan, request.issue)
        there = repo.read(tip, path)
        if there is not None and there.decode("utf-8", "replace") == text:
            return self.design_taken(request)  # approved already, or changed back
        blob = repo.run("hash-object", "-w", "--stdin", stdin=text.encode()).stdout
        tree = repo.build_tree(repo.tree(tip), [("100644", blob.decode().strip(), path)])
        work = target.work_branch(request.slug, "design")
        title = f"Design: {plan['title']}"
        again = request.state == st.R_BRIEF  # only the trunk moved
        commit = workshop.commit(tree, tip, f"{title}\n\nRequest #{request.issue}.\n")
        landed = sum(e["state"] == LANDED for e in self.filed(request))
        body = design_card(plan, landed) + "\n" + DESIGN_FOOTER
        whole = fold("The whole design", text)
        body += whole if len(body) + len(whole) < MAX_BODY \
            else f"The whole design is `{path}`, in this pull request's files.\n"
        if self.scanner.scan_commit(repo, tip, commit) or self.scanner.scan(body, "the design"):
            self.stop_request(request, "The design held a credential, so nothing was pushed and "
                              "the request was stopped.")
            return True
        workshop.push(commit, work)
        number = hub.ensure_pr(work, target.trunk, title, body)
        hub.update_pr(number, body, title)
        if number != request.brief_pr:
            request.seen = None  # a new pull request: nothing on it has been read yet
        request.brief_pr, request.state, request.head = number, st.R_BRIEF, commit
        request.failures, request.note = 0, "the design is open"
        with self.store.atomic():
            self.store.save_request(request)
            if not again:
                self.tell_owner(request, f"The design is ready for you: #{number}. Approve it, "
                                "or comment on it to change it or to ask about it.",
                                decision=False)
        self._gate(target, number)  # reports the check; it cannot merge yet
        self.note(request, "the design is on the trunk's new tip" if again
                  else f"design opened as #{number}")
        return True

    def design_waits(self, request: st.RequestState, workshop, target) -> bool:
        """The design is not approved yet. GitHub merges only what holds the trunk's tip."""
        tip = workshop.tip(target.trunk)
        if tip is None or workshop.repo.is_ancestor(tip, request.head):
            return False
        return self.open_design(request, self.draft(request))

    def design_missed(self, request: st.RequestState) -> bool:
        """The trunk moved between the owner's approval and the merge."""
        old = request.head
        self.open_design(request, self.draft(request))
        if request.state == st.R_BRIEF and request.head != old:
            self.tell_owner(request, "Something else landed just as you approved the design, and "
                            f"GitHub counts an approval for one commit only. #{request.brief_pr} "
                            "is up to date again: please approve it once more.", decision=False)
        return True

    def design_taken(self, request: st.RequestState, approved: bool = False) -> bool:
        """The design is on the trunk. A stage the owner had closed is open to be filed."""
        target = self.config.target(request.target)
        workshop, _hub = self.sides(target)
        workshop.delete(target.work_branch(request.slug, "design"))
        self.refresh_target(target, force=True)
        filed = [{**e, "state": DROPPED} if e["state"] == CLOSED else e
                 for e in self.filed(request)]
        request.state, request.failures = st.R_BUILDING, 0
        request.note = "the design was approved" if approved else "the design stands"
        with self.store.atomic():
            self.save_filed(request, filed)
            if approved:
                self.store.touch(request.target, request.slug, "gate1", f"#{request.brief_pr}")
            self.store.save_request(request)
        self.note(request, f"the owner approved the design (#{request.brief_pr})" if approved
                  else request.note)
        return True

    # -- one stage after another -----------------------------------------------------------
    def drop_stages(self, request: st.RequestState) -> list[int]:
        """The owner closed the whole request. The issue of the stage in hand, to close too.
        If the request is started again, that stage is filed anew."""
        filed = self.filed(request)
        going = [e for e in filed if e["state"] == OPEN]
        for entry in going:
            entry["state"] = CLOSED
        self.save_filed(request, filed)
        return [entry["issue"] for entry in going]

    def stages_step(self, request: st.RequestState) -> bool:
        """Follow the stage in hand, and file the next one when it has landed."""
        _workshop, hub = self.sides(self.config.target(request.target))
        issue = hub.issue(request.issue)
        if issue is None:
            return False
        if self.closed(request, issue):
            return True
        asked, draft = intake.parse_request(issue), self.draft(request)
        words, mark = self.new_words(request, hub, asked)
        if words:
            return self.redesign(request, draft, words, "Reading this against the design.",
                                 mark, asked.text())
        filed = self.filed(request)
        last = filed[-1] if filed else None
        if last is not None and last["state"] in (OPEN, CLOSED):
            stage = self.store.request(request.target, last["issue"])
            if stage.state == st.R_DONE:
                return self.stage_landed(request, draft, filed)
            if stage.state != st.R_STOPPED:
                last["state"], was = OPEN, last["state"]
                if was != OPEN:
                    self.save_filed(request, filed)  # the owner started it again
                return was != OPEN
            if stage.note == WITHDRAWN:
                why = self.store.mark(f"redesign:{stage.target}/{stage.issue}") or ""
                last["state"], last["withdrawn"] = DROPPED, True
                return self.redesign(
                    request, draft, [
                        (f"stage #{stage.issue}", f"The planner of stage `{last['stage']['name']}` "
                         f"says that the design has to change first: {why}")],
                    f"Stage \"{last['stage']['title']}\" cannot be built on the design as it is: "
                    f"{why}\n\nRevising the design. You will be asked to approve the change.",
                    filed=filed)
            if last["state"] == OPEN and (hub.issue(stage.issue) or {}).get("state") == "closed":
                last["state"] = CLOSED
                with self.store.atomic():
                    self.save_filed(request, filed)
                    self.tell_owner(request, f"#{stage.issue} was closed, so the stages after it "
                                    "wait. Say here what should be different, or reopen it and "
                                    "comment `retry` there.", decision=False)
                return True
            return False
        done = sum(e["state"] == LANDED for e in filed)
        if done < len(draft.plan["stages"]):
            return self.file_stage(request, draft.plan, done + 1, filed, hub)
        request.state, request.note = st.R_DONE, f"all {done} stages have landed"
        with self.store.atomic():
            self.store.save_request(request)
            self.tell_owner(request, f"All {done} stages have landed.", decision=False)
            self.store.queue(request.target, "unlabel", request.issue, "decision-needed")
            self.store.queue(request.target, "close", request.issue)
        self.note(request, request.note)
        return True

    def redesign(self, request: st.RequestState, draft: Draft, words: list[tuple[str, str]],
                 said: str, mark: str | None = None, text: str | None = None,
                 filed: list[dict] | None = None) -> bool:
        """Have the planner read the design again with `words`. The stage in hand goes on."""
        draft.revise(words, request=text)
        draft.save()
        request.state, request.note = st.R_DRAFTING, "the design is read again"
        with self.store.atomic():
            if filed is not None:
                self.save_filed(request, filed)
            if mark is not None:
                self.act_on_words(request, words, mark, "revision", said)
            else:
                self.store.save_request(request)
                self.tell_owner(request, said, decision=False)
        return True

    def file_stage(self, request: st.RequestState, design: dict, number: int, filed: list[dict],
                   hub) -> bool:
        """File one stage as a request. The issue is looked for first, in case the daemon was
        stopped between filing it and writing that down."""
        stage, total = design["stages"][number - 1], len(design["stages"])
        marker = f"<!-- factory:stage {request.target} #{request.issue}.{len(filed) + 1} -->"
        title = f"{stage['title']} (stage {number}/{total})"
        body = stage_request(design, number, request.slug, request.issue, request.target)
        issue = hub.find_issue(marker, intake.REQUEST_LABEL) \
            or hub.open_issue(title, f"{marker}\n\n{body}", [intake.REQUEST_LABEL])
        if issue is None:
            return False
        asked = intake.parse_request({"number": issue, "title": title, "body": body})
        state = st.RequestState(request.target, issue, intake.slug_for(stage["title"], issue),
                                stage["kind"])
        request.note = f"stage {number} of {total} is #{issue}"
        with self.store.atomic():
            self.take_on(state, asked)
            self.store.set_mark(f"stage-of:{state.target}/{issue}", str(request.issue))
            self.save_filed(request, [*filed, {"stage": stage, "issue": issue,
                                               "slug": state.slug, "state": OPEN}])
            self.store.save_request(request)
            self.tell_owner(request, f"Stage {number} of {total} is #{issue}: {stage['title']}. "
                            "Its brief will be there for you to approve.", decision=False)
        self.note(request, request.note)
        return True

    def stage_landed(self, request: st.RequestState, draft: Draft, filed: list[dict]) -> bool:
        last = filed[-1]
        last["state"] = LANDED
        done, stage = sum(e["state"] == LANDED for e in filed), last["stage"]
        request.note = f"stage {done} has landed"
        with self.store.atomic():
            self.save_filed(request, filed)
            self.store.save_request(request)
            self.tell_owner(request, f"Stage {done} of {len(draft.plan['stages'])} has landed: "
                            f"{stage['title']}." + (f"\n\nTry it: {stage['try']}"
                                                    if stage["try"] else ""), decision=False)
        self.note(request, request.note)
        return True

    def withdraw_stage(self, request: st.RequestState, draft: Draft, why: str) -> bool:
        """A stage's planner found that the design has to change. The whole request, which
        looks at its stage, takes it from here."""
        if not why:
            draft.problems, draft.attempted = ["`reason` is empty."], None
            draft.save()
            return self.fail_request(request, "The planner did not say what has to change.")
        request.state, request.note = st.R_STOPPED, WITHDRAWN
        with self.store.atomic():
            self.store.set_mark(f"redesign:{request.target}/{request.issue}", why[:2000])
            self.store.save_request(request)
            self.tell_owner(request, f"The design has to change before this can be built: "
                            f"{why[:2000]}\n\nIt goes on there, and this stage is filed again.",
                            decision=False)
            self.store.queue(request.target, "close", request.issue)
        self.note(request, "the planner says the design has to change")
        return True
