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
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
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


def run_tests(source_root: Path, arguments: list[str], timeout: int) -> bool:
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--min-score", type=float, default=0.85)
    parser.add_argument("--timeout", type=int, default=300, help="seconds for one test run")
    parser.add_argument("--source-root", default="src")
    parser.add_argument("--tests", required=True, help="pytest arguments, as one string")
    parser.add_argument("files", nargs="+")
    args = parser.parse_args()
    tests = shlex.split(args.tests)

    root = Path(args.source_root)
    with tempfile.TemporaryDirectory(prefix="factory-mutate-") as tmp:
        work = Path(tmp) / "src"
        shutil.copytree(root, work, ignore=shutil.ignore_patterns("__pycache__"))
        if not run_tests(work, tests, args.timeout):
            print("The tests fail before anything is changed; nothing can be measured.")
            return 2
        caught = total = 0
        survivors = []
        for name in args.files:
            target = work / Path(name).relative_to(root)
            source = Path(name).read_text(encoding="utf-8")
            for index, what in sites(ast.parse(source)):
                try:
                    changed, line, description = mutate(source, index, what)
                    compile(changed, name, "exec")
                except (SyntaxError, ValueError, TypeError, AttributeError):
                    continue  # not a change that can be made here
                total += 1
                target.write_text(changed, encoding="utf-8")
                try:
                    if run_tests(work, tests, args.timeout):
                        survivors.append(f"{name}:{line}: {description}")
                    else:
                        caught += 1
                finally:
                    target.write_text(source, encoding="utf-8")
            print(f"{name}: done", flush=True)
    score = caught / total if total else 1.0
    for survivor in survivors:
        print(f"survived  {survivor}")
    print(f"{caught} of {total} changes were caught by the tests ({score:.0%}); "
          f"{args.min_score:.0%} is asked for.")
    return 0 if score >= args.min_score else 1


if __name__ == "__main__":
    sys.exit(main())
