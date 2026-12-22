"""Builder and reviewer runs (design sections 2.6.1, 2.6.3 and 2.6.4).

Any job can go to either vendor's command-line tool: `claude -p`, signed in with the
subscription token, or `agy -p`, with a copy of its login. A builder runs inside the
repository's own check image, a reviewer in a plain image with the trusted tree mounted
read-only. This module starts them, reads their output and says what happened in terms
the daemon can act on: a structured result, a usage limit to park on, a soft denial, or
a failure.

Verified on Claude Code 2.1.348 and Antigravity CLI 1.6.1:

- With `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1`, a builder's shell does not see
  `CLAUDE_CODE_OAUTH_TOKEN`, and runs in its own process namespace, so it cannot read
  the variable from Claude Code's process either. The scrub needs `bwrap` and `socat`.
- With `--setting-sources user`, the repository's `CLAUDE.md`, rules, settings and
  hooks are not loaded. The trusted `CLAUDE.md` is passed with a flag instead.
- `--allowedTools` says what may run unasked, and every other tool is still described to the
  model, at some 20,000 tokens a run (measured on 2.1.354). `--tools` leaves them out.
- `agy` honours `HTTPS_PROXY`, needs two login files, and runs with three hosts allowed.
- `agy` cannot start its own sandbox inside the container and runs shell commands without
  it. The container is what confines it, and its shell can read its login, so everything
  it leaves is searched for the login's tokens before it is published.
"""

from __future__ import annotations

import calendar
import json
import os
import re
import shutil
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from factory.credentials import AGY_LOGIN_FILES, agy_login_dir, login_tokens
from factory.reviewing import BUILD_SCHEMA, GROUNDS, REVIEW_SCHEMA
from factory.sandbox import AGY, CLAUDE, PROXY_IMAGE, Mount, Sandbox

BUILDER_TOOLS = "Bash Read Edit Write Glob Grep"
READ_TOOLS = "Bash Read Glob Grep"
REVIEW_TOOLS = "Read Glob Grep"
# What a run with nothing to read is told in place of Claude Code's own instructions.
ANSWER_ONLY = "Answer from the text you are given, in the structure you are asked for."
# Linux allows 128 KiB in one argument, and `agy` takes its prompt as one.
MAX_PROMPT_ARGUMENT = 100_000

# `agy -p` reports a denied tool call on stderr and still exits 0 (design 2.6.1). A
# run whose stderr says any of this did not do what it reports, so it counts as failed.
SOFT_DENIAL = re.compile(
    r"\b(denied|rejected|not permitted|not allowed|permission required|requires approval|"
    r"requires permission|needs approval)\b", re.IGNORECASE)
BUILD_OUTCOMES = tuple(BUILD_SCHEMA["properties"]["outcome"]["enum"])
LIMIT_TEXT = re.compile(
    r"(usage limit|session limit|weekly limit|rate limit|hit your limit|quota|"
    r"resource[_ ]exhausted|\b429\b)", re.IGNORECASE)


EFFORT = re.compile(r"-(low|medium|high|xhigh|max)$")


def claude_model(name: str) -> list[str]:
    """The arguments that choose a Claude model. `agy` has the effort level in its models'
    names, and routes name Claude's the same way: `claude-sonnet-5-6-medium`."""
    effort = EFFORT.search(name)
    return ["--model", name[:effort.start()], "--effort", effort.group(1)] if effort \
        else ["--model", name]


def claude_binary() -> Path:
    """Claude Code. `ops/phase4/install.sh` points the daemon at its own copy of the version
    the factory was tried on, because both tools replace themselves when run by hand."""
    path = Path(os.environ.get("FACTORY_CLAUDE_BIN", Path.home() / ".local" / "bin" / "claude"))
    return path.resolve()


def agy_binary() -> Path:
    return Path(os.environ.get("FACTORY_AGY_BIN", Path.home() / ".local" / "bin" / "agy")).resolve()


@dataclass
class AgentResult:
    harness: str
    model: str
    ok: bool = False
    outcome: str | None = None  # builder: done, blocked, check_wrong. reviewer: pass, block
    # usage_limit, soft_denial, timeout, error, no_result, interrupted
    failure: str | None = None
    summary: str = ""
    detail: dict = field(default_factory=dict)
    resets_at: float | None = None  # when the usage window reopens, for a usage_limit
    seconds: float = 0.0
    cost_usd: float | None = None  # the CLI's own estimate at API prices; not a charge
    usage: dict = field(default_factory=dict)
    quota_before: dict | None = None
    quota_after: dict | None = None
    log: str | None = None
    text: str = ""  # everything the agent wrote that the daemon might publish


# -- Claude Code's stream ------------------------------------------------------------


@dataclass
class ClaudeStream:
    """Reads `claude -p --output-format stream-json` one line at a time."""

    result: dict | None = None
    usage_limit: dict | None = None  # {"resets_at": ..., "rate_limit_type": ...}
    windows_first: dict | None = None
    windows_last: dict | None = None
    errors: list[str] = field(default_factory=list)

    def feed(self, line: str) -> bool:
        """Take one line. Returns True when the run should stop now: Claude Code is
        waiting for a usage window to reset, and the daemon parks instead."""
        line = line.strip()
        if not line.startswith("{"):
            return False
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            return False
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "api_retry":
            limit = event.get("usage_limit")
            if isinstance(limit, dict):
                self.usage_limit = {"resets_at": limit.get("resets_at"),
                                    "rate_limit_type": limit.get("rate_limit_type")}
                return True
        elif kind == "rate_limit_event":
            info = event.get("rate_limit_info") or {}
            windows = {name: {"used": window.get("utilization"),
                              "resets_at": window.get("resetsAt")}
                       for name, window in (info.get("unifiedWindows") or {}).items()}
            if windows:
                self.windows_first = self.windows_first or windows
                self.windows_last = windows
            if info.get("status") in ("rejected", "blocked", "exceeded"):
                self.usage_limit = {"resets_at": info.get("resetsAt"),
                                    "rate_limit_type": info.get("rateLimitType")}
                return True
        elif kind == "result":
            self.result = event
        return False


def _claude_usage(result: dict) -> dict:
    models = {}
    for name, used in (result.get("modelUsage") or {}).items():
        models[name] = {"input": used.get("inputTokens", 0), "output": used.get("outputTokens", 0),
                        "cache_read": used.get("cacheReadInputTokens", 0),
                        "cache_write": used.get("cacheCreationInputTokens", 0),
                        "cost_usd": used.get("costUSD")}
    return {"models": models, "turns": result.get("num_turns")}


def interpret_claude(stream: ClaudeStream, completed, model: str,
                     outcomes: tuple[str, ...] | None = BUILD_OUTCOMES) -> AgentResult:
    """Turn a finished `claude -p` run into a result. `outcomes` lists the values of
    `outcome` the job's schema allows; None means the schema has no such field."""
    result = AgentResult("claude", model, seconds=completed.seconds,
                         quota_before=stream.windows_first, quota_after=stream.windows_last)
    final = stream.result or {}
    result.cost_usd = final.get("total_cost_usd")
    result.usage = _claude_usage(final) if final else {}
    said = final.get("result")
    result.text = said if isinstance(said, str) else json.dumps(said or "")
    if stream.usage_limit:
        result.failure = "usage_limit"
        reset = stream.usage_limit.get("resets_at")
        result.resets_at = float(reset) if reset else None
        result.summary = (f"Claude's {stream.usage_limit.get('rate_limit_type') or 'usage'} "
                          "limit is reached.")
        return result
    if completed.timed_out:
        result.failure, result.summary = "timeout", "The run went over its time limit."
        return result
    if not final:
        tail = (completed.stderr or completed.stdout)[-600:].strip()
        if LIMIT_TEXT.search(tail):
            result.failure, result.summary = "usage_limit", tail[-300:]
        else:
            result.failure, result.summary = "no_result", f"The run ended with no result: {tail}"
        return result
    if final.get("is_error") or final.get("subtype") != "success":
        if LIMIT_TEXT.search(result.text):
            result.failure, result.summary = "usage_limit", result.text[-300:]
        else:
            result.failure = "error"
            result.summary = f"{final.get('subtype')}: {result.text[-600:]}"
        return result
    structured = final.get("structured_output")
    if not isinstance(structured, dict) or (
            outcomes is not None and structured.get("outcome") not in outcomes):
        result.failure = "no_result"
        result.summary = "The run finished without the structured result."
        return result
    result.ok, result.detail, result.outcome = True, structured, structured.get("outcome")
    result.summary = str(structured.get("summary", ""))
    result.text += "\n" + json.dumps(structured)
    return result


# -- Antigravity's output --------------------------------------------------------------


def parse_agy_quota(text: str) -> dict | None:
    """`agy usage --json` as {"five_hour": {"remaining", "resets_at"}, "weekly": {...}} for
    the Gemini models. None if the output is not what we expect."""
    try:
        groups = json.loads(text)["command"]["data"]["groups"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return None
    for group in groups:
        if "gemini" not in group.get("name", "").lower():
            continue
        quota = {}
        for bucket in group.get("buckets", []):
            name = {"weekly": "weekly", "5h": "five_hour"}.get(bucket.get("window"))
            if name is None:
                continue
            reset = bucket.get("reset_time")
            try:
                when = calendar.timegm(time.strptime(reset, "%Y-%m-%dT%H:%M:%SZ")) \
                    if reset else None
            except ValueError:
                when = None
            quota[name] = {"remaining": bucket.get("remaining_fraction"), "resets_at": when}
        return quota or None
    return None


def validate_findings(detail: dict, changed: set[str]) -> tuple[list[dict], list[str]]:
    """Split a reviewer's findings into those that block and the reasons others do not.

    A block must name a file in the change, a line and one of the five grounds."""
    blocking, dropped = [], []
    for finding in detail.get("findings") or []:
        if not isinstance(finding, dict):
            dropped.append("a finding that is not an object")
            continue
        path = str(finding.get("file", "")).lstrip("./")
        line, ground = finding.get("line"), finding.get("ground")
        if ground not in GROUNDS:
            dropped.append(f"{path}: '{ground}' is not one of the five grounds")
        elif path not in changed:
            dropped.append(f"{path}: not a file in this change")
        elif not isinstance(line, int) or isinstance(line, bool) or line < 1:
            dropped.append(f"{path}: no line number")
        else:
            blocking.append({"file": path, "line": line, "ground": ground,
                             "explanation": str(finding.get("explanation", ""))[:1000]})
    return blocking, dropped


def read_agy(completed, model: str) -> tuple[AgentResult, dict | None]:
    """Turn a finished `agy -p --output-format json` run into a result and its structured
    output. The result is not yet `ok`: the caller checks the shape it asked for."""
    result = AgentResult("agy", model, seconds=completed.seconds)
    if completed.timed_out:
        result.failure, result.summary = "timeout", "The run went over its time limit."
        return result, None
    denial = SOFT_DENIAL.search(completed.stderr or "")
    if denial:
        line = next((ln for ln in completed.stderr.splitlines() if SOFT_DENIAL.search(ln)), "")
        result.failure = "soft_denial"
        result.summary = f"agy reported a denied action and still exited: {line.strip()[:300]}"
        return result, None
    try:
        data = json.loads(completed.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        data = None
    if not isinstance(data, dict):
        tail = ((completed.stderr or "") + (completed.stdout or ""))[-600:].strip()
        result.failure = "usage_limit" if LIMIT_TEXT.search(tail) else "no_result"
        result.summary = f"agy gave no JSON result: {tail}"
        return result, None
    usage = data.get("usage") or {}
    result.usage = {"models": {model: {"input": usage.get("input_tokens", 0),
                                       "output": usage.get("output_tokens", 0),
                                       "cache_read": usage.get("cache_read_tokens", 0),
                                       "thinking": usage.get("thinking_tokens", 0)}},
                    "turns": data.get("num_turns")}
    result.text = str(data.get("response", ""))
    if completed.exit_code != 0 or data.get("status") != "SUCCESS":
        error = str(data.get("error", "")) or result.text
        result.failure = "usage_limit" if LIMIT_TEXT.search(error) else "error"
        result.summary = f"agy failed: {error[-600:]}"
        return result, None
    structured = data.get("structured_output")
    if not isinstance(structured, dict):
        result.failure, result.summary = "no_result", "The run had no structured result."
        return result, None
    result.text += "\n" + json.dumps(structured)
    return result, structured


def interpret_agy(completed, model: str, changed: set[str]) -> AgentResult:
    """Turn a finished `agy` review into a result."""
    result, structured = read_agy(completed, model)
    return result if structured is None else judge_review(result, structured, changed)


def judge_review(result: AgentResult, structured: dict, changed: set[str]) -> AgentResult:
    """Fill in what a review's structured answer says, whichever vendor wrote it."""
    if not isinstance(structured.get("findings"), list):
        result.ok = False
        result.failure, result.summary = "no_result", "The review had no structured result."
        return result
    blocking, dropped = validate_findings(structured, changed)
    result.ok = True
    result.outcome = "block" if blocking else "pass"
    result.detail = {"findings": blocking, "dropped": dropped,
                     "summary": str(structured.get("summary", ""))[:1000]}
    result.summary = result.detail["summary"]
    return result


# -- starting the runs -----------------------------------------------------------------


class Agents:
    """Starts builder and reviewer containers. The daemon talks to this interface, so
    tests can put a scripted stand-in behind it."""

    def __init__(self, sandbox: Sandbox, claude_token: str | None,
                 learn: Callable[[dict[str, str]], None] = lambda tokens: None) -> None:
        self.sandbox = sandbox
        self.claude_token = claude_token
        self.learn = learn  # told every login token a run held, so that it is searched for

    def _claude(self, image: str, model: str, prompt: str, *, worktree: Path | None,
                system_file: Path | None, schema: dict | None, env: dict[str, str],
                timeout_s: int, cpus: float, memory_gb: float, log: Path | None,
                binary: Path | None = None, tools: str = BUILDER_TOOLS,
                data: tuple[Mount, ...] = (), writable: bool = True,
                add_dir: str | None = None):
        """One `claude -p` run, on the subscription. Without a `worktree` there is nothing
        to read, so the run gets no tools, whatever `tools` says."""
        home = Path(tempfile.mkdtemp(prefix="factory-home-"))
        scratch = None
        if worktree is None:
            scratch = worktree = Path(tempfile.mkdtemp(prefix="factory-empty-"))
            given = ["--tools", "", "--system-prompt", ANSWER_ONLY]
        else:
            given = ["--tools", tools.replace(" ", ","), "--allowedTools", tools]
        mounts = [Mount(worktree, "/work", writable), Mount(home, "/home/agent", True),
                  Mount(binary or claude_binary(), "/usr/local/bin/claude"),
                  *data, *self.sandbox.tool_mounts()]
        argv = ["claude", "-p", *claude_model(model), "--setting-sources", "user",
                "--output-format", "stream-json", "--verbose", *given]
        if schema:
            argv += ["--json-schema", json.dumps(schema)]
        if add_dir:
            argv += ["--add-dir", add_dir]
        if system_file:
            mounts.append(Mount(system_file, "/opt/trusted/CLAUDE.md"))
            argv += ["--append-system-prompt-file", "/opt/trusted/CLAUDE.md"]
        stream = ClaudeStream()
        try:
            completed = self.sandbox.run(
                CLAUDE, image, argv, mounts=mounts, stdin=prompt, inner_sandbox=True,
                env={"HOME": "/home/agent", "CI": "1", "DISABLE_AUTOUPDATER": "1",
                     "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB": "1",
                     "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                     "CLAUDE_CODE_RETRY_WATCHDOG": "1", **env},
                secret_env={"CLAUDE_CODE_OAUTH_TOKEN": self.claude_token or ""},
                timeout_s=timeout_s, cpus=cpus, memory_gb=memory_gb, on_line=stream.feed,
                log=log)
        finally:
            self.sandbox.remove_tree(home)
            if scratch:
                self.sandbox.remove_tree(scratch)
        return stream, completed

    def build(self, *, harness: str, image: str, worktree: Path, model: str, prompt: str,
              system_file: Path | None = None, env: dict[str, str] | None = None,
              timeout_s: int = 2700, cpus: float = 2, memory_gb: float = 4,
              log: Path | None = None, binary: Path | None = None,
              data: tuple[Mount, ...] = ()) -> AgentResult:
        """One builder run in `worktree`, which it may change. `system_file` is the trusted
        `CLAUDE.md`, and `data` are the repository's data directories, mounted read-only
        inside the worktree."""
        if harness == "agy":
            if system_file:  # `agy` has no flag for it
                prompt = ("## This repository's own rules\n\n"
                          + system_file.read_text(encoding="utf-8").strip() + "\n\n" + prompt)
            return self.agy_task(
                job="build", model=model, prompt=prompt, schema=BUILD_SCHEMA,
                outcomes=BUILD_OUTCOMES, worktree=worktree, image=image, env=env,
                timeout_s=timeout_s, cpus=cpus, memory_gb=memory_gb, log=log, binary=binary,
                data=data)
        stream, completed = self._claude(
            image, model, prompt, worktree=worktree, system_file=system_file,
            schema=BUILD_SCHEMA, env=env or {}, timeout_s=timeout_s, cpus=cpus,
            memory_gb=memory_gb, log=log, binary=binary, data=data)
        result = interpret_claude(stream, completed, model)
        result.log = str(log) if log else None
        return result

    def claude_task(self, *, job: str, model: str, prompt: str, schema: dict,
                    outcomes: tuple[str, ...] | None = None, image: str = PROXY_IMAGE,
                    worktree: Path | None = None, tools: str = READ_TOOLS,
                    timeout_s: int = 1800, cpus: float = 2, memory_gb: float = 4,
                    log: Path | None = None, binary: Path | None = None,
                    env: dict[str, str] | None = None,
                    data: tuple[Mount, ...] = ()) -> AgentResult:
        """One Claude run that answers in `schema`: the planner, the back-translation,
        the comparison, a decision. `worktree`, when given, is a copy it may read."""
        stream, completed = self._claude(
            image, model, prompt, worktree=worktree, system_file=None, schema=schema,
            env=env or {}, timeout_s=timeout_s, cpus=cpus, memory_gb=memory_gb, log=log,
            binary=binary, tools=tools, data=data)
        result = interpret_claude(stream, completed, model, outcomes)
        result.log = str(log) if log else None
        return result

    def claude_quota(self, image: str = PROXY_IMAGE) -> dict | None:
        """How much of each Claude usage window is used, read from one tiny request.
        Claude Code reports it at the start of a run and nowhere else."""
        stream, _completed = self._claude(
            image, "haiku", "Reply with the single word: ok", worktree=None, system_file=None,
            schema=None, env={}, timeout_s=180, cpus=1, memory_gb=2, log=None)
        return stream.windows_last

    def _agy(self, argv: list[str], *, mounts: list[Mount], timeout_s: int,
             prompt: str | None = None, binary: Path | None = None, image: str = PROXY_IMAGE,
             cpus: float = 2, memory_gb: float = 4, env: dict[str, str] | None = None):
        home = Path(tempfile.mkdtemp(prefix="factory-home-"))
        task = None
        try:
            if prompt is not None and len(prompt.encode()) > MAX_PROMPT_ARGUMENT:
                task = Path(tempfile.mkdtemp(prefix="factory-prompt-"))
                (task / "task.md").write_text(prompt, encoding="utf-8")
                mounts = [*mounts, Mount(task, "/task")]
                argv = [*argv, "--add-dir", "/task"]
                prompt = ("Your whole task is in the file `/task/task.md`. Read all of it, to "
                          "the last line, before you do anything else. Then do it.")
            if prompt is not None:
                argv = ["-p", prompt, *argv]
            login = home / ".gemini" / "antigravity-cli"
            login.mkdir(parents=True)
            for name in AGY_LOGIN_FILES:
                source = agy_login_dir() / name
                if source.exists():
                    shutil.copy2(source, login / name)
            self.learn(login_tokens(login))
            completed = self.sandbox.run(
                AGY, image, ["agy", *argv],
                mounts=[Mount(home, "/home/agent", writable=True),
                        Mount(binary or agy_binary(), "/usr/local/bin/agy"), *mounts],
                env={"HOME": "/home/agent", "AGY_CLI_DISABLE_AUTO_UPDATE": "true",
                     **(env or {})},
                timeout_s=timeout_s, cpus=cpus, memory_gb=memory_gb)
            self.learn(login_tokens(login))  # it may have been renewed during the run
            return completed
        finally:
            self.sandbox.remove_tree(home)
            if task:
                self.sandbox.remove_tree(task)

    def review(self, *, harness: str, tree: Path, review_dir: Path, model: str, prompt: str,
               changed: set[str], timeout_s: int = 900, log: Path | None = None,
               binary: Path | None = None) -> AgentResult:
        """One reviewer run. `tree` is the trusted branch, mounted read-only as the working
        directory, so nothing the builder wrote is loaded as configuration."""
        if harness == "claude":
            stream, completed = self._claude(
                PROXY_IMAGE, model, prompt, worktree=tree, writable=False, system_file=None,
                schema=REVIEW_SCHEMA, env={}, timeout_s=timeout_s, cpus=2, memory_gb=4,
                log=log, binary=binary, tools=REVIEW_TOOLS,
                data=(Mount(review_dir, "/review"),), add_dir="/review")
            result = interpret_claude(stream, completed, model, None)
            if result.ok:
                result = judge_review(result, result.detail, changed)
            result.log = str(log) if log else None
            return result
        completed = self._agy(
            ["--model", model, "--output-format", "json",
             "--json-schema", json.dumps(REVIEW_SCHEMA), "--add-dir", "/review",
             "--print-timeout", f"{max(60, timeout_s - 30)}s"],
            mounts=[Mount(tree, "/work"), Mount(review_dir, "/review")], prompt=prompt,
            timeout_s=timeout_s, binary=binary)
        if log:
            log.write_text(completed.stdout + "\n--- stderr ---\n" + completed.stderr,
                           encoding="utf-8")
        result = interpret_agy(completed, model, changed)
        result.log = str(log) if log else None
        return result

    def agy_task(self, *, job: str, model: str, prompt: str, schema: dict, worktree: Path,
                 outcomes: tuple[str, ...] | None = None, image: str = PROXY_IMAGE,
                 env: dict[str, str] | None = None, timeout_s: int = 1800, cpus: float = 2,
                 memory_gb: float = 4, log: Path | None = None,
                 binary: Path | None = None, data: tuple[Mount, ...] = ()) -> AgentResult:
        """One Gemini run that answers in `schema`: a builder, an acceptance author, an
        explorer. It works in `worktree`, which it may change. `outcomes` lists the values
        of `outcome` the schema allows; None means it is not checked."""
        completed = self._agy(
            ["--model", model, "--output-format", "json",
             "--json-schema", json.dumps(schema),
             "--print-timeout", f"{max(60, timeout_s - 30)}s"],
            mounts=[Mount(worktree, "/work", writable=True), *data], timeout_s=timeout_s,
            prompt=prompt, binary=binary, image=image, cpus=cpus, memory_gb=memory_gb, env=env)
        if log:
            log.write_text(completed.stdout + "\n--- stderr ---\n" + completed.stderr,
                           encoding="utf-8")
        result, structured = read_agy(completed, model)
        if structured is not None and outcomes is not None \
                and structured.get("outcome") not in outcomes:
            result.failure = "no_result"
            result.summary = "The run finished without the structured result."
        elif structured is not None:
            result.ok, result.detail = True, structured
            result.outcome = structured.get("outcome")
            result.summary = str(structured.get("summary", ""))[:1000]
        result.log = str(log) if log else None
        return result

    def agy_quota(self) -> dict | None:
        empty = Path(tempfile.mkdtemp(prefix="factory-empty-"))
        try:
            completed = self._agy(["usage", "--json"], mounts=[Mount(empty, "/work")],
                                  timeout_s=120)
        finally:
            self.sandbox.remove_tree(empty)
        return parse_agy_quota(completed.stdout.strip().splitlines()[-1]
                               if completed.stdout.strip() else "")
