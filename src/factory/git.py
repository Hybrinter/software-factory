"""Git plumbing for the gate.

The gate works on tree entries, never on patches or a checked-out work tree, so
renames, deletions, symlinks and oddly spelled paths are all just entries. Paths
are handled NUL-terminated and decoded with `surrogateescape`, so no path can be
misparsed.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

ZERO = "0" * 40
REGULAR_MODES = ("100644", "100755")
SYMLINK_MODE = "120000"


class GitError(RuntimeError):
    pass


@dataclass(frozen=True)
class Entry:
    """One difference between two trees. Rename detection is off, so a rename is
    a deletion and an addition."""

    status: str  # A added, M modified, D deleted, T type changed
    old_mode: str
    new_mode: str
    old_sha: str
    new_sha: str
    path: str

    @property
    def deleted(self) -> bool:
        return self.status == "D"

    @property
    def existed(self) -> bool:
        return self.status != "A"

    @property
    def regular(self) -> bool:
        """Whether the result is a regular file. A deletion leaves nothing behind."""
        return self.deleted or self.new_mode in REGULAR_MODES


def _decode(raw: bytes) -> str:
    return raw.decode("utf-8", "surrogateescape")


def _encode(text: str) -> bytes:
    return text.encode("utf-8", "surrogateescape")


class Repo:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def run(self, *args: str, stdin: bytes | None = None, env: dict[str, str] | None = None,
            check: bool = True) -> subprocess.CompletedProcess[bytes]:
        full_env = dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C")
        # Never let repository or user configuration change how trees are read.
        full_env.update(GIT_CONFIG_NOSYSTEM="1", GIT_ATTR_NOSYSTEM="1")
        full_env.update(env or {})
        done = subprocess.run(["git", *args], cwd=self.path, input=stdin, env=full_env,
                              capture_output=True)
        if check and done.returncode != 0:
            raise GitError(f"git {' '.join(args[:3])}: {_decode(done.stderr).strip()}")
        return done

    def text(self, *args: str) -> str:
        return _decode(self.run(*args).stdout).strip()

    # -- objects -------------------------------------------------------------
    def commit(self, rev: str) -> str:
        return self.text("rev-parse", "--verify", f"{rev}^{{commit}}")

    def tree(self, rev: str) -> str:
        return self.text("rev-parse", "--verify", f"{rev}^{{tree}}")

    def is_ancestor(self, ancestor: str, descendant: str) -> bool:
        done = self.run("merge-base", "--is-ancestor", ancestor, descendant, check=False)
        if done.returncode not in (0, 1):
            raise GitError(_decode(done.stderr).strip())
        return done.returncode == 0

    def blob(self, sha: str) -> bytes:
        return self.run("cat-file", "blob", sha).stdout

    def entry_at(self, treeish: str, path: str) -> tuple[str, str] | None:
        """(mode, sha) of `path` in a tree, or None if absent."""
        out = self.run("ls-tree", "-z", treeish, "--", path).stdout
        for record in out.split(b"\0"):
            if not record:
                continue
            meta, _, name = record.partition(b"\t")
            mode, kind, sha = meta.split()
            if _decode(name) == path and kind == b"blob":
                return mode.decode(), sha.decode()
        return None

    def read(self, treeish: str, path: str) -> bytes | None:
        entry = self.entry_at(treeish, path)
        return self.blob(entry[1]) if entry else None

    def files(self, treeish: str) -> dict[str, tuple[str, str]]:
        """Every file in a tree: path -> (mode, sha)."""
        out = self.run("ls-tree", "-r", "-z", treeish).stdout
        result = {}
        for record in out.split(b"\0"):
            if record:
                meta, _, name = record.partition(b"\t")
                mode, _kind, sha = meta.split()
                result[_decode(name)] = (mode.decode(), sha.decode())
        return result

    # -- comparing -----------------------------------------------------------
    def diff(self, old: str, new: str) -> list[Entry]:
        """Tree entries that differ between two trees or commits."""
        out = self.run("diff-tree", "-r", "-z", "--raw", "--no-renames", "--no-abbrev",
                       "--no-commit-id", old, new).stdout
        fields = out.split(b"\0")
        entries = []
        for index in range(0, len(fields) - 1, 2):
            meta = fields[index].decode()
            old_mode, new_mode, old_sha, new_sha, status = meta.lstrip(":").split()
            entries.append(Entry(status[0], old_mode, new_mode, old_sha, new_sha,
                                 _decode(fields[index + 1])))
        return entries

    def changed_lines(self, old: str, new: str) -> dict[str, int]:
        """Added plus deleted lines per path. A binary file counts by its size."""
        out = self.run("diff-tree", "-r", "-z", "--numstat", "--no-renames", "--no-commit-id",
                       "--no-ext-diff", "--no-textconv", old, new).stdout
        counts: dict[str, int] = {}
        for record in out.split(b"\0"):
            if not record:
                continue
            added, deleted, name = record.split(b"\t", 2)
            path = _decode(name)
            if added == b"-":
                entry = self.entry_at(new, path) or self.entry_at(old, path)
                size = int(self.text("cat-file", "-s", entry[1])) if entry else 0
                counts[path] = max(1, -(-size // 80))
            else:
                counts[path] = int(added) + int(deleted)
        return counts

    def added_lines(self, old: str, new: str, path: str) -> list[str]:
        """Lines a change adds to one file. Empty for a binary file or a deletion."""
        out = self.run("diff", "-U0", "--no-renames", "--no-color", "--no-ext-diff",
                       "--no-textconv", old, new, "--", f":(literal){path}").stdout
        lines, in_hunk = [], False
        for raw in out.split(b"\n"):
            if raw.startswith(b"@@"):
                in_hunk = True
            elif in_hunk and raw.startswith(b"+"):
                lines.append(_decode(raw[1:]))
        return lines

    # -- building ------------------------------------------------------------
    def build_tree(self, base_tree: str, changes: list[tuple[str, str, str] | str]) -> str:
        """A new tree: `base_tree` with changes applied. A change is (mode, sha, path)
        to set a file, or a bare path to remove one."""
        with tempfile.TemporaryDirectory(prefix="factory-index-") as tmp:
            env = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
            self.run("read-tree", base_tree, env=env)
            if changes:
                lines = []
                for change in changes:
                    if isinstance(change, str):
                        lines.append(b"0 " + ZERO.encode() + b"\t" + _encode(change))
                    else:
                        mode, sha, path = change
                        lines.append(f"{mode} {sha}\t".encode() + _encode(path))
                self.run("update-index", "-z", "--index-info",
                         stdin=b"\0".join(lines) + b"\0", env=env)
            return _decode(self.run("write-tree", env=env).stdout).strip()

    def merge_tree(self, ours: str, theirs: str) -> str | None:
        """The tree of merging two commits, or None on conflict."""
        done = self.run("merge-tree", "--write-tree", "--no-messages", ours, theirs, check=False)
        if done.returncode == 0:
            return _decode(done.stdout).split()[0]
        if done.returncode == 1:
            return None
        raise GitError(_decode(done.stderr).strip())

    def _blobs(self, shas: set[str]) -> dict[str, bytes]:
        """Read many blobs with one process."""
        ordered = sorted(shas)
        out = self.run("cat-file", "--batch", stdin="\n".join(ordered).encode() + b"\n").stdout
        result, offset = {}, 0
        for sha in ordered:
            end = out.index(b"\n", offset)
            name, kind, size = out[offset:end].split()
            if name.decode() != sha or kind != b"blob":
                raise GitError(f"unexpected object for {sha}")
            start = end + 1
            result[sha] = out[start:start + int(size)]
            offset = start + int(size) + 1
        return result

    def export(self, tree: str, dest: Path) -> None:
        """Write a tree's files to `dest`, byte for byte.

        Deliberately not `git archive` or a checkout: those honour `.gitattributes`
        (`export-ignore`, `eol`, filters), which would let a committed attribute file
        change what the checks see."""
        dest.mkdir(parents=True, exist_ok=True)
        root = dest.resolve()
        files = {p: e for p, e in self.files(tree).items() if e[0] != "160000"}  # no submodules
        contents = self._blobs({sha for _mode, sha in files.values()})
        for path, (mode, sha) in files.items():
            target = dest / path
            if root not in target.parent.resolve().parents and target.parent.resolve() != root:
                raise GitError(f"refusing to export outside the destination: {path!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            content = contents[sha]
            if mode == SYMLINK_MODE:
                os.symlink(_decode(content), target)
            else:
                target.write_bytes(content)
                target.chmod(0o755 if mode == "100755" else 0o644)
