"""Git plumbing for the gate.

The gate works on tree entries, never on patches or a checked-out work tree, so
renames, deletions, symlinks and oddly spelled paths are all just entries. Paths
are handled NUL-terminated and decoded with `surrogateescape`, so no path can be
misparsed.
"""

from __future__ import annotations

import atexit
import os
import re
import subprocess
import tempfile
import threading
import weakref
from collections import OrderedDict, deque
from dataclasses import dataclass
from itertools import count
from pathlib import Path

ZERO = "0" * 40
REGULAR_MODES = ("100644", "100755")
SYMLINK_MODE = "120000"
_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_SAFE_HEAD_REF = re.compile(r"^refs/heads/[A-Za-z0-9._/-]+$")
_BATCH_POOL_MAX = 16
_MAX_CACHED_BLOB_BYTES = 262_144

_POOL_LOCK = threading.Lock()
_BATCH_POOL: OrderedDict[int, _BatchReader] = OrderedDict()
_FORGOTTEN: deque[int] = deque()  # readers whose `Repo` is gone, still to be closed
_REPO_IDS = count(1)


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


def _cache_put(cache: OrderedDict, key, value, limit: int) -> None:
    if key in cache:
        cache.move_to_end(key)
    cache[key] = value
    while len(cache) > limit:
        cache.popitem(last=False)


class _BatchReader:
    """Persistent `git cat-file --batch` reader for immutable 40-hex object lookups."""

    def __init__(self, path: Path) -> None:
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C",
                   GIT_CONFIG_NOSYSTEM="1", GIT_ATTR_NOSYSTEM="1")
        self._lock = threading.Lock()
        self._closed = False
        self._proc = subprocess.Popen(
            ["git", "cat-file", "--batch"], cwd=path,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)

    def read_object(self, sha: str) -> tuple[str, bytes] | None:
        with self._lock:
            if self._closed or self._proc.poll() is not None:
                raise EOFError("batch reader closed")
            assert self._proc.stdin is not None and self._proc.stdout is not None
            self._proc.stdin.write(f"{sha}\n".encode())
            self._proc.stdin.flush()
            header = self._proc.stdout.readline()
            if not header:
                raise EOFError("batch reader EOF")
            parts = header.rstrip(b"\r\n").split()
            if len(parts) == 2 and parts[1] == b"missing":
                return None
            if len(parts) != 3:
                raise GitError(f"unexpected cat-file header: {header!r}")
            _name, kind, size_b = parts
            size = int(size_b)
            data = self._proc.stdout.read(size)
            nl = self._proc.stdout.read(1)
            if len(data) != size or nl != b"\n":
                raise EOFError("truncated cat-file body")
            return kind.decode(), data

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            for pipe in (self._proc.stdin, self._proc.stdout):
                if pipe is not None:
                    try:
                        pipe.close()
                    except OSError:
                        pass
            if self._proc.poll() is None:
                try:
                    self._proc.terminate()
                    self._proc.wait(timeout=2)
                except (OSError, subprocess.TimeoutExpired):
                    try:
                        self._proc.kill()
                        self._proc.wait(timeout=1)
                    except (OSError, subprocess.TimeoutExpired):
                        pass


def _close_reader(repo_id: int) -> None:
    with _POOL_LOCK:
        reader = _BATCH_POOL.pop(repo_id, None)
    if reader is not None:
        reader.close()


def _forget_reader(repo_id: int) -> None:
    """Close the reader of a `Repo` that was garbage collected. The collector can run this
    in the middle of any code, so also in a thread that already holds the lock, where
    waiting for it would never end. If the lock is taken, the next `_acquire_reader` does
    the work."""
    if not _POOL_LOCK.acquire(blocking=False):
        _FORGOTTEN.append(repo_id)
        return
    try:
        reader = _BATCH_POOL.pop(repo_id, None)
    finally:
        _POOL_LOCK.release()
    if reader is not None:
        reader.close()


def _close_all_readers() -> None:
    with _POOL_LOCK:
        readers = list(_BATCH_POOL.values())
        _BATCH_POOL.clear()
    for reader in readers:
        reader.close()


atexit.register(_close_all_readers)


def _acquire_reader(repo_id: int, path: Path) -> _BatchReader:
    evicted: list[_BatchReader] = []
    with _POOL_LOCK:
        reader = _BATCH_POOL.get(repo_id)
        if reader is not None:
            _BATCH_POOL.move_to_end(repo_id)
            return reader
        while _FORGOTTEN:
            old_reader = _BATCH_POOL.pop(_FORGOTTEN.popleft(), None)
            if old_reader is not None:
                evicted.append(old_reader)
        reader = _BatchReader(path)
        _BATCH_POOL[repo_id] = reader
        while len(_BATCH_POOL) > _BATCH_POOL_MAX:
            _old_id, old_reader = _BATCH_POOL.popitem(last=False)
            evicted.append(old_reader)
    for old_reader in evicted:
        old_reader.close()
    return reader


def _parse_tree_entries(raw: bytes) -> list[tuple[bytes, str, str]]:
    """Parse raw git tree object bytes into `(mode_bytes, name, sha_hex)` tuples."""
    entries: list[tuple[bytes, str, str]] = []
    offset, total = 0, len(raw)
    while offset < total:
        space = raw.index(b" ", offset)
        nul = raw.index(b"\0", space + 1)
        mode = raw[offset:space]
        name = _decode(raw[space + 1:nul])
        sha = raw[nul + 1:nul + 21].hex()
        offset = nul + 21
        entries.append((mode, name, sha))
    return entries


class Repo:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._repo_id = next(_REPO_IDS)
        self._lock = threading.RLock()
        self._tree_cache: OrderedDict[str, str] = OrderedDict()
        self._files_cache: OrderedDict[str, dict[str, tuple[str, str]]] = OrderedDict()
        self._blob_cache: OrderedDict[str, bytes] = OrderedDict()
        self._ancestor_cache: OrderedDict[tuple[str, str], bool] = OrderedDict()
        self._diff_cache: OrderedDict[tuple[str, str], tuple[Entry, ...]] = OrderedDict()
        self._exists_cache: OrderedDict[str, bool] = OrderedDict()
        weakref.finalize(self, _forget_reader, self._repo_id)

    def close(self) -> None:
        _close_reader(self._repo_id)

    def _git_dir(self) -> Path | None:
        dot = self.path / ".git"
        if dot.is_dir():
            return dot
        if (self.path / "HEAD").is_file():
            return self.path
        return None

    def _resolve_loose_ref(self, rev: str) -> str | None:
        if _HEX40.match(rev):
            return rev
        if not _SAFE_HEAD_REF.match(rev) or ".." in rev:
            return None
        git_dir = self._git_dir()
        if git_dir is None:
            return None
        ref_file = git_dir / rev
        try:
            if ref_file.is_file():
                val = ref_file.read_text(encoding="ascii", errors="ignore").strip()
                if _HEX40.match(val):
                    return val
        except OSError:
            return None
        return None

    def _read_object(self, sha: str) -> tuple[str, bytes] | None:
        for attempt in range(2):
            reader = _acquire_reader(self._repo_id, self.path)
            try:
                return reader.read_object(sha)
            except (EOFError, BrokenPipeError, OSError):
                _close_reader(self._repo_id)
                if attempt == 1:
                    raise
        return None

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
    def has_commit(self, sha: str) -> bool:
        """Whether `sha` exists as a commit object in this repository."""
        if not self.path.exists():
            return False
        if not _HEX40.match(sha):
            return self.run("cat-file", "-e", f"{sha}^{{commit}}", check=False).returncode == 0
        with self._lock:
            if sha in self._exists_cache:
                self._exists_cache.move_to_end(sha)
                return True
        try:
            obj = self._read_object(sha)
        except (GitError, OSError):
            return False
        if obj is not None and obj[0] == "commit":
            with self._lock:
                _cache_put(self._exists_cache, sha, True, 4096)
            return True
        return self.run("cat-file", "-e", f"{sha}^{{commit}}", check=False).returncode == 0

    def commit(self, rev: str) -> str:
        sha = self._resolve_loose_ref(rev)
        if sha is not None:
            with self._lock:
                if sha in self._exists_cache:
                    self._exists_cache.move_to_end(sha)
                    return sha
            try:
                obj = self._read_object(sha)
            except (GitError, OSError):
                obj = None
            if obj is not None and obj[0] == "commit":
                with self._lock:
                    _cache_put(self._exists_cache, sha, True, 4096)
                return sha
        out = self.text("rev-parse", "--verify", f"{rev}^{{commit}}")
        with self._lock:
            _cache_put(self._exists_cache, out, True, 4096)
        return out

    def tree(self, rev: str) -> str:
        sha = self._resolve_loose_ref(rev)
        if sha is not None:
            with self._lock:
                cached = self._tree_cache.get(sha)
                if cached is not None:
                    self._tree_cache.move_to_end(sha)
                    return cached
            try:
                obj = self._read_object(sha)
            except (GitError, OSError):
                obj = None
            if obj is not None:
                kind, data = obj
                if kind == "tree":
                    with self._lock:
                        _cache_put(self._tree_cache, sha, sha, 4096)
                    return sha
                if kind == "commit":
                    first = data.split(b"\n", 1)[0]
                    if first.startswith(b"tree ") and len(first) == 45:
                        tree_sha = first[5:].decode("ascii")
                        with self._lock:
                            _cache_put(self._exists_cache, sha, True, 4096)
                            _cache_put(self._tree_cache, sha, tree_sha, 4096)
                        return tree_sha
        out = self.text("rev-parse", "--verify", f"{rev}^{{tree}}")
        if sha is not None:
            with self._lock:
                _cache_put(self._tree_cache, sha, out, 4096)
        return out

    def is_ancestor(self, ancestor: str, descendant: str) -> bool:
        a = self._resolve_loose_ref(ancestor)
        d = self._resolve_loose_ref(descendant)
        if a is not None and d is not None:
            if a == d and self.has_commit(a):
                return True
            with self._lock:
                cached = self._ancestor_cache.get((a, d))
                if cached is not None:
                    self._ancestor_cache.move_to_end((a, d))
                    return cached
            done = self.run("merge-base", "--is-ancestor", a, d, check=False)
            if done.returncode not in (0, 1):
                raise GitError(_decode(done.stderr).strip())
            ans = done.returncode == 0
            with self._lock:
                _cache_put(self._ancestor_cache, (a, d), ans, 4096)
            return ans
        done = self.run("merge-base", "--is-ancestor", ancestor, descendant, check=False)
        if done.returncode not in (0, 1):
            raise GitError(_decode(done.stderr).strip())
        return done.returncode == 0

    def blob(self, sha: str) -> bytes:
        if not _HEX40.match(sha):
            return self.run("cat-file", "blob", sha).stdout
        with self._lock:
            cached = self._blob_cache.get(sha)
            if cached is not None:
                self._blob_cache.move_to_end(sha)
                return cached
        obj = self._read_object(sha)
        if obj is None or obj[0] != "blob":
            raise GitError(f"git cat-file blob: missing or not a blob: {sha}")
        data = obj[1]
        if len(data) <= _MAX_CACHED_BLOB_BYTES:
            with self._lock:
                _cache_put(self._blob_cache, sha, data, 2048)
        return data

    def entry_at(self, treeish: str, path: str) -> tuple[str, str] | None:
        """(mode, sha) of `path` in a tree, or None if absent."""
        files = self.files(treeish)
        entry = files.get(path)
        if entry is None or entry[0] == "160000":
            return None
        return entry

    def read(self, treeish: str, path: str) -> bytes | None:
        entry = self.entry_at(treeish, path)
        return self.blob(entry[1]) if entry else None

    def _collect_tree(self, tree_sha: str, prefix: str,
                      out: dict[str, tuple[str, str]]) -> None:
        obj = self._read_object(tree_sha)
        if obj is None or obj[0] != "tree":
            raise GitError(f"unexpected object for tree {tree_sha}")
        for mode, name, sha in _parse_tree_entries(obj[1]):
            if mode in (b"40000", b"040000"):
                self._collect_tree(sha, f"{prefix}{name}/", out)
            else:
                out[f"{prefix}{name}"] = (mode.decode("ascii"), sha)

    def files(self, treeish: str) -> dict[str, tuple[str, str]]:
        """Every file in a tree: path -> (mode, sha)."""
        tree_sha = self.tree(treeish)
        with self._lock:
            cached = self._files_cache.get(tree_sha)
            if cached is not None:
                self._files_cache.move_to_end(tree_sha)
                return dict(cached)
        result: dict[str, tuple[str, str]] = {}
        self._collect_tree(tree_sha, "", result)
        with self._lock:
            _cache_put(self._files_cache, tree_sha, result, 1024)
        return dict(result)

    # -- comparing -----------------------------------------------------------
    def diff(self, old: str, new: str) -> list[Entry]:
        """Tree entries that differ between two trees or commits."""
        o = self._resolve_loose_ref(old)
        n = self._resolve_loose_ref(new)
        if o is not None and n is not None:
            if o == n:
                with self._lock:
                    if o in self._exists_cache or o in self._tree_cache:
                        return []
            with self._lock:
                cached = self._diff_cache.get((o, n))
                if cached is not None:
                    self._diff_cache.move_to_end((o, n))
                    return list(cached)
            old_arg, new_arg = o, n
        else:
            old_arg, new_arg = old, new
        out = self.run("diff-tree", "-r", "-z", "--raw", "--no-renames", "--no-abbrev",
                       "--no-commit-id", old_arg, new_arg).stdout
        fields = out.split(b"\0")
        entries = []
        for index in range(0, len(fields) - 1, 2):
            meta = fields[index].decode()
            old_mode, new_mode, old_sha, new_sha, status = meta.lstrip(":").split()
            entries.append(Entry(status[0], old_mode, new_mode, old_sha, new_sha,
                                 _decode(fields[index + 1])))
        if o is not None and n is not None:
            with self._lock:
                _cache_put(self._diff_cache, (o, n), tuple(entries), 1024)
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
                size = len(self.blob(entry[1])) if entry else 0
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
        if not changes:
            return self.tree(base_tree)
        with tempfile.TemporaryDirectory(prefix="factory-index-") as tmp:
            env = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
            self.run("read-tree", base_tree, env=env)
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
        """Read many blobs using the cache and persistent batch reader."""
        return {sha: self.blob(sha) for sha in sorted(shas)}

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
