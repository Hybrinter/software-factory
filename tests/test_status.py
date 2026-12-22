"""The status page: what the daemon notes about the present, the snapshot made from it and
from the daemon's records, and the server that hands both out. The requests are taken
through the real loop, so a change in what the daemon writes shows here."""

from __future__ import annotations

import http.client
import json
import threading
import time

import pytest

from conftest import CONTRACT, CUBE
from factory import store as st
from factory.config import DEFAULT_ROUTES, Config
from factory.contract import load_contract
from factory.live import (
    FAILED,
    PASSED,
    PROGRESS_ENV,
    QUEUED,
    RUNNING,
    Live,
    note_check,
    read_checks,
)
from factory.page import allowed, serve
from factory.runner import Outcome, PodmanRunner
from factory.status import Gates, Status
from fakes import TARGET, World, two_at_once, write
from test_changes import C1_LOUD, LOUD, SHOUT, to_acceptance
from test_changes import ask as ask_for
from test_pipeline import C1, C1_PATH, FORM, GOOD, PLAN, SLUG


def on_disk(world: World) -> Status:
    """Give a world the files the installed daemon keeps, and something to read them."""
    state = world.tmp / "state"
    (state / "daemon").mkdir(parents=True)
    (state / "daemon" / "o--r.git").symlink_to(world.tmp / "mirror.git")
    features = world.store.features()
    world.store = st.Store(state / "factory.db")
    for target, slug in features:
        world.store.add_feature(target, slug)
    judge = world.gate

    def recorded(target, number) -> dict:
        verdict = judge(target, number)
        with (state / "gate-records.jsonl").open("a") as handle:
            handle.write(json.dumps({
                **verdict, "target": target.name, "repo": target.repo, "pr": number,
                "head": world.hub.heads.get(number), "started": time.time() - 2,
                "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}) + "\n")
        return verdict

    world.gate = recorded
    world.daemon = world.start()
    world.daemon.live = Live(state / "live")
    return Status(Config({"fix": TARGET}, dict(DEFAULT_ROUTES)), state)


@pytest.fixture
def world(fx, tmp_path) -> World:
    world = World(fx, tmp_path, feature=False)
    world.hub.file(7, "Add cube", FORM.format(kind="feature"))
    world.agents.tasks = {"plan": [PLAN], "acceptance": [write({C1_PATH: C1})]}
    return world


def test_a_request_is_followed_from_its_issue_to_the_trunk(world):
    status = on_disk(world)
    assert status.snapshot()["requests"] == []
    world.agents.builds = [GOOD]
    world.run()
    [brief] = status.snapshot(fresh=True)["requests"]
    assert (brief["state"], brief["title"], brief["issue"]) == ("brief", "Cube", 7)
    assert brief["url"] == "https://github.com/o/r/issues/7"
    assert brief["brief"]["number"] == 100 and brief["brief"]["opened_at"]
    assert brief["brief"]["closed_at"] is None
    assert [r["stage"] for r in brief["planning"]] == ["plan", "acceptance", "translate",
                                                       "compare"]
    [cube] = brief["components"]  # known from the draft before anything is approved
    assert (cube["name"], cube["rows"], cube["state"]) == ("cube", ["C1"], "ready")

    world.approve(100)
    world.run()
    [waiting] = status.snapshot(fresh=True)["requests"]
    assert waiting["accepting"] and waiting["acceptance"]["opened_at"]
    assert waiting["brief"]["closed_at"] >= waiting["brief"]["opened_at"]
    [cube] = waiting["components"]
    assert cube["state"] == "merged" and cube["merged_at"] and cube["pr"] == 101
    assert [r["stage"] for r in cube["runs"]] == ["build", "review"]
    assert [g["outcome"] for g in cube["gates"]] == ["passed", "merged"]
    assert waiting["finished_at"] is None

    world.approve(waiting["acceptance"]["number"])
    world.run()
    found = status.snapshot(fresh=True)
    [done] = found["requests"]
    assert done["state"] == "done" and done["finished_at"] and done["acceptance"]["closed_at"]
    assert done["components"][0]["rows"] == ["C1"]  # the plan is read from the trunk now
    assert {v["id"]: set(v["windows"]) for v in found["vendors"]} == {
        "claude": {"weekly"}, "agy": {"five_hour", "weekly"}}
    assert found["vendors"][1]["windows"]["weekly"]["used"] == pytest.approx(0.1)
    assert found["slots"] == [] and found["beat"]


def test_a_comparison_that_sent_a_check_back_is_shown_as_one(world):
    status = on_disk(world)
    world.agents.tasks["acceptance"] = [write({C1_PATH: C1}), write({C1_PATH: C1 + "# 2\n"})]
    world.agents.tasks["compare"] = [
        {"rows": [{"row": "C1", "same": False, "difference": "Only one input is tried."}]}]
    world.run()
    [request] = status.snapshot()["requests"]
    first, second = [r for r in request["planning"] if r["stage"] == "compare"]
    assert (first["outcome"], first["failure"]) == ("mismatch", "C1")
    assert second["outcome"] != "mismatch"


def test_a_stopped_request_waits_for_the_owner_unless_the_owner_closed_it(world):
    status = on_disk(world)
    world.agents.tasks = {}  # the planner gives nothing usable
    world.run()
    [stopped] = status.snapshot()["requests"]
    assert stopped["state"] == "stopped" and not stopped["closed"]
    assert stopped["title"] == "Add cube"  # there is no plan to take one from
    request = world.store.request("fix", 7)
    request.note = "the request was closed"
    world.store.save_request(request)
    assert status.snapshot(fresh=True)["requests"][0]["closed"]


def test_the_last_five_finished_requests_follow_the_open_ones(world):
    status = on_disk(world)
    for number in range(20, 28):
        world.store.save_request(st.RequestState("fix", number, f"old-{number}", "feature",
                                                 state=st.R_DONE))
        world.store.db.execute("UPDATE requests SET updated_at = ? WHERE issue = ?",
                               (f"2026-12-{number}T10:00:00-0500", number))
    world.store.save_request(st.RequestState("fix", 30, "now-30", "feature"))
    world.store.db.commit()
    assert [r["issue"] for r in status.snapshot()["requests"]] == [30, 27, 26, 25, 24, 23]


def test_a_review_only_the_owner_can_give_is_a_decision(world):
    status = on_disk(world)
    world.agents.tasks["plan"] = [{**PLAN, "components": [
        {**PLAN["components"][0], "paths": ["src/calc/cube.sh", "src/io/out.sh"]}]}]
    world.agents.builds = [write({"src/calc/cube.sh": CUBE, "src/io/out.sh": "out() { :; }\n"})]
    world.run()
    world.approve(100)
    world.run()
    world.run()  # asked again, the gate gives the same answer
    [cube] = status.snapshot()["requests"][0]["components"]
    assert cube["decision"]["cause"] == "review_mode" and cube["decision"]["number"] == 101
    assert cube["decision"]["url"].endswith("/pull/101") and cube["decision"]["since"]
    assert [g["outcome"] for g in cube["gates"]] == ["owner"]
    assert not world.agents.review_calls  # the owner reads it, so no model has to
    assert "No model has reviewed it." in world.hub.said(101)
    world.approve(101)
    world.run()
    [cube] = status.snapshot(fresh=True)["requests"][0]["components"]
    assert cube["decision"] is None and cube["decided"][1] >= cube["decided"][0]


def test_a_change_the_owner_asked_for_waits_for_them_and_holds_the_build(world):
    status = on_disk(world)
    world.agents.builds = [GOOD]
    accept = to_acceptance(world)
    assert status.snapshot(fresh=True)["requests"][0]["change"] is None
    ask_for(world, "Loud, please.", SHOUT, acceptance=[write({C1_PATH: C1_LOUD})])
    [shown] = status.snapshot(fresh=True)["requests"]
    assert shown["change"]["url"].endswith(f"/pull/{accept + 1}") and shown["change"]["since"]
    assert [c["name"] for c in shown["components"]] == ["cube"]
    assert [r["stage"] for r in shown["planning"]].count("plan") == 2
    world.approve(accept + 1)
    world.agents.builds = [write({"src/calc/cube.sh": LOUD})]
    world.run()
    assert status.snapshot(fresh=True)["requests"][0]["change"] is None


def test_what_two_builders_are_doing_shows_while_they_do_it(fx, tmp_path):
    seen: list[dict] = []
    both = threading.Barrier(2, timeout=10)
    looked = threading.Event()

    def building(component: str) -> None:
        if both.wait() == 0:
            for log in world.store.unfinished_runs():
                path = tmp_path / "state" / "runs" / f"{log['id']:05d}-build-par-x.jsonl"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("".join(json.dumps(line) + "\n" for line in [
                    {"type": "assistant", "message": {"content": [
                        {"type": "text", "text": "Looking."},
                        {"type": "tool_use", "name": "Read",
                         "input": {"file_path": "/work/src/calc/cube.sh"}}]}},
                    {"type": "assistant", "message": {"content": [
                        {"type": "tool_use", "name": "Bash",
                         "input": {"command": "cd /work; sh tests/unit/a.sh"}}]}}])
                    + '{"type": "assist')  # a line half written
            seen.append(status.snapshot(fresh=True))
            looked.set()
        looked.wait(10)

    world = two_at_once(fx, tmp_path, building)
    status = on_disk(world)
    world.run()
    [found] = seen
    assert [(s["kind"], s["slug"]) for s in found["slots"]] == [("agent", "par")] * 2
    assert {s["component"] for s in found["slots"]} == {"cube", "dbl"}
    assert status.snapshot(fresh=True)["slots"] == []
    activity = status._activity
    assert activity == {}  # nothing is kept of a run that has ended


def test_a_councils_two_planners_show_as_one_piece_of_work_with_two_runs(fx, tmp_path):
    seen: list[dict] = []
    both, looked = threading.Barrier(2, timeout=10), threading.Event()

    def planning(_kw):
        if both.wait() == 0:
            seen.append(status.snapshot(fresh=True))
            looked.set()
        looked.wait(10)
        return {"outcome": "decline", "reason": "Enough seen."}

    world = World(fx, tmp_path, feature=False)
    world.hub.file(7, "Add cube", "### What\n\nA cube.\n\n### Kind\n\nfeature\n\n"
                   "### Council\n\n- [x] Plan this with a council\n")
    world.agents.tasks = {"plan": [planning], "council": [planning]}
    status = on_disk(world)
    world.run()
    [found] = seen
    [slot], [shown] = found["slots"], found["requests"]
    assert slot["kind"] == "agent" and slot["runs"] == [r["id"] for r in shown["planning"]]
    assert [r["stage"] for r in shown["planning"]] == ["council", "council"]
    assert {r["harness"] for r in shown["planning"]} == {"claude", "agy"}


def test_a_claude_runs_tools_are_read_as_they_are_used(world):
    status = on_disk(world)
    world.store.save_request(st.RequestState("fix", 7, SLUG, "feature", state=st.R_DRAFTING))
    run = world.store.start_run("fix", SLUG, "-", "plan", 1, "claude", "claude-opus-5-6")
    log = world.tmp / "state" / "runs" / f"{run:05d}-plan-{SLUG}.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)

    def used(name: str, **given) -> str:
        return json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": name, "input": given}]}}) + "\n"

    def activity():
        return status.snapshot(fresh=True)["requests"][0]["planning"][0]["activity"]

    log.write_text(json.dumps({"type": "system"}) + "\n")
    assert activity() is None
    half = used("Bash", command="cd /work; ls  -R")
    with log.open("a") as handle:
        handle.write(used("Read", file_path="/work/src/a.sh") + half[:20])
    assert activity() == {"tools": [["Read", "src/a.sh"]], "counts": {"Read": 1}}
    with log.open("a") as handle:
        handle.write(half[20:] + used("StructuredOutput", outcome="plan"))
    assert activity() == {"tools": [["Read", "src/a.sh"], ["Bash", "ls -R"]],
                          "counts": {"Read": 1, "Bash": 1}}


def test_work_waits_for_a_vendor_a_gate_or_a_slot(fx, tmp_path):
    world = two_at_once(fx, tmp_path, lambda _component: None)
    status = on_disk(world)
    world.store.save_request(st.RequestState("fix", 7, "par", "feature", state=st.R_BUILDING))
    world.daemon.refresh()

    def waiting() -> dict:
        [request] = status.snapshot(fresh=True)["requests"]
        return {c["name"]: c["waiting"] and c["waiting"]["on"] for c in request["components"]}

    assert waiting() == {"cube": "retry", "dbl": "retry"}
    world.store.save(st.ComponentState("fix", "par", "dbl", st.MERGED))
    assert waiting() == {"cube": "retry", "dbl": None}
    world.store.park("claude", time.time() + 600, "usage limit")
    world.store.save(st.ComponentState("fix", "par", "dbl", st.GATE, pr=100))
    assert waiting() == {"cube": "vendor", "dbl": "retry"}
    live = world.daemon.live
    live.begin()

    def look() -> dict:
        with live.doing("gate", pr=100, target="fix"):
            world.store.save(st.ComponentState("fix", "par", "cube", st.GATE, pr=101))
            return waiting()

    assert live.during("comp:fix/par/dbl", look) == {"cube": "gate", "dbl": None}


def test_a_claude_reviews_steps_are_read_from_a_log_of_another_name(fx, tmp_path):
    world = two_at_once(fx, tmp_path, lambda _component: None)
    status = on_disk(world)
    world.store.save_request(st.RequestState("fix", 7, "par", "feature", state=st.R_BUILDING))
    world.daemon.refresh()
    run = world.store.start_run("fix", "par", "cube", "review", 1, "claude", "claude-opus-5-6")
    log = tmp_path / "state" / "runs" / f"{run:05d}-review-par-cube.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Grep", "input": {"pattern": "cube"}}]}}) + "\n")
    [review] = status.snapshot()["requests"][0]["components"][0]["runs"]
    assert review["activity"] == {"tools": [["Grep", "cube"]], "counts": {"Grep": 1}}


def test_a_push_after_a_build_counts_from_the_end_of_the_build(fx, tmp_path):
    world = two_at_once(fx, tmp_path, lambda _component: None)
    status = on_disk(world)
    run = world.store.start_run("fix", "par", "cube", "build.x", 1, "claude", "m")
    world.store.db.execute("UPDATE runs SET started_at = ?, finished_at = ? WHERE id = ?",
                           (time.time() - 90, time.time() - 3, run))
    world.store.db.commit()
    live = world.daemon.live
    live.begin()

    def pushing() -> dict:
        live._work["comp:fix/par/cube"]["started_at"] -= 95
        live._save()
        return status.snapshot(fresh=True)

    found = live.during("comp:fix/par/cube", pushing)
    [slot] = found["slots"]
    assert slot["kind"] == "work" and 2 < found["now"] - slot["started_at"] < 10


# -- the daemon's side ---------------------------------------------------------------------


def test_a_gate_run_shows_its_checks_and_leaves_nothing_behind(world, tmp_path):
    status = on_disk(world)
    folder = tmp_path / "state" / "live"
    folder.mkdir()
    (folder / "1-1.jsonl").write_text("left by a daemon that was killed\n")
    live = world.daemon.live
    live.begin()
    assert [p.name for p in folder.iterdir()] == ["daemon.json"]

    def judged() -> dict:
        path = world.daemon._progress.path
        for check, state in (("lint", QUEUED), ("tests", QUEUED), ("lint", RUNNING),
                             ("lint", PASSED), ("tests", RUNNING)):
            note_check(check, state, path)
        [slot] = status.snapshot(fresh=True)["slots"]
        return slot

    world.daemon._judge = lambda target, number: judged()
    slot = live.during("upkeep:owner_changes", lambda: world.daemon._gate(TARGET, 12))
    assert (slot["kind"], slot["pr"], slot["target"], slot["slug"]) == ("gate", 12, "fix", None)
    assert slot["url"] == "https://github.com/o/r/pull/12"
    assert [(c["id"], c["state"]) for c in slot["checks"]] == [("lint", PASSED),
                                                               ("tests", RUNNING)]
    assert slot["checks"][0]["seconds"] >= 0 and slot["checks"][1]["started_at"]
    assert [p.name for p in folder.iterdir()] == ["daemon.json"]
    assert status.snapshot(fresh=True)["slots"] == []


def test_the_gates_process_is_told_where_to_note_its_checks(world, monkeypatch):
    on_disk(world)
    given = []

    class Done:
        returncode, stdout, stderr = 0, "{}", ""

    monkeypatch.setattr("factory.daemon.subprocess.run",
                        lambda *args, **kw: given.append(kw["env"].get(PROGRESS_ENV)) or Done())
    monkeypatch.setenv(PROGRESS_ENV, "/somewhere/else")
    daemon = world.daemon
    daemon._judge = daemon._run_gate
    daemon.live.begin()
    daemon.live.during("req:fix/x", lambda: daemon._gate(TARGET, 5))
    daemon._gate_command("run", timeout=5)
    assert given[0].startswith(str(daemon.live.folder)) and given[1] is None


def test_the_runner_notes_a_check_as_it_starts_and_ends(fx, tmp_path, monkeypatch):
    progress = tmp_path / "progress.jsonl"
    monkeypatch.setenv(PROGRESS_ENV, str(progress))
    contract = load_contract(CONTRACT.encode())
    runner = PodmanRunner(fx.repo, contract, fx.feature)
    codes = iter([0, 1, 1])
    runner._container = lambda check, kind, run, tree, *_a, **_k: (
        Outcome(check, kind, tree, next(codes), 1.0), {})
    tests = contract.check("tests")
    runner.run(tests, "tree")
    runner.run(tests, "tree", expect_fail=True)
    runner.run(contract.check("lint"), "tree")
    assert [(c["id"], c["state"]) for c in read_checks(progress)] == [
        ("tests", PASSED), ("tests before", PASSED), ("lint", FAILED)]


def test_the_beat_goes_on_through_a_rest_and_stops_with_the_loop(tmp_path, monkeypatch):
    monkeypatch.setattr("factory.live.BEAT_SECONDS", 0.02)
    live = Live(tmp_path / "live")
    live.begin()

    def beat() -> float:
        return json.loads((tmp_path / "live" / "daemon.json").read_text())["beat"]

    first = beat()
    live.rest(0.1)
    after = beat()
    assert after - first >= 0.05
    time.sleep(0.05)
    assert beat() == after


def test_a_live_file_that_cannot_be_written_stops_nothing(tmp_path):
    (tmp_path / "live").write_text("a file where the folder should be")
    live = Live(tmp_path / "live")
    live.begin()
    live.beat()
    with pytest.raises(ZeroDivisionError):  # the work's own errors still come through
        live.during("comp:a/b/c", lambda: 1 / 0)

    def work() -> str:
        with live.doing("gate", pr=1) as progress:
            note_check("lint", RUNNING, progress)
            return "done"

    assert live.during("comp:a/b/c", work) == "done"


def test_a_daemon_without_a_folder_writes_nothing(world):
    world.agents.builds = [GOOD]
    world.run()
    assert not (world.tmp / "state" / "live").exists()


# -- old and broken records ------------------------------------------------------------------


def test_gate_records_that_do_not_say_when_they_began(tmp_path):
    path = tmp_path / "gate-records.jsonl"
    base = {"target": "fix", "repo": "o/r", "kind": "component", "slug": "s", "component": "c"}
    check = {"id": "tests", "passed": True, "seconds": 300}
    entries = [
        {**base, "at": "2026-12-17T10:10:00+0000", "state": "pending", "waiting": "reviewer",
         "head": "a", "checks": [check]},
        {**base, "at": "2026-12-17T10:11:00+0000", "state": "pending", "waiting": None,
         "head": "a", "checks": []},  # not a run of the checks
        {**base, "at": "2026-12-17T10:20:00+0000", "state": "failed", "head": "b",
         "checks": [{**check, "passed": False}, {"id": "lint", "passed": True, "seconds": 900}]},
        {**base, "at": "2026-12-17T10:30:00+0000", "state": "green", "merged": None,
         "merging": True, "head": "c", "checks": [check]},
        {**base, "at": "2026-12-17T10:30:01+0000", "state": "green", "merged": True, "head": "c",
         "checks": [check]}]
    path.write_text("not json\n[]\n" + "".join(json.dumps(e) + "\n" for e in entries))
    gates = Gates(path)
    gates.read()
    first, second, third = gates.of("fix", "s", "c", [])
    assert (first["outcome"], first["seconds"], first["why"]) == ("passed", 300, "")
    # The checks ran side by side: 1200 s of them cannot reach back past the last run.
    assert (second["outcome"], second["seconds"], second["why"]) == ("refused", 600, "tests")
    assert (third["outcome"], third["seconds"]) == ("merged", 300)
    assert gates.of("fix", "s", "other", []) == []


def test_there_is_a_page_before_there_is_a_daemon(tmp_path):
    found = Status(Config({"fix": TARGET}, dict(DEFAULT_ROUTES)), tmp_path).snapshot()
    assert found["beat"] is None and found["requests"] == [] and found["slots"] == []


# -- the server ------------------------------------------------------------------------------


@pytest.fixture
def server(tmp_path):
    server = serve(Status(Config({"fix": TARGET}, dict(DEFAULT_ROUTES)), tmp_path), 0, ("box",))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def ask(server, path: str, host: str = "localhost", method: str = "GET"):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    connection.request(method, path, headers={"Host": host})
    answer = connection.getresponse()
    body = answer.read()
    connection.close()
    return answer, body


def test_the_server_gives_the_page_and_its_state_and_nothing_else(server):
    assert server.server_address[0] == "127.0.0.1"
    answer, body = ask(server, "/")
    assert answer.status == 200 and b"<title>Factory</title>" in body
    assert "default-src 'none'" in answer.headers["Content-Security-Policy"]
    answer, body = ask(server, "/state.json")
    assert answer.status == 200 and json.loads(body)["requests"] == []
    assert answer.headers["Cache-Control"] == "no-store"
    assert ask(server, "/../factory.db")[0].status == 404
    assert ask(server, "/", method="POST")[0].status == 501


def test_only_this_machines_names_are_answered(server):
    assert ask(server, "/state.json", host="rebound.example")[0].status == 403
    assert ask(server, "/state.json", host="box:4180")[0].status == 200
    for host in ("localhost:4180", "127.0.0.1", "[::1]:4180", "192.168.1.5:4180"):
        assert allowed(host), host
    for host in (None, "", "example.com", "localhost.example.com", "127.0.0.1.example.com", "["):
        assert not allowed(host), host


def test_a_state_that_cannot_be_read_is_an_error_and_not_a_crash(server, tmp_path):
    (tmp_path / "factory.db").write_text("this is no database, and longer than a header " * 9)
    assert ask(server, "/state.json")[0].status == 500
    assert ask(server, "/")[0].status == 200
