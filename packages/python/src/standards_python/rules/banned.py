lazy from collections.abc import Mapping, Sequence

from checks.base import ast_grep
from checks.base.exceptions import RULES, Exceptions
from checks.base.stale import Finding as ExceptionFinding
from standards_runtime.collections import FrozenList
from standards_runtime.results import Err, Ok, Result
lazy from checks.base.schema import Malformed, Records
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
        line=match.line,
        column=match.column,
        code=RULES,
        message=match.message,
        scope=match.rule,
    )


def run(
    report: str,
    *,
    sources: Mapping[str, str],
    exceptions: Exceptions,
    records: Records,
    standard: Sequence[str],
) -> Result[Outcome, Malformed]:
    matched = ast_grep.parsed(report, records=records)
    if isinstance(matched, Err):
        return matched
    files = FrozenList(sources)
    found = FrozenList((
        *(
            (match.path, finding(match))
            for match in ast_grep.at_threshold(matched.value)
        ),
        *module_reaches(sources, standard=standard),
    ))
    evidence = FrozenList(
        ExceptionFinding(path=path, rule=judged.key()) for path, judged in found
    )
    return Ok(
        value=concluded(
            RULES,
            found=FrozenList(
                (path, judged)
                for path, judged in found
                if not excepted(path, finding=judged, exceptions=exceptions)
            ),
            stale=stale_found(
                RULES, paths=files, exceptions=exceptions, found=evidence
            ),
        )
    )
