"""The factory's own configuration, `factory.yaml` in the factory repository.

It is the allowlist of targets the factory may act on, says how each one names its
branches, and holds the routing table that picks a model for each job.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class RepoConfig:
    """One target: a trunk and its feature branches inside a GitHub repository."""

    name: str  # short name used on the command line and in state files
    repo: str  # owner/name
    trunk: str  # the trusted branch that features land on
    feature_prefix: str  # feature branches are <feature_prefix><slug>
    work_prefix: str  # unprotected branches the daemon pushes agent work to
    owners: tuple[str, ...]  # approvers until the repository has a contract
    # Where this machine keeps the target's large inputs, which are not in git. A
    # contract's `environment.data` paths are looked up under it.
    data: str | None = None

    def data_dir(self) -> Path:
        if self.data:
            return Path(self.data).expanduser()
        base = os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
        return Path(os.environ.get("FACTORY_DATA_DIR",
                                   Path(base) / "software-factory" / "data")) / self.name

    def slug_of(self, branch: str) -> str | None:
        if branch.startswith(self.feature_prefix):
            slug = branch[len(self.feature_prefix):]
            return slug if slug and "/" not in slug else None
        return None

    def feature_branch(self, slug: str) -> str:
        return f"{self.feature_prefix}{slug}"

    def work_branch(self, slug: str, name: str) -> str:
        return f"{self.work_prefix}{slug}/{name}"


@dataclass(frozen=True)
class Route:
    """Which model does a job, by attempt. The last entry repeats."""

    harness: str  # "claude" or "agy"
    models: tuple[str, ...]

    def model(self, attempt: int) -> str:
        return self.models[min(attempt, len(self.models)) - 1]


# Design section 2.6.4. A builder never comes from the vendor that wrote the
# acceptance checks, so there is no Gemini builder.
DEFAULT_ROUTES = {
    "build.routine": Route("claude", ("sonnet", "opus", "fable")),
    "build.core": Route("claude", ("opus", "opus", "fable")),
    "review": Route("agy", ("gemini-4-neon-high",)),
    # The planner and everything it writes: the brief, what each check asserts, whether
    # that matches the row, and decisions.
    "plan": Route("claude", ("fable",)),
    "translate": Route("claude", ("fable",)),
    "compare": Route("claude", ("fable",)),
    "decide": Route("claude", ("fable",)),
    # The acceptance author is never a model from the builders' vendor.
    "acceptance": Route("agy", ("gemini-4-neon-high",)),
    "acceptance.core": Route("agy", ("gemini-4-carbon-high",)),
    # On the monthly API credit, which the `claude-api` harness draws on: the review
    # when Google's window is used up, and condensing a failed check's long output.
    "review.fallback": Route("claude-api", ("sonnet",)),
    "build.credit": Route("claude-api", ("sonnet",)),
    "condense": Route("claude-api", ("haiku",)),
    "condense.fallback": Route("agy", ("gemini-4-hydrogen-low",)),
    # An `explore` request: one agent on a scratch branch that never merges.
    "explore": Route("claude", ("opus",)),
    # `factory init`: one agent reads a repository and proposes its contract.
    "onboard": Route("claude", ("fable",)),
}


@dataclass(frozen=True)
class Config:
    targets: dict[str, RepoConfig]
    routes: dict[str, Route]
    max_attempts: int = 3
    # Read each vendor's usage windows around every run, at the price of one tiny
    # extra request, so quota per merged component can be measured.
    measure_quota: bool = True
    path: Path | None = None
    # The API credit (design section 2.6.4). The limit is the factory's own count of
    # what its runs on the credit cost this calendar month; it stops well short of $100.
    credit_monthly_usd: float = 50.0
    review_fallback: bool = True
    fallback_after_minutes: int = 30  # wait this long for Google before falling back
    condense_logs: bool = True
    credit_builds_in_last_week: bool = False
    # Unattended work (design sections 2.6.2 and 2.9).
    nightly_hour: int = 2  # local hour from which the nightly stage may start
    report_label: str = "factory-report"
    concurrency: int = 4
    check_workers: int = 4

    def target(self, key: str) -> RepoConfig:
        """A target by name, or by owner/name when that names exactly one."""
        if key in self.targets:
            return self.targets[key]
        matches = [t for t in self.targets.values() if t.repo.lower() == key.lower()]
        if len(matches) == 1:
            return matches[0]
        if matches:
            names = ", ".join(t.name for t in matches)
            raise KeyError(f"{key} has several targets; name one of: {names}")
        raise KeyError(f"{key} is not in factory.yaml; the factory only acts on listed targets")


def find_config(start: Path | None = None) -> Path:
    if os.environ.get("FACTORY_CONFIG"):
        return Path(os.environ["FACTORY_CONFIG"])
    here = (start or Path.cwd()).resolve()
    for folder in (here, *here.parents):
        if (folder / "factory.yaml").exists():
            return folder / "factory.yaml"
    raise FileNotFoundError("no factory.yaml here or in any parent directory")


def load_config(path: Path | None = None) -> Config:
    path = path or find_config()
    raw = yaml.safe_load(path.read_text()) or {}
    targets = {}
    for item in raw.get("repositories", []):
        target = RepoConfig(
            name=item.get("name", item["repo"].split("/")[-1]),
            repo=item["repo"],
            trunk=item.get("trunk", "main"),
            feature_prefix=item.get("feature_prefix", "feature/"),
            work_prefix=item.get("work_prefix", "factory/"),
            owners=tuple(item.get("owners", [])),
            data=item.get("data"),
        )
        if not target.owners:
            raise ValueError(f"{target.name}: 'owners' must list at least one GitHub login")
        if target.name in targets:
            raise ValueError(f"two targets are named '{target.name}'")
        targets[target.name] = target
    routes = dict(DEFAULT_ROUTES)
    for job, item in (raw.get("routing") or {}).items():
        routes[job] = Route(item["harness"], tuple(item["models"]))
    credit = raw.get("api_credit") or {}
    unattended = raw.get("unattended") or {}
    return Config(
        targets, routes, int(raw.get("max_attempts", 3)),
        bool(raw.get("measure_quota", True)), path.resolve(),
        credit_monthly_usd=float(credit.get("monthly_usd", 50.0)),
        review_fallback=bool(credit.get("review_fallback", True)),
        fallback_after_minutes=int(credit.get("fallback_after_minutes", 30)),
        condense_logs=bool(credit.get("condense_logs", True)),
        credit_builds_in_last_week=bool(credit.get("builds_in_last_week", False)),
        nightly_hour=int(unattended.get("nightly_hour", 2)),
        report_label=str(unattended.get("report_label", "factory-report")),
        concurrency=max(1, int(raw.get("concurrency", 4))),
        check_workers=max(1, int(raw.get("check_workers", 4))))


def repo_config(key: str, path: Path | None = None) -> RepoConfig:
    return load_config(path).target(key)
