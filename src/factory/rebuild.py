"""Whether a report's committed files come out again from its build (design 2.5.2).

An analysis delivers a report, and every number the report quotes has to come from the
code that was run, not from text someone typed. The gate cannot read a report for
sense, but it can do this: delete the committed output, run the repository's declared
build command in a clean container, and compare what comes out with what was committed.
The words must be the same and each number must be within the tolerance the contract
states. A number typed into the committed output by hand does not come out of the
build, so it is found.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

# A number as a report prints it: digits with an optional fraction and exponent. A sign
# belongs to it only where it cannot be a hyphen or a minus between two terms, and a
# full stop only where a digit follows, so the one that ends a sentence is left alone.
NUMBER = re.compile(r"(?:(?<![\w.)\]])[-+])?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?")
MAX_TEXT_BYTES = 5_000_000  # a larger file is not compared as text
MAX_PROBLEMS = 40


@dataclass
class Comparison:
    files: int = 0  # text files compared
    numbers: int = 0  # numbers compared in them
    largest: float = 0.0  # the largest relative difference between two numbers that matched
    opaque: list[str] = field(default_factory=list)  # not text: produced again, not compared
    problems: list[str] = field(default_factory=list)

    @property
    def same(self) -> bool:
        return not self.problems

    def note(self, problem: str) -> None:
        if len(self.problems) < MAX_PROBLEMS:
            self.problems.append(problem)
        elif len(self.problems) == MAX_PROBLEMS:
            self.problems.append("More differences were found and are not listed.")

    def summary(self, rtol: float, atol: float) -> str:
        text = (f"{self.files} text file(s) and {self.numbers} number(s) compared with the "
                f"committed copy; tolerance {rtol:g} relative"
                + (f" or {atol:g} absolute" if atol else "")
                + f"; largest relative difference {self.largest:.3g}.")
        if self.opaque:
            text += (f" {len(self.opaque)} file(s) that are not text were produced again and "
                     "their content was not compared.")
        return text


def as_text(data: bytes) -> str | None:
    """The file as text, or None if it is not text or too large to compare as text."""
    if len(data) > MAX_TEXT_BYTES or b"\0" in data:
        return None
    try:
        return data.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        return None


def split(text: str) -> tuple[list[str], list[tuple[str, int]]]:
    """The words of a text and its numbers. `words[i]` is what stands before number `i`;
    the last entry is what follows the last number. Each number comes with its line."""
    words, numbers, at, line = [], [], 0, 1
    for match in NUMBER.finditer(text):
        words.append(text[at:match.start()])
        line += text.count("\n", at, match.start())
        numbers.append((match.group(), line))
        at = match.end()
    words.append(text[at:])
    return words, numbers


def close(a: str, b: str, rtol: float, atol: float) -> tuple[bool, float]:
    """Whether two printed numbers agree, and their relative difference."""
    if a == b:
        return True, 0.0
    x, y = float(a), float(b)
    if not (math.isfinite(x) and math.isfinite(y)):
        return x == y, 0.0
    if x == y:
        return True, 0.0
    difference = abs(x - y)
    relative = difference / max(abs(x), abs(y))
    return difference <= atol or relative <= rtol, relative


def _first_difference(committed: str, rebuilt: str) -> tuple[int, str | None, str | None]:
    """The first line on which the two texts' words differ, and that line in each. A
    line is None where that text has already ended."""
    # A NUL stands for each number; `as_text` has refused any file that holds one.
    old = NUMBER.sub("\0", committed).split("\n")
    new = NUMBER.sub("\0", rebuilt).split("\n")
    index = next((i for i, (a, b) in enumerate(zip(old, new, strict=False)) if a != b),
                 min(len(old), len(new)))
    was, now = committed.split("\n"), rebuilt.split("\n")
    return (index + 1, was[index] if index < len(was) else None,
            now[index] if index < len(now) else None)


def _shown(line: str | None) -> str:
    return "nothing: the file has ended" if line is None else f"\"{line.strip()[:160]}\""


def compare_text(path: str, committed: str, rebuilt: str, rtol: float, atol: float,
                 found: Comparison) -> None:
    old_words, old_numbers = split(committed)
    new_words, new_numbers = split(rebuilt)
    if old_words != new_words:
        line, was, now = _first_difference(committed, rebuilt)
        found.note(f"`{path}`, line {line}: the text the build wrote is not the committed "
                   f"text. Committed: {_shown(was)}. The build wrote: {_shown(now)}.")
        return
    found.files += 1
    # The words between the numbers are equal, so there are as many numbers in each.
    for (old, line), (new, _line) in zip(old_numbers, new_numbers, strict=True):
        same, relative = close(old, new, rtol, atol)
        found.numbers += 1
        if same:
            found.largest = max(found.largest, relative)
        else:
            found.note(f"`{path}`, line {line}: committed {old}, the build gives {new} "
                       f"(relative difference {relative:.3g})")


def compare(committed: dict[str, bytes], rebuilt: dict[str, bytes], rtol: float,
            atol: float = 0.0) -> Comparison:
    """Compare a report's committed files with the files its build just wrote. Both map
    a path to the file's bytes."""
    found = Comparison()
    if not committed:
        found.note("No report output is committed, so there is nothing to confirm.")
    for path in sorted(set(committed) | set(rebuilt)):
        if path not in rebuilt:
            found.note(f"`{path}` is committed but the build did not write it.")
            continue
        if path not in committed:
            found.note(f"The build wrote `{path}`, which is not committed.")
            continue
        old, new = as_text(committed[path]), as_text(rebuilt[path])
        if old is None or new is None:
            if (old is None) != (new is None):
                found.note(f"`{path}`: text in one copy and not in the other.")
            else:
                found.opaque.append(path)
            continue
        compare_text(path, old, new, rtol, atol, found)
    return found
