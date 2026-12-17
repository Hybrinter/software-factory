"""Path patterns decide what a builder may touch and what is protected, so the matcher
is compared here with a second one written a different way."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from factory.globs import GlobError, compile_glob, matches, matches_any

# Letters in both cases, and characters that mean something to a regular expression.
NAME = st.text(alphabet="abA.+[(", min_size=1, max_size=4).filter(lambda s: s not in (".", ".."))
PATH = st.lists(NAME, min_size=1, max_size=5).map("/".join)
PIECE = st.one_of(
    st.just("**"),
    st.text(alphabet="abA.+[(*?", min_size=1, max_size=4).filter(
        lambda s: "**" not in s and s not in (".", "..")))
PATTERN = st.lists(PIECE, min_size=1, max_size=5).map("/".join)


def name_fits(name: str, piece: str) -> bool:
    """One path segment against one pattern segment, a character at a time."""
    if not piece:
        return not name
    if piece[0] == "*":
        return any(name_fits(name[cut:], piece[1:]) for cut in range(len(name) + 1))
    if not name:
        return False
    return (piece[0] == "?" or piece[0] == name[0]) and name_fits(name[1:], piece[1:])


def fits(names: list[str], pieces: list[str]) -> bool:
    """The dialect as its documentation states it, segment by segment."""
    if not pieces:
        return not names
    first, rest = pieces[0], pieces[1:]
    if first == "**":
        if not rest:
            return bool(names)  # last: everything below, and there must be something
        return any(fits(names[skip:], rest) for skip in range(len(names) + 1))
    return bool(names) and name_fits(names[0], first) and fits(names[1:], rest)


@given(PATH, PATTERN)
def test_the_matcher_agrees_with_the_dialect_as_documented(path, pattern):
    wanted = fits(path.split("/"), pattern.split("/"))  # which tells `a` from `A`
    assert matches(path, pattern) == wanted
    assert (compile_glob(pattern).fullmatch(path) is not None) == wanted
    assert matches_any(path, [pattern]) == wanted


@given(PATH, PATH)
def test_a_pattern_without_wildcards_matches_only_itself(path, other):
    assert matches(path, path)
    assert matches(other, path) == (other == path)


@given(PATH, PATH)
def test_a_directory_pattern_matches_exactly_what_is_under_it(directory, path):
    assert matches(f"{directory}/{path}", f"{directory}/")
    assert matches(path, f"{directory}/") == path.startswith(f"{directory}/")
    assert not matches(directory, f"{directory}/")  # the directory itself is not a file


@given(PATH, PATTERN)
def test_ignoring_case_matches_every_spelling(path, pattern):
    assert matches(path.upper(), pattern, ignore_case=True) == \
        matches(path, pattern, ignore_case=True) == matches(path.lower(), pattern.lower())
    assert matches_any(path.swapcase(), [pattern], ignore_case=True) == \
        matches(path, pattern, ignore_case=True)


@given(PATH, st.data())
def test_case_matters_unless_the_caller_asks_otherwise(path, data):
    """Protected paths are matched without regard to case; a component's own paths are
    not. Each way of asking must default to the strict one."""
    other = "".join(data.draw(st.sampled_from([c.lower(), c.upper()])) for c in path)
    same = other == path
    assert matches(other, path) == same
    assert matches_any(other, [path]) == same
    assert (compile_glob(path).fullmatch(other) is not None) == same
    assert matches(other, path, ignore_case=True)
    assert matches_any(other, [path], ignore_case=True)


@given(PATH, st.lists(PATTERN, max_size=4))
def test_matching_any_is_matching_one(path, patterns):
    assert matches_any(path, patterns) == any(matches(path, p) for p in patterns)


@given(PATTERN, st.sampled_from(["/{}", "{}//x", "../{}", "{}/..", "{}/./x", "x**/{}", ""]))
def test_a_pattern_that_could_reach_outside_the_repository_is_refused(pattern, shape):
    with pytest.raises(GlobError):
        compile_glob(shape.format(pattern))
