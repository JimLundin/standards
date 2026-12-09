import re
from itertools import groupby, takewhile
from typing import TYPE_CHECKING, Final

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.exceptions import COMMENT, Issue
from checks.base.values import required

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from checks.base.comments import Comment, Source

RESHAPE: Final = (
    "fix: name, type or restructure the code so it needs none,"
    " or, if it explains what we can't reshape, a `comment` exception with"
    " its reason"
)
LICENCE: Final = re.compile(r"SPDX-License-Identifier|Copyright")


def run_start(pair: tuple[int, Comment]) -> int:
    index, comment = pair
    return comment.line - index


def blocks(found: FrozenList[Comment]) -> Iterator[FrozenList[Comment]]:
    for _, run in groupby(enumerate(found), run_start):
        yield FrozenList(comment for _, comment in run)


def opens_file(lines: FrozenList[str], block: FrozenList[Comment]) -> bool:
    first = next(iter(block))
    return all(
        not line.strip() or (number == 0 and line.startswith("#!"))
        for number, line in enumerate(lines[: first.line - 1])
    )


def is_whole_line(comment: Comment, line: str) -> bool:
    if comment.kind == "docstring":
        return False
    first = next(iter(comment.text.splitlines())).strip()
    return line.strip() == first


def licence(text: str, found: FrozenList[Comment]) -> FrozenList[Comment]:
    lines = FrozenList(text.splitlines())
    numbered = FrozenOrderedDict(enumerate(lines, 1))
    if not found:
        return FrozenList()
    first = next(blocks(found))
    if not opens_file(lines, first):
        return FrozenList()
    header = FrozenList(
        takewhile(
            lambda comment: is_whole_line(
                comment, required(numbered, comment.line)
            ),
            first,
        )
    )
    named = any(LICENCE.search(comment.text) for comment in header)
    return header if named else FrozenList()


def reshaped(comment: Comment, documentation: str) -> str:
    if comment.kind in {"doc", "docstring"}:
        return f"{documentation}; {RESHAPE}"
    return f"comment; {RESHAPE}"


def file_issues(
    file: str,
    source: Source,
    kept: Sequence[Comment],
    failures: Mapping[Comment, str],
) -> Iterator[Issue]:
    allowed = FrozenOrderedSet((*licence(source.text, source.comments), *kept))
    yield from (
        Issue(f"{file}:{comment.line}", required(failures, comment), COMMENT)
        for comment in source.comments
        if comment not in allowed
    )
