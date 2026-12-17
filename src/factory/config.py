"""The factory's own configuration, `factory.yaml` in the factory repository.

It is the allowlist of repositories the factory may act on, and says how each one
names its branches.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class RepoConfig:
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


def find_config(start: Path | None = None) -> Path:
    here = (start or Path.cwd()).resolve()
    for folder in (here, *here.parents):
        if (folder / "factory.yaml").exists():
            return folder / "factory.yaml"
    raise FileNotFoundError("no factory.yaml here or in any parent directory")


def load_config(path: Path | None = None) -> dict[str, RepoConfig]:
    raw = yaml.safe_load((path or find_config()).read_text()) or {}
    repos = {}
    for item in raw.get("repositories", []):
        config = RepoConfig(
            repo=item["repo"],
            trunk=item.get("trunk", "main"),
            feature_prefix=item.get("feature_prefix", "feature/"),
            work_prefix=item.get("work_prefix", "factory/"),
            owners=tuple(item.get("owners", [])),
        )
        if not config.owners:
            raise ValueError(f"{config.repo}: 'owners' must list at least one GitHub login")
        repos[config.repo.lower()] = config
    return repos


def repo_config(name: str, path: Path | None = None) -> RepoConfig:
    repos = load_config(path)
    if name.lower() not in repos:
        raise KeyError(f"{name} is not in factory.yaml; the factory only acts on listed "
                       "repositories")
    return repos[name.lower()]
