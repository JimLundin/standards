from functools import partial
from typing import Final
lazy from collections.abc import Mapping, Sequence

from checks.base import ast_grep
from checks.base.schema import JsonValue
from checks.gates.shared import standard_run, standard_wanted
from checks.runtime.decoder import decode_json, decode_toml, optional, validate
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Result
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Malformed
lazy from checks.base.values import Finding, Outcome
lazy from checks.rules.repository.policy import Policy

from standards_python.gates import python as python_gate
from standards_python.rules import banned, dependencies, purity
from standards_python.rules import tool_config as python_tool_config
from standards_python.rules import tool_output as python_output
from standards_python.rules.pyproject import Pyproject

KINDS: Final = python_gate.KINDS
known: Final = python_gate.known


def pyproject(text: str | None) -> Pyproject | Malformed | None:
    return optional(decode_toml, text=text, schema=Pyproject)


def ruff_findings(report: str, root: str) -> FrozenList[Finding]:
    return python_output.ruff_findings(
        decode_json(report, schema=list[python_output.RuffFinding]), root=root
    )


def type_findings(report: str, root: str) -> FrozenList[Finding]:
    decoded = decode_json(report, schema=Mapping[str, JsonValue])
    return python_output.type_findings(
        validate(
            python_output.diagnostics_of(decoded),
            schema=list[python_output.Diagnostic],
        ),
        root=root,
    )


def banned_run(
    report: str, files: Sequence[str], exceptions: Exceptions
) -> Outcome:
    return banned.run(
        report,
        sources=FrozenOrderedDict((path, "") for path in files),
        exceptions=exceptions,
        records=known(ast_grep.wanted(report)),
        standard=python_gate.STANDARD_MODULES,
    )


def purity_run(
    text: str | None,
    sources: Mapping[str, str],
    exceptions: Exceptions,
    trusted: Sequence[str] = (),
) -> Outcome:
    return purity.run(
        pyproject(text), sources=sources, exceptions=exceptions, trusted=trusted
    )


def dependency_roots(
    text: str | None, members: Mapping[str, str]
) -> FrozenList[str]:
    return dependencies.dependency_roots(pyproject(text), members=members)


def workspace_sourced(text: str | None) -> bool:
    return dependencies.workspace_sourced(pyproject(text))


def path_sources(text: str | None) -> FrozenList[tuple[str, str]]:
    return dependencies.path_sources(pyproject(text))


def workspace_names(text: str | None) -> FrozenList[str]:
    return dependencies.workspace_names(pyproject(text))


def use_of(text: str | None, name: str) -> dependencies.Use | None:
    return dependencies.use_of(pyproject(text), name=name)


def entry_points(text: str | None) -> FrozenList[tuple[str, str]]:
    return dependencies.entry_points(pyproject(text))


def core_modules(text: str | None) -> FrozenList[str]:
    return purity.core_modules(pyproject(text))


def core_paths(text: str | None, paths: Sequence[str]) -> FrozenList[str]:
    return purity.core_paths(pyproject(text), paths=paths)


def shell_paths(text: str | None, paths: Sequence[str]) -> FrozenList[str]:
    return purity.shell_paths(pyproject(text), paths=paths)


def basedpyright_config(
    path: str, text: str, extra_paths: Sequence[str]
) -> Result[str, python_tool_config.UnconfiguredTypes]:
    return python_tool_config.basedpyright_config(
        path,
        pyproject=decode_toml(text, schema=Pyproject),
        extra_paths=extra_paths,
    )


def ruff_run(files: str, report: str, cwd: str) -> python_tool_config.RuffRun:
    return python_tool_config.RuffRun(
        files=files,
        report=decode_json(report, schema=list[python_tool_config.RuffFinding]),
        cwd=cwd,
    )


def policy_run(asked: Policy, texts: Mapping[str, str]) -> Outcome:
    standard = python_gate.STANDARD_POLICY
    held = python_gate.staged(partial(standard_wanted, asked, standard, texts))
    return standard_run(asked, standard=standard, found=texts, held=held)
