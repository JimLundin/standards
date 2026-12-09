from re import DOTALL, Match, sub
from re import compile as regex
from typing import Final

STRING: Final = r'"(?:\\.|[^"\\])*"'
COMMENTS: Final = regex(rf"{STRING}|(?P<comment>//[^\r\n]*|/\*.*?\*/)", DOTALL)
TRAILING: Final = regex(
    rf"(?P<value>{STRING}|[\w}}\]])(?P<space>\s*),(?=\s*[}}\]])|{STRING}",
    DOTALL,
)


def blank_comment(match: Match[str]) -> str:
    if match.group("comment") is None:
        return match.group()
    return sub(r"[^\r\n]", " ", match.group())


def drop_comma(match: Match[str]) -> str:
    value = match.group("value")
    return value + match.group("space") if value is not None else match.group()


def json_source(source: str) -> str:
    return TRAILING.sub(drop_comma, COMMENTS.sub(blank_comment, source))
