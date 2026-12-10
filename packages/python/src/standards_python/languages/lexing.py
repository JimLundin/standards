from functools import partial
from tokenize import TokenError, TokenInfo, generate_tokens, tok_name
lazy from collections.abc import Iterator, Mapping

from standards_runtime.collections import FrozenList, FrozenOrderedSet

from standards_python.rules.mutmut import Lexeme, diff_side, rewords


def tokens(text: str) -> Iterator[TokenInfo]:
    try:
        lines = iter(text.splitlines(keepends=True))
        yield from generate_tokens(partial(next, lines, ""))
    except TokenError:
        return


def lexemes(text: str) -> FrozenList[Lexeme]:
    return FrozenList(
        Lexeme(kind=tok_name.get(token.type, ""), text=token.string)
        for token in tokens(text)
    )


def reworded(diff: str) -> bool:
    return rewords(
        lexemes(diff_side(diff, marker="-")),
        after=lexemes(diff_side(diff, marker="+")),
    )


def reworded_keys(diffs: Mapping[str, str]) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        key for key, diff in diffs.items() if reworded(diff)
    )
