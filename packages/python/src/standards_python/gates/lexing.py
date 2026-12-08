import tokenize
lazy from collections.abc import Iterator, Mapping

from ordered.types import FrozenList, FrozenOrderedSet

from standards_python.rules.mutmut import Lexeme, diff_side, rewords


def tokens(text: str) -> Iterator[tokenize.TokenInfo]:
    try:
        yield from tokenize.generate_tokens(
            iter(text.splitlines(keepends=True)).__next__
        )
    except tokenize.TokenError:
        return


def lexemes(text: str) -> FrozenList[Lexeme]:
    return FrozenList(
        Lexeme(tokenize.tok_name.get(token.type, ""), token.string)
        for token in tokens(text)
    )


def reworded(diff: str) -> bool:
    return rewords(lexemes(diff_side(diff, "-")), lexemes(diff_side(diff, "+")))


def reworded_keys(diffs: Mapping[str, str]) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        key for key, diff in diffs.items() if reworded(diff)
    )
