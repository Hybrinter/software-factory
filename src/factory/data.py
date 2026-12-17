"""Large inputs kept outside git (design section 2.4.1, `environment.data`).

A contract names a directory and the hash of what it holds. The host's copy lives under
the target's data directory. The gate mounts it read-only at the same path inside the
check container, and only after its content hash matches: a check that ran on other
data would prove nothing about the data the owner approved.

The hash covers every file's path and bytes. Hashing is repeated only when the listing
(names, sizes, modification times) has changed; `factory doctor` always hashes in full.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path


class DataError(ValueError):
    pass


def _files(root: Path) -> list[Path]:
    if root.is_symlink() or not root.is_dir():
        raise DataError(f"`{root}` is not a directory")
    found = []
    for folder, names, files in os.walk(root, followlinks=False):
        for name in (*names, *files):
            if (Path(folder) / name).is_symlink():
                raise DataError(f"`{Path(folder) / name}` is a symbolic link; data must be "
                                "plain files")
        found += [Path(folder) / name for name in files]
    return sorted(found, key=lambda p: p.relative_to(root).as_posix())


def listing(root: Path) -> str:
    """A fingerprint of names, sizes and times: cheap, and changes when a file does."""
    digest = hashlib.sha256()
    for path in _files(root):
        stat = path.stat()
        digest.update(f"{path.relative_to(root).as_posix()}\0{stat.st_size}\0"
                      f"{stat.st_mtime_ns}\n".encode())
    return digest.hexdigest()


def tree_digest(root: Path) -> str:
    """The content hash a contract states for a data directory."""
    digest = hashlib.sha256()
    for path in _files(root):
        inner = hashlib.sha256()
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                inner.update(block)
        digest.update(f"{path.relative_to(root).as_posix()}\0{inner.hexdigest()}\n".encode())
    return digest.hexdigest()


def problem(root: Path, expected: str, cache: Path | None = None) -> str | None:
    """Why the directory may not be used, or None if it holds what the contract states.
    With `cache`, an unchanged listing is not hashed again."""
    try:
        seen = listing(root)
        known = {}
        if cache is not None and cache.is_file():
            try:
                known = json.loads(cache.read_text())
            except (OSError, json.JSONDecodeError):
                known = {}
        entry = known.get(str(root))
        if entry and entry.get("listing") == seen:
            actual = entry["sha256"]
        else:
            actual = tree_digest(root)
            if cache is not None:
                known[str(root)] = {"listing": seen, "sha256": actual}
                cache.parent.mkdir(parents=True, exist_ok=True)
                beside = cache.with_name(cache.name + f".{os.getpid()}.new")
                beside.write_text(json.dumps(known, indent=1) + "\n")
                os.replace(beside, cache)
    except DataError as err:
        return str(err)
    except OSError as err:
        return f"`{root}` could not be read: {err}"
    if actual != expected:
        return (f"`{root}` does not hold what the contract states: its hash is {actual[:16]}..., "
                f"the contract says {expected[:16]}...")
    return None
