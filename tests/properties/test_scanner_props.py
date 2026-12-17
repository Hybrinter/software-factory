"""The scan that runs before anything is pushed or posted. A credential must be found
wherever it sits and however it is wrapped."""

from __future__ import annotations

import base64

from hypothesis import given
from hypothesis import strategies as st

from factory.credentials import MIN_SECRET_LENGTH, Scanner

SECRET = st.text(alphabet=st.characters(min_codepoint=33, max_codepoint=126),
                 min_size=MIN_SECRET_LENGTH, max_size=80)
AROUND = st.binary(max_size=40)


@given(SECRET, AROUND, AROUND)
def test_a_credential_is_found_anywhere_in_the_bytes(secret, before, after):
    scanner = Scanner({"KEY": secret})
    assert scanner.scan(before + secret.encode() + after, "output")


@given(st.text(alphabet="abcXYZ019_-", min_size=MIN_SECRET_LENGTH, max_size=MIN_SECRET_LENGTH),
       AROUND, AROUND)
def test_the_shortest_credential_is_still_found(secret, before, after):
    scanner = Scanner({"KEY": secret})
    assert scanner.scan(before + secret.encode() + after, "output")
    assert scanner.scan(base64.b64encode(before + secret.encode() + after), "output")
    # One character fewer is too short to be a credential and would match by accident.
    assert not Scanner({"KEY": secret[1:]}).needles


@given(SECRET, AROUND, AROUND, st.booleans())
def test_it_is_found_inside_base64_of_anything_longer(secret, before, after, urlsafe):
    encode = base64.urlsafe_b64encode if urlsafe else base64.b64encode
    wrapped = encode(before + secret.encode() + after)
    found = Scanner({"KEY": secret}).scan(b"data: " + wrapped + b"\n", "output")
    assert found and found[0].secret == "KEY"


@given(SECRET, AROUND, AROUND, st.booleans())
def test_it_is_found_in_hex_and_written_backwards(secret, before, after, upper):
    scanner = Scanner({"KEY": secret})
    as_hex = (before + secret.encode() + after).hex()
    assert scanner.scan(as_hex.upper() if upper else as_hex, "output")
    assert scanner.scan(before + secret.encode()[::-1] + after, "output")


@given(SECRET, st.text(alphabet="abcdefgh \n", max_size=200))
def test_a_report_never_holds_the_credential_it_names(secret, text):
    for leak in Scanner({"KEY": secret}).scan(text + secret, "a file"):
        assert secret not in str(leak) and secret not in repr(leak)


@given(st.text(alphabet="abcdefgh \n", max_size=300))
def test_text_without_the_credential_is_clean(text):
    assert not Scanner({"KEY": "Zq9-" * 8}).scan(text, "a file")


def test_a_commit_that_also_deletes_files_is_searched_without_reading_what_is_gone(fx):
    """Not a property: the scan of a real commit, which has no content for a deletion."""
    secret = "sk-ant-oat01-" + "Zq9" * 20
    head = fx.commit("work", fx.feature, {"src/calc/util.sh": None,
                                          "src/calc/notes.txt": f"token {secret}\n"})
    leaks = Scanner({"KEY": secret}).scan_commit(fx.repo, fx.feature, head)
    assert [(leak.secret, leak.where) for leak in leaks] == [("KEY", "`src/calc/notes.txt`")]
    gone = fx.commit("work2", fx.feature, {"src/calc/util.sh": None})
    assert not Scanner({"KEY": secret}).scan_commit(fx.repo, fx.feature, gone)
