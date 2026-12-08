from functools import partial
lazy from collections.abc import Callable, Mapping, Sequence

from checks.base.schema import JsonValue
from checks.gates.shared import standard_run, standard_wanted
from checks.runtime import schemas
from checks.runtime.decoder import decode_json, decode_toml, optional, validate
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Malformed, Records, Wanted
lazy from checks.base.values import Finding, Outcome
lazy from checks.rules.repository import shell
lazy from checks.rules.repository.policy import Policy
lazy from ordered.types import FrozenList

from standards_python.gates import python as python_gate
from standards_python.rules import dependencies, purity, slop
from standards_python.rules import shell as python_shell
from standards_python.rules import tool_config as python_tool_config
from standards_python.rules import tool_output as python_output
from standards_python.rules.pyproject import Pyproject

KINDS = python_gate.KINDS


def known(wanted: Sequence[Wanted]) -> Records:
    return schemas.known(KINDS, wanted)


def staged(want: Callable[[Records], Sequence[Wanted]]) -> Records:
    return schemas.staged(KINDS, want)


def pyproject(text: str | None) -> Pyproject | Malformed | None:
    return optional(decode_toml, text, Pyproject)


def ruff_findings(report: str, root: str) -> FrozenList[Finding]:
    return python_output.ruff_findings(
        decode_json(report, list[python_output.RuffFinding]), root
    )


def type_findings(report: str, root: str) -> FrozenList[Finding]:
    decoded = decode_json(report, Mapping[str, JsonValue])
    return python_output.type_findings(
        validate(
            python_output.diagnostics_of(decoded),
            list[python_output.Diagnostic],
        ),
        root,
    )


def slop_run(
    report: str, files: Sequence[str], exceptions: Exceptions
) -> Outcome:
    return slop.run(report, files, exceptions, known(slop.wanted(report)))


def python_records(
    text: str | None, sources: Mapping[str, str]
) -> FrozenList[shell.Function | shell.Failure]:
    return python_shell.records(pyproject(text), sources)


def python_run(
    text: str | None, sources: Mapping[str, str], exceptions: Exceptions
) -> Outcome:
    return python_shell.run(pyproject(text), sources, exceptions)


def python_share_run(
    text: str | None, sources: Mapping[str, str], exceptions: Exceptions
) -> Outcome:
    return python_shell.share_run(pyproject(text), sources, exceptions)


def purity_run(
    text: str | None,
    sources: Mapping[str, str],
    exceptions: Exceptions,
    trusted: Sequence[str] = (),
) -> Outcome:
    return purity.run(pyproject(text), sources, exceptions, trusted)


def dependency_roots(
    text: str | None, members: Mapping[str, str]
) -> FrozenList[str]:
    return dependencies.dependency_roots(pyproject(text), members)


def workspace_sourced(text: str | None) -> bool:
    return dependencies.workspace_sourced(pyproject(text))


def path_sources(text: str | None) -> FrozenList[tuple[str, str]]:
    return dependencies.path_sources(pyproject(text))


def workspace_names(text: str | None) -> FrozenList[str]:
    return dependencies.workspace_names(pyproject(text))


def use_of(text: str | None, name: str) -> dependencies.Use | None:
    return dependencies.use_of(pyproject(text), name)


def entry_points(text: str | None) -> FrozenList[tuple[str, str]]:
    return dependencies.entry_points(pyproject(text))


def core_modules(text: str | None) -> FrozenList[str]:
    return purity.core_modules(pyproject(text))


def basedpyright_config(
    path: str, text: str, extra_paths: Sequence[str]
) -> str:
    return python_tool_config.basedpyright_config(
        path, decode_toml(text, Pyproject), extra_paths
    )


def ruff_run(files: str, report: str, cwd: str) -> python_tool_config.RuffRun:
    return python_tool_config.RuffRun(
        files, decode_json(report, list[python_tool_config.RuffFinding]), cwd
    )


def policy_run(asked: Policy, texts: Mapping[str, str]) -> Outcome:
    standard = python_gate.STANDARD_POLICY
    held = staged(partial(standard_wanted, asked, standard, texts))
    return standard_run(asked, standard, texts, held)
