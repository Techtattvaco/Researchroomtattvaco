"""The Copilot's grounding check: sentence splitting, citation parsing, and the keep/remove rule."""

import random

import pytest

from services.copilot_grounding import (
    CITED,
    NOT_FOUND,
    REMOVED,
    SentenceStream,
    check,
    citation_keys,
    ground,
    split_units,
)

ALLOWED = {"E1", "E2", "E14", "C7"}


def statuses(text, allowed=ALLOWED):
    return [(s.text, s.citations, s.status) for s in ground(text, allowed)]


def test_each_cited_line_is_kept_with_its_citations():
    out = statuses("Ships left Calicut in late August [E14].\nPepper prices rose after 1850 [E1][C7].")
    assert out == [("Ships left Calicut in late August.", ("E14",), CITED),
                   ("Pepper prices rose after 1850.", ("E1", "C7"), CITED)]


def test_sentence_without_citation_is_removed():
    out = statuses("The monsoon shaped trade [E1]. Everyone knew this already.")
    assert [s for _, _, s in out] == [CITED, REMOVED]


def test_invented_ids_do_not_count():
    s = check("Boats were built in Konkan [E99].", ALLOWED)
    assert s.status == REMOVED and s.citations == () and s.invented == ("E99",)
    s = check("Boats were built in Konkan [E99][E2].", ALLOWED)
    assert s.status == CITED and s.citations == ("E2",) and s.invented == ("E99",)


def test_not_found_needs_no_citation():
    out = statuses("Not found in this session's evidence: the date of the first steamship.")
    assert out[0][2] == NOT_FOUND


def test_citation_after_the_full_stop_belongs_to_that_sentence():
    out = statuses("Ships left in August. [E14] Prices rose. [E1]")
    assert out == [("Ships left in August.", ("E14",), CITED), ("Prices rose.", ("E1",), CITED)]


def test_citation_on_the_next_line_moves_back():
    assert statuses("Ships left in August.\n[E14]") == [("Ships left in August.", ("E14",), CITED)]


@pytest.mark.parametrize("text", [
    "Trade peaked c. 1850 [E1].",
    "J. Smith described the harbour [E1].",
    "The ledger is on pp. 12-14 of the register [E1].",
    "Dr. Rao's notes cover the port [E1].",
])
def test_abbreviations_and_initials_do_not_split(text):
    assert [s for _, _, s in statuses(text)] == [CITED]


def test_grouped_and_comma_separated_markers():
    assert citation_keys("x [E1, E2] y [C7; 14] z [E1]") == ["E1", "E2", "C7", "C14"]


def test_list_markers_and_bold_are_tolerated():
    out = statuses("- **Ships** left in August [E14].\n2. Prices rose [E1].")
    assert out == [("Ships left in August.", ("E14",), CITED), ("Prices rose.", ("E1",), CITED)]


def test_stray_marker_with_no_sentence_is_ignored():
    assert statuses("[E1]") == []


def test_split_keeps_markers_with_sentences():
    assert split_units("A happened [E1]. B happened. [E2]\nC [C7]") == ["A happened [E1].", "B happened. [E2]", "C [C7]"]


TEXT = ("Ships left Calicut in late August [E14]. Prices rose c. 1850. [E1]\n"
        "Everyone agreed on this.\n"
        "Not found in this session's evidence: the return voyage.\n"
        "Disputed accounts exist [E2][C7].")


def test_stream_gives_the_same_sentences_as_the_whole_text_however_it_is_chunked():
    expected = split_units(TEXT)
    rng = random.Random(7)
    for _ in range(200):
        stream, got, i = SentenceStream(), [], 0
        while i < len(TEXT):
            n = rng.randint(1, 6)
            got += stream.feed(TEXT[i:i + n])
            i += n
        got += stream.flush()
        assert got == expected


def test_stream_holds_a_sentence_until_its_citation_could_no_longer_arrive():
    stream = SentenceStream()
    assert stream.feed("Ships left in August. ") == []
    assert stream.feed("[E1") == []          # half a marker: wait
    assert stream.feed("4] Then") == ["Ships left in August. [E14]"]
