"""`factory init --target`: bringing a repository into the factory (design section 2.8).

One agent reads the repository's build files, CI and test layout and writes a contract
and a Containerfile. Nothing it writes is trusted. The factory validates the contract,
builds the image, runs every check in it and audits them with `factory doctor`; what
fails goes back to the agent for a few rounds. The result is opened as a pull request
with the audit in its description. The owner corrects and approves it, and the gate
merges it like any other change the owner makes.

The owner's part is: install the two Apps on the repository, add the target to
`factory.yaml`, run this command, and review one pull request.
"""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

from factory import data as datadirs
from factory.agents import BUILDER_TOOLS
from factory.config import RepoConfig
from factory.contract import CONTRACT_PATH, ContractError, load_contract
from factory.doctor import audit
from factory.prompts import ONBOARD_OUTCOMES, ONBOARD_SCHEMA, onboard_prompt
from factory.sandbox import Mount

MAX_ROUNDS = 3
ONBOARD_TIMEOUT_S = 1800
BRANCH_NAME = "owner-contract"  # under the work prefix; removed once its pull request merges
# What the agent may add or change. Everything else it touched is put back.
ALLOWED = (".factory/", "CODEOWNERS", ".gitignore")
MAX_DATA_DEPTH = 4


def find_data(root: Path) -> list[dict]:
    """The data directories kept for a target: the shallowest directories under `root`
    that hold files directly. Each comes with the hash a contract would state."""
    found: list[dict] = []
    if not root.is_dir():
        return found

    def visit(folder: Path, depth: int) -> None:
        entries = sorted(folder.iterdir())
        if folder != root and any(e.is_file() and not e.is_symlink() for e in entries):
            try:
                files = [p for p in folder.rglob("*") if p.is_file()]
                found.append({"path": folder.relative_to(root).as_posix() + "/",
                              "sha256": datadirs.tree_digest(folder), "files": len(files),
                              "bytes": sum(p.stat().st_size for p in files)})
            except datadirs.DataError:
                pass  # holds a link; it cannot be declared as it is
            return
        if depth < MAX_DATA_DEPTH:
            for entry in entries:
                if entry.is_dir() and not entry.is_symlink():
                    visit(entry, depth + 1)

    visit(root, 0)
    return found


def allowed(path: str) -> bool:
    return any(path == rule or (rule.endswith("/") and path.startswith(rule))
               for rule in ALLOWED)


def describe(target: RepoConfig, summary: str, notes: list[str], audit_text: str,
             problems: list[str], rounds: int, model: str, dropped: list[str]) -> str:
    """The pull request's description."""
    lines = [f"This proposes the factory's contract for `{target.name}` "
             f"(`{target.trunk}`). It was written by {model} from the repository's build "
             "files and test layout, then checked by the factory: the image was built and "
             "every check was run in it.", "", summary.strip(), ""]
    if notes:
        lines += ["**For you to check or decide**", ""] + [f"- {note}" for note in notes] + [""]
    if problems:
        lines += [f"**Not clean after {rounds} round(s).** The factory still finds:", ""]
        lines += [f"- {problem}" for problem in problems] + [""]
    if audit_text:
        lines += ["**What `factory doctor` says about this proposal**", "", "```",
                  audit_text.strip(), "```", ""]
    if dropped:
        lines += ["The agent also changed these files, which a contract proposal may not "
                  "touch. They were left out: " + ", ".join(f"`{p}`" for p in dropped) + ".", ""]
    lines += ["**What to do**", "",
              "1. Read `.factory/repo.yaml`. It decides what merges without you: check each "
              "command under `checks`, the `protected` list and the `automerge` rules. To "
              "correct it, commit to this branch (the pencil on the file will do) and then run "
              f"`factory propose --target {target.name} --branch {target.work_prefix}"
              f"{BRANCH_NAME}`: the trunk's ruleset does not count an approval from whoever "
              "pushed last, so the factory opens the same commits again from a branch only "
              "it has pushed, and closes this one. Or close this and run "
              "`factory init --again`.",
              "2. Approve this pull request. The gate then runs the checks from this contract "
              "on this commit and merges it.",
              f"3. Run `factory doctor --target {target.name}` to see what can merge without "
              "review, then file a request."]
    return "\n".join(lines) + "\n"


class OnboardSteps:
    """Mixed into the daemon, whose agents, clone and scanner this uses."""

    def onboard(self, target: RepoConfig, say=print, again: bool = False) -> str | None:
        """Propose a contract for a target. Returns the pull request's address, or None
        if nothing could be proposed."""
        workshop, hub = self.sides(target)
        workshop.fetch()
        tip = workshop.tip(target.trunk)
        if tip is None:
            say(f"`{target.trunk}` is not a branch of {target.repo}.")
            return None
        repo = workshop.repo
        if repo.read(tip, CONTRACT_PATH) is not None and not again:
            say(f"`{target.trunk}` already has {CONTRACT_PATH}. Run `factory doctor --target "
                f"{target.name}`, or pass --again to propose a new contract.")
            return None
        owner = target.owners[0]
        data_found = find_data(target.data_dir())
        for entry in data_found:
            say(f"data: {entry['path']} ({entry['files']} files) sha256 {entry['sha256']}")
        mounts = tuple(Mount(target.data_dir() / d["path"], f"/work/{d['path'].rstrip('/')}")
                       for d in data_found)
        base_tree = repo.tree(tip)
        scratch = Path(tempfile.mkdtemp(prefix="factory-onboard-"))
        worktree = scratch / "work"
        repo.export(base_tree, worktree)
        problems: list[str] = []
        audit_text, commit, result, dropped = "", None, None, []
        try:
            for attempt in range(1, MAX_ROUNDS + 1):
                say(f"round {attempt}: the agent reads the repository and writes the contract")
                result = self.run_agent(
                    target.name, "onboard", "-", "onboard",
                    prompt=onboard_prompt(owner, data_found, problems or None,
                                          audit_text or None),
                    schema=ONBOARD_SCHEMA, outcomes=ONBOARD_OUTCOMES, worktree=worktree,
                    attempt=attempt, tools=BUILDER_TOOLS, timeout_s=ONBOARD_TIMEOUT_S,
                    **({"data": mounts} if mounts else {}))
                if result is None:
                    say("The model's usage limit is reached; try again after it resets.")
                    return None
                if not result.ok:
                    say(f"the agent gave no result ({result.failure}): {result.summary[:300]}")
                    return None
                if result.outcome == "cannot":
                    say("the agent says this repository cannot be onboarded: "
                        + result.summary[:1000])
                    return None
                commit, dropped, problems, audit_text = self.judge_proposal(
                    target, tip, worktree, result, say)
                if not problems:
                    break
        finally:
            self.discard(scratch)
        if commit is None:
            say("No usable contract after " + str(MAX_ROUNDS) + " rounds:")
            for problem in problems:
                say(f"  - {problem}")
            return None

        notes = [" ".join(str(n).split())[:500] for n in result.detail.get("notes") or []][:12]
        body = describe(target, result.summary[:1500], notes, audit_text, problems, attempt,
                        result.model, dropped)
        leaks = self.scanner.scan_commit(repo, tip, commit) + self.scanner.scan(
            body, "the proposal's description")
        if leaks:
            say("The agent's output held a credential, so nothing was pushed.")
            return None
        branch = f"{target.work_prefix}{BRANCH_NAME}"
        workshop.push(commit, branch)
        title = f"Factory contract for {target.name}"
        number = hub.ensure_pr(branch, target.trunk, title, body)
        hub.update_pr(number, body, title)
        return f"https://github.com/{target.repo}/pull/{number}"

    def judge_proposal(self, target: RepoConfig, tip: str, worktree: Path, result, say
                       ) -> tuple[str | None, list[str], list[str], str]:
        """What the factory makes of the files an onboarding agent wrote: the commit
        that holds them (None if they cannot be used at all), the files that were left
        out, the problems that remain, and the audit's text."""
        from factory.building import remove_placeholders

        workshop, _hub = self.sides(target)
        repo = workshop.repo
        base_tree = repo.tree(tip)
        # The empty files the agent's sandbox leaves are not changes the agent made.
        remove_placeholders(worktree, set(repo.files(base_tree)), allowed)
        full = workshop.snapshot(worktree, base_tree)
        changes, dropped = [], []
        for entry in repo.diff(base_tree, full):
            if not allowed(entry.path) or not entry.regular:
                dropped.append(entry.path)
            elif entry.deleted:
                changes.append(entry.path)
            else:
                changes.append((entry.new_mode, entry.new_sha, entry.path))
        tree = repo.build_tree(base_tree, changes)
        raw = repo.read(tree, CONTRACT_PATH)
        if raw is None:
            return None, dropped, [f"`{CONTRACT_PATH}` was not written."], ""
        try:
            contract = load_contract(raw)
        except ContractError as err:
            return None, dropped, [f"`{CONTRACT_PATH}`: {p}" for p in err.problems], ""
        problems = []
        if repo.entry_at(tree, contract.environment.containerfile) is None:
            return None, dropped, [f"`{contract.environment.containerfile}` was not written."], ""
        owners = [a.lower() for a in contract.approvers]
        if owners != [o.lower() for o in target.owners]:
            problems.append(f"`approvers` must be {list(target.owners)}: only the target's "
                            "owners may approve.")
        if not any(repo.entry_at(tree, p) for p in
                   ("CODEOWNERS", ".github/CODEOWNERS", "docs/CODEOWNERS")):
            problems.append("`CODEOWNERS` was not written.")
        commit = workshop.commit(tree, tip, f"Propose the factory contract for {target.name}"
                                 f"\n\n{result.summary.strip()}\n\nWritten by {result.model} "
                                 "and checked by `factory doctor`.\n")
        say("building the image and running every check in it")
        started = time.monotonic()
        try:
            report = audit(repo, commit,
                           lambda c, trusted: self._runners(repo, c, trusted,
                                                            data_root=target.data_dir()),
                           ("component", "feature"), data_root=target.data_dir())
        except Exception as err:  # the image could not be built, or podman failed
            return commit, dropped, [*problems, f"The checks could not be run: {err}"[:1500]], ""
        say(f"audited in {time.monotonic() - started:.0f}s: "
            + ("healthy" if report.healthy else "not clean"))
        for check in report.checks:
            if check.passes is False:
                problems.append(f"Check `{check.check_id}` fails on the trunk as it is: "
                                f"{check.note}"[:1500])
            elif check.hollow:
                problems.append(f"Check `{check.check_id}` still passes when the files it "
                                f"`covers` are deleted ({check.note or 'it does not test them'}).")
        if report.all_static:
            problems.append("Every per-component check is static, so nothing tests behaviour.")
        problems += report.data_problems
        if report.rebuild_failed:
            problems.append("The report does not rebuild: " + report.rebuild[:1500])
        return commit, dropped, problems, report.text()


def environment_notes(target: RepoConfig, gate_app, agent_app, owner_token: str | None
                      ) -> list[str]:
    """What stands between a target and the factory on GitHub's side: whether each App
    can see the repository, and whether the rulesets are in place."""
    from factory.github import GitHubError, call

    notes = []
    for app in (agent_app, gate_app):
        try:
            status, found = call("GET", "/installation/repositories?per_page=100",
                                 token=app.token())
            names = [r["full_name"].lower() for r in (found or {}).get("repositories", [])] \
                if status == 200 else []
        except (GitHubError, OSError) as err:
            notes.append(f"The {app.key} App could not be asked which repositories it sees: "
                         f"{err}")
            continue
        if target.repo.lower() not in names:
            notes.append(
                f"The {app.key} App is not installed on {target.repo}. Add the repository at "
                f"https://github.com/apps/{app.record['slug']}/installations/new and run this "
                "again.")
    if not owner_token and not os.environ.get("GH_OWNER_TOKEN"):
        notes.append(f"Rulesets were not applied, because GH_OWNER_TOKEN is not set. Run "
                     f"`factory rulesets --target {target.name}` with the owner's token before "
                     "the factory is trusted with this repository.")
    return notes
