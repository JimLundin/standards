import json
from dataclasses import dataclass
from typing import Final, TypedDict, final
lazy from collections.abc import Sequence

from checks.base.schema import JsonValue, Malformed, valid
from checks.base.sides import tests_of
from checks.base.stale import Finding as ExceptionFinding
from checks.base.values import Outcome, relative
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
lazy from checks.base.exceptions import ExceptionEntry, Exceptions

from standards_python.rules.catalog import PYTHON_RULES
from standards_python.rules.pyproject import Pyproject, load_pyproject
from standards_python.rules.python_source import concluded, stale_found

TEST_IGNORES: Final = FrozenList((
    "assert",
    "implicit-namespace-package",
    "magic-value-comparison",
))
EFFECTS: Final = FrozenList(("TID251", "S404", "S603"))


def ruff_config(
    entries: Sequence[ExceptionEntry], shell: Sequence[str] = ()
) -> str:
    base: FrozenOrderedDict[str, FrozenList[str]] = FrozenOrderedDict((
        *((glob, TEST_IGNORES) for glob in tests_of("python")),
        *((path, EFFECTS) for path in shell),
    ))
    ruff = FrozenList(
        entry for entry in entries if PYTHON_RULES.kind(entry.rule) == "ruff"
    )
    rules = FrozenOrderedDict(
        (
            path,
            FrozenList((
                *base.get(path, ()),
                *(entry.rule for entry in ruff if entry.path == path),
            )),
        )
        for path in FrozenOrderedSet((*base, *(entry.path for entry in ruff)))
    )
    pairs = ", ".join(
        f"{json.dumps(path)} = {json.dumps(list(names))}"
        for path, names in rules.items()
    )
    return f"lint.extend-per-file-ignores = {{{pairs}}}"


class RuffFinding(TypedDict, extra_items=JsonValue):
    code: str | None
    name: str | None
    filename: str


@final
@dataclass(frozen=True, slots=True)
class RuffRun:
    files: str
    report: Sequence[RuffFinding] | Malformed
    cwd: str


def selects(rule: str, name: str | None, code: str) -> bool:
    return rule in {"ALL", name} or code.startswith(rule)


def ruff_stale(
    ran: RuffRun, tracked: Sequence[str], exceptions: Exceptions
) -> Outcome:
    scanned = FrozenOrderedSet(
        relative(path, ran.cwd) for path in ran.files.splitlines()
    )
    found = valid(ran.report)
    invalid = FrozenOrderedSet(
        relative(item.get("filename"), ran.cwd)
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
        ExceptionFinding(relative(item.get("filename"), ran.cwd), rule)
        for item in found
        if (code := item.get("code"))
        for rule in selectors
        if selects(rule, item.get("name"), code)
    )
    stale = stale_found("ruff", checked, exceptions, evidence, unchecked)
    return concluded("ruff", (), stale) if stale else Outcome()


def basedpyright_config(
    path: str, pyproject: Pyproject | Malformed, extra_paths: Sequence[str]
) -> str:
    project = load_pyproject(pyproject, path=path)
    config = project.tool.basedpyright
    if config is None:
        message = f"{path}: missing tool.basedpyright"
        raise KeyError(message)
    return json.dumps({**config, "extraPaths": list(extra_paths)})
