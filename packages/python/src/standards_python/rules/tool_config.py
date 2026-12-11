from functools import reduce
from json import dumps
from typing import Final, final
lazy from collections.abc import Sequence

from checks.base.items import UNNAMED
from checks.base.sides import DATA_FOLDERS, tests_of
from checks.base.stale import Finding
from checks.base.values import Outcome, relative
from std.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
    OrderedSet,
)
from std.record import record
from std.result import Err, Ok, Result
from std.schema import Malformed
lazy from checks.base.exceptions import ExceptionEntry, Exceptions

from standards_python.rules.catalog import PYTHON_CODE, PYTHON_RULES
from standards_python.rules.pyproject import Pyproject, load_pyproject, tools_of
from standards_python.rules.source import concluded, stale_found
from standards_python.rules.tool_output import RuffFinding

TEST_IGNORES: Final = FrozenList((
    "assert",
    "implicit-namespace-package",
    "magic-value-comparison",
))
EFFECTS: Final = FrozenList(("TID251", "S404", "S603"))
ALL_FILES: Final = "**"
EVERY_RULE_APPLIES: Final = FrozenOrderedSet[str]()
RUFF_EXCLUDED: Final = f"extend-exclude = {dumps(DATA_FOLDERS)}"


type Ignores = FrozenOrderedDict[str, FrozenList[str]]


def with_ignore(rules: Ignores, entry: ExceptionEntry) -> Ignores:
    known = rules.get(str(entry.path), FrozenList())
    return rules | FrozenOrderedDict({
        str(entry.path): FrozenList((*known, entry.rule))
    })


def ruff_config(
    entries: Sequence[ExceptionEntry],
    *,
    shell: Sequence[str] = (),
    skipped: OrderedSet[str] = EVERY_RULE_APPLIES,
) -> str:
    companion = FrozenList(
        rule for rule in skipped if PYTHON_RULES.kind(rule) == "ruff"
    )
    ignored: Ignores = FrozenOrderedDict((
        *((glob, TEST_IGNORES) for glob in tests_of(PYTHON_CODE)),
        *((path, EFFECTS) for path in shell),
        *(((ALL_FILES, companion),) if companion else ()),
    ))
    rules = reduce(
        with_ignore,
        (entry for entry in entries if PYTHON_RULES.kind(entry.rule) == "ruff"),
        ignored,
    )
    pairs = ", ".join(
        f"{dumps(path)} = {dumps(FrozenList(names))}"
        for path, names in rules.items()
    )
    return f"lint.extend-per-file-ignores = {{{pairs}}}"


@final
@record
class RuffRun:
    files: str
    report: Result[Sequence[RuffFinding], Malformed]
    cwd: str


def selects(rule: str, *, name: str | None, code: str) -> bool:
    return rule in {"ALL", name} or code.startswith(rule)


def ruff_stale(
    ran: RuffRun, *, tracked: Sequence[str], exceptions: Exceptions
) -> Result[Outcome, Malformed]:
    report = ran.report
    if isinstance(report, Err):
        return report
    found = report.value
    scanned = FrozenOrderedSet(
        relative(path, cwd=ran.cwd) for path in ran.files.splitlines()
    )
    invalid = FrozenOrderedSet(
        relative(item.get("filename"), cwd=ran.cwd)
        for item in found
        if item.get("code") in {None, "invalid-syntax"}
    )
    checked = FrozenList(path for path in scanned if path not in invalid)
    unchecked = FrozenList(
        path for path in (*tracked, *invalid) if path not in checked
    )
    selectors = FrozenOrderedSet(
        entry.rule
        for entry in exceptions.entries
        if PYTHON_RULES.kind(entry.rule) == "ruff"
    )
    evidence = FrozenList(
        Finding(
            path=relative(item.get("filename"), cwd=ran.cwd),
            rule=rule,
            item=UNNAMED,
        )
        for item in found
        if (code := item.get("code"))
        for rule in selectors
        if selects(rule, name=item.get("name"), code=code)
    )
    stale = stale_found(
        "ruff",
        paths=checked,
        exceptions=exceptions,
        found=evidence,
        unchecked=unchecked,
    )
    return Ok(
        value=concluded("ruff", found=(), stale=stale) if stale else Outcome()
    )


def basedpyright_config(
    path: str,
    *,
    pyproject: Result[Pyproject, Malformed],
    extra_paths: Sequence[str],
) -> Result[str, Malformed]:
    loaded = load_pyproject(pyproject, path=path)
    if isinstance(loaded, Err):
        return loaded
    match tools_of(loaded.value):
        case {"basedpyright": config}:
            settings = FrozenOrderedDict({
                **config,
                "extraPaths": FrozenList(extra_paths),
            })
            return Ok(value=dumps(settings, default=dict))
        case _:
            return Err(
                error=Malformed(message=f"{path}: missing tool.basedpyright")
            )
