"""The report comparison, on generated reports: it accepts a report against itself and
within tolerance, and never accepts a changed word or a number outside tolerance."""

from __future__ import annotations

from hypothesis import assume, given
from hypothesis import strategies as st

from factory.rebuild import NUMBER, compare, split

WORDS = st.text(alphabet="abcdefghij klmno:=,()\n", min_size=1, max_size=12).filter(
    lambda s: not NUMBER.search(s))
VALUES = st.floats(min_value=1e-6, max_value=1e9, allow_nan=False, allow_infinity=False)


@st.composite
def reports(draw):
    """Words and numbers in turn, as a report prints them."""
    count = draw(st.integers(min_value=1, max_value=8))
    words = [draw(WORDS) for _ in range(count + 1)]
    # Each word starts with a space or letter, so no number runs into the next.
    words = [w if w[0] in " \n" else " " + w for w in words]
    values = [draw(VALUES) for _ in range(count)]
    return words, values


def render(words: list[str], values: list[float]) -> bytes:
    text = words[0]
    for value, word in zip(values, words[1:], strict=True):
        text += f"{value:.9e}" + word
    return text.encode()


@given(st.text(max_size=300))
def test_any_text_matches_itself(text):
    data = text.encode()
    found = compare({"r/a.md": data}, {"r/a.md": data}, 0.0)
    assert found.same


@given(st.text(alphabet="ab 1.-+e5\n", max_size=60))
def test_split_loses_nothing(text):
    words, numbers = split(text)
    assert len(words) == len(numbers) + 1
    rebuilt = words[0] + "".join(n + w for (n, _line), w in zip(numbers, words[1:], strict=True))
    assert rebuilt == text
    assert all(1 <= line <= text.count("\n") + 1 for _n, line in numbers)


@given(reports(), st.data())
def test_numbers_inside_the_tolerance_pass_and_one_outside_fails(report, data):
    words, values = report
    rtol = 1e-4
    near = [v * (1 + data.draw(st.floats(min_value=-rtol / 4, max_value=rtol / 4)))
            for v in values]
    found = compare({"a.md": render(words, values)}, {"a.md": render(words, near)}, rtol)
    assert found.same and found.numbers == len(values)

    index = data.draw(st.integers(min_value=0, max_value=len(values) - 1))
    factor = data.draw(st.sampled_from([1 + 4 * rtol, 1 - 4 * rtol, 2.0, 0.5]))
    far = list(values)
    far[index] = values[index] * factor
    found = compare({"a.md": render(words, values)}, {"a.md": render(words, far)}, rtol)
    assert not found.same and len(found.problems) == 1


@given(reports(), st.data())
def test_a_changed_word_is_never_accepted(report, data):
    words, values = report
    index = data.draw(st.integers(min_value=0, max_value=len(words) - 1))
    other = data.draw(WORDS)
    other = other if other[0] in " \n" else " " + other
    assume(other != words[index])
    changed = [*words[:index], other, *words[index + 1:]]
    found = compare({"a.md": render(words, values)}, {"a.md": render(changed, values)}, 0.5)
    assert not found.same
