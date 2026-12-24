"""The repository contract, `.factory/repo.yaml` (design section 2.4.1).

A repository declares its own checks here. The gate always loads this file from the
trusted branch, never from a pull request.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Any

import yaml

from factory.globs import GlobError, compile_glob, matches_any

CONTRACT_PATH = ".factory/repo.yaml"

KINDS = ("static", "test", "property", "numeric", "proof", "mutation")
STAGES = ("component", "feature", "nightly")
OWNER = "owner"
# What a finished feature needs to reach the trunk: the owner's approval; that until the
# record is earned; or, once the brief is approved, the checks alone.
LANDINGS = ("approve", "auto", "checks")

# Files that define the checks or configure the agents. Protected whatever the
# contract says, and matched without regard to case: a miss here would let a
# builder commit configuration that later agent sessions load.
ALWAYS_PROTECTED = (
    ".factory/**",
    ".github/**",
    "CODEOWNERS",
    "docs/CODEOWNERS",
    "specs/**",
    "**/.claude/**",
    "**/.mcp.json",
    "**/CLAUDE.md",
    "**/CLAUDE.local.md",
    "**/AGENTS.md",
    "**/GEMINI.md",
    "**/.agents/**",
    "**/.agent/**",
    "**/_agents/**",
    "**/_agent/**",
    ".gemini/**",
)

_DURATION = re.compile(r"^(\d+)\s*([smh]?)$")
_ID = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _directory(value: str) -> str | None:
    """Why `value` cannot name a directory inside the repository, or None."""
    parts = value.split("/")
    if not value.endswith("/") or value.startswith("/") or len(parts) < 2:
        return "must be a directory inside the repository, ending in '/'"
    if any(part in ("", ".", "..") or "*" in part or "?" in part for part in parts[:-1]):
        return "must be a plain path with no '.', '..' or wildcard"
    return None


class ContractError(ValueError):
    """Every problem found, one per line."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Check:
    id: str
    kind: str
    run: str | None
    status: str | None
    covers: tuple[str, ...]
    timeout_s: int
    stage: str
    required: bool
    red_run: str | None = None

    @property
    def behavioural(self) -> bool:
        return self.kind != "static"

    def for_red(self) -> Check:
        """The check definition used when verifying it fails before a change."""
        return replace(self, run=self.red_run) if self.red_run else self


@dataclass(frozen=True)
class AutomergeRule:
    paths: tuple[str, ...]
    needs: tuple[str, ...]

    @property
    def owner_only(self) -> bool:
        return OWNER in self.needs


@dataclass(frozen=True)
class DataMount:
    """A directory of large inputs kept outside git. The gate mounts the host's copy
    read-only at `path` and refuses to run a check if its content hash differs."""

    path: str
    sha256: str


@dataclass(frozen=True)
class Report:
    """How an analysis report is built (design section 2.5.2). `build` writes the
    report's files under `output`. The committed copy of those files must come out
    again when the gate runs the command in a clean container: the same text, and every
    number within `rtol` (relative) or `atol` (absolute) of the committed one."""

    build: str
    output: str
    rtol: float
    atol: float
    timeout_s: int

    def holds(self, path: str) -> bool:
        return path.startswith(self.output)


@dataclass(frozen=True)
class Environment:
    containerfile: str
    cpus: int
    memory_gb: int
    data: tuple[DataMount, ...]
    seed_env: str | None
    changed_env: str | None = None  # names a file that lists what the change touches


@dataclass(frozen=True)
class Contract:
    environment: Environment
    checks: tuple[Check, ...]
    protected: tuple[str, ...]
    tests: tuple[str, ...]
    acceptance_dir: str
    component_roots: tuple[str, ...]
    max_changed_lines: int
    automerge: tuple[AutomergeRule, ...]
    report: Report | None
    approvers: tuple[str, ...]
    landing: str
    strict_cross_vendor: bool
    audit_profile: str
    format: str | None = None  # run on a builder's files before they are committed
    forbid_patterns: tuple[re.Pattern[str], ...] = field(compare=False, repr=False, default=())

    # -- path questions ------------------------------------------------------
    def is_protected(self, path: str) -> bool:
        return matches_any(path, ALWAYS_PROTECTED, ignore_case=True) or matches_any(
            path, self.protected
        ) or self.is_data(path)

    def is_data(self, path: str) -> bool:
        """Whether `path` lies where a data directory is mounted. Nothing in git may sit
        there: the mount would hide it from every check."""
        return any(path.startswith(mount.path) for mount in self.environment.data)

    def is_test(self, path: str) -> bool:
        return matches_any(path, self.tests)

    def check(self, check_id: str) -> Check | None:
        return next((c for c in self.checks if c.id == check_id), None)

    def component_checks(self) -> list[Check]:
        """Required checks that run on every component."""
        return [c for c in self.checks if c.stage == "component" and c.required]

    def kinds_covering(self, path: str, flagged: frozenset[str] = frozenset()) -> set[str]:
        """Kinds of required per-component check that vouch for `path`.

        A check that `factory doctor` flagged counts for nothing until it is fixed."""
        return {
            c.kind
            for c in self.component_checks()
            if c.id not in flagged and matches_any(path, c.covers)
        }

    def automerge_rule(self, path: str) -> AutomergeRule | None:
        """The first matching rule wins."""
        return next((r for r in self.automerge if matches_any(path, r.paths)), None)

    def review_reason(self, path: str, flagged: frozenset[str] = frozenset()) -> str | None:
        """Why a change to `path` must wait for the owner, or None if it may auto-merge."""
        rule = self.automerge_rule(path)
        if rule is None:
            return "no automerge rule matches this path"
        if rule.owner_only:
            return "this path always needs the owner"
        missing = sorted(set(rule.needs) - self.kinds_covering(path, flagged))
        if missing:
            return f"no required check of kind {', '.join(missing)} covers this path"
        return None


# -- loading -------------------------------------------------------------------


def parse_duration(value: Any) -> int:
    match = _DURATION.match(str(value).strip())
    if not match:
        raise ValueError(f"not a duration: {value!r} (use for example 90s, 15m or 3h)")
    return int(match.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600}[match.group(2)]


class _Reader:
    """Reads keys from a mapping, records problems, and reports unknown keys."""

    def __init__(self, data: Any, where: str, problems: list[str]) -> None:
        self.where, self.problems = where, problems
        if not isinstance(data, dict):
            problems.append(f"{where}: expected a mapping")
            data = {}
        self.data = dict(data)

    def take(self, key: str, kind: type | tuple[type, ...], default: Any = None,
             required: bool = False) -> Any:
        if key not in self.data:
            if required:
                self.problems.append(f"{self.where}: missing '{key}'")
            return default
        value = self.data.pop(key)
        if isinstance(value, bool) and kind is int or not isinstance(value, kind):
            self.problems.append(f"{self.where}.{key}: wrong type")
            return default
        return value

    def globs(self, key: str, default: tuple[str, ...] = (), required: bool = False) -> tuple:
        values = self.take(key, list, list(default), required)
        good = []
        for value in values:
            try:
                compile_glob(str(value))
                good.append(str(value))
            except GlobError as err:
                self.problems.append(f"{self.where}.{key}: {err}")
        return tuple(good)

    def done(self) -> None:
        for key in self.data:
            self.problems.append(f"{self.where}: unknown key '{key}'")


def load_contract(text: str | bytes) -> Contract:
    """Parse and validate a contract. Raises ContractError listing every problem."""
    problems: list[str] = []
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as err:
        raise ContractError([f"not valid YAML: {err}"]) from err
    top = _Reader(raw, "repo.yaml", problems)

    if top.take("version", int, required=True) not in (1, None):
        problems.append("repo.yaml.version: only version 1 is supported")

    env = _Reader(top.take("environment", dict, {}, required=True), "environment", problems)
    resources = _Reader(env.take("resources", dict, {}), "environment.resources", problems)
    data = []
    for index, item in enumerate(env.take("data", list, [])):
        reader = _Reader(item, f"environment.data[{index}]", problems)
        mount = DataMount(str(reader.take("path", str, "", required=True)),
                          str(reader.take("sha256", str, "", required=True)).lower())
        reader.done()
        wrong = _directory(mount.path)
        if wrong:
            problems.append(f"environment.data[{index}].path: {wrong}")
        elif any(mount.path.startswith(d.path) or d.path.startswith(mount.path) for d in data):
            problems.append(f"environment.data[{index}].path: overlaps another data directory")
        if not _SHA256.match(mount.sha256):
            problems.append(f"environment.data[{index}].sha256: not a SHA-256 hex digest; "
                            "`factory data hash <directory>` prints it")
        data.append(mount)
    environment = Environment(
        containerfile=env.take("containerfile", str, "", required=True),
        cpus=resources.take("cpus", int, 2),
        memory_gb=resources.take("memory_gb", int, 4),
        data=tuple(data),
        seed_env=env.take("seed_env", str),
        changed_env=env.take("changed_env", str),
    )
    if environment.changed_env and environment.changed_env == environment.seed_env:
        problems.append("environment.changed_env: is the same variable as seed_env")
    resources.done()
    env.done()

    checks: list[Check] = []
    for index, item in enumerate(top.take("checks", list, [], required=True)):
        reader = _Reader(item, f"checks[{index}]", problems)
        check_id = str(reader.take("id", str, "", required=True))
        where = f"checks[{check_id or index}]"
        kind = reader.take("kind", str, "", required=True)
        run, status = reader.take("run", str), reader.take("status", str)
        red_run = reader.take("red_run", str)
        stage = reader.take("stage", str, "component")
        covers = reader.globs("covers")
        timeout = reader.take("timeout", (str, int), "15m")
        required = reader.take("required", bool, True)
        reader.done()
        if check_id and not _ID.match(check_id):
            problems.append(f"{where}: id must be lower-case letters, digits, '-' or '_'")
        if any(c.id == check_id for c in checks):
            problems.append(f"{where}: duplicate id")
        if kind not in KINDS:
            problems.append(f"{where}: kind must be one of {', '.join(KINDS)}")
        if (run is None) == (status is None):
            problems.append(f"{where}: give exactly one of 'run' or 'status'")
        if red_run is not None:
            if not red_run.strip():
                problems.append(f"{where}.red_run: must not be empty")
            if status is not None:
                problems.append(f"{where}.red_run: only valid with 'run', not 'status'")
            if kind == "static":
                problems.append(f"{where}.red_run: not valid for a static check")
        if stage not in STAGES:
            problems.append(f"{where}: stage must be one of {', '.join(STAGES)}")
        if not covers:
            if kind == "static":
                covers = ("**",)
            elif stage == "component":
                problems.append(f"{where}: a per-component {kind} check must state 'covers'")
        try:
            timeout_s = parse_duration(timeout)
        except ValueError as err:
            problems.append(f"{where}.timeout: {err}")
            timeout_s = 0
        checks.append(Check(check_id, kind, run, status, covers, timeout_s, stage, required,
                            red_run))

    forbid = [str(p) for p in top.take("forbid_added", list, [])]
    compiled = []
    for pattern in forbid:
        try:
            compiled.append(re.compile(pattern))
        except re.error as err:
            problems.append(f"forbid_added: {pattern!r} is not a regular expression ({err})")

    components = _Reader(top.take("components", dict, {}), "components", problems)
    roots = components.globs("roots")
    max_changed = components.take("max_changed_lines", int, 400)
    components.done()

    rules: list[AutomergeRule] = []
    for index, item in enumerate(top.take("automerge", list, [])):
        reader = _Reader(item, f"automerge[{index}]", problems)
        paths = reader.globs("paths", required=True)
        needs = tuple(str(n) for n in reader.take("needs", list, [], required=True))
        reader.done()
        bad = [n for n in needs if n != OWNER and n not in KINDS]
        if bad:
            problems.append(f"automerge[{index}].needs: unknown {', '.join(bad)}")
        if not needs:
            problems.append(f"automerge[{index}].needs: must not be empty")
        rules.append(AutomergeRule(paths, needs))

    reader = _Reader(top.take("report", dict, {}), "report", problems)
    report = None
    if reader.data:
        timeout = reader.take("timeout", (str, int), "30m")
        try:
            timeout_s = parse_duration(timeout)
        except ValueError as err:
            problems.append(f"report.timeout: {err}")
            timeout_s = 0
        tolerances = {}
        for key, default in (("rtol", 1e-9), ("atol", 0.0)):
            # YAML reads `1e-6`, written without a dot, as text.
            raw = reader.take(key, (int, float, str), default)
            try:
                tolerances[key] = float(raw)
            except (TypeError, ValueError):
                problems.append(f"report.{key}: not a number")
                tolerances[key] = default
        report = Report(
            build=str(reader.take("build", str, "", required=True)),
            output=str(reader.take("output", str, "", required=True)),
            rtol=tolerances["rtol"], atol=tolerances["atol"], timeout_s=timeout_s)
        wrong = _directory(report.output) if report.output else None
        if wrong:
            problems.append(f"report.output: {wrong}")
        elif report.output.startswith(("specs/", ".factory/", ".github/")):
            problems.append("report.output: may not be under a directory the factory protects")
        if not report.build.strip():
            problems.append("report.build: is empty")
        if not (0 <= report.rtol < 1 and 0 <= report.atol < float("inf")):
            problems.append("report: rtol must be at least 0 and below 1, and atol at least 0")
    reader.done()

    approvers = tuple(str(a) for a in top.take("approvers", list, [], required=True))
    if not approvers:
        problems.append("approvers: at least one GitHub login is needed")
    landing = top.take("landing", str, "approve")
    if landing not in LANDINGS:
        problems.append("landing: must be 'approve', 'auto' or 'checks'")
    formatter = top.take("format", str)
    if formatter is not None and not formatter.strip():
        problems.append("format: must not be empty")
    audit = top.take("audit_profile", str, "standard")
    if audit not in ("standard", "traceability"):
        problems.append("audit_profile: must be 'standard' or 'traceability'")

    contract = Contract(
        environment=environment,
        checks=tuple(checks),
        protected=top.globs("protected"),
        tests=top.globs("tests"),
        acceptance_dir=top.take("acceptance_dir", str, "tests/acceptance/"),
        component_roots=roots,
        max_changed_lines=max_changed,
        automerge=tuple(rules),
        report=report,
        approvers=approvers,
        landing=landing,
        strict_cross_vendor=top.take("strict_cross_vendor", bool, False),
        audit_profile=audit,
        format=formatter,
        forbid_patterns=tuple(compiled),
    )
    top.done()
    if problems:
        raise ContractError(problems)
    return contract
