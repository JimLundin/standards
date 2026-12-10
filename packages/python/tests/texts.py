from functools import partial
from typing import Final
lazy from collections.abc import Mapping, Sequence

from checks.base import ast_grep
from checks.base.schema import JsonValue
from checks.gates.shared import standard_run, standard_wanted
from checks.runtime.decoder import decode_json, decode_toml, optional, validate
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Err, Result
from standards_testkit.helpers import ok
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Malformed
lazy from checks.base.values import Finding, Outcome
lazy from checks.rules.repository.policy import Policy

from standards_python.gates import python as python_gate
from standards_python.rules import banned, dependencies, purity
from standards_python.rules import tool_config as python_tool_config
from standards_python.rules import tool_output as python_output
from standards_python.rules.items import sources_items
from standards_python.rules.pyproject import Pyproject, load_pyproject

KINDS: Final = python_gate.KINDS
known: Final = python_gate.known


def pyproject(text: str | None) -> Result[Pyproject, Malformed] | None:
    return optional(decode_toml, text=text, schema=Pyproject)


def loaded(text: str | None) -> Pyproject:
    return ok(load_pyproject(pyproject(text)))


def ruff_findings(
    report: str, root: str
) -> Result[FrozenList[Finding], Malformed]:
    return python_output.ruff_findings(
        decode_json(report, schema=list[python_output.RuffFinding]), root=root
    )


def type_findings(
    report: str, root: str
) -> Result[FrozenList[Finding], Malformed]:
    decoded = decode_json(report, schema=Mapping[str, JsonValue])
    diagnostics = python_output.diagnostics_of(decoded)
    if isinstance(diagnostics, Err):
        return diagnostics
    return python_output.type_findings(
        validate(diagnostics.value, schema=list[python_output.Diagnostic]),
        root=root,
    )


def banned_run(
    report: str, files: Sequence[str], exceptions: Exceptions, source: str = ""
) -> Outcome:
    sources = FrozenOrderedDict((path, source) for path in files)
    named = ast_grep.located(
        report,
        items=sources_items(sources),
        records=known(ast_grep.wanted(report)),
    )
    return banned.run(
        ok(named),
        sources=sources,
        exceptions=exceptions,
        standard=python_gate.STANDARD_MODULES,
    )


def purity_run(
    text: str | None,
    sources: Mapping[str, str],
    exceptions: Exceptions,
    trusted: Sequence[str] = (),
) -> Outcome:
    return purity.run(
        loaded(text), sources=sources, exceptions=exceptions, trusted=trusted
    )


def dependency_roots(
    text: str | None, members: Mapping[str, str]
) -> FrozenList[str]:
    return dependencies.dependency_roots(loaded(text), members=members)


def workspace_sourced(text: str | None) -> bool:
    return dependencies.workspace_sourced(loaded(text))


def path_sources(text: str | None) -> FrozenList[tuple[str, str]]:
    return dependencies.path_sources(loaded(text))


def workspace_names(text: str | None) -> FrozenList[str]:
    return dependencies.workspace_names(loaded(text))


def use_of(text: str | None, name: str) -> dependencies.Use | None:
    return dependencies.use_of(loaded(text), name=name)


def entry_points(text: str | None) -> FrozenList[tuple[str, str]]:
    return dependencies.entry_points(loaded(text))


def core_modules(text: str | None) -> FrozenList[str]:
    return purity.core_modules(loaded(text))


def core_paths(text: str | None, paths: Sequence[str]) -> FrozenList[str]:
    return purity.core_paths(loaded(text), paths=paths)


def shell_paths(text: str | None, paths: Sequence[str]) -> FrozenList[str]:
    return purity.shell_paths(loaded(text), paths=paths)


def basedpyright_config(
    path: str, text: str, extra_paths: Sequence[str]
) -> Result[str, Malformed]:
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
    held = python_gate.staged(
        partial(standard_wanted, asked, standard=standard, found=texts)
    )
    return ok(standard_run(asked, standard=standard, found=texts, held=held))
