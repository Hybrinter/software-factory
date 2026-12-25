"""From a request to an approved brief (design sections 2.1 and 2.2).

These are the daemon's steps before Gate 1. Each step does one thing, usually one
agent run, and saves where it got to, so the daemon can stop between any two:

    new       -> the planner reads the request and the repository and drafts a plan
    questions -> an answer would change the plan, so the owner is asked on the issue
    drafting  -> a council plans on if the request asks for one, see `council.py`; the
                 acceptance author writes one check per row; the daemon shows each check
                 fails on the trunk; a fresh planner session says what each check
                 asserts without seeing its row; a third compares that with the row
    brief     -> the brief pull request is open and waits for the owner: Gate 1

What the owner writes on the request's issue is heard in every one of these states, see
`asking.py`. A check that does not fail on the trunk, or that does not say what its row
says, goes back to its author. What is still different after that is stated in the brief.
"""

from __future__ import annotations

import tempfile
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from factory import intake
from factory import store as st
from factory.agents import BUILDER_TOOLS
from factory.asking import DECISION_LABEL
from factory.brief import (
    brief_path,
    fold,
    plan_document,
    render_brief,
    render_card,
    staged_path,
)
from factory.config import RepoConfig, judge_job
from factory.contract import Contract
from factory.gate import read_contract
from factory.live import FAILED, PASSED, QUEUED, RUNNING, note_check
from factory.plan import PlanError, load_plan, plan_path
from factory.planning import Draft, draft_class
from factory.prompts import (
    AUTHOR_SCHEMA,
    COMPARE_SCHEMA,
    TRANSLATE_SCHEMA,
    author_prompt,
    compare_prompt,
    outcomes_of,
    planner_prompt,
    translate_prompt,
)
from factory.runner import check_workers, run_red

MAX_FAILURES = 3  # agent runs in a row that gave nothing usable, before the owner is told
MAX_AUTHOR_ROUNDS = 2  # times a check goes back to its author
MAX_CHECK_BYTES = 200_000
REVISED = "the owner changed the request while it was being planned"
NO_TARGET = "The request does not say which target it is for."
BRIEF_FOOTER = ("**Gate 1.** Approve this pull request to start the build. To change anything, "
                "comment here or on the request.{landing}\n\n")
LANDS_ALONE = " If every check then passes, it lands without asking you again."


def now_utc() -> str:
    """The time as GitHub writes it, for comparing with comment timestamps."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


@dataclass
class Job:
    """What the check-writing steps work on: a request's draft before Gate 1, or the
    amendment of one check for a decision after it. The steps are the same; who hears
    of a failure differs."""

    target: RepoConfig
    slug: str
    component: str  # "-" before Gate 1
    base: str  # the commit the checks are written against, and must fail on
    contract: Contract
    draft: Draft
    fail: Callable[[str], bool]  # an agent run gave nothing usable
    stop: Callable[[str], None]  # only the owner can move this on
    progress: Callable[[str], None]  # a step succeeded
    log: Callable[[str], None]
    replan: Callable[[list[str]], bool] | None = None  # the planner must hear of this
    change: str | None = None  # what the owner asked for, if the feature is being built


class CheckSteps:
    """Writing acceptance checks and showing they say what their rows say. Mixed into
    the daemon."""

    def check_step(self, job: Job) -> bool | None:
        """Do the next thing a draft's rows need. None when every row has a check that
        fails on the base, a back-translation and a comparison."""
        draft, rows = job.draft, job.draft.rows()
        for row in rows:
            # A revised plan can hand a component to the vendor that wrote its checks.
            author = self.config.routes[self.judge(job, row, "acceptance")].harness
            if draft.authors.get(row["id"], author) != author:
                draft.forget(row["id"])
                job.log(f"row {row['id']}: its component has another builder now, so its check "
                        "is written again")
        missing = [row for row in rows if row["id"] not in draft.checks]
        if missing:
            return self.author_step(job, missing)
        untested = [row for row in rows if row["id"] not in draft.preflight]
        if untested:
            return self.preflight_step(job, untested)
        untranslated = [row for row in rows if row["id"] not in draft.asserts]
        if untranslated:
            # One reader at a time; the other vendor's rows are next.
            stage = self.judge(job, untranslated[0], "translate")
            return self.translate_step(job, stage, [
                row for row in untranslated if self.judge(job, row, "translate") == stage])
        uncompared = [row for row in rows if row["id"] not in draft.verdicts]
        if uncompared:
            return self.compare_step(job, uncompared)
        return None

    def judge(self, job: Job, row: dict, what: str) -> str:
        """The route of `what`, `acceptance` or `translate`, for a row's check. It depends
        on who will build the row's component."""
        klass = draft_class(job.draft.plan, row["component"], job.contract)
        return judge_job(what, self.config.routes[f"build.{klass}"].harness)

    def send_back(self, job: Job, row: dict, why: str) -> bool:
        """Return a check to its author. False if it has been back too often already."""
        draft = job.draft
        rounds = draft.rounds.get(row["id"], 0)
        if rounds >= MAX_AUTHOR_ROUNDS:
            return False
        draft.rounds[row["id"]] = rounds + 1
        draft.feedback[row["id"]] = why
        draft.forget(row["id"], keep_text=True)
        job.log(f"row {row['id']}: the check goes back to its author: {why[:200]}")
        return True

    def author_step(self, job: Job, rows: list[dict]) -> bool:
        workshop, _hub = self.sides(job.target)
        draft, contract = job.draft, job.contract
        by_stage: dict[str, list[dict]] = {}
        for row in rows:
            by_stage.setdefault(self.judge(job, row, "acceptance"), []).append(row)
        concurrency = max(1, getattr(self, "concurrency", 1))
        # One run for each vendor: every run reads the repository again before it writes.
        batches = list(by_stage.items())
        base_tree = workshop.repo.tree(job.base)
        image = self._images(workshop.repo, contract, job.base)
        data = self.data_mounts(job.target, contract)

        def _run_batch(stage: str, batch: list[dict]):
            scratch = Path(tempfile.mkdtemp(prefix="factory-author-"))
            try:
                worktree = scratch / "work"
                workshop.repo.export(base_tree, worktree)
                for row in batch:
                    if row["id"] in draft.rejected:
                        path = worktree / row["final"]
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(draft.rejected[row["id"]], encoding="utf-8")
                feedback = {row["id"]: draft.feedback[row["id"]] for row in batch
                            if row["id"] in draft.feedback}
                env = {}
                if contract.environment.seed_env:
                    env[contract.environment.seed_env] = str(int(time.time()) % 2**31)
                result = self.run_agent(
                    job.target.name, job.slug, job.component, stage,
                    prompt=author_prompt(contract, draft.plan, batch, feedback, job.change),
                    schema=AUTHOR_SCHEMA, tools=BUILDER_TOOLS, worktree=worktree, env=env,
                    image=image,
                    cpus=contract.environment.cpus, memory_gb=contract.environment.memory_gb + 2,
                    data=data)
                if result is None:
                    return batch, None, {}, []
                written, absent = {}, []
                for row in batch:
                    path = worktree / row["final"]
                    if path.is_symlink() or not path.is_file() \
                            or not 0 < path.stat().st_size <= MAX_CHECK_BYTES:
                        absent.append(row["id"])
                        continue
                    text = path.read_bytes().decode("utf-8", "replace")
                    if text == draft.rejected.get(row["id"]):
                        absent.append(row["id"])  # sent back, and returned unchanged
                        continue
                    written[row["id"]] = text
                return batch, result, written, absent
            finally:
                self.discard(scratch)

        if len(batches) > 1 and concurrency > 1:
            with ThreadPoolExecutor(max_workers=min(len(batches), concurrency)) as pool:
                outcomes = list(pool.map(lambda b: _run_batch(b[0], b[1]), batches))
        else:
            outcomes = [_run_batch(stage, batch) for stage, batch in batches]

        leaks = []
        for _batch, result, written, _absent in outcomes:
            if result is None:
                continue
            leaks += self.scanner.scan(result.text, "the acceptance author's answer")
            for text in written.values():
                leaks += self.scanner.scan(text, "an acceptance check")
        if leaks:
            job.stop("The acceptance author's output held a credential, so it was discarded "
                     "and the work was stopped.")
            return True

        total_written: list[str] = []
        for batch, result, written, _absent in outcomes:
            if result is not None and result.ok and result.outcome != "cannot" and written:
                for row, text in written.items():
                    draft.checks[row] = text
                    draft.authors[row] = self.config.routes[
                        self.judge(job, batch[0], "acceptance")].harness
                    draft.rejected.pop(row, None)
                    draft.feedback.pop(row, None)
                    total_written.append(row)
        if total_written:
            draft.save()

        for _batch, result, _written, absent in outcomes:
            if result is None:
                continue
            if not result.ok:
                return job.fail("The acceptance author gave no result "
                                f"({result.failure}): {result.summary}")
            if result.outcome == "cannot":
                problem = "The acceptance author could not encode the rows as checks: " \
                    + result.summary
                # A row that cannot be encoded is a fault in the plan, so the planner hears it.
                return job.replan([problem]) if job.replan else job.fail(problem)
            if absent:
                return job.fail("The acceptance author did not write a new, usable file for "
                                f"{', '.join(absent)}.")
        if any(result is None for _batch, result, _written, _absent in outcomes):
            return bool(total_written)
        job.progress(f"checks written for {', '.join(total_written)}")
        return True

    def preflight_step(self, job: Job, rows: list[dict]) -> bool:
        """Show that each new check fails on the base, tried alone, as the gate will
        require. A check that passes already tests nothing, or is not collected."""
        repo = self.sides(job.target)[0].repo
        draft, contract = job.draft, job.contract
        runner = self._runners(repo, contract, job.base, data_root=job.target.data_dir())
        base_tree = repo.tree(job.base)
        tasks: list[tuple[dict, object, str]] = []
        for row in rows:
            judge = contract.check(row["check"])
            if judge.stage != "component" or judge.run is None:
                draft.preflight[row["id"]] = "not tried: the check does not run per component"
                continue
            blob = repo.run("hash-object", "-w", "--stdin",
                            stdin=draft.checks[row["id"]].encode()).stdout.decode().strip()
            tree = repo.build_tree(base_tree, [("100644", blob, row["final"])])
            tasks.append((row, judge, tree))

        workers = check_workers(contract, len(tasks))
        outcomes: dict[str, object] = {}
        with self.live.doing("proof") as progress:
            def attempt(row: dict, judge, tree: str):
                if progress:
                    note_check(row["id"], RUNNING, progress)
                outcome = run_red(runner, judge, tree)
                if progress:  # what is wanted here is a clean failure
                    note_check(row["id"], PASSED if outcome.failed_cleanly else FAILED, progress)
                return outcome

            for row, _judge, _tree in tasks if progress else ():
                note_check(row["id"], QUEUED, progress)
            if workers > 1:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futs = {row["id"]: pool.submit(attempt, row, judge, tree)
                            for row, judge, tree in tasks}
                    for row_id, fut in futs.items():
                        outcomes[row_id] = fut.result()
            else:
                for row, judge, tree in tasks:
                    outcomes[row["id"]] = attempt(row, judge, tree)

        for row, judge, _tree in tasks:
            outcome = outcomes[row["id"]]
            if outcome.failed_cleanly:
                draft.preflight[row["id"]] = "red"
                continue
            if not outcome.passed:
                draft.save()
                return job.fail(f"The check for row {row['id']} could not be tried: "
                                f"{'it timed out' if outcome.timed_out else outcome.error}")
            absent = "change" if job.change else "feature"
            why = (f"With this file at `{row['final']}` and the {absent} absent, the check "
                   f"`{judge.id}` still passes. Either the file is not collected by "
                   f"`{judge.run}`, or it asserts nothing the missing {absent} would fail.")
            if not self.send_back(job, row, why):
                draft.save()
                problem = (f"No check could be written for row {row['id']} that fails before "
                           f"the {absent} exists. {why}")
                if job.replan:  # the row or its path may be at fault, so the planner hears
                    return job.replan([problem])
                job.stop(problem)
                return True
        draft.save()
        job.progress("every new check fails, as it must for now")
        return True

    def translate_step(self, job: Job, stage: str, rows: list[dict]) -> bool:
        draft = job.draft
        files = {row["id"]: (row["final"], draft.checks[row["id"]]) for row in rows}
        result = self.run_agent(job.target.name, job.slug, job.component, stage,
                                prompt=translate_prompt(files), schema=TRANSLATE_SCHEMA)
        if result is None:
            return False
        said = {str(item.get("row")): " ".join(str(item.get("asserts", "")).split())[:600]
                for item in (result.detail.get("rows") or []) if isinstance(item, dict)} \
            if result.ok else {}
        if not all(said.get(row["id"]) for row in rows):
            return job.fail("The back-translation did not cover every row "
                            f"({result.failure or 'incomplete'}): {result.summary}")
        if self.scanner.scan(result.text, "the back-translation"):
            job.stop("The back-translation held a credential, so it was discarded and the "
                     "work was stopped.")
            return True
        for row in rows:
            draft.asserts[row["id"]] = said[row["id"]]
        draft.save()
        job.progress(f"back-translated {', '.join(files)}")
        return True

    def compare_step(self, job: Job, rows: list[dict]) -> bool:
        draft = job.draft
        shown = [{**row, "asserts": draft.asserts[row["id"]]} for row in rows]
        result = self.run_agent(job.target.name, job.slug, job.component, "compare",
                                prompt=compare_prompt(shown), schema=COMPARE_SCHEMA)
        if result is None:
            return False
        verdicts = {str(item.get("row")): item for item in (result.detail.get("rows") or [])
                    if isinstance(item, dict) and isinstance(item.get("same"), bool)} \
            if result.ok else {}
        if not all(row["id"] in verdicts for row in rows):
            return job.fail("The comparison did not cover every row "
                            f"({result.failure or 'incomplete'}): {result.summary}")
        mismatched = []
        for row in rows:
            verdict = verdicts[row["id"]]
            difference = " ".join(str(verdict.get("difference", "")).split())[:600]
            if verdict["same"]:
                draft.verdicts[row["id"]] = {"same": True, "difference": ""}
                continue
            mismatched.append(row["id"])
            why = (f"A reader who saw only the code says it asserts: {draft.asserts[row['id']]} "
                   f"The row says: {row['statement']} (threshold: {row['threshold']}). "
                   f"The difference: {difference or 'not stated'}")
            if not self.send_back(job, row, why):
                # Still different after the author's last try: the owner is told in the brief.
                draft.verdicts[row["id"]] = {"same": False, "difference": difference}
                draft.gaps[row["id"]] = (f"the check asserts \"{draft.asserts[row['id']]}\"; "
                                         f"{difference or 'this differs from the row'}")
        draft.save()
        job.progress("the back-translation exposed a mismatch in " + ", ".join(mismatched)
                     if mismatched else "every check says what its row says")
        return True


class RequestSteps:
    """From a request to Gate 1. Mixed into the daemon."""

    poll_seconds = 15  # how often GitHub is asked what the owner did
    now = staticmethod(now_utc)  # GitHub's clock, as near as the daemon can tell

    # -- finding requests ----------------------------------------------------------
    def discover(self) -> bool:
        """Look for new request issues. Returns True if one was taken on."""
        if time.monotonic() - getattr(self, "_polled", -1e9) < self.poll_seconds:
            return False
        self._polled = time.monotonic()
        by_repo: dict[str, list] = {}
        for target in self.config.targets.values():
            by_repo.setdefault(target.repo, []).append(target)
        found = False
        for targets in by_repo.values():
            hub = self.sides(targets[0])[1]
            for issue in hub.open_requests():
                request = intake.parse_request(issue)
                known = next((r for t in targets
                              if (r := self.store.request(t.name, request.number))), None)
                if known is not None and known.state != st.R_STOPPED:
                    continue
                named = [t for t in targets if t.name == request.target]
                target = named[0] if named else targets[0] if len(targets) == 1 else None
                owners = {o.lower() for t in ([target] if target else targets) for o in t.owners}
                if intake.is_draft(issue) or not (
                        request.author.lower() in owners
                        or known is not None and self.stage_of(known)
                        or (hub.undrafted_by(request.number) or "").lower() in owners):
                    continue  # anyone can open an issue, but only an owner can start work
                if known is not None:
                    if known.kind in intake.KINDS \
                            and not (known.note or "").startswith(NO_TARGET):
                        found |= self.resume(known, hub, issue)
                        continue
                    if target is None or request.kind not in intake.KINDS:
                        continue  # it was refused as filed, and still would be
                found = True
                state = st.RequestState((target or targets[0]).name, request.number,
                                        intake.slug_for(request.title, request.number),
                                        request.kind)
                if target is None:
                    self.stop_request(state, f"{NO_TARGET} Edit it to name one of: "
                                      + ", ".join(t.name for t in targets) + ".", again=False)
                elif request.kind not in intake.KINDS:
                    self.stop_request(state, f"`{request.kind}` is not a kind of request. Edit "
                                      "it to name one of: " + ", ".join(intake.KINDS) + ".",
                                      again=False)
                else:
                    with self.store.atomic():
                        if known is not None:
                            self.store.drop_request(known)
                            self.store.queue(state.target, "unlabel", state.issue,
                                             DECISION_LABEL)
                        self.take_on(state, request)
        return found

    def take_on(self, state: st.RequestState, asked: intake.Request) -> None:
        self.store.save_request(state)
        self.store.set_mark(self.heard_key(state), self.heard_mark("", asked))
        # For the status page, until there is a plan with a title.
        self.store.set_mark(f"title:{state.target}/{state.slug}", asked.title)
        self.tell_owner(state, "Exploring this." if state.kind == "explore"
                        else "Planning this.", decision=False)
        self.note(state, f"took on request #{asked.number} as `{state.slug}` ({state.kind})")

    # -- plumbing -------------------------------------------------------------------
    def note(self, request: st.RequestState, text: str) -> None:
        self._log(f"{time.strftime('%H:%M:%S')} {request.target}/{request.slug}: {text}")
        self.store.event(request.target, request.slug, None, text)

    def draft_at(self, target: str, slug: str) -> Draft:
        return Draft(self.state_root / "drafts" / target / slug / "draft.json")

    def draft(self, request: st.RequestState) -> Draft:
        return self.draft_at(request.target, request.slug)

    def tell_owner(self, request: st.RequestState, body: str, decision: bool = True) -> None:
        """Have a comment posted on the request issue. It is saved with whatever else
        the caller saves in the same `atomic()` block and sent afterwards, so the owner
        hears of a change exactly once. Text that holds a credential is never posted."""
        if self.scanner.scan(body, "a comment"):
            body = "An agent's output held a credential, so it is not shown here."
        with self.store.atomic():
            self.store.queue(request.target, "comment", request.issue,
                             (f"**{DECISION_LABEL}**: " if decision else "") + body)
            if decision:
                self.store.queue(request.target, "label", request.issue, DECISION_LABEL)

    def stop_request(self, request: st.RequestState, why: str, again: bool = True) -> None:
        """Stop, and tell the owner why and, with `again`, how to start it again."""
        request.state, request.note = st.R_STOPPED, why
        how = ""
        if again and request.kind != "explore":
            built = self.store.resume_state(request) == st.R_BUILDING
            how = "\n\nComment `retry`" + ("" if built else ", or what to change,") \
                + " to start it again."
        with self.store.atomic():
            self.store.save_request(request)
            self.tell_owner(request, why + how)
        self.note(request, f"stopped: {why[:300]}")

    def fail_request(self, request: st.RequestState, what: str) -> bool:
        """Count an agent run that gave nothing usable. After a few, the owner is told."""
        request.failures += 1
        request.note = what[:500]
        self.note(request, what[:300])
        if request.failures >= MAX_FAILURES:
            self.stop_request(request, f"The factory could not get past this after "
                              f"{request.failures} tries: {what[:1500]}")
        else:
            self.store.save_request(request)
        return True

    def trunk_view(self, request: st.RequestState):
        """(target, workshop, hub, trunk tip, contract) for a request, or None with the
        request stopped if the target has no usable contract."""
        target = self.config.target(request.target)
        workshop, hub = self.sides(target)
        tip = workshop.tip(target.trunk)
        try:
            contract = read_contract(workshop.repo, tip) if tip else None
        except ValueError as err:
            self.stop_request(request, f"The repository's contract is not valid: {err}")
            return None
        if contract is None:
            self.stop_request(request, "The repository has no `.factory/repo.yaml`, so the "
                              "factory cannot work on it.")
            return None
        return target, workshop, hub, tip, contract

    def other_plans(self, request: st.RequestState) -> list[str]:
        """One line for each other feature in progress on the same target."""
        lines = []
        target = self.config.target(request.target)
        for other in self.store.requests((st.R_BRIEF, st.R_BUILDING, st.R_SYNC, st.R_ACCEPTANCE)):
            if other.target != request.target or other.slug == request.slug \
                    or other.kind == intake.STAGED:  # its stages are here themselves
                continue
            feature = self.load_feature(target, other.slug)
            plan = feature.plan if feature else None
            paths = sorted({p for c in plan.components for p in c.paths}) if plan else []
            lines.append(f"`{other.slug}`" + (f": {plan.title}; paths "
                                              f"{', '.join(paths)}" if plan else ""))
        return lines

    # -- the planner ----------------------------------------------------------------
    def planner_run(self, request: st.RequestState, view, stage: str, job: str, *, prompt: str,
                    schema: dict, outcomes=None, image: str | None = None):
        """One run of a planner, in a copy of the trunk, or None if its vendor's queue is
        parked. It changes nothing about the request, so two can go at the same time."""
        if self.store.parked(self.config.routes[job].harness) is not None:
            return None
        target, workshop, _hub, tip, contract = view
        extra = {}
        scratch = Path(tempfile.mkdtemp(prefix="factory-plan-"))
        try:
            workshop.repo.export(workshop.repo.tree(tip), scratch / "work")
            if mounts := self.data_mounts(target, contract):
                extra["data"] = mounts
            return self.run_agent(request.target, request.slug, "-", stage, job=job,
                                  prompt=prompt, schema=schema, outcomes=outcomes,
                                  worktree=scratch / "work",
                                  image=image or self._images(workshop.repo, contract, tip),
                                  attempt=request.failures + 1, **extra)
        finally:
            self.discard(scratch)

    def planning_run(self, request: st.RequestState, view, stage: str = "plan",
                     job: str = "plan", who: str = "planner", **asked):
        """One run of one planner. Its result, or what the step has to return if there is
        none to use."""
        result = self.planner_run(request, view, stage, job, **asked)
        if result is None:
            return False  # the vendor's queue is parked
        if not result.ok:
            return self.fail_request(request, f"The {who} gave no answer ({result.failure}): "
                                     f"{result.summary}")
        if self.scanner.scan(result.text, f"the {who}'s answer"):
            self.stop_request(request, f"The {who}'s output held a credential, so it was "
                              "discarded and the request was stopped.")
            return True
        return result

    def usable_plan(self, request: st.RequestState, draft: Draft, view, answer: dict,
                    problems: list[str] | None = None) -> dict | None:
        """The plan in a planner's answer, or None if it declined or the plan has problems,
        with the request stopped or the problems kept for its next try."""
        if answer["outcome"] == "decline":
            self.stop_request(request, "The planner says this request cannot be done here: "
                              + str(answer.get("reason", ""))[:2000])
            return None
        plan = self.shaped(request, answer)
        problems = [*(problems or []), *self.plan_problems(request, view, plan)]
        if problems:
            draft.problems, draft.attempted = problems, plan
            draft.save()
            self.fail_request(request, "The plan has problems: " + " ".join(problems))
            return None
        return plan

    def plan_step(self, request: st.RequestState) -> bool:
        view = self.trunk_view(request)
        if view is None:
            return True
        _target, _workshop, hub, _tip, contract = view
        issue = hub.issue(request.issue)
        if issue is None:
            self.stop_request(request, "The request issue could not be read.")
            return True
        if self.closed(request, issue):
            return True
        asked = intake.parse_request(issue)
        draft = self.draft(request)
        words, mark = self.new_words(request, hub, asked)
        if words:
            reply = self.revising(draft)
            draft.revise(words)
            draft.save()
            if request.state == st.R_NEW:  # part of the request: there is no plan to revise
                self.store.set_mark(self.heard_key(request), mark)
            else:
                request.note = REVISED
                self.act_on_words(request, words, mark, "revision", reply)
        if self.council_called(request, draft, asked):
            return self.apart_step(request, draft, view, asked.text())
        schema = self.plan_schema(request, draft)
        prompt = planner_prompt(contract, request.kind, asked.text(), previous=draft.previous,
                                said=[body for _at, body in draft.said],
                                comments="\n\n".join(body for _at, body in draft.comments),
                                problems=draft.problems or None,
                                attempted=draft.attempted,
                                others=self.other_plans(request) or None,
                                stage=self.stage_note(request), may=outcomes_of(schema))
        result = self.planning_run(request, view, prompt=prompt, schema=schema,
                                   outcomes=outcomes_of(schema))
        if isinstance(result, bool):
            return result
        if result.detail["outcome"] == "reply":
            return self.reply_on_design(request, draft,
                                        str(result.detail.get("reply") or "").strip())
        if result.detail["outcome"] == "redesign":
            return self.withdraw_stage(request, draft,
                                       str(result.detail.get("reason") or "").strip())
        plan = self.usable_plan(request, draft, view, result.detail)
        if plan is None:
            return True
        draft.adopt(plan, asked.text())
        draft.save()
        request.state, request.failures = st.R_DRAFTING, 0
        request.note = f"planned: {self.size_of(plan)}"
        self.store.save_request(request)
        self.note(request, request.note)
        return True

    # -- drafting -------------------------------------------------------------------
    def request_job(self, request: st.RequestState) -> Job | None:
        view = self.trunk_view(request)
        if view is None:
            return None
        target, _workshop, _hub, tip, contract = view
        draft = self.draft(request)

        def progress(text: str) -> None:
            request.failures, request.note = 0, text
            self.store.save_request(request)
            self.note(request, text)

        def replan(problems: list[str]) -> bool:
            draft.attempted, draft.plan, draft.problems = draft.plan, None, problems
            draft.save()
            return self.fail_request(request, problems[0])

        return Job(target, request.slug, "-", tip, contract, draft,
                   fail=lambda what: self.fail_request(request, what),
                   stop=lambda why: self.stop_request(request, why),
                   progress=progress, log=lambda text: self.note(request, text),
                   replan=replan)

    def draft_step(self, request: st.RequestState) -> bool:
        draft = self.draft(request)
        if draft.plan is None:
            return self.plan_step(request)
        if draft.reply:
            return self.post_reply(request, draft)
        _workshop, hub = self.sides(self.config.target(request.target))
        issue, asked = hub.issue(request.issue), None
        if issue is not None:
            if self.closed(request, issue):
                return True
            asked = intake.parse_request(issue)
            words, mark = self.new_words(request, hub, asked)
            if words:
                reply = self.revising(draft)
                draft.revise(words, request=asked.text())
                draft.save()
                request.note = REVISED
                self.act_on_words(request, words, mark, "revision", reply)
                return True
        moved = self.council_step(request, draft, asked)
        if moved is not None:
            return moved
        if questions := draft.unanswered():
            return self.ask(request, draft, questions)
        job = self.request_job(request)
        if job is None:
            return True
        moved = self.check_step(job)
        return self.open_brief(request, job.draft) if moved is None else moved

    # -- Gate 1 ---------------------------------------------------------------------
    def brief_files(self, request: st.RequestState, draft: Draft, contract) -> dict[str, str]:
        """Everything the brief pull request holds. Raises PlanError if the plan the
        draft gives is not one the gate would accept."""
        text = plan_document(draft.with_translations(), request.slug, request.issue,
                             request.kind, draft.checks)
        plan = load_plan(text, request.slug, contract)
        files = {plan_path(request.slug): text, brief_path(request.slug): render_brief(plan)}
        for row in draft.rows():
            files[staged_path(request.slug, row["final"])] = draft.checks[row["id"]]
        return files

    def open_brief(self, request: st.RequestState, draft: Draft) -> bool:
        if request.kind == intake.STAGED:
            return self.open_design(request, draft)
        view = self.trunk_view(request)
        if view is None:
            return True
        target, workshop, hub, tip, contract = view
        repo = workshop.repo
        try:
            files = self.brief_files(request, draft, contract)
        except PlanError as err:
            draft.attempted, draft.plan, draft.problems = draft.plan, None, list(err.problems)
            draft.save()
            return self.fail_request(request, "The plan is not one the gate accepts: "
                                     + " ".join(err.problems))
        branch = target.feature_branch(request.slug)
        base = workshop.tip(branch)
        if base is None:
            # A new feature branch starts at the trunk's tip. The gate checks that it does.
            workshop.push(tip, branch, force=False)
            base = tip
        elif repo.read(base, plan_path(request.slug)) is not None:
            request.state, request.note = st.R_BUILDING, "the brief has merged"
            self.store.save_request(request)
            self.store.add_feature(request.target, request.slug)
            return True
        changes = []
        for path, content in files.items():
            blob = repo.run("hash-object", "-w", "--stdin", stdin=content.encode()).stdout
            changes.append(("100644", blob.decode().strip(), path))
        title = draft.plan["title"]
        commit = workshop.commit(repo.build_tree(repo.tree(base), changes), base,
                                 f"Brief: {title}\n\nRequest #{request.issue}.\n")
        if self.scanner.scan_commit(repo, base, commit):
            self.stop_request(request, "The brief held a credential, so nothing was pushed and "
                              "the request was stopped.")
            return True
        work = target.work_branch(request.slug, "brief")
        workshop.push(commit, work)
        plan = load_plan(files[plan_path(request.slug)], request.slug, contract)
        alone = contract.landing == "checks" and plan.kind != "analysis"
        body = (render_card(plan, contract) + "\n"
                + BRIEF_FOOTER.format(landing=LANDS_ALONE if alone else "")
                + fold("The whole brief, as the gate will enforce it",
                       files[brief_path(request.slug)]))
        number = hub.ensure_pr(work, branch, f"Brief: {title}", body)
        hub.update_pr(number, body, f"Brief: {title}")
        if number != request.brief_pr:
            request.seen = None  # a new pull request: nothing on it has been read yet
        request.brief_pr, request.state, request.head = number, st.R_BRIEF, commit
        request.failures, request.note = 0, "the brief is open"
        with self.store.atomic():
            self.store.save_request(request)
            self.tell_owner(request, f"The brief is ready for you: #{request.brief_pr}. "
                            "Approve it to start the build, or comment on it to change it.",
                            decision=False)
        self._gate(target, request.brief_pr)  # reports the check; it cannot merge yet
        gaps = len(draft.gaps)
        self.note(request, f"brief opened as #{request.brief_pr}"
                  + (f", with {gaps} known gap(s)" if gaps else ""))
        return True

    def brief_step(self, request: st.RequestState) -> bool:
        """Gate 1: wait for the owner to approve the brief, or to say what to change."""
        target = self.config.target(request.target)
        workshop, hub = self.sides(target)
        pull = hub.pull(request.brief_pr)
        if pull is None:
            return False
        if pull["merged"]:
            return self.brief_merged(request)
        if pull["state"] != "open":
            request.state, request.note = st.R_STOPPED, "the brief was closed without merging"
            self.store.save_request(request)
            self.note(request, request.note)
            return True
        issue = hub.issue(request.issue)
        if issue is not None and self.closed(request, issue):
            return True
        on_brief = hub.owner_words(request.brief_pr, request.seen, target.owners)
        asked = intake.parse_request(issue) if issue is not None else None
        on_issue, mark = self.new_words(request, hub, asked) if asked else ([], "")
        words = sorted([*on_brief, *on_issue])
        approved = hub.approved(request.brief_pr, request.head, target.owners)
        if words and not (approved and words[-1][0] <= approved):  # the last word counts
            draft = self.draft(request)
            draft.revise(words)
            draft.save()
            request.state, request.revisions = st.R_DRAFTING, request.revisions + 1
            request.note = "the owner asked for changes to the brief"
            if on_brief:
                request.seen = on_brief[-1][0]
            if on_issue:
                self.act_on_words(request, on_issue, mark, "revision", "Revising the "
                                  + ("design." if request.kind == intake.STAGED else "brief."))
                return True
            with self.store.atomic():
                self.store.save_request(request)
                self.store.touch(request.target, request.slug, "revision",
                                 f"#{request.brief_pr}@{request.seen}")
            self.note(request, request.note)
            return True
        if not approved:
            if asked is None or not asked.council or self.draft(request).council is not None:
                return request.kind == intake.STAGED \
                    and self.design_waits(request, workshop, target)
            # The owner read the brief and ticked the box: the council starts from its plan.
            request.state, request.note = st.R_DRAFTING, "the owner called a council"
            with self.store.atomic():
                self.store.save_request(request)
                self.tell_owner(request, "A council is planning this. The brief will be revised.",
                                decision=False)
            self.note(request, request.note)
            return True
        if on_issue:  # written before the approval, which settles it
            self.store.set_mark(self.heard_key(request), mark)
        verdict = self._gate(target, request.brief_pr)
        if verdict.get("state") == "green" and verdict.get("merged"):
            return self.brief_merged(request)
        if request.kind == intake.STAGED and verdict.get("waiting") == "sync":
            return self.design_missed(request)
        if verdict.get("state") == "failed":
            self.stop_request(request, "The gate refused the brief: "
                              + "; ".join(str(r) for r in verdict.get("reasons") or []))
            return True
        return False

    def brief_merged(self, request: st.RequestState) -> bool:
        if request.kind == intake.STAGED:
            return self.design_taken(request, approved=True)
        target = self.config.target(request.target)
        workshop, hub = self.sides(target)
        request.state, request.note = st.R_BUILDING, "the brief was approved"
        workshop.delete(target.work_branch(request.slug, "brief"))
        self.refresh_target(target, force=True)
        with self.store.atomic():
            self.store.add_feature(request.target, request.slug)
            self.store.touch(request.target, request.slug, "gate1", f"#{request.brief_pr}")
            self.store.save_request(request)
        self.note(request, f"Gate 1: the owner approved the brief (#{request.brief_pr})")
        return True
