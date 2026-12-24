"""One component from its brief to its merge (design sections 2.1 and 2.6): the builder
runs, the gate judges the pull request, and the reviewer reads the change."""

from __future__ import annotations

import re
import tempfile
import time
from pathlib import Path

from factory import store as st
from factory.config import judge_job
from factory.globs import matches_any
from factory.plan import holds_output
from factory.prompts import builder_prompt
from factory.reviewing import GROUNDS, reviewer_prompt
from factory.service import REVIEW_BLOCK, REVIEW_PASS
from factory.sides import Feature

RUN_MARKER = "<!-- factory:run target={target} slug={slug} component={component} -->"
INLINE_DIFF_BYTES = 60_000
MAX_REVIEW_FAILURES = 3
DEFAULT_PARK_SECONDS = 3600  # when a vendor does not say when its window reopens
LONG_OUTPUT_BYTES = 4000  # of a failed check's output longer than this, only parts are shown
RAW_END = 1500  # characters of its end that are shown as they are
FAILURE_CHARS = 4000  # and at most this much of what it says about failures before that
_FAILURE = re.compile(r"error|fail|panic|exception|traceback|fatal|assert|mismatch|^E\s",
                      re.IGNORECASE)
_NO_FAILURE = re.compile(r"\bPASSED\b|\bok$|\b0 (errors?|fail(ed|ures?))\b")


def failure_lines(output: str) -> str:
    """The lines of a check's output that speak of a failure, each with two lines either
    side, up to `FAILURE_CHARS`. The first failures are kept: later ones often follow
    from them."""
    lines = output.splitlines()
    shown: list[str] = []
    size, last = 0, -1
    for at, line in enumerate(lines):
        if not _FAILURE.search(line) or _NO_FAILURE.search(line):
            continue
        for near in range(max(last + 1, at - 2), min(len(lines), at + 3)):
            text = ("...\n" if near > last + 1 else "") + lines[near][:300]
            size += len(text) + 1
            if size > FAILURE_CHARS:
                return "\n".join([*shown, "..."])
            shown.append(text)
            last = near
    return "\n".join(shown)


def remove_placeholders(worktree: Path, known: set[str], keep) -> list[str]:
    """Delete the empty files Claude Code's sandbox leaves in a working directory.

    To stop a command writing files such as `.bashrc` or `.mcp.json`, the sandbox
    mounts over those names and leaves an empty file behind for each. They are not the
    builder's work. An empty file that was not there before is removed unless it sits
    where the component may write, which is where a builder might mean one."""
    removed = []
    for path in sorted(worktree.rglob("*")):
        relative = path.relative_to(worktree).as_posix()
        if path.is_symlink() or not path.is_file() or relative in known or keep(relative):
            continue
        if path.stat().st_size == 0:
            path.chmod(0o644)
            path.unlink()
            removed.append(relative)
    return removed


class BuildSteps:
    """Mixed into the daemon."""

    # -- build -----------------------------------------------------------------------
    def start_tree(self, feature: Feature, state: st.ComponentState) -> tuple[str, str | None]:
        """The tree a builder starts from, and a note if an earlier attempt was dropped.

        A first attempt starts from the feature branch. A retry starts from the earlier
        attempt, brought up to date. In both, every protected path is put back to the
        trusted branch's version, and the component's acceptance checks are copied in
        from the approved brief."""
        repo = self.sides(feature.target)[0].repo
        tip_tree = repo.tree(feature.tip)
        base, note = tip_tree, None
        if state.head and self.sides(feature.target)[0].has(state.head):
            if repo.is_ancestor(feature.tip, state.head):
                base = repo.tree(state.head)
            else:
                merged = repo.merge_tree(feature.tip, state.head)
                if merged:
                    base = merged
                else:
                    note = ("The earlier attempt conflicted with components that merged "
                            "since, so this attempt starts again from the feature branch.")
        tip_files, base_files = repo.files(tip_tree), repo.files(base)
        changes: list = []
        for path in sorted(set(tip_files) | set(base_files)):
            if not feature.contract.is_protected(path):
                continue
            if path not in tip_files:
                changes.append(path)
            elif base_files.get(path) != tip_files[path]:
                changes.append((*tip_files[path], path))
        for row in feature.plan.promoted_by(state.component):
            changes.append(("100644", tip_files[row.staged][1], row.final))
        return repo.build_tree(base, changes), note

    def build(self, feature: Feature, state: st.ComponentState) -> bool:
        attempt = state.attempts + 1
        if attempt > self.config.max_attempts:
            self.decide(feature, state, "exhausted",
                        f"{self.config.max_attempts} attempts did not pass the gate. The last "
                        f"refusal:\n\n{state.feedback or state.note or ''}")
            return True
        workshop, hub = self.sides(feature.target)
        repo, contract, plan = workshop.repo, feature.contract, feature.plan
        component = plan.component(state.component)
        klass = plan.component_class(component.name, contract)
        route = self.config.routes[f"build.{klass}"]
        model = route.model(attempt)
        ready, before = self.agent_ready(route.harness)
        if not ready:
            return False

        start, restart_note = self.start_tree(feature, state)
        feedback = "\n\n".join(x for x in (restart_note, state.feedback) if x) or None
        # The request as the approved plan read it: the issue may have been edited since.
        request = (self.draft_at(feature.target.name, state.slug).request
                   or hub.issue_text(plan.request)) if plan.request else None
        prompt = builder_prompt(contract, plan, component.name, feature.brief, request, feedback)
        image = self._images(repo, contract, feature.tip)
        mounts = self.data_mounts(feature.target, contract)

        scratch = Path(tempfile.mkdtemp(prefix="factory-build-"))
        worktree = scratch / "work"
        repo.export(start, worktree)
        system_file = None
        trusted_rules = repo.read(feature.tip, "CLAUDE.md")
        if trusted_rules is not None:
            system_file = scratch / "CLAUDE.md"
            system_file.write_bytes(trusted_rules)
        env = {}
        if contract.environment.seed_env:
            env[contract.environment.seed_env] = str(int(time.time()) % 2**31)

        run_id = self.store.start_run(state.target, state.slug, state.component, "build",
                                      attempt, route.harness, model)
        log = self.state_root / "runs" / f"{run_id:05d}-build-{state.slug}-{state.component}.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        self.say(f"build attempt {attempt} with {model} ({klass})", state)
        try:
            result = self.agents.build(
                harness=route.harness, image=image, worktree=worktree, model=model, prompt=prompt,
                system_file=system_file, env=env, cpus=contract.environment.cpus,
                memory_gb=contract.environment.memory_gb + 2, log=log,
                **({"data": mounts} if mounts else {}))
            self.settle(run_id, route.harness, before, result)
            return self.after_build(feature, state, attempt, result, worktree, start)
        finally:
            self.discard(scratch)

    def after_build(self, feature: Feature, state: st.ComponentState, attempt: int, result,
                    worktree: Path, start: str) -> bool:
        workshop, hub = self.sides(feature.target)
        repo, plan = workshop.repo, feature.plan
        component = plan.component(state.component)
        if result.failure == "usage_limit":
            self.keep_partial(feature, state, worktree, start)
            return True  # the attempt is not counted; it resumes after the reset
        state.attempts = attempt
        if not result.ok:
            state.feedback = (f"The previous run ended without a result ({result.failure}): "
                              f"{result.summary}")
            state.note = f"attempt {attempt}: {result.failure}"
            self.store.save(state)
            self.say(f"attempt {attempt} failed: {result.failure}: {result.summary[:200]}", state)
            return True
        if result.outcome in ("blocked", "check_wrong"):
            reason = str(result.detail.get("reason") or result.summary)
            what = ("says acceptance check " + str(result.detail.get("row", "?")) + " is wrong"
                    if result.outcome == "check_wrong" else "could not finish inside the limits")
            self.decide(feature, state, result.outcome, f"The builder {what}.",
                        agent_text=reason)
            return True

        removed = remove_placeholders(
            worktree, set(repo.files(start)),
            lambda p: feature.contract.is_test(p) or matches_any(p, component.paths))
        tree = self.formatted(feature, state, workshop.snapshot(worktree, start))
        if tree == repo.tree(feature.tip):
            state.feedback = "The previous run reported that it was done but changed nothing."
            state.note = f"attempt {attempt}: no change"
            self.store.save(state)
            self.say("the builder changed nothing", state)
            return True
        message = (f"{state.slug}: {state.component}\n\n{result.summary.strip()}\n\n"
                   f"Built by {result.model}, attempt {attempt}.\n")
        commit = workshop.commit(tree, feature.tip, message)

        # Nothing an agent produced is published before it has been searched.
        leaks = self.scanner.scan_commit(repo, feature.tip, commit)
        leaks += self.scanner.scan(result.text, "the builder's reply")
        if leaks:
            state.head = None
            found = "; ".join(sorted({str(leak) for leak in leaks}))
            self.decide(feature, state, "credential", "The builder's output held a credential, "
                        f"so nothing was pushed and the run was stopped. Found: {found}.")
            return True

        branch = feature.target.work_branch(state.slug, state.component)
        workshop.push(commit, branch)
        marker = RUN_MARKER.format(target=state.target, slug=state.slug,
                                   component=state.component)
        body = (f"{result.summary.strip()}\n\nComponent `{state.component}` of `{state.slug}`, "
                f"built by {result.model} (attempt {attempt}). The gate decides whether it "
                f"merges.\n\n{marker}")
        state.pr = hub.ensure_pr(branch, feature.branch, f"{state.slug}: {state.component}", body)
        state.state, state.head, state.feedback = st.GATE, commit, None
        state.note = f"attempt {attempt} pushed" + (f"; dropped {len(removed)} sandbox "
                                                    "placeholder files" if removed else "")
        self.store.save(state)
        self.say(f"pushed {commit[:10]} as #{state.pr}", state)
        return True

    def formatted(self, feature: Feature, state: st.ComponentState, tree: str) -> str:
        """`tree` after the contract's formatter, so that no attempt is lost to a layout a
        tool can put right. Only files the component changed are taken from it, and if it
        fails the tree stays as the builder left it, for the gate to judge."""
        contract = feature.contract
        if contract.format is None:
            return tree
        repo = self.sides(feature.target)[0].repo
        approved = {acceptance.final for acceptance in feature.plan.acceptance}
        mine = {entry.path: entry for entry in repo.diff(repo.tree(feature.tip), tree)
                if not entry.deleted and entry.regular and entry.path not in approved
                and not contract.is_protected(entry.path)}
        if not mine:
            return tree
        runner = self._runners(repo, contract, feature.tip,
                               data_root=feature.target.data_dir())
        outcome, files = runner.format(contract.format, tree, mine)
        if not outcome.passed:
            why = "timed out" if outcome.timed_out else outcome.error or outcome.tail[-300:]
            self.say(f"the formatter failed, so nothing was formatted: {why}", state)
            return tree
        changes = []
        for path, content in files.items():
            blob = repo.run("hash-object", "-w", "--stdin", stdin=content).stdout.decode().strip()
            if blob != mine[path].new_sha:
                changes.append((mine[path].new_mode, blob, path))
        return repo.build_tree(tree, changes)

    def keep_partial(self, feature: Feature, state: st.ComponentState, worktree: Path,
                     start: str) -> None:
        """Keep what a builder had written when its usage window closed, so the next
        session continues from it (design section 2.6.2). The commit stays in the
        daemon's own clone; nothing is pushed."""
        workshop, _hub = self.sides(feature.target)
        repo = workshop.repo
        component = feature.plan.component(state.component)
        remove_placeholders(
            worktree, set(repo.files(start)),
            lambda p: feature.contract.is_test(p) or matches_any(p, component.paths))
        tree = workshop.snapshot(worktree, start)
        if tree == start:
            return
        commit = workshop.commit(tree, feature.tip, f"{state.slug}: {state.component} "
                                 "(unfinished: the usage window closed)\n")
        if self.scanner.scan_commit(repo, feature.tip, commit):
            return
        state.head = commit
        note = ("The previous session was cut off when the usage window closed. What it had "
                "written is in the working tree. Check it, then finish the component.")
        if note not in (state.feedback or ""):
            state.feedback = "\n\n".join(x for x in (state.feedback, note) if x)
        state.note = "unfinished work kept for the next session"
        self.store.save(state)
        self.say(state.note, state)

    # -- gate --------------------------------------------------------------------------
    def merged(self, feature: Feature, state: st.ComponentState, how: str = "") -> bool:
        workshop, _hub = self.sides(feature.target)
        # The branch goes first: stopped between the two, the daemon comes back here.
        workshop.delete(feature.target.work_branch(state.slug, state.component))
        # What comes next starts from the branch with this component in it.
        self.refresh_target(feature.target, force=True)
        state.state, state.note = st.MERGED, f"merged as #{state.pr}{how}"
        self.store.save(state)
        self.say(f"merged (#{state.pr}) after {state.attempts} attempt(s){how}", state)
        return True

    def gate_step(self, feature: Feature, state: st.ComponentState) -> bool:
        workshop, hub = self.sides(feature.target)
        # Look before asking: the gate may have merged it just before the daemon stopped.
        pull = hub.pull(state.pr) if state.pr else None
        if pull and pull["merged"]:
            return self.merged(feature, state)
        if pull and pull["state"] != "open":
            state.state, state.pr, state.note = st.READY, None, "its pull request was closed"
            self.store.save(state)
            self.say("the pull request was closed without merging; back to the builder", state)
            return True
        tip = workshop.tip(feature.target.work_branch(state.slug, state.component))
        if tip is not None and tip != state.head:
            # The daemon stopped between pushing an update and saving that it had, or
            # someone else pushed. The gate judges what the branch holds, so that is what
            # has to be reviewed; with the old commit here the two would never agree.
            state.head = tip
            self.store.save(state)
            self.say(f"the branch is at {tip[:10]}; going on from there", state)
        verdict = self._gate(feature.target, state.pr)
        outcome = verdict.get("state")
        reasons = [str(r) for r in verdict.get("reasons") or []]
        if outcome == "green":
            if not verdict.get("merged"):
                state.note = "green; GitHub has not merged it yet"
                self.store.save(state)
                return False
            return self.merged(feature, state)
        if outcome == "pending" and verdict.get("waiting") == "reviewer":
            state.state, state.note = st.REVIEW, "checks passed; waiting for the reviewer"
            self.store.save(state)
            self.say("checks passed", state)
            return True
        if outcome == "pending":
            return self.resync(feature, state)
        if outcome == "review":
            why = "\n".join(f"- {r}" for r in verdict.get("review_reasons") or [])
            self.decide(feature, state, "review_mode", "Every check passed, but the change "
                        "touches paths the repository's checks do not cover well enough to "
                        f"merge alone:\n\n{why}\n\nNo model has reviewed it.")
            return True
        if outcome != "failed":
            state.note = f"the gate could not run: {'; '.join(reasons)[:300]}"
            self.store.save(state)
            self.say(state.note, state)
            return False

        tails = [self.check_output(state, c) for c in verdict.get("checks") or []
                 if not c.get("passed") and c.get("tail")]
        feedback = "\n".join(f"- {r}" for r in reasons) + ("\n\n" + "\n\n".join(tails)
                                                           if tails else "")
        self.say(f"refused by the gate: {'; '.join(reasons)[:300]}", state)
        if state.blocks >= 2:
            self.decide(feature, state, "blocked_twice",
                        "The reviewer blocked this component twice.\n\n" + feedback)
        elif state.attempts >= self.config.max_attempts:
            self.decide(feature, state, "exhausted", f"{state.attempts} attempts did not pass "
                        f"the gate. The last refusal:\n\n{feedback}")
        else:
            state.state, state.feedback, state.note = st.READY, feedback, "refused by the gate"
            self.store.save(state)
        return True

    def check_output(self, state: st.ComponentState, check: dict) -> str:
        """What a failed check printed, for the builder's next attempt. Of a long output it
        gets the lines about failures and the raw end (design section 2.6.4)."""
        raw = f"Output of `{check['id']}`:\n\n```\n{check['tail']}\n```"
        full = check["tail"]
        path = check.get("log")
        if path and Path(path).is_file():
            full = Path(path).read_bytes().decode("utf-8", "replace")
        if len(full.encode()) <= LONG_OUTPUT_BYTES:
            return raw
        found = failure_lines(full[:-RAW_END])
        if not found or self.scanner.scan(found, "a check's output"):
            return raw
        return (f"What `{check['id']}` printed about failures, from {len(full.encode())} bytes "
                f"of output:\n\n```\n{found}\n```\n\nThe end of the output:\n\n```\n"
                f"{full[-RAW_END:]}\n```")

    def resync(self, feature: Feature, state: st.ComponentState) -> bool:
        """The feature branch moved under an open pull request: put the change on top."""
        workshop, _hub = self.sides(feature.target)
        repo = workshop.repo
        if repo.is_ancestor(feature.tip, state.head):
            state.note = "waiting for the gate"
            self.store.save(state)
            return False
        merged = repo.merge_tree(feature.tip, state.head)
        if merged is None:
            state.state, state.note = st.READY, "conflict with the feature branch"
            state.feedback = ("Other components merged while this one waited, and the change "
                              "no longer applies on top of them.")
            self.store.save(state)
            self.say("conflicts with the feature branch; back to the builder", state)
            return True
        message = repo.text("log", "-1", "--format=%B", state.head)
        commit = workshop.commit(merged, feature.tip, message)
        if self.scanner.scan_commit(repo, feature.tip, commit):
            self.decide(feature, state, "credential", "A credential was found while bringing "
                        "the change up to date. Nothing was pushed.")
            return True
        workshop.push(commit, feature.target.work_branch(state.slug, state.component))
        state.head, state.note = commit, "brought up to date with the feature branch"
        self.store.save(state)
        self.say(f"brought up to date as {commit[:10]}", state)
        return True

    # -- review ------------------------------------------------------------------------
    def review_step(self, feature: Feature, state: st.ComponentState) -> bool:
        workshop, hub = self.sides(feature.target)
        repo, plan = workshop.repo, feature.plan
        # A result already posted on this commit stands: the daemon stopped after posting
        # it and before saving that it had.
        posted = hub.review_on(state.pr, state.head)
        if posted is not None:
            state.blocks += REVIEW_BLOCK in posted
            state.state, state.note = st.GATE, "the reviewer's result was already posted"
            self.store.save(state)
            return True
        # The reviewer is never from the builder's vendor.
        klass = plan.component_class(state.component, feature.contract)
        builder = self.config.routes[f"build.{klass}"].harness
        route = self.config.routes[judge_job("review", builder)]
        ready, before = self.agent_ready(route.harness)
        if not ready:
            return False  # parked: wait for the vendor's window

        model = route.model(1)
        entries = repo.diff(feature.tip, state.head)
        changed = {entry.path for entry in entries}
        diff = repo.run("diff", "-U20", "--no-color", "--no-ext-diff", "--no-textconv",
                        "--no-renames", feature.tip, state.head).stdout.decode("utf-8", "replace")
        acceptance = {row.final: (repo.read(feature.tip, row.staged) or b"").decode(
            "utf-8", "replace") for row in plan.promoted_by(state.component)}
        report = feature.contract.report
        prompt = reviewer_prompt(
            plan, state.component, feature.brief, acceptance,
            diff if len(diff.encode()) <= INLINE_DIFF_BYTES else None,
            report_output=report.output if plan.kind == "analysis" and report is not None
            and holds_output(plan.component(state.component).paths, report.output) else None)

        scratch = Path(tempfile.mkdtemp(prefix="factory-review-"))
        try:
            tree_dir, review_dir = scratch / "tree", scratch / "review"
            repo.export(repo.tree(feature.tip), tree_dir)
            review_dir.mkdir()
            (review_dir / "change.diff").write_text(diff, encoding="utf-8")
            (review_dir / "brief.md").write_text(feature.brief, encoding="utf-8")
            attempt = state.blocks + state.review_failures + 1
            run_id = self.store.start_run(state.target, state.slug, state.component, "review",
                                          attempt, route.harness, model)
            log = self.state_root / "runs" / \
                f"{run_id:05d}-review-{state.slug}-{state.component}.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            self.say(f"review with {model}", state)
            result = self.agents.review(harness=route.harness, tree=tree_dir,
                                        review_dir=review_dir, model=model, prompt=prompt,
                                        changed=changed, log=log)
            within_limit = self.settle(run_id, route.harness, before, result)
        finally:
            self.discard(scratch)

        if not within_limit:
            return True
        if not result.ok:
            state.review_failures += 1
            state.note = f"review failed ({result.failure}): {result.summary[:200]}"
            self.say(state.note, state)
            if state.review_failures >= MAX_REVIEW_FAILURES:
                self.decide(feature, state, "reviewer_failed", "The reviewer could not complete "
                            f"after {state.review_failures} tries. Last: {result.summary[:500]}")
            else:
                self.store.save(state)
            return True

        findings = result.detail.get("findings") or []
        lines = [f"- `{f['file']}` line {f['line']}, {f['ground'].replace('_', ' ')} "
                 f"({GROUNDS[f['ground']].split(',')[0]}): {f['explanation']}" for f in findings]
        who = f"Reviewed by {model}. A reviewer can block and cannot approve."
        if findings:
            body = ("**Reviewer: blocked.** " + result.detail.get("summary", "") + "\n\n"
                    + "\n".join(lines) + f"\n\n{who}\n\n{REVIEW_BLOCK}")
        else:
            body = ("**Reviewer: no blocking finding.** " + result.detail.get("summary", "")
                    + f"\n\n{who}\n\n" + REVIEW_PASS)
        if self.scanner.scan(body, "the review") or self.scanner.scan(result.text, "the review"):
            self.decide(feature, state, "credential", "The reviewer's output held a "
                        "credential, so it was not posted and the run was stopped.")
            return True
        hub.post_review(state.pr, state.head, body)
        if findings:
            state.blocks += 1
        state.state = st.GATE
        state.note = "reviewer blocked" if findings else "reviewer raised nothing"
        self.store.save(state)
        self.say(state.note + (f": {lines[0][:200]}" if lines else ""), state)
        return True
