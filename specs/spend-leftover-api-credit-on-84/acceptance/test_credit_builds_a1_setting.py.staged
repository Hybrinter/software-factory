# A1

from __future__ import annotations

from pathlib import Path

from factory.config import DEFAULT_ROUTES, Config, Route, load_config

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_config_and_routes(tmp_path: Path) -> None:
    assert Config({}, {}).credit_builds_in_last_week is False
    assert DEFAULT_ROUTES["build.credit"] == Route("claude-api", ("sonnet",))

    base_repo = "repositories:\n  - name: demo\n    repo: o/r\n    owners: [owner]\n"

    no_block = tmp_path / "no_block.yaml"
    no_block.write_text(base_repo, encoding="utf-8")
    assert load_config(no_block).credit_builds_in_last_week is False

    no_key = tmp_path / "no_key.yaml"
    no_key.write_text(base_repo + "api_credit:\n  monthly_usd: 50\n", encoding="utf-8")
    assert load_config(no_key).credit_builds_in_last_week is False

    disabled = tmp_path / "disabled.yaml"
    disabled.write_text(
        base_repo + "api_credit:\n  builds_in_last_week: false\n", encoding="utf-8",
    )
    assert load_config(disabled).credit_builds_in_last_week is False

    enabled = tmp_path / "enabled.yaml"
    enabled.write_text(
        base_repo + "api_credit:\n  builds_in_last_week: true\n", encoding="utf-8",
    )
    assert load_config(enabled).credit_builds_in_last_week is True

    repo_cfg = load_config(REPO_ROOT / "factory.yaml")
    assert repo_cfg.credit_builds_in_last_week is False
    assert repo_cfg.routes["build.credit"] == Route("claude-api", ("sonnet",))
