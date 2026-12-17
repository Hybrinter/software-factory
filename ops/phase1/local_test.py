"""The phase 1 scenario against a local repository, with real containers and no GitHub.

    uv run python ops/phase1/local_test.py

Useful before the GitHub run: it exercises the gate core, the Podman runner and
`doctor` on the sandbox package in about a minute.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import scenario as sc  # noqa: E402
from workspace import Workspace  # noqa: E402

from factory.doctor import audit  # noqa: E402
from factory.gate import evaluate_brief, evaluate_component  # noqa: E402
from factory.git import Repo  # noqa: E402
from factory.runner import PodmanRunner  # noqa: E402


def main() -> int:
    work = Workspace(Path(tempfile.mkdtemp(prefix="factory-p1-local-")))
    repo = Repo(work.path)

    def runner(contract, trusted):
        return PodmanRunner(repo, contract, trusted)

    failures = 0

    def record(name: str, expect: str, verdict, reason: str = "") -> None:
        nonlocal failures
        ok = verdict.state.value == expect and (
            not reason or any(reason in r for r in verdict.reasons))
        failures += not ok
        first = (verdict.reasons or [""])[0][:110]
        print(f"[{'ok  ' if ok else 'FAIL'}] {name:28} {verdict.state.value:8} {first}", flush=True)
        if not ok:
            print(verdict.markdown())

    trunk = work.commit(None, sc.quadlab_files(), "quadlab")

    report = audit(repo, trunk, runner)
    print(report.text(), "\n")
    failures += not report.healthy
    hollow = sc.quadlab_files()[".factory/repo.yaml"].replace(
        "protected:", sc.HOLLOW_CHECK + "protected:")
    flagged = audit(repo, work.commit(trunk, {".factory/repo.yaml": hollow}, "hollow"), runner)
    ok = flagged.flagged == ["smoke"]
    failures += not ok
    print(f"[{'ok  ' if ok else 'FAIL'}] doctor flags the hollow check: {flagged.flagged}\n")

    slug = "simpson"
    brief = work.commit(trunk, sc.brief_files(slug, "simpson", sc.SIMPSON_ROWS), "brief")
    record("brief (unapproved)", "review", evaluate_brief(repo, trunk, brief, slug, False))
    record("brief (approved)", "green", evaluate_brief(repo, trunk, brief, slug, True))

    for case in sc.ALLOWED + sc.TAMPERS:
        extra = {k.format(slug=slug): v for k, v in case.extra.items()}
        head = work.commit(brief, {**sc.GOOD, **extra}, case.name)
        record(case.name, case.expect,
               evaluate_component(repo, brief, head, slug, "simpson", runner), case.reason)

    moved = work.commit(brief, {f"specs/{slug}/brief.md": sc.BRIEF + "\n"}, "feature moved on")
    behind = work.commit(brief, sc.GOOD, "behind")
    record("behind", "pending", evaluate_component(repo, moved, behind, slug, "simpson", runner))

    weak = work.commit(trunk, sc.brief_files("weak", "noop", sc.WEAK_ROWS), "weak brief")
    head = work.commit(weak, sc.WEAK_GOOD, "noop")
    record(sc.WEAK_CASE.name, "failed",
           evaluate_component(repo, weak, head, "weak", "noop", runner), sc.WEAK_CASE.reason)

    print(f"\n{'all as required' if not failures else f'{failures} FAILED'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
