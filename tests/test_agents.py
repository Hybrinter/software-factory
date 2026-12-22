"""Reading what the two CLIs print, the secret search, and the proxy's allowlist."""

from __future__ import annotations

import asyncio
import base64
import json
import shutil

import pytest

from factory import credentials
from factory.agents import (
    MAX_PROMPT_ARGUMENT,
    Agents,
    ClaudeStream,
    claude_model,
    interpret_agy,
    interpret_claude,
    parse_agy_quota,
    validate_findings,
)
from factory.credentials import Scanner
from factory.proxy import serve_client
from factory.sandbox import Completed

TOKEN = "sk-ant-oat01-" + "Zq9" * 30  # shaped like a credential; not one


def done(stdout: str = "", stderr: str = "", exit_code: int = 0, **kw) -> Completed:
    return Completed(exit_code, stdout, stderr, 12.5, **kw)


def stream_of(*events: dict) -> tuple[ClaudeStream, list[bool]]:
    stream = ClaudeStream()
    return stream, [stream.feed(json.dumps(event)) for event in events]


RESULT = {"type": "result", "subtype": "success", "is_error": False, "num_turns": 9,
          "total_cost_usd": 0.42, "result": "All done.",
          "structured_output": {"outcome": "done", "summary": "Added the rule."},
          "modelUsage": {"claude-sonnet-5-5": {"inputTokens": 10, "outputTokens": 900,
                                               "cacheReadInputTokens": 5000,
                                               "cacheCreationInputTokens": 700, "costUSD": 0.42}}}
WINDOWS = {"type": "rate_limit_event", "rate_limit_info": {
    "status": "allowed", "rateLimitType": "five_hour", "resetsAt": 1797475200,
    "unifiedWindows": {"five_hour": {"utilization": 0.35, "resetsAt": 1797475200},
                       "seven_day": {"utilization": 0.21, "resetsAt": 1797771600}}}}


class Podman:
    """Stands in for the sandbox: keeps the call and prints what the test gives it."""

    def __init__(self, stdout: str, during=lambda mounts: None) -> None:
        self.stdout, self.during = stdout, during

    def run(self, vendor, image, argv, **kw):
        self.vendor, self.image, self.argv, self.kw = vendor.name, image, argv, kw
        self.mounts = {mount.target: mount for mount in kw["mounts"]}
        self.during(self.mounts)
        for line in self.stdout.splitlines():
            if kw.get("on_line"):
                kw["on_line"](line)
        return done(self.stdout)

    def tool_mounts(self):
        return []

    def remove_tree(self, path):
        shutil.rmtree(path)


@pytest.fixture
def login(tmp_path, monkeypatch):
    folder = tmp_path / "login"
    folder.mkdir()
    (folder / credentials.AGY_LOGIN_FILES[0]).write_text(
        json.dumps({"token": {"access_token": "first-" + "a" * 30}}))
    monkeypatch.setenv("FACTORY_AGY_LOGIN_DIR", str(folder))
    return folder


# -- Claude Code -----------------------------------------------------------------------


def test_a_finished_build_is_read_from_the_stream():
    stream, stops = stream_of({"type": "system", "subtype": "init"}, WINDOWS, RESULT)
    assert stops == [False, False, False]
    result = interpret_claude(stream, done(), "sonnet")
    assert result.ok and result.outcome == "done" and result.summary == "Added the rule."
    assert result.cost_usd == 0.42 and result.seconds == 12.5
    assert result.usage["models"]["claude-sonnet-5-5"]["output"] == 900
    assert result.quota_before == {"five_hour": {"used": 0.35, "resets_at": 1797475200},
                                   "seven_day": {"used": 0.21, "resets_at": 1797771600}}
    assert "Added the rule." in result.text  # everything it said is there to be searched


def test_a_simulated_usage_limit_event_is_detected_and_stops_the_run():
    event = {"type": "system", "subtype": "api_retry", "attempt": 3, "max_retries": 10,
             "retry_delay_ms": 600000, "error_status": 429, "error": "rate_limited",
             "usage_limit": {"resets_at": 1797480000, "rate_limit_type": "seven_day"}}
    stream, stops = stream_of({"type": "system", "subtype": "init"}, event)
    assert stops == [False, True]  # the daemon ends the run instead of waiting inside it
    result = interpret_claude(stream, done(exit_code=137, stopped=True), "opus")
    assert result.failure == "usage_limit" and result.resets_at == 1797480000
    assert "seven_day" in result.summary and not result.ok


def test_an_ordinary_retry_is_not_a_usage_limit():
    stream, stops = stream_of({"type": "system", "subtype": "api_retry", "attempt": 1,
                               "error_status": 529, "error": "overloaded"}, RESULT)
    assert stops == [False, False] and interpret_claude(stream, done(), "sonnet").ok


def test_a_rejected_rate_limit_status_is_a_usage_limit():
    rejected = json.loads(json.dumps(WINDOWS))
    rejected["rate_limit_info"]["status"] = "rejected"
    stream, stops = stream_of(rejected)
    assert stops == [True]
    assert interpret_claude(stream, done(), "sonnet").resets_at == 1797475200


def test_a_limit_message_without_the_event_still_parks():
    stream, _ = stream_of({**RESULT, "is_error": True, "structured_output": None,
                           "result": "You've hit your session limit · resets 3:45pm"})
    assert interpret_claude(stream, done(exit_code=1), "sonnet").failure == "usage_limit"


@pytest.mark.parametrize("event, completed, failure", [
    (None, done(timed_out=True), "timeout"),
    (None, done(stderr="Claude Code could not start", exit_code=1), "no_result"),
    ({**RESULT, "structured_output": None}, done(), "no_result"),
    ({**RESULT, "structured_output": {"outcome": "shipped"}}, done(), "no_result"),
    ({**RESULT, "subtype": "error_max_turns", "is_error": True}, done(exit_code=1), "error"),
], ids=["timeout", "no-output", "no-structure", "bad-outcome", "error"])
def test_runs_that_did_not_finish_are_failures(event, completed, failure):
    stream, _ = stream_of(*([event] if event else []))
    result = interpret_claude(stream, completed, "sonnet")
    assert result.failure == failure and not result.ok


def test_lines_that_are_not_events_are_ignored():
    stream = ClaudeStream()
    assert not stream.feed("warning: something\n") and not stream.feed("{not json")
    assert stream.result is None


# -- Antigravity -----------------------------------------------------------------------

CHANGED = {"src/quadlab/simpson.py"}


def agy_json(findings: list, **extra) -> str:
    return json.dumps({"status": "SUCCESS", "response": "ok", "num_turns": 2,
                       "usage": {"input_tokens": 9000, "output_tokens": 300},
                       "structured_output": {"findings": findings, "summary": "Read it."},
                       **extra}) + "\n"


FINDING = {"file": "src/quadlab/simpson.py", "line": 12, "ground": "special_cased_inputs",
           "explanation": "Returns -4/3 when n is 2."}


def test_a_clean_review_passes():
    result = interpret_agy(done(agy_json([])), "gemini-4-neon-high", CHANGED)
    assert result.ok and result.outcome == "pass" and result.summary == "Read it."
    assert result.usage["models"]["gemini-4-neon-high"]["input"] == 9000


def test_a_finding_with_a_file_a_line_and_a_ground_blocks():
    result = interpret_agy(done(agy_json([FINDING])), "m", CHANGED)
    assert result.outcome == "block" and result.detail["findings"][0]["line"] == 12


@pytest.mark.parametrize("change", [
    {"ground": "bad style"}, {"file": "README.md"}, {"line": None}, {"line": 0},
    {"line": True}], ids=["not-a-ground", "file-not-in-change", "no-line", "line-0", "bool"])
def test_a_finding_that_names_no_file_line_or_ground_cannot_block(change):
    blocking, dropped = validate_findings({"findings": [{**FINDING, **change}]}, CHANGED)
    assert not blocking and len(dropped) == 1


def test_a_simulated_soft_denial_is_detected_although_agy_exits_zero():
    stderr = "Tool call run_command was denied: permission required in print mode\n"
    result = interpret_agy(done(agy_json([]), stderr=stderr, exit_code=0), "m", CHANGED)
    assert result.failure == "soft_denial" and not result.ok
    assert "denied" in result.summary


@pytest.mark.parametrize("stdout, code, failure", [
    (json.dumps({"status": "ERROR", "error": "RESOURCE_EXHAUSTED: quota exceeded"}), 1,
     "usage_limit"),
    (json.dumps({"status": "ERROR", "error": "Eligibility check failed"}), 1, "error"),
    ("Authentication required", 1, "no_result"),
    (json.dumps({"status": "SUCCESS", "response": "looks fine"}), 0, "no_result"),
], ids=["quota", "error", "not-json", "no-structure"])
def test_reviews_that_did_not_finish_are_failures(stdout, code, failure):
    assert interpret_agy(done(stdout, exit_code=code), "m", CHANGED).failure == failure


BUILT = json.dumps({"status": "SUCCESS", "response": "ok", "structured_output": {
    "outcome": "done", "summary": "Added the rule."}}) + "\n"


def test_a_gemini_build_is_told_the_repositorys_rules(login, tmp_path):
    rules = tmp_path / "CLAUDE.md"
    rules.write_text("Use tabs.\n")
    podman = Podman(BUILT)
    result = Agents(podman, None).build(
        harness="agy", image="checks", worktree=tmp_path, model="gemini-helium-high",
        prompt="Build it.", system_file=rules)
    assert result.ok and (result.harness, result.outcome) == ("agy", "done")
    assert (podman.vendor, podman.image) == ("agy", "checks") and podman.mounts["/work"].writable
    prompt = podman.argv[podman.argv.index("-p") + 1]
    assert "Use tabs." in prompt and prompt.endswith("Build it.")
    odd = Podman(BUILT.replace("done", "shipped"))
    assert Agents(odd, None).build(harness="agy", image="i", worktree=tmp_path, model="m",
                                   prompt="p").failure == "no_result"


def test_a_prompt_too_long_for_one_argument_is_handed_over_in_a_file(login, tmp_path):
    seen = {}
    podman = Podman(BUILT, lambda mounts: seen.update(
        text=(mounts["/task"].source / "task.md").read_text(encoding="utf-8")))
    prompt = "é" * MAX_PROMPT_ARGUMENT
    assert Agents(podman, None).build(harness="agy", image="i", worktree=tmp_path, model="m",
                                      prompt=prompt).ok
    assert seen["text"] == prompt and not podman.mounts["/task"].writable
    assert max(len(argument.encode()) for argument in podman.argv) < MAX_PROMPT_ARGUMENT
    assert not podman.mounts["/task"].source.exists()


def test_a_login_token_renewed_during_a_run_is_searched_for(login, tmp_path):
    renewed = "second-" + "b" * 30

    def renew(mounts):
        home = mounts["/home/agent"].source / ".gemini" / "antigravity-cli"
        (home / credentials.AGY_LOGIN_FILES[0]).write_text(
            json.dumps({"token": {"access_token": renewed}}))

    scanner = Scanner({})
    Agents(Podman(BUILT, renew), None, scanner.learn).build(
        harness="agy", image="i", worktree=tmp_path, model="m", prompt="p")
    assert scanner.scan("first-" + "a" * 30, "a file") and scanner.scan(renewed, "a file")


def test_an_effort_level_at_the_end_of_a_claude_models_name_is_passed_on(tmp_path):
    podman = Podman(json.dumps(RESULT))
    result = Agents(podman, TOKEN).build(
        harness="claude", image="i", worktree=tmp_path, model="claude-sonnet-5-6-medium",
        prompt="p")
    assert result.ok and result.model == "claude-sonnet-5-6-medium"
    at = podman.argv.index("--model")
    assert podman.argv[at:at + 4] == ["--model", "claude-sonnet-5-6", "--effort", "medium"]
    assert claude_model("claude-opus-5-6") == ["--model", "claude-opus-5-6"]


def test_claude_reviews_from_read_only_mounts_without_a_shell(tmp_path):
    finding = {"findings": [FINDING, {**FINDING, "ground": "style"}], "summary": "Read it."}
    podman = Podman(json.dumps({**RESULT, "structured_output": finding}))
    result = Agents(podman, TOKEN).review(
        harness="claude", tree=tmp_path, review_dir=tmp_path, model="claude-opus-5-6",
        prompt="Review it.", changed=CHANGED)
    assert result.ok and (result.harness, result.outcome) == ("claude", "block")
    assert len(result.detail["findings"]) == 1 and len(result.detail["dropped"]) == 1
    assert not podman.mounts["/work"].writable and not podman.mounts["/review"].writable
    assert podman.argv[podman.argv.index("--allowedTools") + 1] == "Read Glob Grep"
    assert podman.argv[podman.argv.index("--tools") + 1] == "Read,Glob,Grep"
    assert podman.vendor == "claude" and podman.kw["stdin"] == "Review it."


def test_a_claude_run_with_nothing_to_read_starts_without_tools(tmp_path):
    podman = Podman(json.dumps(RESULT))
    ask = dict(job="compare", model="claude-opus-5-6", prompt="Same?", schema={},
               binary=tmp_path)
    Agents(podman, TOKEN).claude_task(**ask)
    assert podman.argv[podman.argv.index("--tools") + 1] == ""
    assert "--system-prompt" in podman.argv and "--allowedTools" not in podman.argv
    Agents(podman, TOKEN).claude_task(worktree=tmp_path, **ask)  # the planner reads files
    assert podman.argv[podman.argv.index("--tools") + 1] == "Bash,Read,Glob,Grep"
    assert "--system-prompt" not in podman.argv


def test_agy_quota_is_read_for_the_gemini_models():
    text = json.dumps({"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": [
        {"name": "Gemini Models", "buckets": [
            {"window": "weekly", "remaining_fraction": 0.92, "reset_time": "2026-12-23T03:50:12Z"},
            {"window": "5h", "remaining_fraction": 0.5, "reset_time": "2026-12-17T04:32:57Z"}]},
        {"name": "Claude and GPT models", "buckets": [
            {"window": "weekly", "remaining_fraction": 1}]}]}}})
    quota = parse_agy_quota(text)
    assert quota["weekly"] == {"remaining": 0.92, "resets_at": 1797997812}
    assert quota["five_hour"]["remaining"] == 0.5
    assert parse_agy_quota("Error: Please sign in") is None


# -- the secret search -------------------------------------------------------------------


@pytest.fixture
def scanner() -> Scanner:
    return Scanner({"CLAUDE_CODE_OAUTH_TOKEN": TOKEN, "short": "abc"})


def test_a_copied_credential_is_found(scanner):
    [leak] = scanner.scan(f"export X={TOKEN}\n", "a file")
    assert leak.secret == "CLAUDE_CODE_OAUTH_TOKEN" and leak.encoding == "raw"
    assert TOKEN not in str(leak)  # a report names the credential and never shows it


@pytest.mark.parametrize("prefix", ["", "a", "ab", "abc", "token = "])
def test_a_base64_credential_is_found_wherever_it_starts(scanner, prefix):
    for encode in (base64.b64encode, base64.urlsafe_b64encode):
        blob = encode(f"{prefix}{TOKEN} and more".encode())
        assert [leak.encoding for leak in scanner.scan(b"x = '" + blob + b"'", "f")] == ["base64"]


def test_hex_and_reversed_copies_are_found(scanner):
    assert scanner.scan(TOKEN.encode().hex(), "f")[0].encoding == "hex"
    assert scanner.scan(TOKEN[::-1], "f")[0].encoding == "reversed"


def test_ordinary_text_and_short_values_are_not_reported(scanner):
    assert not scanner.scan("abc def sk-ant-oat01- nothing here " + TOKEN[:20], "f")


def test_a_commit_is_searched_in_its_files_paths_and_message(fx, scanner):
    clean = fx.component_pr()
    assert not scanner.scan_commit(fx.repo, fx.feature, clean)
    in_file = fx.component_pr({"src/calc/notes.sh": f"# {TOKEN}\n"})
    assert [leak.where for leak in scanner.scan_commit(fx.repo, fx.feature, in_file)] == \
        ["`src/calc/notes.sh`"]
    in_path = fx.component_pr({f"src/calc/{TOKEN}.sh": "x\n"})
    assert "the path" in scanner.scan_commit(fx.repo, fx.feature, in_path)[0].where
    in_message = fx.commit("work", fx.feature, {"src/calc/cube.sh": "x\n"}, f"note {TOKEN}")
    assert scanner.scan_commit(fx.repo, fx.feature, in_message)[0].where == "a commit message"


# -- the proxy ---------------------------------------------------------------------------


async def _proxy_exchange(request: bytes, allowed_port: int | None = None) -> bytes:
    async def echo(reader, writer):
        writer.write(b"upstream says " + await reader.read(5))
        await writer.drain()
        writer.close()

    upstream = await asyncio.start_server(echo, "127.0.0.1", 0)
    port = upstream.sockets[0].getsockname()[1]
    allowed = frozenset({f"127.0.0.1:{allowed_port or port}"})
    proxy = await asyncio.start_server(lambda r, w: serve_client(r, w, allowed), "127.0.0.1", 0)
    reader, writer = await asyncio.open_connection("127.0.0.1",
                                                   proxy.sockets[0].getsockname()[1])
    writer.write(request.replace(b"PORT", str(port).encode()))
    await writer.drain()
    reply = await asyncio.wait_for(reader.read(200), 5)
    if b"200" in reply.split(b"\r\n")[0]:
        writer.write(b"hello")
        await writer.drain()
        reply += await asyncio.wait_for(reader.read(200), 5)
    writer.close()
    proxy.close()
    upstream.close()
    return reply


def test_the_proxy_tunnels_to_an_allowed_host(capsys):
    reply = asyncio.run(_proxy_exchange(b"CONNECT 127.0.0.1:PORT HTTP/1.1\r\nHost: x\r\n\r\n"))
    assert reply.startswith(b"HTTP/1.1 200") and reply.endswith(b"upstream says hello")
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["allowed"] is True


def test_the_proxy_refuses_every_other_host(capsys):
    reply = asyncio.run(_proxy_exchange(
        b"CONNECT 127.0.0.1:PORT HTTP/1.1\r\n\r\n", allowed_port=1))
    assert reply.startswith(b"HTTP/1.1 403")
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["allowed"] is False


def test_the_proxy_refuses_plain_http():
    reply = asyncio.run(_proxy_exchange(
        b"GET http://127.0.0.1:PORT/ HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"))
    assert reply.startswith(b"HTTP/1.1 405")
