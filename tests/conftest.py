"""A small fixture repository for the gate's own tests.

Its "package" and its checks are shell scripts, so the tests need no container and
run in well under a second each. The shape mirrors a real target repository: a
contract, protected files, unit and acceptance tests, and one approved feature.
"""

from __future__ import annotations

import atexit
import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from factory.git import Repo
from factory.runner import UnsafeLocalRunner

CONTRACT = """\
version: 1
environment:
  containerfile: .factory/Containerfile
  seed_env: FACTORY_SEED
checks:
  - {id: lint, kind: static, run: "! grep -rn FIXME src", timeout: 30s}
  - {id: tests, kind: test, run: "sh tools/run.sh tests/unit tests/acceptance",
     covers: ["src/**", "tests/**"], timeout: 30s}
  - {id: props, kind: property, run: "sh tools/run.sh tests/properties",
     covers: ["src/calc/**"], timeout: 30s}
protected: ["tests/acceptance/**", "tests/reference/**", "tools/**", "requirements.lock"]
forbid_added: ['#\\s*skip', 'SKIP_TEST']
tests: ["tests/**"]
acceptance_dir: tests/acceptance/
components: {roots: ["src/*/"], max_changed_lines: 40}
automerge:
  - {paths: ["src/io/**"], needs: [owner]}
  - {paths: ["src/calc/**"], needs: [static, test, property]}
  - {paths: ["tests/**"], needs: [static, test]}
approvers: [owner]
"""

RUN_SH = """\
# Runs every test script under the given directories. Exit 5 if there are none.
found=0
for dir in "$@"; do
  for t in "$dir"/*.sh; do
    [ -f "$t" ] || continue
    found=1
    sh "$t" || { echo "FAILED $t"; exit 1; }
  done
done
[ "$found" = 1 ] || exit 5
"""

A1_CHECK = """\
# A1: cube 3 is 27
. src/calc/cube.sh
[ "$(cube 3)" = 27 ]
"""

A2_CHECK = """\
# A2 (deliberately weak): passes without the component
. src/calc/square.sh
[ "$(square 2)" = 4 ]
"""


def plan_yaml(acceptance: dict[str, str], extra: str = "") -> str:
    """A plan with one component `cube` that owns the given rows."""
    rows = ", ".join(acceptance)
    entries = "".join(
        f"  - {{row: {row}, staged: specs/cube/acceptance/test_{row.lower()}.sh.staged,\n"
        f"     sha256: {hashlib.sha256(text.encode()).hexdigest()},\n"
        f"     final: tests/acceptance/test_{row.lower()}.sh, component: cube, check: tests}}\n"
        for row, text in acceptance.items()
    )
    return (
        "version: 1\nslug: cube\nkind: feature\n"
        "components:\n"
        f"  - {{name: cube, paths: [\"src/calc/**\", \"src/io/**\"], rows: [{rows}]}}\n"
        f"acceptance:\n{entries}"
        "blast_radius:\n  changed_tests: [\"tests/unit/test_square.sh\"]\n" + extra
    )


BASE_FILES = {
    ".factory/repo.yaml": CONTRACT,
    ".factory/Containerfile": "FROM scratch\n",
    "requirements.lock": "nothing==1.0\n",
    "tools/run.sh": RUN_SH,
    "src/calc/square.sh": "square() { echo $(( $1 * $1 )); }\n",
    "src/calc/util.sh": "# helpers nobody uses yet\n",
    "tests/unit/test_square.sh": ". src/calc/square.sh\n[ \"$(square 3)\" = 9 ]\n",
    "tests/unit/test_misc.sh": "[ 1 = 1 ]\n",
    "tests/properties/test_square_positive.sh":
        ". src/calc/square.sh\nfor n in 1 2 3 4; do [ \"$(square $n)\" -gt 0 ] || exit 1; done\n",
    "tests/reference/tolerance.txt": "1e-8\n",
    "docs/notes.md": "notes\n",
}

CUBE = "cube() { echo $(( $1 * $1 * $1 )); }\n"


class Symlink(str):
    """A file value meaning: create a symlink to this target."""


_TEMPLATE: tuple[Path, str, str] | None = None


def _template_fixture() -> tuple[Path, str, str]:
    global _TEMPLATE
    if _TEMPLATE is None or not _TEMPLATE[0].is_dir():
        tpl = Path(tempfile.mkdtemp(prefix="factory-fixture-tpl-"))
        atexit.register(lambda p=tpl: shutil.rmtree(p, ignore_errors=True))
        fx = Fixture.__new__(Fixture)
        fx._init_fresh(tpl)
        fx.repo.close()
        _TEMPLATE = (tpl, fx.trunk, fx.feature)
    return _TEMPLATE


class Fixture:
    def __init__(self, path: Path) -> None:
        tpl, self.trunk, self.feature = _template_fixture()
        shutil.copytree(tpl, path, dirs_exist_ok=True, symlinks=True)
        self.path = path
        self.data_root = path.parent / "data"  # where this "machine" keeps data directories
        self.repo = Repo(path)

    def _init_fresh(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.data_root = path.parent / "data"  # where this "machine" keeps data directories
        self.repo = Repo(path)
        self._git("init", "-q", "-b", "trunk")
        self._git("config", "user.name", "test")
        self._git("config", "user.email", "test@example.invalid")
        self._git("config", "core.autocrlf", "false")
        self.trunk = self.commit("trunk", None, BASE_FILES, "base")
        # The approved brief: plan and staged acceptance check on the feature branch.
        self.feature = self.commit("feature", "trunk", {
            "specs/cube/brief.md": "# Cube\n",
            "specs/cube/plan.yaml": plan_yaml({"A1": A1_CHECK}),
            "specs/cube/acceptance/test_a1.sh.staged": A1_CHECK,
        }, "brief")

    def _git(self, *args: str) -> str:
        done = subprocess.run(["git", *args], cwd=self.path, capture_output=True, text=True,
                              env=dict(os.environ, GIT_CONFIG_NOSYSTEM="1"))
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def commit(self, branch: str, parent: str | None, files: dict[str, str | None],
               message: str = "change") -> str:
        """Commit `files` on a new branch from `parent`. A value of None deletes the
        file; a Symlink creates a link."""
        if parent is not None:
            self._git("checkout", "-q", "-B", branch, parent)
        for name, content in files.items():
            target = self.path / name
            if content is None:
                target.unlink()
            elif isinstance(content, Symlink):
                target.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(str(content), target)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)
        self._git("add", "-A")
        self._git("commit", "-q", "--allow-empty", "-m", message)
        return self._git("rev-parse", "HEAD")

    def component_pr(self, extra: dict[str, str | None] | None = None, *,
                     base: str | None = None, promote: bool = True, cube: bool = True) -> str:
        """A good `cube` component commit, plus `extra` changes."""
        files: dict[str, str | None] = {}
        if cube:
            files["src/calc/cube.sh"] = CUBE
        if promote:
            files["tests/acceptance/test_a1.sh"] = A1_CHECK
        files.update(extra or {})
        return self.commit("work", base or self.feature, files, "component")

    def runner_factory(self):
        runners: list[UnsafeLocalRunner] = []

        def make(contract, trusted):
            runner = UnsafeLocalRunner(self.repo, contract.environment.seed_env, contract,
                                       self.data_root)
            runners.append(runner)
            return runner

        make.runners = runners
        return make


@pytest.fixture
def fx(tmp_path: Path) -> Fixture:
    return Fixture(tmp_path / "repo")
