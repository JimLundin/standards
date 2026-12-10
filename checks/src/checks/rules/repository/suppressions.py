from re import Pattern
from re import compile as regex
from typing import Final
lazy from collections.abc import Iterator, Mapping, Sequence

from standards_runtime.collections import FrozenList, FrozenOrderedSet

from checks.base.exceptions import Issue
lazy from checks.base.comments import Comment, Source

REASON: Final = regex(r'reason\s*=\s*"(?:[^"\\]|\\.)*"')


def silences(tool: str) -> str:
    return (
        f"silences {tool}; fix: change the code so {tool} passes, or, if the"
        " rule can't apply, an exception for that rule with its reason"
    )


def silenced_tool(tools: Mapping[Pattern[str], str], *, marker: str) -> str:
    return next(
        tool for pattern, tool in tools.items() if pattern.search(marker)
    )


def marker_issues(
    tools: Mapping[Pattern[str], str],
    *,
    markers: Mapping[str, Sequence[Comment]],
) -> Iterator[Issue]:
    yield from (
        Issue(
            path=f"{file}:{comment.line}",
            message=f"`{comment.text}` {silences(silenced_tool(tools, marker=comment.text))}",
        )
        for file, found in markers.items()
        for comment in found
    )


def attribute_lints(arguments: str) -> FrozenList[str]:
    inner = REASON.sub("", arguments.strip()[1:-1])
    return FrozenList(part.strip() for part in inner.split(",") if part.strip())


def used_attributes(
    sources: Mapping[str, Source],
) -> FrozenOrderedSet[tuple[str, str]]:
    return FrozenOrderedSet(
        (file, lint)
        for file, source in sources.items()
        for lint in expected_lints(source)
    )


def expected_lints(source: Source) -> Iterator[str]:
    return (
        lint
        for attribute in source.attributes
        if attribute.name == "expect"
        for lint in attribute_lints(attribute.arguments)
    )
