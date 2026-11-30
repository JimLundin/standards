import re
from itertools import pairwise, takewhile
from typing import TYPE_CHECKING

from ordered import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.core.comments import UNSAFE
from checks.core.exceptions import COMMENT, Exceptions, Issue
from checks.core.suppressions import is_suppression
from checks.core.values import required

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from checks.core.comments import Comment, Source

RESHAPE = (
    "fix: name, type or restructure the code so it needs none,"
    " or, if it explains what we can't reshape, a `comment` exception with"
    " its reason"
)
TYPE_COMMENT = re.compile(r"#\s*type\s*:")
DIRECTIVE = re.compile(r"///\s*<reference\b")
LICENCE = re.compile(r"SPDX-License-Identifier|Copyright")
SAFETY = re.compile(r"(?://|/\*)\s*SAFETY:")
KNIP_TAG = re.compile(r"@(?:public|beta|alias|internal)(?![A-Za-z0-9_])")


def blocks(found: FrozenList[Comment]) -> Iterator[FrozenList[Comment]]:
    start = 0
    for index, (previous, current) in enumerate(pairwise(found), 1):
        if current.line != previous.line + 1:
            yield found[start:index]
            start = index
    if found:
        yield found[start:]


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
    first = next(blocks(found), FrozenList())
    if not first or not opens_file(lines, first):
        return FrozenList()
    start = next(iter(first)).line - 1
    header = FrozenList(
        comment
        for comment, _ in takewhile(
            lambda pair: is_whole_line(*pair),
            zip(first, lines[start : start + len(first)], strict=True),
        )
    )
    named = any(LICENCE.search(comment.text) for comment in header)
    return header if named else FrozenList()


def is_safety(block: FrozenList[Comment]) -> bool:
    first = next(iter(block))
    last = next(reversed(block))
    return bool(SAFETY.match(first.text)) and last.precedes == UNSAFE


def kept(
    language: str, text: str, found: FrozenList[Comment]
) -> Iterator[Comment]:
    yield from licence(text, found)
    for block in blocks(found):
        whole = language == "rust" and is_safety(block)
        yield from (
            comment
            for comment in block
            if whole or is_suppression(language, comment)
        )


DOC_COMMENTS = FrozenOrderedDict({
    "python": "docstring",
    "rust": "doc comment",
    "typescript": "JSDoc comment",
})


def failure(language: str, comment: Comment) -> str:
    if language == "python" and TYPE_COMMENT.match(comment.text):
        return "type comment; fix: use an annotation"
    if language == "typescript" and DIRECTIVE.match(comment.text):
        return (
            "triple-slash directive; fix: name it in"
            " `compilerOptions.types` in tsconfig.json"
        )
    if comment.kind in {"doc", "docstring"}:
        return f"{required(DOC_COMMENTS, language)}; {RESHAPE}"
    return f"comment; {RESHAPE}"


def file_issues(language: str, file: str, source: Source) -> Iterator[Issue]:
    allowed = FrozenOrderedSet(kept(language, source.text, source.comments))
    yield from (
        Issue(f"{file}:{comment.line}", failure(language, comment))
        for comment in source.comments
        if comment not in allowed
    )


def tag_issues(file: str, source: Source) -> Iterator[Issue]:
    yield from (
        Issue(
            f"{file}:{comment.line}",
            (
                f"knip tag `{tag}` takes the code after it out of the"
                " dead-code checks; fix: remove it"
            ),
        )
        for comment in source.comments
        for tag in FrozenOrderedSet(
            found.group() for found in KNIP_TAG.finditer(comment.text)
        )
    )


def comment_issues(
    language: str, sources: Mapping[str, Source], exceptions: Exceptions
) -> Iterator[Issue]:
    for file, source in sources.items():
        if language == "typescript":
            yield from tag_issues(file, source)
        if not exceptions.covers(COMMENT, file):
            yield from file_issues(language, file, source)
