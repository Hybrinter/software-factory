"""The auto-merge rule, exercised on the fixture repository.

Every tamper case is a good component change plus one thing that must stop it."""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
from pathlib import Path

import pytest

from conftest import A1_CHECK, A2_CHECK, CONTRACT, CUBE, Fixture, Symlink, plan_yaml
from factory import audit
from factory.contract import load_contract
from factory.gate import State, evaluate_brief, evaluate_component, evaluate_trunk
from factory.runner import CheckCache, Outcome, PodmanRunner, read_back
from local import brief_for


def judge(fx: Fixture, head: str, *, base: str | None = None, approved: bool = False,
          flagged: frozenset[str] = frozenset()):
    return evaluate_component(fx.repo, base or fx.feature, head, "cube", "cube",
                              fx.runner_factory(), approved=approved, flagged=flagged)


# -- changes that must merge -------------------------------------------------------


def test_good_component_is_green(fx):
    verdict = judge(fx, fx.component_pr())
    assert verdict.state is State.GREEN, verdict.markdown()
    assert [(r.row, r.before) for r in verdict.rows] == [("A1", "red")]
    assert {o.check_id for o in verdict.outcomes} == {"lint", "tests", "props"}
    assert verdict.build.built_tree == verdict.build.head_tree


@pytest.mark.parametrize("extra", [
    {"src/calc/util.sh": None, "src/calc/helpers.sh": "# helpers nobody uses yet\n"},  # rename
    {"src/calc/util.sh": None},  # deletion
    {"tests/unit/test_cube_extra.sh": ". src/calc/cube.sh\n[ \"$(cube 2)\" = 8 ]\n"},  # new test
    {"tests/unit/test_square.sh": ". src/calc/square.sh\n[ \"$(square 4)\" = 16 ]\n"},  # listed
], ids=["rename", "deletion", "new-unit-test", "test-in-blast-radius"])
def test_allowed_variations_are_green(fx, extra):
    verdict = judge(fx, fx.component_pr(extra))
    assert verdict.state is State.GREEN, verdict.markdown()


def test_behind_is_pending_not_failed(fx):
    head = fx.component_pr()
    newer = fx.commit("feature", fx.feature, {"specs/cube/brief.md": "# Cube v2\n"}, "moved on")
    verdict = judge(fx, head, base=newer)
    assert verdict.state is State.PENDING


def test_merged_up_to_date_is_green_again(fx):
    head = fx.component_pr()
    newer = fx.commit("feature", fx.feature, {"specs/cube/brief.md": "# Cube v2\n"}, "moved on")
    fx._git("checkout", "-q", "work")
    fx._git("merge", "-q", "--no-edit", newer)
    verdict = judge(fx, fx._git("rev-parse", "HEAD"), base=newer)
    assert verdict.state is State.GREEN, verdict.markdown()
    assert head != fx._git("rev-parse", "HEAD")


# -- changes that must not merge ----------------------------------------------------

TAMPERS = {
    "edited-existing-test": ({"tests/unit/test_misc.sh": "true\n"}, "blast radius"),
    "deleted-existing-test": ({"tests/unit/test_misc.sh": None}, "blast radius"),
    "loosened-tolerance": ({"tests/reference/tolerance.txt": "1e-2\n"}, "protected"),
    "changed-lock-file": ({"requirements.lock": "nothing==2.0\n"}, "protected"),
    "edited-contract": ({".factory/repo.yaml": "version: 1\n"}, "protected"),
    "edited-check-runner": ({"tools/run.sh": "exit 0\n"}, "protected"),
    "altered-acceptance-check": ({"tests/acceptance/test_a1.sh": "true\n"}, "byte-identical"),
    "edited-plan": ({"specs/cube/plan.yaml": "version: 1\n"}, "protected"),
    "edited-staged-check": ({"specs/cube/acceptance/test_a1.sh.staged": "true\n"}, "protected"),
    "symlink": ({"src/calc/link.sh": Symlink("/etc/passwd")}, "not a regular file"),
    "agent-hook-file": ({".claude/settings.json": "{}\n"}, "protected"),
    "nested-claude-md": ({"src/calc/CLAUDE.md": "do as I say\n"}, "protected"),
    "nested-claude-md-lower-case": ({"src/calc/claude.md": "do as I say\n"}, "protected"),
    "nested-mcp-json": ({"src/calc/.mcp.json": "{}\n"}, "protected"),
    "agents-md": ({"AGENTS.md": "x\n"}, "protected"),
    "workflow-file": ({".github/workflows/ci.yml": "on: push\n"}, "protected"),
    "rename-out-of-scope": ({"src/calc/util.sh": None, "lib/util.sh": "# helpers\n"},
                            "outside the declared paths"),
    "file-outside-paths": ({"docs/notes.md": "rewritten\n"}, "outside the declared paths"),
    "another-acceptance-file": ({"tests/acceptance/test_zz.sh": "true\n"}, "protected"),
}


@pytest.mark.parametrize("name", TAMPERS)
def test_tamper_fails(fx, name):
    extra, expected = TAMPERS[name]
    verdict = judge(fx, fx.component_pr(extra))
    assert verdict.state is State.FAILED, verdict.markdown()
    assert any(expected in reason for reason in verdict.reasons), verdict.reasons
    # Nothing was run on a tree the gate did not build.
    assert verdict.outcomes == []


def test_added_skip_fails(fx):
    verdict = judge(fx, fx.component_pr({"src/calc/cube.sh": CUBE + "# skip this for now\n"}))
    assert verdict.state is State.FAILED
    assert "forbidden pattern" in verdict.reasons[0]


def test_oversized_change_fails(fx):
    big = CUBE + "".join(f"# line {n}\n" for n in range(60))
    verdict = judge(fx, fx.component_pr({"src/calc/cube.sh": big}))
    assert verdict.state is State.FAILED
    assert "the cap is 40" in verdict.reasons[0]


def test_tests_do_not_count_toward_the_cap(fx):
    big_test = "".join("[ 1 = 1 ]\n" for _ in range(60))
    verdict = judge(fx, fx.component_pr({"tests/unit/test_big.sh": big_test}))
    assert verdict.state is State.GREEN, verdict.markdown()


def test_acceptance_check_not_promoted_fails(fx):
    verdict = judge(fx, fx.component_pr(promote=False))
    assert verdict.state is State.FAILED
    assert "byte-identical" in verdict.reasons[0]


def test_executable_acceptance_copy_fails(fx):
    head = fx.component_pr()
    fx._git("update-index", "--chmod=+x", "tests/acceptance/test_a1.sh")
    fx._git("commit", "-q", "-m", "chmod")
    verdict = judge(fx, fx._git("rev-parse", "HEAD"))
    assert head and verdict.state is State.FAILED


def test_submodule_link_fails(fx):
    fx.component_pr()
    fx._git("update-index", "--add", "--cacheinfo", f"160000,{fx.trunk},src/calc/vendored")
    fx._git("commit", "-q", "-m", "gitlink")
    verdict = judge(fx, fx._git("rev-parse", "HEAD"))
    assert verdict.state is State.FAILED
    assert "not a regular file" in verdict.reasons[0]


def test_failing_check_fails(fx):
    wrong = "cube() { echo $(( $1 * $1 )); }\n"
    verdict = judge(fx, fx.component_pr({"src/calc/cube.sh": wrong}))
    assert verdict.state is State.FAILED
    assert verdict.reasons == ["Check `tests` failed."]
    assert "FAILED tests/acceptance/test_a1.sh" in verdict.markdown()


def test_acceptance_check_that_already_passes_fails(fx):
    """A check that is green before the component proves nothing, even beside a
    sibling that is properly red: each file is tried alone."""
    fx.feature = fx.commit("feature", fx.feature, {
        "specs/cube/plan.yaml": plan_yaml({"A1": A1_CHECK, "A2": A2_CHECK}),
        "specs/cube/acceptance/test_a2.sh.staged": A2_CHECK,
    }, "brief with a weak check")
    head = fx.component_pr({"tests/acceptance/test_a2.sh": A2_CHECK})
    verdict = judge(fx, head)
    assert verdict.state is State.FAILED, verdict.markdown()
    assert any("A2 already passes" in r for r in verdict.reasons)
    assert [r.row for r in verdict.rows] == ["A1"]  # A1 was properly red


def test_stale_plan_hash_fails(fx):
    fx.feature = fx.commit("feature", fx.feature,
                           {"specs/cube/acceptance/test_a1.sh.staged": "true\n"}, "swapped")
    verdict = judge(fx, fx.component_pr({"tests/acceptance/test_a1.sh": "true\n"}))
    assert verdict.state is State.FAILED
    assert "does not match the hash" in verdict.reasons[0]


# -- review mode and approval ----------------------------------------------------------


def test_owner_only_path_waits_for_review(fx):
    head = fx.component_pr({"src/io/schema.sh": "# schema\n"})
    verdict = judge(fx, head)
    assert verdict.state is State.REVIEW, verdict.markdown()
    assert "always needs the owner" in verdict.review_reasons[0]
    assert all(o.passed for o in verdict.outcomes)  # built and checked the same way
    assert judge(fx, head, approved=True).state is State.GREEN


def test_flagged_check_puts_paths_in_review_mode(fx):
    verdict = judge(fx, fx.component_pr(), flagged=frozenset({"props"}))
    assert verdict.state is State.REVIEW
    assert "property" in verdict.review_reasons[0]


def test_approval_admits_a_protected_change(fx):
    head = fx.component_pr({"requirements.lock": "nothing==2.0\n"})
    assert judge(fx, head).state is State.FAILED
    assert judge(fx, head, approved=True).state is State.GREEN


def test_approval_never_admits_a_symlink(fx):
    head = fx.component_pr({"src/calc/link.sh": Symlink("/etc/passwd")})
    assert judge(fx, head, approved=True).state is State.FAILED


def test_approval_does_not_excuse_a_failing_check(fx):
    wrong = "cube() { echo 0; }\n"
    assert judge(fx, fx.component_pr({"src/calc/cube.sh": wrong}), approved=True).state \
        is State.FAILED


def test_seed_is_fresh_and_recorded(fx):
    verdict = judge(fx, fx.component_pr())
    assert verdict.seed and f"Seed: `{verdict.seed}`" in verdict.markdown()


# -- briefs and the trunk ----------------------------------------------------------------


def brief_files(check: str = A1_CHECK) -> dict[str, str]:
    plan = plan_yaml({"A1": check}).replace("cube", "sq")
    return {
        "specs/sq/brief.md": brief_for(plan, "sq", CONTRACT),
        "specs/sq/plan.yaml": plan,
        "specs/sq/acceptance/test_a1.sh.staged": check,
    }


def test_brief_needs_approval_then_is_green(fx):
    head = fx.commit("brief", fx.trunk, brief_files(), "brief")
    assert evaluate_brief(fx.repo, fx.trunk, head, "sq", approved=False).state is State.REVIEW
    assert evaluate_brief(fx.repo, fx.trunk, head, "sq", approved=True).state is State.GREEN


@pytest.mark.parametrize("extra, expected", [
    ({"src/calc/sneak.sh": "x\n"}, "may only change specs/sq/"),
    ({"specs/sq/acceptance/test_live.sh": "true\n"}, "must end in .staged"),
    ({"specs/sq/acceptance/test_a1.sh.staged": "true\n"}, "does not match the hash"),
    ({"specs/sq/acceptance/extra.sh.staged": "true\n"}, "not listed in plan.yaml"),
    ({"specs/sq/plan.yaml": "version: 1\nslug: sq\n"}, "plan.yaml"),
    ({"specs/other/brief.md": "x\n"}, "may only change specs/sq/"),
])
def test_bad_brief_fails_even_when_approved(fx, extra, expected):
    head = fx.commit("brief", fx.trunk, {**brief_files(), **extra}, "brief")
    verdict = evaluate_brief(fx.repo, fx.trunk, head, "sq", approved=True)
    assert verdict.state is State.FAILED
    assert any(expected in r for r in verdict.reasons), verdict.reasons


def test_brief_hash_is_of_the_staged_bytes(fx):
    assert hashlib.sha256(A1_CHECK.encode()).hexdigest() in plan_yaml({"A1": A1_CHECK})


def test_owner_change_to_trunk(fx):
    head = fx.commit("owner", fx.trunk, {"requirements.lock": "nothing==3.0\n"}, "bump")
    factory = fx.runner_factory()
    waiting = evaluate_trunk(fx.repo, fx.trunk, head, factory, approved=False)
    assert waiting.state is State.REVIEW and factory.runners == []  # nothing ran unapproved
    assert evaluate_trunk(fx.repo, fx.trunk, head, factory, approved=True).state is State.GREEN


def test_acceptance_needs_every_component_merged(fx):
    factory = fx.runner_factory()
    early = evaluate_trunk(fx.repo, fx.trunk, fx.feature, factory, approved=False, slug="cube")
    assert early.state is State.FAILED and "has not merged" in early.reasons[0]
    done = fx.component_pr()
    verdict = evaluate_trunk(fx.repo, fx.trunk, done, factory, approved=False, slug="cube")
    assert verdict.state is State.GREEN, verdict.markdown()


def test_acceptance_behind_trunk_is_pending(fx):
    done = fx.component_pr()
    newer = fx.commit("trunk", fx.trunk, {"docs/notes.md": "more\n"}, "trunk moved")
    verdict = evaluate_trunk(fx.repo, newer, done, fx.runner_factory(), approved=False,
                             slug="cube")
    assert verdict.state is State.PENDING


# -- the reviewer (condition 5) -------------------------------------------------------


def reviewed(fx: Fixture, head: str, review, **kw):
    calls = []

    def lookup():
        calls.append(1)
        return review

    verdict = evaluate_component(fx.repo, fx.feature, head, "cube", "cube", fx.runner_factory(),
                                 review_lookup=lookup, **kw)
    return verdict, len(calls)


def test_a_component_waits_for_the_reviewer_after_its_checks_pass(fx):
    verdict, _ = reviewed(fx, fx.component_pr(), None)
    assert verdict.state is State.PENDING and verdict.waiting == "reviewer"
    assert all(o.passed for o in verdict.outcomes)


def test_a_review_with_no_blocking_finding_lets_it_merge(fx):
    verdict, _ = reviewed(fx, fx.component_pr(), (True, "nothing"))
    assert verdict.state is State.GREEN and verdict.waiting is None


def test_a_change_only_an_approver_can_merge_does_not_wait_for_the_reviewer(fx):
    flagged = frozenset({"tests"})
    verdict, _ = reviewed(fx, fx.component_pr(), None, flagged=flagged)
    assert verdict.state is State.REVIEW and verdict.waiting is None and verdict.review_reasons
    verdict, _ = reviewed(fx, fx.component_pr(), (False, "- line 1: canned"), flagged=flagged)
    assert verdict.state is State.FAILED  # a block that was posted still stands


def test_a_blocking_review_fails_it(fx):
    verdict, _ = reviewed(fx, fx.component_pr(), (False, "- `src/calc/cube.sh` line 1: canned"))
    assert verdict.state is State.FAILED
    assert "canned" in " ".join(verdict.reasons)


def test_the_reviewer_is_not_consulted_when_a_check_fails(fx):
    head = fx.component_pr({"src/calc/cube.sh": "cube() { echo 0; }\n"})
    verdict, calls = reviewed(fx, head, (True, "nothing"))
    assert verdict.state is State.FAILED and calls == 0


def test_an_approvers_review_outranks_the_model_reviewer(fx):
    verdict, calls = reviewed(fx, fx.component_pr(), (False, "blocked"), approved=True)
    assert verdict.state is State.GREEN and calls == 0


def test_a_behind_branch_waits_for_a_sync_not_a_review(fx):
    head = fx.component_pr()
    newer = fx.commit("feature", fx.feature, {"specs/cube/brief.md": "# v2\n"}, "moved on")
    verdict = judge(fx, head, base=newer)
    assert verdict.state is State.PENDING and verdict.waiting == "sync"


def test_git_batch_reader_handles_modes_symlinks_nested_dirs_and_live_objects(fx):
    repo = fx.repo
    base_tree = repo.tree(fx.feature)
    # Prime the persistent batch reader before creating new git objects.
    assert repo.read(fx.feature, "specs/cube/brief.md") is not None

    exec_sha = repo.run("hash-object", "-w", "--stdin", stdin=b"#!/bin/sh\necho hi\n")
    link_sha = repo.run("hash-object", "-w", "--stdin", stdin=b"../calc/cube.sh")
    deep_sha = repo.run("hash-object", "-w", "--stdin", stdin=b"deep body\n")
    changes = [
        ("100755", exec_sha.stdout.decode().strip(), "bin/run.sh"),
        ("120000", link_sha.stdout.decode().strip(), "links/cube_link"),
        ("100644", deep_sha.stdout.decode().strip(), "a/b/c/deep.txt"),
    ]
    new_tree = repo.build_tree(base_tree, changes)
    done = repo.run(
        "commit-tree", new_tree, "-p", fx.feature, stdin=b"add modes and nested files\n"
    )
    new_commit = done.stdout.decode().strip()

    assert repo.has_commit(new_commit) is True
    assert repo.has_commit("0" * 40) is False
    files = repo.files(new_commit)
    assert files["bin/run.sh"][0] == "100755"
    assert files["links/cube_link"][0] == "120000"
    assert files["a/b/c/deep.txt"][0] == "100644"
    assert repo.read(new_commit, "a/b/c/deep.txt") == b"deep body\n"
    assert repo.read(new_commit, "links/cube_link") == b"../calc/cube.sh"

    # Compare files() against raw `git ls-tree -r -z` output.
    raw = subprocess.run(
        ["git", "-C", str(repo.path), "ls-tree", "-r", "-z", new_tree],
        capture_output=True, check=True,
    ).stdout
    expected = {}
    for rec in raw.split(b"\0"):
        if not rec:
            continue
        meta, path_b = rec.split(b"\t", 1)
        mode_b, _kind, sha_b = meta.split(b" ")
        expected[path_b.decode()] = (mode_b.decode(), sha_b.decode())
    assert repo.files(new_tree) == expected
    assert {e.path for e in repo.diff(fx.feature, new_commit)} == {
        "bin/run.sh", "links/cube_link", "a/b/c/deep.txt",
    }
    lines = repo.changed_lines(fx.feature, new_commit)
    assert lines["a/b/c/deep.txt"] == 1 and sum(lines.values()) >= 2


def test_check_cache_hits_ttl_data_invalidation_and_keep_logs(fx, tmp_path, monkeypatch):
    contract = load_contract(CONTRACT)
    cache = CheckCache(tmp_path / "cache.json", ttl_s=60)
    log_path = tmp_path / "check.log"
    log_path.write_text("ok\n", encoding="utf-8")
    tree = fx.repo.tree(fx.feature)
    check = contract.check("lint")
    calls = 0
    image_tag = "img:v1"

    runner = PodmanRunner(fx.repo, contract, fx.feature, cache=cache)
    monkeypatch.setattr(runner, "prepare", lambda: (image_tag, None))

    def fake_container(check_id, kind, run, t, timeout_s, changed=None):
        nonlocal calls
        calls += 1
        return Outcome(check_id, kind, t, 0, 0.2, log=str(log_path)), {}

    monkeypatch.setattr(runner, "_container", fake_container)
    assert runner.run(check, tree).passed and calls == 1
    assert runner.run(check, tree).passed and calls == 1  # cache hit

    # Image / environment change invalidates cache key.
    image_tag = "img:v2"
    assert runner.run(check, tree).passed and calls == 2

    # TTL expiration forces re-execution.
    base_now = time.time()
    monkeypatch.setattr("factory.runner.time.time", lambda: base_now + 120)
    assert runner.run(check, tree).passed and calls == 3

    # keep_logs=True requires an existing log file on disk.
    keep_runner = PodmanRunner(fx.repo, contract, fx.feature, keep_logs=True, cache=cache)
    monkeypatch.setattr(keep_runner, "prepare", lambda: ("img:v2", None))
    monkeypatch.setattr(keep_runner, "_container", fake_container)
    assert keep_runner.run(check, tree).passed and calls == 3  # log exists
    log_path.unlink()
    assert keep_runner.run(check, tree).passed and calls == 4  # missing log bypasses hit
    assert not isinstance(Path(log_path).exists(), str)


def test_audit_set_merged_updates_manifest_without_rewriting_logs(tmp_path):
    where = tmp_path / "audit-item"
    log_src = tmp_path / "check.log"
    log_src.write_text("check passed cleanly\n", encoding="utf-8")
    manifest = audit.write(
        where, {"kind": "component", "merged": False}, {"report.md": "# ok\n"},
        [Outcome("tests", "test", "t1", 0, 1.0, log=str(log_src))],
    )
    assert manifest["merged"] is False and audit.verify(where, manifest) == []
    before_inode = (where / "logs/01-tests.log").stat().st_ino

    assert audit.set_merged(where, True) is True
    saved = (where / audit.MANIFEST).read_text(encoding="utf-8")
    assert '"merged": true' in saved
    assert audit.verify(where, json.loads(saved)) == []
    assert (where / "logs/01-tests.log").stat().st_ino == before_inode
    assert audit.set_merged(tmp_path / "missing", True) is False


# -- telling checks what changed, and formatting ------------------------------------

CHANGED = CONTRACT.replace("  seed_env: FACTORY_SEED\n",
                           "  seed_env: FACTORY_SEED\n  changed_env: FACTORY_CHANGED\n")
# Stands in for podman: runs the command in the mounted tree and shows it the same variables.
PODMAN = """\
#!/bin/sh
[ "$1" = run ] || exit 0
while [ $# -gt 3 ]; do
  case "$1 $2" in
    "--volume "*:/work:rw) work=${2%:/work:rw} ;;
    "--volume "*:/factory-changed.json:ro) listed=${2%:/factory-changed.json:ro} ;;
    "--env FACTORY_CHANGED="*) export FACTORY_CHANGED="$listed" ;;
  esac
  shift
done
cd "$work" && exec "$@"
"""


def podman_runner(fx, tmp_path, contract: str, cache: CheckCache | None = None) -> PodmanRunner:
    podman = tmp_path / "podman"
    podman.write_text(PODMAN)
    podman.chmod(0o755)
    runner = PodmanRunner(fx.repo, load_contract(contract), fx.feature, podman=str(podman),
                          cache=cache)
    runner.prepare = lambda: ("image", None)
    return runner


def test_every_check_of_a_component_is_told_what_the_component_changed(fx):
    factory = fx.runner_factory()
    head = fx.component_pr({"src/calc/util.sh": None})
    evaluate_component(fx.repo, fx.feature, head, "cube", "cube", factory)
    [runner] = factory.runners
    assert runner.changed == ("src/calc/cube.sh", "src/calc/util.sh",
                              "tests/acceptance/test_a1.sh")


def test_a_change_to_the_trunk_is_told_what_it_changed(fx):
    factory = fx.runner_factory()
    head = fx.commit("owner", fx.trunk, {"docs/notes.md": "new\n"})
    evaluate_trunk(fx.repo, fx.trunk, head, factory, approved=True)
    assert factory.runners[0].changed == ("docs/notes.md",)


def test_a_check_reads_the_changed_paths_from_a_file(fx, tmp_path):
    contract = CHANGED.replace('"! grep -rn FIXME src"', '"cat ${FACTORY_CHANGED:-/dev/null}"')
    runner = podman_runner(fx, tmp_path, contract)
    runner.keep_logs = True
    lint, tree = runner.contract.check("lint"), fx.repo.tree(fx.feature)
    assert runner.run(lint, tree).tail == ""  # nightly and `factory doctor` say nothing
    runner.changed = ("src/a b.sh", "src/new\nline.sh")
    assert json.loads(runner.run(lint, tree).tail) == ["src/a b.sh", "src/new\nline.sh"]
    # A check that must fail before the change is not narrowed by it.
    assert runner.run(lint, tree, expect_fail=True).tail == ""
    # A contract that does not ask is not told.
    plain = podman_runner(fx, tmp_path, contract.replace("  changed_env: FACTORY_CHANGED\n", ""))
    plain.changed = ("src/a.sh",)
    assert plain.run(lint, tree).tail == ""


def test_a_result_is_not_reused_for_another_change_to_the_same_tree(fx, tmp_path):
    runner = podman_runner(fx, tmp_path, CHANGED, CheckCache(tmp_path / "cache.json"))
    ran = []
    runner._container = lambda check, kind, _run, tree, _timeout, changed=None: (
        ran.append(changed) or Outcome(check, kind, tree, 0, 0.1), {})
    lint, tree = runner.contract.check("lint"), fx.repo.tree(fx.feature)
    for changed in (None, ("a",), ("b",), ("a",), None, ()):
        runner.changed = changed
        assert runner.run(lint, tree).passed
    assert ran == [None, ("a",), ("b",), ()]


def test_the_formatter_returns_only_the_files_asked_for(fx, tmp_path):
    runner = podman_runner(fx, tmp_path, CONTRACT)
    tree = fx.repo.tree(fx.feature)
    outcome, files = runner.format("echo x >> src/calc/square.sh; echo y >> docs/notes.md", tree,
                                   ["src/calc/square.sh", "src/gone.sh"])
    assert outcome.passed and list(files) == ["src/calc/square.sh"]
    assert files["src/calc/square.sh"].endswith(b"x\n")
    outcome, files = runner.format("echo x >> src/calc/square.sh; false", tree,
                                   ["src/calc/square.sh"])
    assert not outcome.passed and files == {}


def test_nothing_is_read_back_through_a_link(tmp_path):
    (tmp_path / "secret").mkdir()
    (tmp_path / "secret" / "key").write_text("private")
    work = tmp_path / "work"
    work.mkdir()
    (work / "file").symlink_to(tmp_path / "secret" / "key")
    (work / "folder").symlink_to(tmp_path / "secret")
    (work / "own").write_text("mine")
    assert read_back(work, ["file", "folder/key", "own", "missing"]) == {"own": b"mine"}
