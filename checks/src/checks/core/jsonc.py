import re

STRING = r'"(?:\\.|[^"\\])*"'
COMMENTS = re.compile(rf"{STRING}|(?P<comment>//[^\r\n]*|/\*.*?\*/)", re.DOTALL)
TRAILING = re.compile(
    rf"(?P<value>{STRING}|[\w}}\]])(?P<space>\s*),(?=\s*[}}\]])|{STRING}",
    re.DOTALL,
)


def blank_comment(match: re.Match[str]) -> str:
    if match.group("comment") is None:
        return match.group()
    return re.sub(r"[^\r\n]", " ", match.group())


def drop_comma(match: re.Match[str]) -> str:
    value = match.group("value")
    return value + match.group("space") if value is not None else match.group()


def json_source(source: str) -> str:
    return TRAILING.sub(drop_comma, COMMENTS.sub(blank_comment, source))
