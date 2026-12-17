# A3

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from factory.agents import Agents
from factory.sandbox import CLAUDE, Completed, Mount


def _record(row: str, name: str, value: int | float, limit: int | float, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if path:
        with Path(path).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "row": row, "name": name, "value": value, "limit": limit, "relation": relation,
            }) + "\n")


class _StandInSandbox:
    def __init__(self, tool_dir: Path, stream_lines: list[str]) -> None:
        self.tool_dir = tool_dir
        self.stream_lines = stream_lines
        self.calls: list[dict] = []

    def tool_mounts(self) -> list[Mount]:
        return [
            Mount(self.tool_dir, "/opt/factory"),
            Mount(self.tool_dir / "bwrap", "/usr/local/bin/bwrap"),
            Mount(self.tool_dir / "socat", "/usr/local/bin/socat"),
        ]

    def remove_tree(self, path: Path) -> None:
        shutil.rmtree(path, ignore_errors=True)

    def run(
        self, vendor, image, argv, *, mounts, env, secret_env=None, stdin=None,
        timeout_s=1800, cpus=2, memory_gb=4, inner_sandbox=False, on_line=None, log=None,
    ) -> Completed:
        self.calls.append({
            "vendor": vendor,
            "image": image,
            "argv": list(argv),
            "mounts": list(mounts),
            "env": dict(env),
            "secret_env": dict(secret_env or {}),
            "stdin": stdin,
            "timeout_s": timeout_s,
            "cpus": cpus,
            "memory_gb": memory_gb,
            "inner_sandbox": inner_sandbox,
            "log": log,
        })
        for line in self.stream_lines:
            if on_line is not None:
                on_line(line)
        return Completed(0, "".join(self.stream_lines), "", 4.2)


def test_build_credit(tmp_path: Path) -> None:
    worktree = tmp_path / "work"
    worktree.mkdir()
    tool_dir = tmp_path / "tools"
    tool_dir.mkdir()
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    binary = tmp_path / "claude"
    binary.write_text("", encoding="utf-8")
    system_file = tmp_path / "CLAUDE.md"
    system_file.write_text("rules\n", encoding="utf-8")

    oauth_token = "sk-ant-oat01-" + "OauthVal" * 6
    api_key = "sk-ant-api03-" + "KeyVal" * 6
    stream_cost = 1.37
    stream_lines = [
        json.dumps({"type": "system", "subtype": "init"}) + "\n",
        json.dumps({
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "num_turns": 4,
            "total_cost_usd": stream_cost,
            "result": "Done.",
            "structured_output": {"outcome": "done", "summary": "Built it."},
        }) + "\n",
    ]
    sandbox = _StandInSandbox(tool_dir, stream_lines)
    agents = Agents(sandbox, oauth_token, api_key=api_key)
    common = {
        "image": "img:test",
        "worktree": worktree,
        "model": "sonnet",
        "prompt": "Build the component.",
        "system_file": system_file,
        "env": {"FACTORY_SEED": "12345"},
        "timeout_s": 1234,
        "cpus": 3.0,
        "memory_gb": 6.0,
        "log": tmp_path / "run.jsonl",
        "binary": binary,
        "data": (Mount(data_dir, "/work/data"),),
    }

    agents.build(**common, credit=False)
    assert len(sandbox.calls) == 1
    sub_call = sandbox.calls.pop()

    result = agents.build(**common, credit=True)
    assert len(sandbox.calls) == 1
    credit_call = sandbox.calls[0]

    assert credit_call["vendor"] == sub_call["vendor"] == CLAUDE
    assert credit_call["image"] == sub_call["image"]
    assert [(m.target, m.writable) for m in credit_call["mounts"]] == [
        (m.target, m.writable) for m in sub_call["mounts"]
    ]
    assert credit_call["env"] == sub_call["env"]
    assert credit_call["env"]["CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"] == "1"
    assert credit_call["stdin"] == sub_call["stdin"]
    assert credit_call["inner_sandbox"] == sub_call["inner_sandbox"] is True
    assert credit_call["timeout_s"] == sub_call["timeout_s"]
    assert credit_call["cpus"] == sub_call["cpus"]
    assert credit_call["memory_gb"] == sub_call["memory_gb"]

    idx = sub_call["argv"].index("--setting-sources")
    assert sub_call["argv"][idx + 1] == "user"
    assert credit_call["argv"] == [*sub_call["argv"][:idx], "--bare", *sub_call["argv"][idx + 2:]]

    assert sub_call["secret_env"] == {"CLAUDE_CODE_OAUTH_TOKEN": oauth_token}
    assert credit_call["secret_env"] == {"ANTHROPIC_API_KEY": api_key}

    outside = [
        *credit_call["argv"],
        *credit_call["env"].keys(),
        *credit_call["env"].values(),
        credit_call["stdin"] or "",
    ]
    key_value_outside = sum(s.count(api_key) for s in outside)
    key_name_outside = sum(s.count("ANTHROPIC_API_KEY") for s in outside)

    all_call_texts = [
        str(credit_call["vendor"]),
        credit_call["image"],
        *outside,
        *credit_call["secret_env"].keys(),
        *credit_call["secret_env"].values(),
        *(str(m.source) for m in credit_call["mounts"]),
        *(m.target for m in credit_call["mounts"]),
        str(credit_call["log"] or ""),
    ]
    oauth_anywhere = sum(s.count(oauth_token) for s in all_call_texts)

    _record("A3", "api key value outside secret_env", key_value_outside, 0, "==")
    _record("A3", "ANTHROPIC_API_KEY name outside secret_env", key_name_outside, 0, "==")
    _record("A3", "oauth token anywhere in credit call", oauth_anywhere, 0, "==")
    _record(
        "A3", "credit build cost_usd",
        result.cost_usd if result.cost_usd is not None else -1.0, stream_cost, "==",
    )

    assert key_value_outside == 0
    assert key_name_outside == 0
    assert oauth_anywhere == 0
    assert result.harness == "claude-api"
    assert result.cost_usd == stream_cost
