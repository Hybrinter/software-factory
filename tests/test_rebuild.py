"""Comparing a report's committed files with what its build writes."""

from __future__ import annotations

from factory.rebuild import NUMBER, as_text, close, compare, split

REPORT = b"# Drift\n\nSlope 0.00312 per day (95% interval 0.00201 to 0.00420), n = 240.\n"


def numbers(text: str) -> list[str]:
    return NUMBER.findall(text)


def test_the_same_files_are_the_same():
    found = compare({"reports/a.md": REPORT}, {"reports/a.md": REPORT}, 1e-9)
    assert found.same and found.files == 1 and found.numbers == 5 and found.largest == 0.0
    assert "1 text file(s) and 5 number(s)" in found.summary(1e-9, 0.0)


def test_a_number_inside_the_tolerance_passes_and_one_outside_is_named():
    rebuilt = REPORT.replace(b"0.00312", b"0.003120000001")
    found = compare({"r/a.md": REPORT}, {"r/a.md": rebuilt}, 1e-6)
    assert found.same and 0 < found.largest < 1e-6
    typed = REPORT.replace(b"0.00312", b"0.00412")  # what someone hoped the slope was
    found = compare({"r/a.md": typed}, {"r/a.md": REPORT}, 1e-6)
    assert not found.same
    assert found.problems == ["`r/a.md`, line 3: committed 0.00412, the build gives 0.00312 "
                              "(relative difference 0.243)"]


def test_every_differing_number_is_listed_up_to_a_limit():
    old = "\n".join(f"x{i} = {i}.5" for i in range(60)).encode()
    new = "\n".join(f"x{i} = {i}.75" for i in range(60)).encode()
    found = compare({"a.txt": old}, {"a.txt": new}, 1e-9)
    assert len(found.problems) == 41 and found.problems[-1].startswith("More differences")
    assert found.problems[0].startswith("`a.txt`, line 1: committed 0.5, the build gives 0.75")


def test_an_absolute_tolerance_covers_numbers_near_zero():
    old, new = b"residual 1e-17\n", b"residual 3e-17\n"
    assert not compare({"a.md": old}, {"a.md": new}, 1e-9).same
    assert compare({"a.md": old}, {"a.md": new}, 1e-9, atol=1e-12).same


def test_words_must_be_the_same_and_the_line_is_given():
    old = b"# T\n\nThe drift is significant.\n\nSlope 2.5\n"
    new = b"# T\n\nThe drift is not significant.\n\nSlope 2.5\n"
    found = compare({"a.md": old}, {"a.md": new}, 0.5)
    assert found.problems == [
        "`a.md`, line 3: the text the build wrote is not the committed text. Committed: "
        "\"The drift is significant.\". The build wrote: \"The drift is not significant.\"."]
    # A number that appears or disappears changes the words around it.
    found = compare({"a.md": b"n = 10\n"}, {"a.md": b"n = 10 of 12\n"}, 0.5)
    assert not found.same and "line 1" in found.problems[0]
    # A sentence added by hand after the last thing the build writes.
    found = compare({"a.md": b"n = 10\n\nSo it works.\n"}, {"a.md": b"n = 10\n"}, 0.5)
    assert found.problems == [
        "`a.md`, line 3: the text the build wrote is not the committed text. Committed: "
        "\"So it works.\". The build wrote: nothing: the file has ended."]
    found = compare({"a.md": b"x 1 # y\n"}, {"a.md": b"x 1 2 y\n"}, 0.5)
    assert not found.same and "line 1" in found.problems[0]


def test_line_endings_do_not_count():
    assert compare({"a.md": b"a 1\r\nb 2\r\n"}, {"a.md": b"a 1\nb 2\n"}, 1e-9).same


def test_a_file_that_is_missing_or_extra_is_a_difference():
    found = compare({"r/a.md": REPORT, "r/old.md": b"x\n"}, {"r/a.md": REPORT, "r/new.md": b"y\n"},
                    1e-9)
    assert found.problems == ["The build wrote `r/new.md`, which is not committed.",
                              "`r/old.md` is committed but the build did not write it."]


def test_nothing_committed_confirms_nothing():
    found = compare({}, {}, 1e-9)
    assert found.problems == ["No report output is committed, so there is nothing to confirm."]


def test_a_file_that_is_not_text_is_produced_again_and_not_compared():
    png, other = b"\x89PNG\0\0one", b"\x89PNG\0\0two"
    found = compare({"r/a.md": REPORT, "r/fig.png": png}, {"r/a.md": REPORT, "r/fig.png": other},
                    1e-9)
    assert found.same and found.opaque == ["r/fig.png"]
    assert "1 file(s) that are not text" in found.summary(1e-9, 0.0)
    found = compare({"r/fig.png": png}, {"r/fig.png": b"now text\n"}, 1e-9)
    assert found.problems == ["`r/fig.png`: text in one copy and not in the other."]


def test_what_counts_as_a_number():
    assert numbers("slope -0.5e-3, n=12, 3. Then") == ["-0.5e-3", "12", "3"]
    assert numbers("[1. 2.5 .5]") == ["1", "2.5", ".5"]
    assert numbers("x-1 and 5-3") == ["1", "5", "3"]  # a hyphen or a minus between terms
    assert numbers("on 2026-12-17") == ["2026", "12", "17"]
    assert numbers("(-2) [+3] f(4)-1") == ["-2", "+3", "4", "1"]
    assert numbers("v1.2.3") == ["1.2", ".3"]
    assert numbers("nan inf none") == []


def test_split_keeps_every_character():
    text = "a 1 b\n-2.5e3 c\n"
    words, found = split(text)
    assert words == ["a ", " b\n", " c\n"] and found == [("1", 1), ("-2.5e3", 2)]
    rebuilt = words[0] + "".join(n + w for (n, _line), w in zip(found, words[1:], strict=True))
    assert rebuilt == text


def test_close_gives_the_relative_difference():
    assert close("1.0", "1.00", 0.0, 0.0) == (True, 0.0)
    same, relative = close("100", "101", 0.02, 0.0)
    assert same and abs(relative - 1 / 101) < 1e-12
    assert close("100", "103", 0.02, 0.0)[0] is False
    assert close("0", "0.0", 0.0, 0.0) == (True, 0.0)
    assert close("1e400", "1e400", 0.0, 0.0)[0] is True  # the same text, whatever it parses to
    assert close("1e400", "2e400", 0.5, 0.0)[0] is True  # both overflow to infinity


def test_a_tolerance_includes_its_own_value():
    assert close("1.0", "1.5", 0.0, 0.5)[0] is True  # exactly the absolute tolerance
    assert close("1", "2", 0.5, 0.0)[0] is True  # exactly the relative tolerance
    assert close("1", "2", 0.49, 0.49)[0] is False
    assert close("1e400", "1.0", 0.9, 0.9)[0] is False  # an overflow matches no number


def test_a_file_with_a_nul_byte_is_not_text():
    assert as_text(b"every byte is valid utf-8 \0 but one is a nul") is None
    assert as_text(b"plain\r\ntext\n") == "plain\ntext\n"
    assert as_text(b"\xff\xfe") is None


def test_text_the_build_adds_after_the_committed_end():
    found = compare({"a.md": b"n = 10"}, {"a.md": b"n = 10\nmore"}, 0.5)
    assert found.problems == [
        "`a.md`, line 2: the text the build wrote is not the committed text. Committed: "
        "nothing: the file has ended. The build wrote: \"more\"."]
