from functools import partial
lazy from collections.abc import Callable, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.package_json import PackageManifest
from checks.base.schema import JsonValue, valid
from checks.base.values import required
from checks.gates import python as python_gate
from checks.gates import rust as rust_gate
from checks.gates import typescript as typescript_gate
from checks.gates.shared import standard_run, standard_wanted
from checks.rules.python import purity, slop
from checks.rules.python import shell as python_shell
from checks.rules.python import tool_config as python_tool_config
from checks.rules.python import tool_output as python_output
from checks.rules.python.mutmut import MutmutMetadata, MutmutRun
from checks.rules.python.pyproject import Pyproject
from checks.rules.repository import rust_shell, workflows
from checks.rules.rust import (
    cargo,
    clippy,
    rust_api,
    rust_config,
    rust_layers,
    rust_test_evidence,
)
from checks.rules.rust import shell as cargo_shell
from checks.rules.rust import tool_output as rust_output
from checks.rules.rust.cargo import (
    Artifact,
    CargoMetadata,
    MetadataPayload,
    cargo_wanted,
)
from checks.rules.rust.clippy import ClippyPayload
from checks.rules.rust.rust_config import CargoConfig
from checks.rules.rust.rust_core import CoreRun
from checks.rules.rust.rust_test_evidence import (
    Mutant,
    MutantsRun,
    MutationReport,
    NextestList,
)
from checks.rules.typescript import knip as knip_rule
from checks.rules.typescript import (
    reports,
    tool_config,
    typescript_api,
    typescript_entry,
    typescript_layers,
    typescript_measure,
    typescript_mutation,
    typescript_stale,
)
from checks.rules.typescript import shell as typescript_shell
from checks.rules.typescript import tool_output as typescript_output
from checks.rules.typescript.reports import VitestReport
from checks.rules.typescript.tool_config import (
    OxlintRead,
    StrykerConfig,
    StrykerFields,
    oxlint_wanted,
)
from checks.rules.typescript.tool_output import KnipJson, OxlintReport
from checks.rules.typescript.typescript_layers import Mapped
from checks.rules.typescript.typescript_mutation import MutationRun
from checks.rules.typescript.typescript_stale import (
    Audit,
    KnipReport,
    LintAudit,
    LintReport,
    LintRule,
)
from checks.runtime import schemas
from checks.runtime.decoder import decode_json, decode_toml, optional, validate
from checks.runtime.markup import decode_xml
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Malformed, Records, Wanted
lazy from checks.base.values import Finding, Outcome
lazy from checks.rules.repository.policy import Policy
lazy from checks.rules.rust.cargo import CompilerMessage
lazy from checks.rules.rust.clippy import ClippyConfig
lazy from checks.rules.rust.rust_layers import Layers
lazy from checks.rules.typescript.tool_config import OxlintSetup
lazy from checks.rules.typescript.typescript_measure import Record

KINDS = python_gate.KINDS | rust_gate.KINDS | typescript_gate.KINDS


def known(wanted: Sequence[Wanted]) -> Records:
    return schemas.known(KINDS, wanted)


def staged(want: Callable[[Records], Sequence[Wanted]]) -> Records:
    return schemas.staged(KINDS, want)


def pyproject(text: str | None) -> Pyproject | Malformed | None:
    return optional(decode_toml, text, Pyproject)


def metadata(text: str | None) -> MetadataPayload | Malformed | None:
    return optional(decode_json, text, MetadataPayload)


def manifests(
    texts: Mapping[str, str],
) -> FrozenOrderedDict[str, PackageManifest | Malformed]:
    return FrozenOrderedDict(
        (path, decode_json(text, PackageManifest))
        for path, text in texts.items()
    )


def layer_maps(
    texts: Mapping[str, str],
) -> FrozenOrderedDict[str, Sequence[Mapped] | Malformed]:
    return FrozenOrderedDict(
        (path, decode_json(text, list[Mapped])) for path, text in texts.items()
    )


def cargo_known(text: str) -> Records:
    return staged(partial(cargo_wanted, text))


def measures_known(text: str) -> Records:
    return known(typescript_measure.wanted(text))


def decisions_known(text: str | None) -> Records:
    return known(cargo_shell.wanted(text))


def oxlint_read(setup: OxlintSetup, texts: Mapping[str, str]) -> OxlintRead:
    return OxlintRead(
        texts,
        manifests(
            FrozenOrderedDict(
                (path, text)
                for path, text in texts.items()
                if path.endswith("package.json")
            )
        ),
        known(oxlint_wanted(setup, texts)),
    )


POLICIES = FrozenOrderedDict({
    "python": python_gate.STANDARD_POLICY,
    "rust": rust_gate.STANDARD_POLICY,
    "typescript": typescript_gate.STANDARD_POLICY,
})


def policy_run(asked: Policy, texts: Mapping[str, str]) -> Outcome:
    standard = required(POLICIES, asked.language)
    held = staged(partial(standard_wanted, asked, standard, texts))
    return standard_run(asked, standard, texts, held)


def clippy_config(text: str) -> ClippyConfig:
    return clippy.clippy_config(decode_toml(text, ClippyPayload))


def proptest_cases(text: str | None) -> int | None:
    return rust_config.proptest_cases(decode_toml(text or "", CargoConfig))


def layers_run(text: str | None) -> Outcome:
    return rust_layers.run(metadata(text))


def layered(text: str | None) -> Layers:
    return rust_layers.layered(metadata(text))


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


def workflows_run(
    errors: str, exceptions: Exceptions, files: Mapping[str, str] | None = None
) -> Outcome:
    given = files or {}
    return workflows.run(
        errors, given, exceptions, known(workflows.wanted(errors, given))
    )


def compiler_messages(text: str) -> FrozenList[CompilerMessage]:
    return rust_output.compiler_messages(text, cargo_known(text))


def api_run(
    documented: Sequence[str | None],
    exceptions: Exceptions,
    *,
    completed: bool = False,
) -> Outcome:
    return rust_api.run(
        documented,
        exceptions,
        staged(partial(rust_api.wanted, documented)),
        completed=completed,
    )


def oxlint(text: str, status: int) -> Outcome:
    return typescript_output.oxlint(decode_json(text, OxlintReport), status)


def knip(text: str) -> FrozenList[Finding]:
    return typescript_output.knip(decode_json(text, KnipJson))


def vitest_report(text: str | None, root: str) -> FrozenList[Finding]:
    return reports.vitest_report(
        optional(decode_json, text, VitestReport), root
    )


def records(text: str) -> FrozenList[Record]:
    return typescript_measure.records(text, measures_known(text))


def typescript_api_run(measures: str, exceptions: Exceptions) -> Outcome:
    return typescript_api.run(measures, exceptions, measures_known(measures))


def measured_of(metadata_text: str, measures: str) -> cargo_shell.Measured:
    return cargo_shell.Measured(
        metadata(metadata_text), measures, decisions_known(measures)
    )


def shell_measured(
    line: str, roots: Mapping[str, bool], root: str
) -> rust_shell.Function | rust_shell.Failure:
    return cargo_shell.measured(
        valid(decode_json(line, cargo_shell.DecisionRecord)), roots, root
    )


def shell_records(
    lines: Sequence[str], found: CargoMetadata
) -> FrozenList[rust_shell.Function | rust_shell.Failure]:
    text = "\n".join(lines)
    return cargo_shell.records(text, found, decisions_known(text))


def typescript_records(
    text: str,
) -> FrozenList[rust_shell.Function | rust_shell.Failure]:
    return typescript_shell.typescript_records(text, measures_known(text))


def typescript_run(measures: str, exceptions: Exceptions) -> Outcome:
    return typescript_shell.typescript_run(
        measures, exceptions, measures_known(measures)
    )


def typescript_share_run(measures: str, exceptions: Exceptions) -> Outcome:
    return typescript_shell.typescript_share_run(
        measures, exceptions, measures_known(measures)
    )


def python_records(
    text: str | None, sources: Mapping[str, str]
) -> FrozenList[rust_shell.Function | rust_shell.Failure]:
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
    text: str | None, sources: Mapping[str, str], exceptions: Exceptions
) -> Outcome:
    return purity.run(pyproject(text), sources, exceptions)


def core_modules(text: str | None) -> FrozenList[str]:
    return purity.core_modules(pyproject(text))


def entry_run(measures: str, packages: Mapping[str, str]) -> Outcome:
    return typescript_entry.run(
        measures, manifests(packages), measures_known(measures)
    )


def layers_of(
    files: Sequence[str], texts: Mapping[str, str], *, ui: bool = False
) -> Outcome:
    return typescript_layers.run(files, manifests(texts), ui=ui)


def basedpyright_config(
    path: str, text: str, extra_paths: Sequence[str]
) -> str:
    return python_tool_config.basedpyright_config(
        path, decode_toml(text, Pyproject), extra_paths
    )


def stryker_config_of(
    text: str | None, *, path: str = "stryker.config.json"
) -> StrykerConfig:
    return tool_config.stryker_config_of(
        optional(decode_json, text, StrykerFields), path=path
    )


def mutation_exclusions(
    exceptions: Exceptions, texts: Mapping[str, str], *, audit: bool
) -> FrozenList[str]:
    return tool_config.mutation_exclusions(
        exceptions, layer_maps(texts), audit=audit
    )


def ruff_run(files: str, report: str, cwd: str) -> python_tool_config.RuffRun:
    return python_tool_config.RuffRun(
        files, decode_json(report, list[python_tool_config.RuffFinding]), cwd
    )


def mutmut_run(log: str, texts: Mapping[str, str]) -> MutmutRun:
    return MutmutRun(
        log,
        FrozenOrderedDict(
            (path, decode_json(text, MutmutMetadata))
            for path, text in texts.items()
        ),
    )


def cargo_records(
    lines: Sequence[str],
) -> FrozenList[Artifact | CompilerMessage]:
    text = "\n".join(lines)
    return FrozenList(cargo.cargo_records(text, cargo_known(text)))


def flaky_run(
    report: str, listings: Mapping[str, str], exceptions: Exceptions
) -> Outcome:
    return rust_test_evidence.flaky_run(
        decode_xml(report),
        FrozenOrderedDict(
            (glob, decode_json(text, NextestList))
            for glob, text in listings.items()
        ),
        exceptions,
    )


def mutants_run(
    mutants: str, outcomes: str | None, eligible: str | None
) -> MutantsRun:
    return MutantsRun(
        decode_json(mutants, Sequence[Mutant]),
        optional(decode_json, outcomes, MutationReport),
        optional(decode_json, eligible, Sequence[Mutant]),
    )


def knip_run(
    setup: knip_rule.KnipSetup, texts: Mapping[str, str], exceptions: Exceptions
) -> Outcome:
    return knip_rule.run(
        setup, texts, exceptions, staged(partial(knip_rule.wanted, texts))
    )


def audit(report: str, scope: str) -> Audit:
    return Audit(decode_json(report, LintReport), scope)


def lint_audit(
    main: Audit, imports: Audit | None, rules: str | None
) -> LintAudit:
    return LintAudit(
        main, imports, optional(decode_json, rules, list[LintRule])
    )


def mutation_run(
    report: str, scope: str, cwd: str, files: FrozenList[str]
) -> MutationRun:
    return MutationRun(
        decode_json(report, typescript_mutation.MutationReport),
        decode_json(scope, list[str]),
        cwd,
        files=files,
    )


def stale_knip(reports: Sequence[str], exceptions: Exceptions) -> Outcome:
    return typescript_stale.knip(
        FrozenList(decode_json(report, KnipReport) for report in reports),
        exceptions,
    )


def core_run(
    metadata: CargoMetadata, diagnostics: str | None, *, completed: bool
) -> CoreRun:
    return CoreRun(
        metadata, diagnostics, completed, cargo_known(diagnostics or "")
    )


def exclusions(text: str | None) -> FrozenList[str] | None:
    return rust_shell.exclusions(optional(decode_json, text, Sequence[str]))
