"""Mutation check: do the tests notice when the code is made wrong?

    python tools/mutate.py [--min-score 0.85] --tests "PYTEST ARGUMENTS" FILE...

For each file, every comparison, `and`/`or`, `not`, boolean and small integer is changed
in turn, one change at a time, in a copy of `src/`. The tests are run against each
changed copy. A change the tests fail on is caught; one they pass on survived, and is
printed with its line. The check fails when the share caught is below `--min-score`.

The factory runs this at night on the code its merge decisions rest on. A survivor is
either a missing test or code that does nothing; both are worth a look. Some changes
cannot be caught because they change nothing that matters, which is why the score
asked for is not 1.
"""

from __future__ import annotations

import argparse
import ast
import atexit
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

SWAPS = {ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Lt: ast.LtE, ast.LtE: ast.Lt,
         ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.In: ast.NotIn, ast.NotIn: ast.In,
         ast.Is: ast.IsNot, ast.IsNot: ast.Is, ast.And: ast.Or, ast.Or: ast.And}


def sites(tree: ast.AST) -> list[tuple[int, str]]:
    """Every place a change can be made, as (index among the tree's nodes, what)."""
    found = []
    # A decorator's arguments, such as `frozen=True`, are not behaviour a test can see.
    skipped = {id(inner) for node in ast.walk(tree)
               for decorator in getattr(node, "decorator_list", [])
               for inner in ast.walk(decorator)}
    for index, node in enumerate(ast.walk(tree)):
        if id(node) in skipped:
            continue
        if isinstance(node, ast.Compare):
            found += [(index, f"op{n}") for n, op in enumerate(node.ops) if type(op) in SWAPS]
        elif isinstance(node, ast.BoolOp):
            found.append((index, "bool"))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            found.append((index, "not"))
        elif isinstance(node, ast.Constant) and isinstance(node.value, bool):
            found.append((index, "flip"))
        elif isinstance(node, ast.Constant) and type(node.value) is int and node.value < 100:
            found.append((index, "plus"))
    return found


_COMPOUND_STMTS = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.TryStar,
    ast.Match,
)


def _collect_spans(
    node: ast.AST,
    stmt_line: int,
    stmt_end: int,
    spans: dict[int, tuple[int, int]],
) -> None:
    """Map each AST node id to the source line range covered when it executes."""
    if isinstance(node, ast.stmt):
        stmt_line = node.lineno
        stmt_end = getattr(node, "end_lineno", stmt_line) or stmt_line
        if isinstance(node, _COMPOUND_STMTS):
            spans[id(node)] = (stmt_line, stmt_line)
            body_fields = {"body", "orelse", "finalbody", "handlers", "cases"}
            for field, value in ast.iter_fields(node):
                if field in body_fields:
                    items = value if isinstance(value, list) else [value]
                    for item in items:
                        if isinstance(item, ast.AST):
                            _collect_spans(item, stmt_line, stmt_end, spans)
                elif isinstance(value, list):
                    for item in value:
                        if isinstance(item, ast.AST):
                            _collect_header(item, stmt_line, spans)
                elif isinstance(value, ast.AST):
                    _collect_header(value, stmt_line, spans)
            return
    spans[id(node)] = (stmt_line, stmt_end)
    for child in ast.iter_child_nodes(node):
        _collect_spans(child, stmt_line, stmt_end, spans)


def _collect_header(node: ast.AST, stmt_line: int, spans: dict[int, tuple[int, int]]) -> None:
    """Expressions in a compound statement header without pulling in its body lines."""
    if isinstance(node, ast.stmt):
        _collect_spans(node, node.lineno, getattr(node, "end_lineno", node.lineno) or node.lineno,
                       spans)
        return
    if isinstance(node, ast.excepthandler):
        if node.type is not None:
            _collect_header(node.type, node.lineno, spans)
        for item in node.body:
            item_end = getattr(item, "end_lineno", item.lineno) or item.lineno
            _collect_spans(item, item.lineno, item_end, spans)
        return
    if isinstance(node, ast.match_case):
        case_line = getattr(node.pattern, "lineno", stmt_line)
        _collect_header(node.pattern, case_line, spans)
        if node.guard is not None:
            _collect_header(node.guard, case_line, spans)
        for item in node.body:
            item_end = getattr(item, "end_lineno", item.lineno) or item.lineno
            _collect_spans(item, item.lineno, item_end, spans)
        return
    end = getattr(node, "end_lineno", stmt_line) or stmt_line
    spans[id(node)] = (min(stmt_line, getattr(node, "lineno", stmt_line)), end)
    for child in ast.iter_child_nodes(node):
        _collect_header(child, stmt_line, spans)


def site_spans(tree: ast.AST) -> dict[int, tuple[int, int]]:
    """Map walked AST node index to enclosing execution line span."""
    by_id: dict[int, tuple[int, int]] = {}
    _collect_spans(tree, 1, 1, by_id)
    return {
        index: by_id.get(
            id(node), (getattr(node, "lineno", 0), getattr(node, "end_lineno", 0) or 0)
        )
        for index, node in enumerate(ast.walk(tree))
    }


def _collect_def_ids(node: ast.AST, in_func: bool, out: set[int]) -> None:
    if not in_func:
        out.add(id(node))
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        for field, value in ast.iter_fields(node):
            child_in_func = in_func or field == "body"
            if isinstance(value, list):
                for item in value:
                    if isinstance(item, ast.AST):
                        _collect_def_ids(item, child_in_func, out)
            elif isinstance(value, ast.AST):
                _collect_def_ids(value, child_in_func, out)
        return
    for child in ast.iter_child_nodes(node):
        _collect_def_ids(child, in_func, out)


def definition_sites(tree: ast.AST) -> set[int]:
    """Walked AST indices evaluated at module/class/function-definition time."""
    def_ids: set[int] = set()
    _collect_def_ids(tree, False, def_ids)
    return {index for index, node in enumerate(ast.walk(tree)) if id(node) in def_ids}


def mutate(source: str, index: int, what: str) -> tuple[str, int, str]:
    """The source with one change, the line it is on, and a description."""
    tree = ast.parse(source)
    node = list(ast.walk(tree))[index]
    before = ast.unparse(node)
    if what.startswith("op"):
        n = int(what[2:])
        node.ops[n] = SWAPS[type(node.ops[n])]()
    elif what == "bool":
        node.op = SWAPS[type(node.op)]()
    elif what == "not":
        replace(tree, node, node.operand)
        node = node.operand
    elif what == "flip":
        node.value = not node.value
    else:
        node.value += 1
    after = ast.unparse(node)
    return ast.unparse(tree) + "\n", getattr(node, "lineno", 0), f"`{before}` became `{after}`"


def replace(tree: ast.AST, old: ast.AST, new: ast.AST) -> None:
    for parent in ast.walk(tree):
        for name, value in ast.iter_fields(parent):
            if value is old:
                setattr(parent, name, new)
                return
            if isinstance(value, list) and any(item is old for item in value):
                value[:] = [new if item is old else item for item in value]
                return


_COV_PLUGIN = '''from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest


def _allocate_tool_id() -> int:
    for tid in (sys.monitoring.COVERAGE_ID, *range(6)):
        try:
            sys.monitoring.use_tool_id(tid, "factory_mutate")
            return tid
        except ValueError:
            continue
    return sys.monitoring.COVERAGE_ID


class _Tracker:
    def __init__(self, targets: dict[str, str], out_path: Path) -> None:
        self.targets = targets
        self.out_path = out_path
        self.tool_id = _allocate_tool_id()
        self.resolved: dict[str, str | None] = {}
        self.current_node: str | None = None
        self.traced_files: set[str] = set()
        self.import_lines: dict[str, set[int]] = {}
        self.line_tests: dict[str, dict[int, set[str]]] = {}
        self.file_tests: dict[str, set[str]] = {}
        self.durations: dict[str, float] = {}

    def on_py_start(self, code, offset):
        fn = code.co_filename
        key = self.resolved.get(fn)
        if fn not in self.resolved:
            try:
                resolved = str(Path(fn).resolve())
            except OSError:
                resolved = fn
            key = self.targets.get(resolved)
            self.resolved[fn] = key
        if key is None:
            return sys.monitoring.DISABLE
        self.traced_files.add(key)
        sys.monitoring.set_local_events(self.tool_id, code, sys.monitoring.events.LINE)
        return sys.monitoring.DISABLE

    def on_line(self, code, line_number: int) -> None:
        key = self.resolved.get(code.co_filename)
        if key is None:
            return
        if self.current_node is None:
            self.import_lines.setdefault(key, set()).add(line_number)
        else:
            self.line_tests.setdefault(key, {}).setdefault(line_number, set()).add(
                self.current_node
            )
            self.file_tests.setdefault(key, set()).add(self.current_node)

    def start(self) -> None:
        events = sys.monitoring.events
        sys.monitoring.register_callback(self.tool_id, events.PY_START, self.on_py_start)
        sys.monitoring.register_callback(self.tool_id, events.LINE, self.on_line)
        sys.monitoring.set_events(self.tool_id, events.PY_START)

    def stop_and_dump(self) -> None:
        try:
            sys.monitoring.set_events(self.tool_id, 0)
            sys.monitoring.free_tool_id(self.tool_id)
        except Exception:
            pass
        payload = {
            "traced_files": sorted(self.traced_files),
            "import_lines": {k: sorted(v) for k, v in self.import_lines.items()},
            "line_tests": {
                k: {str(ln): sorted(tests) for ln, tests in lines.items()}
                for k, lines in self.line_tests.items()
            },
            "file_tests": {k: sorted(v) for k, v in self.file_tests.items()},
            "durations": self.durations,
        }
        self.out_path.write_text(json.dumps(payload), encoding="utf-8")


_TRACKER: _Tracker | None = None


def _init_tracker() -> None:
    global _TRACKER
    if _TRACKER is not None:
        return
    raw = os.environ.get("FACTORY_MUTATE_TARGETS")
    out = os.environ.get("FACTORY_MUTATE_COV")
    if not raw or not out:
        return
    _TRACKER = _Tracker(json.loads(raw), Path(out))
    _TRACKER.start()


_init_tracker()


def pytest_configure(config):
    _init_tracker()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item, nextitem):
    if _TRACKER is None:
        yield
        return
    _TRACKER.current_node = item.nodeid
    started = time.monotonic()
    try:
        yield
    finally:
        _TRACKER.durations[item.nodeid] = time.monotonic() - started
        _TRACKER.current_node = None


def pytest_sessionfinish(session, exitstatus):
    if _TRACKER is not None:
        _TRACKER.stop_and_dump()
'''

_VALUE_FLAGS = {
    "-k",
    "-m",
    "-c",
    "-o",
    "-p",
    "-W",
    "--rootdir",
    "--confcutdir",
    "--basetemp",
    "--maxfail",
}


def _pytest_flags(arguments: list[str]) -> list[str]:
    """Keep non-selection pytest options when substituting covering nodeids."""
    flags: list[str] = []
    skip_next = False
    for index, token in enumerate(arguments):
        if skip_next:
            skip_next = False
            continue
        if token in ("-k", "-m"):
            skip_next = True
            continue
        if token.startswith(("-k=", "-m=")):
            continue
        if token.startswith("-"):
            flags.append(token)
            if token in _VALUE_FLAGS and index + 1 < len(arguments):
                flags.append(arguments[index + 1])
                skip_next = True
    return flags


def run_baseline_with_coverage(
    source_root: Path,
    arguments: list[str],
    targets: dict[str, str],
    tmp: Path,
    timeout: int,
) -> tuple[bool, dict]:
    """Run tests once while recording per-line coverage and durations."""
    import json

    plugin_dir = tmp / "_cov"
    plugin_dir.mkdir(parents=True, exist_ok=True)
    (plugin_dir / "cov_plugin.py").write_text(_COV_PLUGIN, encoding="utf-8")
    cov_path = plugin_dir / "coverage.json"
    path = os.pathsep.join(
        filter(None, [str(source_root), str(plugin_dir), os.environ.get("PYTHONPATH", "")])
    )
    env = dict(
        os.environ,
        PYTHONPATH=path,
        PYTHONDONTWRITEBYTECODE="1",
        FACTORY_MUTATE_TARGETS=json.dumps(targets),
        FACTORY_MUTATE_COV=str(cov_path),
    )
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        "-p",
        "cov_plugin",
        *arguments,
    ]
    try:
        done = subprocess.run(command, env=env, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, {}
    if done.returncode != 0:
        return False, {}
    if not cov_path.is_file():
        return True, {}
    return True, json.loads(cov_path.read_text(encoding="utf-8"))


def run_tests(source_root: Path, arguments: Iterable[str], timeout: int) -> bool:
    """Whether the tests pass against the code under `source_root`."""
    # First on the path, so the changed copy is the one the tests import.
    path = os.pathsep.join(filter(None, [str(source_root), os.environ.get("PYTHONPATH", "")]))
    env = dict(os.environ, PYTHONPATH=path, PYTHONDONTWRITEBYTECODE="1")
    command = [sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", *arguments]
    try:
        done = subprocess.run(command, env=env, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False  # a change that makes the tests hang is caught
    return done.returncode == 0


_WORKER_STATE: dict[str, object] = {}


def _init_worker(source_root: str, timeout: int) -> None:
    tmp = tempfile.mkdtemp(prefix="factory-mutw-")
    atexit.register(shutil.rmtree, tmp, ignore_errors=True)
    work = Path(tmp) / "src"
    shutil.copytree(source_root, work, ignore=shutil.ignore_patterns("__pycache__"))
    _WORKER_STATE["work"] = work
    _WORKER_STATE["timeout"] = timeout


def _run_worker_mutant(
    job: tuple[int, str, str, str, str, int, str, list[str]],
) -> tuple[int, bool]:
    job_id, rel_path, orig_source, changed, _name, _line, _desc, args_for_run = job
    work = _WORKER_STATE["work"]
    timeout = _WORKER_STATE["timeout"]
    assert isinstance(work, Path) and isinstance(timeout, int)
    target = work / rel_path
    target.write_text(changed, encoding="utf-8")
    try:
        passed = run_tests(work, args_for_run, timeout)
        return job_id, passed
    finally:
        target.write_text(orig_source, encoding="utf-8")


def _route_tests(
    file_key: str,
    span: tuple[int, int],
    is_def_site: bool,
    full_tests: list[str],
    traced_files: set[str],
    import_lines: dict[str, set[int]],
    line_tests: dict[str, dict[int, set[str]]],
    file_tests: dict[str, set[str]],
    durations: dict[str, float],
) -> list[str] | None:
    """Return ordered pytest arguments for one mutant, or None if unreachable."""
    if file_key not in traced_files:
        return full_tests
    imp = import_lines.get(file_key, set())
    lo, hi = span
    lines = range(lo, max(lo, hi) + 1)
    if is_def_site or any(ln in imp for ln in lines):
        candidates = file_tests.get(file_key, set())
        if not candidates:
            return full_tests
        return sorted(candidates, key=lambda n: (durations.get(n, 1e9), n))
    by_line = line_tests.get(file_key, {})
    covering: set[str] = set()
    for ln in lines:
        covering |= by_line.get(ln, set())
    if not covering:
        return None
    return sorted(covering, key=lambda n: (durations.get(n, 1e9), n))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--min-score", type=float, default=0.85)
    parser.add_argument("--timeout", type=int, default=300, help="seconds for one test run")
    parser.add_argument("--source-root", default="src")
    parser.add_argument("--tests", required=True, help="pytest arguments, as one string")
    parser.add_argument(
        "--workers",
        type=int,
        default=min(os.cpu_count() or 2, 8),
        help="parallel worker processes for evaluating mutants",
    )
    parser.add_argument("files", nargs="+")
    args = parser.parse_args()
    tests = shlex.split(args.tests)
    workers = max(1, args.workers)

    root = Path(args.source_root)
    with tempfile.TemporaryDirectory(prefix="factory-mutate-") as tmp_dir:
        tmp = Path(tmp_dir)
        work = tmp / "src"
        shutil.copytree(root, work, ignore=shutil.ignore_patterns("__pycache__"))
        targets = {}
        file_sources: dict[str, tuple[str, str]] = {}
        for name in args.files:
            rel = Path(name).relative_to(root).as_posix()
            targets[str((work / rel).resolve())] = rel
            file_sources[name] = (rel, Path(name).read_text(encoding="utf-8"))

        ok, cov = run_baseline_with_coverage(work, tests, targets, tmp, args.timeout)
        if not ok:
            print("The tests fail before anything is changed; nothing can be measured.")
            return 2

        traced_files = set(cov.get("traced_files", ()))
        import_lines = {k: set(v) for k, v in (cov.get("import_lines") or {}).items()}
        line_tests = {
            k: {int(ln): set(ts) for ln, ts in lines.items()}
            for k, lines in (cov.get("line_tests") or {}).items()
        }
        file_tests = {k: set(v) for k, v in (cov.get("file_tests") or {}).items()}
        durations: dict[str, float] = cov.get("durations") or {}
        flags = _pytest_flags(tests)

        jobs = []
        instant_survivors: dict[int, tuple[str, int, str]] = {}
        job_id = 0
        for name in args.files:
            rel, source = file_sources[name]
            tree = ast.parse(source)
            spans = site_spans(tree)
            def_sites = definition_sites(tree)
            for index, what in sites(tree):
                try:
                    changed, line, description = mutate(source, index, what)
                    compile(changed, name, "exec")
                except (SyntaxError, ValueError, TypeError, AttributeError):
                    continue  # not a change that can be made here
                span = spans.get(index, (line, line))
                selected = _route_tests(
                    rel, span, index in def_sites, tests, traced_files,
                    import_lines, line_tests, file_tests, durations
                )
                cur_id = job_id
                job_id += 1
                if selected is None:
                    instant_survivors[cur_id] = (name, line, description)
                else:
                    args_for_run = selected if selected is tests else [*flags, *selected]
                    jobs.append(
                        (cur_id, rel, source, changed, name, line, description, args_for_run)
                    )

        total = job_id
        results: dict[int, bool] = {}
        for cid in instant_survivors:
            results[cid] = True

        if jobs:
            if workers > 1 and len(jobs) > 1:
                with ProcessPoolExecutor(
                    max_workers=min(workers, len(jobs)),
                    initializer=_init_worker,
                    initargs=(str(root), args.timeout),
                ) as pool:
                    for cid, passed in pool.map(_run_worker_mutant, jobs):
                        results[cid] = passed
            else:
                for cid, rel, src, chg, _name, _line, _desc, args_for_run in jobs:
                    target = work / rel
                    target.write_text(chg, encoding="utf-8")
                    try:
                        results[cid] = run_tests(work, args_for_run, args.timeout)
                    finally:
                        target.write_text(src, encoding="utf-8")

        for name in args.files:
            print(f"{name}: done", flush=True)

        caught = 0
        survivors = []
        all_meta: dict[int, tuple[str, int, str]] = dict(instant_survivors)
        for cid, _rel, _src, _chg, name, line, description, _sel in jobs:
            all_meta[cid] = (name, line, description)
        for cid in range(total):
            name, line, description = all_meta[cid]
            if results[cid]:
                survivors.append(f"{name}:{line}: {description}")
            else:
                caught += 1

    score = caught / total if total else 1.0
    for survivor in survivors:
        print(f"survived  {survivor}")
    print(f"{caught} of {total} changes were caught by the tests ({score:.0%}); "
          f"{args.min_score:.0%} is asked for.")
    return 0 if score >= args.min_score else 1


if __name__ == "__main__":
    sys.exit(main())
