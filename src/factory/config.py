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
    """Which model does a job, by attempt. The last entry repeats. A name can end in an
    effort level, such as `-medium`, for either vendor."""

    harness: str  # "claude" or "agy"
    models: tuple[str, ...]

    def model(self, attempt: int) -> str:
        return self.models[min(attempt, len(self.models)) - 1]


# Design section 2.6.4. A component's checks are written before it is built and stay the
# same for every attempt, so all of a class's builders come from one vendor, and its
# checks and reviews from another. `check_independence` holds the table to that.
DEFAULT_ROUTES = {
    "build.routine": Route("claude", ("claude-sonnet-5-6-medium", "claude-opus-5-6")),
    "build.core": Route("agy", ("gemini-helium-high", "gemini-helium-high",
                                "gemini-4-neon-high")),
    # The jobs that judge a builder's work. The plain name is for what Claude builds,
    # and `<job>.<harness>` for what that harness builds.
    "review": Route("agy", ("gemini-4-neon-high",)),
    "review.agy": Route("claude", ("claude-opus-5-6",)),
    "acceptance": Route("agy", ("gemini-4-neon-high",)),
    "acceptance.agy": Route("claude", ("claude-opus-5-6",)),
    # Says what a check asserts, and never comes from the vendor that wrote the check.
    "translate": Route("claude", ("claude-opus-5-6",)),
    "translate.agy": Route("agy", ("gemini-4-neon-high",)),
    # The planner writes the brief, compares each row with what its check asserts, and
    # writes decisions.
    "plan": Route("claude", ("claude-opus-5-6",)),
    # The second planner of a council, from another vendor than the first.
    "council": Route("agy", ("gemini-4-neon-high",)),
    "compare": Route("claude", ("claude-opus-5-6",)),
    "decide": Route("claude", ("claude-opus-5-6",)),
    # Writes the page that says what a brief or a finished feature is, for the owner.
    "announce": Route("agy", ("gemini-4-neon-high",)),
    # An `explore` request: one agent on a scratch branch that never merges.
    "explore": Route("agy", ("gemini-helium-high",)),
    # `factory init`: one agent reads a repository and proposes its contract.
    "onboard": Route("claude", ("claude-opus-5-6",)),
}
HARNESSES = ("claude", "agy")


def judge_job(job: str, builder: str) -> str:
    """The route of a job that judges what `builder` builds: `review`, `acceptance` or
    `translate`."""
    return job if builder == "claude" else f"{job}.{builder}"


def check_independence(routes: dict[str, Route]) -> None:
    """Refuse a table in which a vendor would judge its own work."""
    problems = [f"{job}: unknown harness '{route.harness}'" for job, route in routes.items()
                if route.harness not in HARNESSES]
    if "council" in routes and "plan" in routes \
            and routes["council"].harness == routes["plan"].harness:
        problems.append("council and plan are the same vendor: the second planner must be another")
    for job, route in routes.items():
        if not job.startswith("build."):
            continue
        # `agy` also serves Claude models. They would be judged as Gemini's work.
        problems += [f"{job}: {model} is not a Gemini model" for model in route.models
                     if route.harness == "agy" and not model.startswith("gemini-")]
        for judge in ("acceptance", "review"):
            name = judge_job(judge, route.harness)
            if name not in routes:
                problems.append(f"{job} is built by {route.harness}, which needs a `{name}` route")
            elif routes[name].harness == route.harness:
                problems.append(f"{job} and {name} are both {route.harness}: a builder's vendor "
                                "cannot write its checks or review it")
        author, reader = (routes.get(judge_job(j, route.harness))
                          for j in ("acceptance", "translate"))
        if reader is None or author and author.harness == reader.harness:
            problems.append(f"{judge_job('translate', route.harness)} must be a route to another "
                            "vendor than the one that writes the checks")
    if problems:
        raise ValueError("routing: " + "; ".join(dict.fromkeys(problems)))


@dataclass(frozen=True)
class Config:
    targets: dict[str, RepoConfig]
    routes: dict[str, Route]
    max_attempts: int = 3
    # Read each vendor's usage windows around every run, at the price of one tiny
    # extra request, so quota per merged component can be measured.
    measure_quota: bool = True
    path: Path | None = None
    # Unattended work (design sections 2.6.2 and 2.9).
    nightly_hour: int = 2  # local hour from which the nightly stage may start
    report_label: str = "factory-report"
    concurrency: int = 2  # pieces of work going at once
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
    check_independence(routes)
    unattended = raw.get("unattended") or {}
    return Config(
        targets, routes, int(raw.get("max_attempts", 3)),
        bool(raw.get("measure_quota", True)), path.resolve(),
        nightly_hour=int(unattended.get("nightly_hour", 2)),
        report_label=str(unattended.get("report_label", "factory-report")),
        concurrency=max(1, int(raw.get("concurrency", 2))),
        check_workers=max(1, int(raw.get("check_workers", 4))))


def repo_config(key: str, path: Path | None = None) -> RepoConfig:
    return load_config(path).target(key)
