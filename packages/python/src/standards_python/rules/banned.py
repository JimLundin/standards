lazy from collections.abc import Mapping, Sequence

from checks.base import ast_grep
from checks.base.exceptions import RULES, Exceptions
from checks.base.stale import Finding as ExceptionFinding
from ordered.types import FrozenList
lazy from checks.base.values import Outcome

from standards_python.rules.module_reach import module_reaches
from standards_python.rules.python_source import (
    Finding,
    concluded,
    excepted,
    stale_found,
)


def finding(match: ast_grep.Match) -> Finding:
    return Finding(
        match.line, match.column, RULES, match.message, match.rule, match.item
    )


def run(
    matched: Sequence[ast_grep.Match],
    sources: Mapping[str, str],
    exceptions: Exceptions,
    standard: Sequence[str],
) -> Outcome:
    files = FrozenList(sources)
    found = FrozenList((
        *((match.path, finding(match)) for match in matched),
        *module_reaches(sources, standard),
    ))
    evidence = FrozenList(
        ExceptionFinding(path, judged.key(), judged.item)
        for path, judged in found
    )
    return concluded(
        RULES,
        FrozenList(
            (path, judged)
            for path, judged in found
            if not excepted(path, judged, exceptions)
        ),
        stale_found(RULES, files, exceptions, evidence),
    )
