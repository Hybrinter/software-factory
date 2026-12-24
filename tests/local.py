"""What only the tests use: checks run with no container, and a brief from plain text."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from factory.brief import render_brief
from factory.contract import Check, Contract, Report, load_contract
from factory.git import Repo
from factory.plan import load_plan
from factory.runner import (
    EVIDENCE_ENV,
    EVIDENCE_FILE,
    FORMAT_ID,
    FORMAT_KIND,
    FORMAT_TIMEOUT_S,
    REPORT_ID,
    REPORT_KIND,
    Outcome,
    _tail,
    collect,
    data_problem,
    read_back,
    read_evidence,
)


def brief_for(plan_text: str, slug: str, contract_text: str) -> str:
    """The brief for a plan given as text, under a contract given as text."""
    return render_brief(load_plan(plan_text, slug, load_contract(contract_text)))


class UnsafeLocalRunner:
    """Runs checks as plain subprocesses with no isolation.

    Only for the gate's own tests, where the "repository" is a fixture the test wrote."""

    def __init__(self, repo: Repo, seed_env: str | None = None,
                 contract: Contract | None = None, data_root: Path | None = None) -> None:
        self.repo, self.seed_env = repo, seed_env
        self.contract, self.data_root = contract, data_root
        self.seed = "12345"
        self.changed = None
        self.calls: list[tuple[str, str]] = []

    def run(self, check: Check, tree: str, *, expect_fail: bool = False) -> Outcome:
        self.calls.append((check.id, tree))
        if check.run is None:
            return Outcome(check.id, check.kind, tree, None, 0.0, error="external status check")
        return self._local(check.id, check.kind, check.run, tree, check.timeout_s)[0]

    def rebuild(self, report: Report, tree: str) -> tuple[Outcome, dict[str, bytes]]:
        self.calls.append((REPORT_ID, tree))
        return self._local(REPORT_ID, REPORT_KIND, report.build, tree, report.timeout_s,
                           empty=report.output,
                           take=lambda work: collect(work / report.output, report.output))

    def format(self, run: str, tree: str, paths) -> tuple[Outcome, dict[str, bytes]]:
        self.calls.append((FORMAT_ID, tree))
        return self._local(FORMAT_ID, FORMAT_KIND, run, tree, FORMAT_TIMEOUT_S,
                           take=lambda work: read_back(work, paths))

    def _local(self, check_id: str, kind: str, run: str, tree: str, timeout_s: int,
               empty: str | None = None, take=None) -> tuple[Outcome, dict[str, bytes]]:
        if self.contract is not None:
            wrong = data_problem(self.contract, self.data_root)
            if wrong:
                return Outcome(check_id, kind, tree, None, 0.0, error=wrong), {}
        with tempfile.TemporaryDirectory(prefix="factory-tree-") as tmp, \
                tempfile.TemporaryDirectory(prefix="factory-evidence-") as evidence:
            self.repo.export(tree, Path(tmp))
            if empty:
                shutil.rmtree(Path(tmp) / empty, ignore_errors=True)
            for mount in (self.contract.environment.data if self.contract else ()):
                shutil.copytree(self.data_root / mount.path, Path(tmp) / mount.path,
                                dirs_exist_ok=True)
            env = dict(os.environ)
            env[EVIDENCE_ENV] = str(Path(evidence) / EVIDENCE_FILE)
            if self.seed_env:
                env[self.seed_env] = self.seed
            if self.contract and self.contract.environment.changed_env \
                    and self.changed is not None:
                listed = Path(evidence) / "changed.json"
                listed.write_text(json.dumps(self.changed))
                env[self.contract.environment.changed_env] = str(listed)
            started = time.monotonic()
            try:
                done = subprocess.run(["sh", "-c", run], cwd=tmp, capture_output=True,
                                      timeout=timeout_s, env=env)
            except subprocess.TimeoutExpired:
                return Outcome(check_id, kind, tree, None, time.monotonic() - started,
                               timed_out=True), {}
            written = take(Path(tmp)) if take is not None and done.returncode == 0 else {}
            return Outcome(check_id, kind, tree, done.returncode,
                           time.monotonic() - started, tail=_tail(done.stdout + done.stderr),
                           evidence=read_evidence(Path(evidence)) if take is None else ()), \
                written
