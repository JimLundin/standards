from functools import partial
from typing import Final
lazy from collections.abc import Mapping, Sequence

from checks.base import ast_grep
from checks.languages.shared import standard_run, standard_wanted
from checks.runtime import schemas
from standards_testkit.helpers import ok
from std.collections import FrozenList, FrozenOrderedDict
from std.decode import decode_json, decode_toml, validate
from std.result import Err, Result
from std.schema import JsonValue
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.values import Finding, Outcome
lazy from checks.rules.repository.policy import Policy
lazy from std.schema import Malformed

from standards_python.languages import python
from standards_python.rules import (
    banned,
    dependencies,
    purity,
    tool_config,
    tool_output,
)
from standards_python.rules.items import sources_items
from standards_python.rules.pyproject import Pyproject, load_pyproject

DECODERS: Final = python.DECODERS
known: Final = partial(schemas.known, DECODERS)


def pyproject(text: str | None) -> Result[Pyproject, Malformed] | None:
    return decode_toml(text, schema=Pyproject) if text is not None else None


def loaded(text: str | None) -> Pyproject:
    return ok(load_pyproject(pyproject(text)))


def ruff_findings(
    report: str, root: str
) -> Result[FrozenList[Finding], Malformed]:
    return tool_output.ruff_findings(
        decode_json(report, schema=list[tool_output.RuffFinding]), root=root
    )


def type_findings(
    report: str, root: str
) -> Result[FrozenList[Finding], Malformed]:
    decoded = decode_json(report, schema=Mapping[str, JsonValue])
    diagnostics = tool_output.diagnostics_of(decoded)
    if isinstance(diagnostics, Err):
        return diagnostics
    return tool_output.type_findings(
        validate(diagnostics.value, schema=list[tool_output.Diagnostic]),
        root=root,
    )


def banned_run(
    report: str, files: Sequence[str], exceptions: Exceptions, source: str = ""
) -> Outcome:
    sources = FrozenOrderedDict((path, source) for path in files)
    named = ast_grep.located(
        report,
        items=sources_items(sources),
        records=known(wanted=ast_grep.wanted(report)),
    )
    return banned.run(
        ok(named),
        sources=sources,
        exceptions=exceptions,
        standard=python.STANDARD_MODULES,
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


def effect_paths(text: str | None, paths: Sequence[str]) -> FrozenList[str]:
    return purity.effect_paths(loaded(text), paths=paths)


def basedpyright_config(
    path: str, text: str, extra_paths: Sequence[str]
) -> Result[str, Malformed]:
    return tool_config.basedpyright_config(
        path,
        pyproject=decode_toml(text, schema=Pyproject),
        extra_paths=extra_paths,
    )


def ruff_run(files: str, report: str, cwd: str) -> tool_config.RuffRun:
    return tool_config.RuffRun(
        files=files,
        report=decode_json(report, schema=list[tool_output.RuffFinding]),
        cwd=cwd,
    )


def policy_run(asked: Policy, texts: Mapping[str, str]) -> Outcome:
    standard = python.STANDARD_POLICY
    held = schemas.staged(
        DECODERS,
        want=partial(standard_wanted, asked, standard=standard, found=texts),
    )
    return ok(standard_run(asked, standard=standard, found=texts, held=held))
