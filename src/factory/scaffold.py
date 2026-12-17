"""`factory init --owner`: a template contract for a repository that has none.

This writes a template for the owner to correct, with no agent and no GitHub. It is
deliberately conservative, so nothing auto-merges until the owner says which checks
cover which paths. `factory init --target` (see `factory.onboard`) is the usual way
in: there an agent reads the repository and proposes its real checks.
"""

from __future__ import annotations

from pathlib import Path

PYTHON_CHECKS = """\
  - {id: lint, kind: static, run: "ruff check .", timeout: 5m}
  - {id: tests, kind: test, run: "pytest -q", covers: ["src/**", "tests/**"], timeout: 15m}
"""
GENERIC_CHECKS = """\
  # Replace with this repository's real commands. Each must exit 0 on success.
  - {id: build, kind: static, run: "true", timeout: 5m}
"""

CONTRACT = """\
# The repository contract: the checks this repository offers and where they reach.
# The factory runs them untampered and refuses to auto-merge where they do not reach.
version: 1
environment:
  containerfile: .factory/Containerfile
  resources: {{cpus: 4, memory_gb: 8}}
  # seed_env: FACTORY_SEED    # a variable your commands read for a fresh random seed
checks:
{checks}protected: [{protected}]
forbid_added: [{forbid}]
tests: ["tests/**"]
acceptance_dir: tests/acceptance/
components: {{roots: ["src/*/"], max_changed_lines: 400}}
# Which kinds of check must cover a path before a change there merges without you.
# The first matching rule wins. A path that matches no rule always waits for review.
# Source paths are left out on purpose: add a property, numeric or proof check that
# covers them, then a rule such as
#   - {{paths: ["src/**"], needs: [static, test, property]}}
automerge:
  - {{paths: ["tests/**"], needs: [static, test]}}
approvers: [{owner}]
landing: approve
"""

PYTHON_CONTAINERFILE = """\
# The environment the checks run in. It is built with the network, from protected
# files only; the checks themselves run with no network.
FROM docker.io/library/python:3.13-slim
COPY pyproject.toml /tmp/project/pyproject.toml
# Install this repository's pinned dependencies here, from a protected lock file.
ENV PYTHONDONTWRITEBYTECODE=1
"""
GENERIC_CONTAINERFILE = """\
# The environment the checks run in. It is built with the network, from protected
# files only; the checks themselves run with no network.
FROM docker.io/library/debian:stable-slim
"""


def write(root: Path, owner: str) -> list[str]:
    """Write the files that are missing. Never overwrites."""
    python = (root / "pyproject.toml").exists()
    protected = ['"tests/acceptance/**"']
    if python:
        protected += ['"pyproject.toml"', '"**/conftest.py"']
        protected += [f'"{name}"' for name in ("uv.lock", "requirements.lock", "poetry.lock")
                      if (root / name).exists()]
    forbid = (r"'#\s*type:\s*ignore', '#\s*noqa', 'pytest\.mark\.(skip|xfail)'" if python else "")
    files = {
        ".factory/repo.yaml": CONTRACT.format(
            checks=PYTHON_CHECKS if python else GENERIC_CHECKS,
            protected=", ".join(protected), forbid=forbid, owner=owner),
        ".factory/Containerfile": PYTHON_CONTAINERFILE if python else GENERIC_CONTAINERFILE,
        "CODEOWNERS": f"* @{owner}\n",
    }
    written = []
    for name, content in files.items():
        target = root / name
        if name == "CODEOWNERS" and any((root / p).exists() for p in
                                        ("CODEOWNERS", ".github/CODEOWNERS", "docs/CODEOWNERS")):
            continue
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        written.append(name)
    return written
