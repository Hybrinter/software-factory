"""Path patterns used by the repository contract and the plan.

One small dialect, anchored at the repository root:

- `*` matches within one path segment, `?` one character within a segment.
- `**` matches any number of whole segments, including none when it is not last.
- A pattern ending in `/` means everything under that directory.
- Everything else is literal. There are no character classes and no negation.

Patterns match file paths only (git tracks no directories), always with `/`
separators and no leading slash.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import lru_cache


class GlobError(ValueError):
    pass


def _segment(segment: str) -> str:
    out = []
    for char in segment:
        if char == "*":
            out.append("[^/]*")
        elif char == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(char))
    return "".join(out)


@lru_cache(maxsize=4096)
def compile_glob(pattern: str, ignore_case: bool = False) -> re.Pattern[str]:
    if not pattern or pattern.startswith("/"):
        raise GlobError(f"pattern must be a relative path: {pattern!r}")
    if pattern.endswith("/"):
        pattern += "**"
    segments = pattern.split("/")
    if any(s == "" or s in (".", "..") for s in segments):
        raise GlobError(f"pattern has an empty, '.' or '..' segment: {pattern!r}")
    parts: list[str] = []
    last = len(segments) - 1
    for index, segment in enumerate(segments):
        if segment == "**":
            parts.append(".+" if index == last else "(?:[^/]+/)*")
        elif "**" in segment:
            raise GlobError(f"'**' must be a whole segment: {pattern!r}")
        else:
            parts.append(_segment(segment) + ("" if index == last else "/"))
    return re.compile("".join(parts), re.IGNORECASE if ignore_case else 0)


def matches(path: str, pattern: str, ignore_case: bool = False) -> bool:
    return compile_glob(pattern, ignore_case).fullmatch(path) is not None


def matches_any(path: str, patterns: Iterable[str], ignore_case: bool = False) -> bool:
    return any(matches(path, pattern, ignore_case) for pattern in patterns)
