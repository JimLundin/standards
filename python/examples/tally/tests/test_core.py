from typing import Final

from hypothesis import given
from hypothesis import strategies as st

from tally.core import counts, report, words

texts: Final = st.lists(st.sampled_from(("a", "B", "c")), max_size=8).map(
    " ".join
)


def test_words_are_lowered_and_split_on_whitespace() -> None:
    assert words(" One\ttwo\nONE ") == ("one", "two", "one")


def test_counts_keep_the_order_words_first_appear_in() -> None:
    assert tuple(counts("b a B c a b").items()) == (
        ("b", 3),
        ("a", 2),
        ("c", 1),
    )


@given(texts)
def test_the_counts_add_up_to_the_words(text: str) -> None:
    assert sum(counts(text).values()) == len(words(text))


def test_the_report_has_one_line_a_word() -> None:
    assert report("a b a") == "a 2\nb 1\n"


def test_an_empty_text_reports_nothing() -> None:
    assert not report("")
