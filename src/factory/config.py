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
        )
        if not target.owners:
            raise ValueError(f"{target.name}: 'owners' must list at least one GitHub login")
        if target.name in targets:
            raise ValueError(f"two targets are named '{target.name}'")
        targets[target.name] = target
    routes = dict(DEFAULT_ROUTES)
    for job, item in (raw.get("routing") or {}).items():
        routes[job] = Route(item["harness"], tuple(item["models"]))
    return Config(targets, routes, int(raw.get("max_attempts", 3)),
                  bool(raw.get("measure_quota", True)), path.resolve())


def repo_config(key: str, path: Path | None = None) -> RepoConfig:
    return load_config(path).target(key)
