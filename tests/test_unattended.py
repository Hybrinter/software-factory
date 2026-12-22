"""Running with nobody watching (design section 3, phase 4): messages that arrive once,
starting again after a stop, the nightly stage, the weekly
report and changes the owner makes directly."""

from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import CUBE
from factory import credentials, proxy, report, service
from factory import store as st
from factory.agents import AgentResult
from factory.building import FAILURE_CHARS, failure_lines
from factory.gate import State
from factory.sandbox import Sandbox
from factory.service import REVIEW_PASS, REVIEW_SAME_VENDOR, GateService
from factory.upkeep import NIGHTLY_LABEL, week_bounds, week_of
from fakes import TARGET, World, write

GOOD = write({"src/calc/cube.sh": CUBE})
USED_UP = {"weekly": {"remaining": 0.0, "resets_at": time.time() + 7200},
           "five_hour": {"remaining": 0.5, "resets_at": time.time() + 600}}


@pytest.fixture
def world(fx, tmp_path) -> World:
    return World(fx, tmp_path)


def configure(world: World, **changes) -> None:
    world.daemon.config = dataclasses.replace(world.daemon.config, **changes)


# -- messages ----------------------------------------------------------------------------


def test_a_comment_that_arrived_before_the_line_dropped_is_not_posted_again(world):
    world.store.queue("fix", "comment", 7, "The brief is ready.")
    posted = world.hub.comment

    def drops_after_posting(number, body):
        posted(number, body)
        raise ConnectionError("the reply was lost")

    world.hub.comment = drops_after_posting
    with pytest.raises(ConnectionError):
        world.daemon.flush()
    assert len(world.store.outgoing()) == 1  # not known to have arrived
    world.hub.comment = posted
    world.daemon.flush()
    assert not world.store.outgoing()
    [(number, body)] = world.hub.comments
    assert number == 7 and body.startswith("The brief is ready.")


def test_what_cannot_be_sent_waits_and_nothing_overtakes_it(world):
    world.daemon.strict = False
    world.store.queue("fix", "comment", 7, "first")
    world.store.queue("fix", "label", 7, "decision-needed")
    posted = world.hub.comment
    world.hub.comment = lambda number, body: (_ for _ in ()).throw(TimeoutError("away"))
    world.daemon.flush()
    assert len(world.store.outgoing()) == 2 and not world.hub.labels
    world.hub.comment = posted
    world.daemon.flush()
    assert not world.store.outgoing() and world.hub.labels == [(7, "decision-needed")]
    assert world.hub.said(7).startswith("first")


def test_an_issue_that_was_opened_before_a_stop_is_found_and_not_opened_twice(world):
    marker = world.store.queue("fix", "issue", None, "A check fails.", title="Nightly",
                               labels=[NIGHTLY_LABEL])
    [item] = world.store.outgoing()
    world.store.attempted(item)  # the daemon stopped after asking and before the answer
    world.hub.open_issue("Nightly", f"A check fails.\n\n{marker}", [NIGHTLY_LABEL])
    world.daemon.flush()
    assert len(world.hub.issues) == 1 and not world.store.outgoing()


# -- starting again ----------------------------------------------------------------------


def test_a_run_cut_off_by_a_stop_is_closed_and_is_not_an_attempt(world):
    world.store.start_run("fix", "cube", "cube", "build", 1, "claude", "sonnet")
    cleared = []
    daemon = world.start()
    daemon._housekeeping = lambda: cleared.append(1) or 3
    world.agents.builds = [GOOD]
    daemon.run(until_idle=True, max_steps=60)
    first, second = world.store.runs()[:2]
    assert first["failure"] == "interrupted" and first["finished_at"] is not None
    assert second["stage"] == "build" and second["attempt"] == 1  # the first did not count
    assert world.state().state == st.MERGED and world.state().attempts == 1
    assert cleared == [1]
    [start] = [i for i in world.store.incidents() if i["kind"] == "start"]
    assert json.loads(start["detail"])["interrupted"] == ["build:cube:cube"]
    assert json.loads(start["detail"])["cleared"] == 3


def test_a_start_removes_the_last_daemons_containers_scratch_files_and_proxies(tmp_path):
    calls = []

    class Podman(Sandbox):
        def _podman(self, *args, check=True, timeout=600):
            calls.append(args)
            listed = {"label=factory.session=daemon": "aaa bbb\n",
                      "label=factory.proxy": "ccc\n"}.get(args[-1], "")
            return subprocess.CompletedProcess(args, 0, stdout=listed, stderr="")

    (tmp_path / "factory-build-1" / "work").mkdir(parents=True)
    (tmp_path / "factory-review-2").mkdir()
    sandbox = Podman(podman="true")  # the checks' container has no podman to call
    assert sandbox.clear_session("daemon", tmp_path) == 4 and not list(tmp_path.iterdir())
    assert ("rm", "--force", "--time", "0", "aaa", "bbb") in calls
    # A proxy can outlive the process that keeps its container and still show as running.
    assert sandbox.reset_proxies() == 1 and calls[-1] == ("rm", "--force", "--time", "0", "ccc")


def test_the_proxy_keeps_tunnelling_when_nothing_reads_its_log(monkeypatch):
    def gone(*_args, **_kw):
        raise BrokenPipeError

    monkeypatch.setattr("builtins.print", gone)
    proxy.log(target="api.anthropic.com:443", allowed=True)  # does not raise


def test_an_error_on_one_feature_is_recorded_and_the_owner_hears_after_three(world):
    world.daemon.strict = False
    world.store.save_request(st.RequestState("fix", 7, "cube", "feature", state=st.R_BUILDING))

    def broken(*_args):
        raise RuntimeError("the plan could not be read")

    world.daemon.build = broken
    for _ in range(3):
        world.daemon._held = {key: (count, 0.0) for key, (count, _t) in
                              world.daemon._held.items()}  # the wait is over
        world.daemon.step()
    assert world.daemon._held["fix/cube/cube"][0] == 3
    world.daemon.step()  # held back: nothing is tried, and nothing more is said
    errors = [i for i in world.store.incidents() if i["kind"] == "error"]
    assert len(errors) == 3 and "the plan could not be read" in errors[0]["detail"]
    assert "keeps hitting an internal error" in world.hub.said(7)
    assert len(world.hub.comments) == 1


def test_an_outage_is_not_blamed_on_the_request(world):
    world.daemon.strict = False

    def away(*_args):
        raise TimeoutError("timed out")

    world.daemon.build = away
    with pytest.raises(TimeoutError):
        world.daemon.step()
    assert not world.daemon._held and not world.store.incidents()


def test_work_unfinished_at_a_usage_limit_is_there_for_the_next_session(world):
    def half(worktree):
        (worktree / "src/calc").mkdir(parents=True, exist_ok=True)
        (worktree / "src/calc/cube.sh").write_text("# half written\n")
        return AgentResult("claude", "sonnet", failure="usage_limit",
                           resets_at=time.time() + 3600, summary="limit")

    def finish(worktree):
        assert (worktree / "src/calc/cube.sh").read_text() == "# half written\n"
        (worktree / "src/calc/cube.sh").write_text(CUBE)

    world.agents.builds = [half, finish]
    world.run()
    assert world.state().attempts == 0 and world.state().head
    assert not world.remote_has("work/cube/cube")  # nothing unfinished is pushed
    world.store.park("claude", time.time() - 1, "the window reset")
    world.run()
    assert world.state().state == st.MERGED and world.state().attempts == 1
    assert "cut off when the usage window closed" in world.agents.build_calls[1]["prompt"]


@pytest.mark.parametrize("how", ["step", "run"])
def test_a_retired_target_waits_and_does_not_stop_the_others(world, how):
    """Its features, requests and messages stay in the records when it leaves
    `factory.yaml`; everything else goes on."""
    world.store.add_feature("gone", "old")  # a feature filed by hand, with no request
    world.store.save_request(st.RequestState("gone", 3, "busy", "feature", st.R_BUILDING))
    world.store.add_feature("gone", "busy")
    world.store.save_request(st.RequestState("gone", 4, "new", "feature", st.R_NEW))
    world.store.queue("gone", "comment", 3, "still to say")
    world.agents.builds = [GOOD]
    if how == "run":
        world.run()
        [told] = [i for i in world.store.incidents() if i["kind"] == "error"]
        assert "gone is not in factory.yaml" in told["detail"] and "busy" in told["detail"]
    else:
        while world.daemon.step():
            pass
    assert world.state().state == st.MERGED
    assert [item.target for item in world.store.outgoing()] == ["gone"]
    assert world.store.request("gone", 4).state == st.R_NEW


# -- without a model to hand ----------------------------------------------------------------


def test_the_review_waits_when_googles_window_is_used_up(world):
    world.agents.builds = [GOOD]
    world.agents.agy_quota = lambda: USED_UP
    world.run()
    assert world.state().state == st.REVIEW and not world.agents.review_calls
    assert world.store.parked("agy")


def test_a_long_check_output_is_cut_to_its_failures_and_its_end(world, tmp_path):
    noise = [f"tests/test_{n}.py::test_error_{n} PASSED" for n in range(900)]
    lines = [*noise[:400], "    def test_cube():", ">       assert cube(3) == 27",
             "E       assert 0 == 27", "", "tests/test_cube.py:4: AssertionError", *noise[400:],
             "1 failed, 900 passed"]
    log = tmp_path / "check.log"
    log.write_text("\n".join(lines), encoding="utf-8")
    check = {"id": "tests", "tail": "\n".join(lines)[-6000:], "log": str(log)}
    text = world.daemon.check_output(world.state(), check)
    assert "E       assert 0 == 27" in text and "tests/test_cube.py:4: AssertionError" in text
    assert "    def test_cube():" in text  # the lines around a failure come with it
    assert "test_error_100 " not in text  # a passing test is not one, whatever its name
    assert text.endswith("1 failed, 900 passed\n```") and len(text) < 3000
    assert not world.agents.task_calls

    short = world.daemon.check_output(world.state(), {"id": "tests", "tail": "FAILED x"})
    assert short == "Output of `tests`:\n\n```\nFAILED x\n```"
    quiet = {"id": "tests", "tail": "\n".join(noise)}  # nothing in it speaks of a failure
    assert world.daemon.check_output(world.state(), quiet).startswith("Output of `tests`:")


def test_the_first_failures_are_kept_when_there_are_too_many():
    text = failure_lines("\n".join(f"error {n}: " + "x" * 500 for n in range(100)))
    assert text.startswith("error 0:") and text.endswith("\n...") and "error 99" not in text
    assert len(text) <= FAILURE_CHARS + 4


def test_the_api_key_and_every_login_token_are_searched_for(tmp_path, monkeypatch):
    secrets, login = tmp_path / "config" / "secrets", tmp_path / "login"
    secrets.mkdir(parents=True)
    login.mkdir()
    (secrets / "claude-oauth-token").write_text("sk-ant-oat01-" + "a" * 40 + "\n")
    (secrets / "anthropic-api-key").write_text("sk-ant-usr01-" + "b" * 40 + "\n")
    (login / credentials.AGY_LOGIN_FILES[0]).write_text(json.dumps(
        {"token": {"access": "ya29." + "c" * 11, "refresh": "1//" + "d" * 40, "n": 5,
                   "short": "e" * 15}}))
    monkeypatch.setenv("FACTORY_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("FACTORY_AGY_LOGIN_DIR", str(login))
    found = credentials.load_secrets()
    assert found == {"CLAUDE_CODE_OAUTH_TOKEN": "sk-ant-oat01-" + "a" * 40,
                     "ANTHROPIC_API_KEY": "sk-ant-usr01-" + "b" * 40,
                     "agy login token 1": "ya29." + "c" * 11,  # exactly the shortest kept
                     "agy login token 2": "1//" + "d" * 40}
    scanner = credentials.Scanner(found)
    assert [leak.secret for leak in scanner.scan("key=sk-ant-usr01-" + "b" * 40, "a log")] == \
        ["ANTHROPIC_API_KEY"]
    (login / credentials.AGY_LOGIN_FILES[0]).write_text("not json " + "f" * 30)
    assert credentials.load_secrets()["agy login token 1"] == "not json " + "f" * 30


# -- the gate ----------------------------------------------------------------------------


def gate_service(tmp_path) -> GateService:
    gate = GateService.__new__(GateService)
    gate.config, gate.state = TARGET, tmp_path
    return gate


def test_a_merge_the_gate_did_not_live_to_record_is_recorded_when_it_looks_again(tmp_path):
    gate = gate_service(tmp_path)
    intent = {"repo": "o/r", "target": "fix", "pr": 5, "head": "abc", "kind": "component",
              "slug": "cube", "component": "cube", "state": "green", "merged": None,
              "merging": True, "checks": [{"id": "tests", "passed": True}]}
    gate.append(intent)
    pull = {"state": "closed", "merged": True, "head": {"sha": "abc"}}
    target, verdict = gate.settle(5, pull)
    assert verdict.state is State.GREEN and verdict.merged and target.component == "cube"
    last = gate.records()[-1]
    assert last["merged"] is True and last["settled"] and "merging" not in last
    assert last["checks"] == intent["checks"]  # the evidence is the one gathered before
    assert gate.settle(5, pull)[1] is None and len(gate.records()) == 2  # once


def test_a_pull_request_merged_by_someone_else_is_not_recorded_as_the_gates(tmp_path):
    gate = gate_service(tmp_path)
    gate.append({"repo": "o/r", "target": "fix", "pr": 5, "head": "abc", "kind": "component",
                 "state": "failed", "merged": None})
    assert gate.settle(5, {"state": "closed", "merged": True, "head": {"sha": "abc"}})[1] is None
    assert gate.settle(6, {"state": "closed", "merged": False, "head": {"sha": "x"}})[1] is None
    assert len(gate.records()) == 1


def test_a_strict_repository_does_not_count_a_same_vendor_review(tmp_path, monkeypatch):
    gate = gate_service(tmp_path)
    monkeypatch.setattr(service, "app_record", lambda name: {"slug": "agent"})
    reviews = [{"user": {"login": "agent[bot]"}, "commit_id": "abc",
                "body": f"fine\n\n{REVIEW_SAME_VENDOR}\n\n{REVIEW_PASS}"}]
    gate.github = type("Hub", (), {"pages": staticmethod(lambda path: reviews)})()
    assert gate.reviewer_result(5, "abc")[0] is True
    assert gate.reviewer_result(5, "abc", strict=True) is None


# -- changes the owner makes directly ----------------------------------------------------


def test_the_gate_is_asked_about_an_owner_change_once_and_again_on_approval(world):
    world.fx._git("branch", "work/owner-fix-typo", "trunk")  # as `factory propose` pushes it
    asked, usual = [], world.gate

    def gate(target, number):
        if world.hub.pulls[number][0] != "work/owner-fix-typo":
            return usual(target, number)
        approved = number in world.hub.approvals
        asked.append((number, approved))
        if approved:
            world.hub.merged.add(number)
        return {"kind": "owner", "state": "green" if approved else "review",
                "merged": approved or None, "reasons": [], "review_reasons": ["needs an owner"]}

    world.gate = gate
    world.daemon = world.start()
    number = world.hub.ensure_pr("work/owner-fix-typo", "trunk", "Fix a typo", "")
    world.fx._git("branch", "elsewhere", "trunk")
    world.hub.ensure_pr("elsewhere", "feat/cube", "Not into the trunk", "")
    world.agents.builds = [GOOD]
    world.run()
    world.daemon._owner_polled = -1e9
    world.daemon.step()
    assert asked == [(number, False)]  # once for this commit, however often it looks
    world.approve(number)
    world.daemon._owner_polled = -1e9
    world.daemon.step()
    assert asked == [(number, False), (number, True)] and number in world.hub.merged
    assert not world.remote_has("work/owner-fix-typo")  # tidied away once merged
    events = [e["text"] for e in world.store.events_between(0, time.time() + 1)]
    assert f"owner change #{number}: green and merged" in events


# -- the nightly stage -------------------------------------------------------------------


def nightly(passed: bool, doctor: dict | None = None) -> dict:
    return {"state": "green" if passed else "failed", "branches": [
        {"branch": "trunk", "commit": "abc1234567890", "checks": [
            {"id": "slow", "passed": passed, "tail": "" if passed else "boom at step 3"}]}],
        "doctor": doctor or {"problems": [], "flagged": []}}


def night(world: World) -> None:
    """Another night comes."""
    world.store.set_mark("nightly:last", None)
    world.daemon.step()
    world.daemon.step()


def test_a_nightly_failure_gets_one_issue_which_closes_when_the_check_passes(world):
    world.agents.builds = [GOOD]
    configure(world, nightly_hour=0)
    world.nightly_results = [nightly(False), nightly(False), nightly(True)]
    world.run()
    assert len(world.nightly_results) == 2  # once a day, not once a step
    [issue] = [i for i in world.hub.issues.values() if NIGHTLY_LABEL in i["labels"]]
    assert issue["title"] == "Nightly: `slow` fails on `trunk` (fix)"
    assert "boom at step 3" in issue["body"] and "`abc1234567`" in issue["body"]
    night(world)
    assert len(world.hub.issues) == 1 and issue["state"] == "open"  # the same failure
    night(world)
    assert issue["state"] == "closed"
    assert "`slow` passes again on `trunk`." in world.hub.said(issue["number"])
    assert not world.store.db.execute(
        "SELECT key FROM marks WHERE key LIKE 'nightly-issue:%'").fetchall()


def test_a_check_that_constrains_nothing_is_reported_by_the_nightly_audit(world):
    world.agents.builds = [GOOD]
    configure(world, nightly_hour=0)
    world.nightly_results = [nightly(True, {"problems": [], "flagged": ["props"]})]
    world.run()
    [issue] = world.hub.issues.values()
    assert issue["title"] == "Nightly: `doctor` fails on `trunk` (fix)"
    assert "`props` is flagged" in issue["body"]


def test_a_nightly_stage_that_could_not_run_is_an_incident_and_not_an_issue(world):
    world.agents.builds = [GOOD]
    configure(world, nightly_hour=0)
    world.nightly_results = [{"state": "error", "reasons": ["the image did not build"]}]
    world.run()
    assert not world.hub.issues
    assert any("the image did not build" in i["detail"] for i in world.store.incidents())


# -- the weekly report -------------------------------------------------------------------


def test_last_weeks_report_is_posted_once_on_a_pinned_issue(world):
    world.agents.builds = [GOOD]
    world.run()  # the first run only notes which week it is
    assert world.store.mark("weekly:last") == week_of(time.time()) and not world.hub.issues
    # A week later.
    earlier = week_of(week_bounds(week_of(time.time()))[0] - 86400)
    world.store.set_mark("weekly:last", earlier)
    world.run()
    [issue] = world.hub.issues.values()
    assert issue["title"] == "Factory weekly report" and world.hub.pinned == issue["number"]
    assert issue["labels"] == ["factory-report"]
    [(number, body)] = world.hub.comments
    assert number == issue["number"] and body.startswith(f"## Week {earlier}")
    world.run()
    assert len(world.hub.comments) == 1 and len(world.hub.issues) == 1


def test_the_report_counts_what_merged_what_it_cost_and_how_the_daemon_ran(world):
    world.agents.builds = [write({"src/calc/cube.sh": "cube() { echo 0; }\n"}), GOOD]
    world.run()
    assert world.state().state == st.MERGED
    # The gate's records, as the real gate writes them beside the daemon's state.
    at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    (world.tmp / "state" / "gate-records.jsonl").write_text("".join(
        json.dumps({**record, "target": "fix", "at": at}) + "\n" for record in world.records))
    world.store.incident("intervention", "daemon retry")
    world.store.sample("fix", "cube", 100, "fine")
    # A review cut off by a stop gave no review, so it is not counted as one.
    world.store.start_run("fix", "cube", "cube", "review", 1, "agy", "gemini-4-neon-high")
    world.store.interrupt_runs()
    world.daemon.post_report(week_of(time.time()), until=time.time() + 5)
    world.daemon.flush()
    body = world.hub.comments[-1][1]
    assert body.startswith(f"## Week {week_of(time.time())} so far")
    assert "No feature landed." in body  # a component merged; no request was accepted
    assert "| claude-opus-5-6 | 1 | 0% | 2.0 |" in body  # refused once, then merged on the retry
    assert "Reviews: 1." in body
    assert "Spot checks at Gate 2: 1 looked at, 0 marked as a problem" in body
    assert "The daemon started 1 time(s)" in body and "by hand to move work on: 1." in body
    assert "| review | 2 |" in body
    assert "1 component(s) merged; 1 on the checks and the reviewer alone (100%)" in body


def test_the_report_names_a_check_that_gave_both_results_on_one_tree(world):
    at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    records = [{"target": "fix", "at": at, "kind": "component", "checks": [
        {"id": "tests", "passed": passed, "seconds": seconds, "tree": "t1"},
        {"id": "lint", "passed": True, "seconds": 1, "tree": "t1"}]}
        for passed, seconds in ((True, 10), (False, 30))]
    records.append({"target": "other", "at": at, "checks": [{"id": "x", "passed": False}]})
    found = report.measure(world.store, records, ["fix"], time.time() - 60, time.time() + 60)
    assert found["checks"]["tests"] == {"runs": 2, "failed": 1, "seconds": 40.0,
                                        "slowest": 30, "flaky": 1}
    assert found["checks"]["lint"]["flaky"] == 0 and "x" not in found["checks"]
    text = report.weekly(world.store, records, ["fix"], time.time() - 60, time.time() + 60)
    assert "| `tests` | 2 | 1 | 20 s | 30 s | 1 |" in text


def test_mutate_coverage_guided_parallel_runner(tmp_path):
    src = tmp_path / "src"
    tests = tmp_path / "tests"
    src.mkdir()
    tests.mkdir()
    mod = src / "mod.py"
    mod.write_text(
        "def is_positive(x: int) -> bool:\n"
        "    return x > 0\n\n"
        "def untouched(y: int) -> bool:\n"
        "    return y == 5\n",
        encoding="utf-8",
    )
    test_file = tests / "test_mod.py"
    test_file.write_text(
        "from mod import is_positive\n\n"
        "def test_positive():\n"
        "    assert is_positive(1) is True\n"
        "    assert is_positive(0) is False\n",
        encoding="utf-8",
    )
    script = Path(__file__).parent.parent / "tools" / "mutate.py"
    done = subprocess.run(
        [sys.executable, str(script), "--workers", "2", "--min-score", "0.50",
         "--source-root", str(src), "--tests", str(test_file), str(mod)],
        capture_output=True, text=True, timeout=60,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"{mod}: done" in done.stdout
    assert "y == 5" in done.stdout
    assert "2 of 4 changes were caught by the tests (50%)" in done.stdout
