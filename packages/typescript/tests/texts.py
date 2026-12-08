from functools import partial
lazy from collections.abc import Callable, Mapping, Sequence

from checks.base.package_json import PackageManifest
from checks.gates.shared import standard_run, standard_wanted
from checks.runtime import schemas
from checks.runtime.decoder import decode_json, optional
from ordered.types import FrozenList, FrozenOrderedDict
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Malformed, Records, Wanted
lazy from checks.base.values import Finding, Outcome
lazy from checks.rules.repository import shell
lazy from checks.rules.repository.policy import Policy

from standards_typescript.gates import typescript as typescript_gate
from standards_typescript.rules import knip as knip_rule
from standards_typescript.rules import (
    reports,
    tool_config,
    typescript_api,
    typescript_entry,
    typescript_layers,
    typescript_measure,
    typescript_mutation,
    typescript_stale,
)
from standards_typescript.rules import shell as typescript_shell
from standards_typescript.rules import tool_output as typescript_output
from standards_typescript.rules.reports import VitestReport
from standards_typescript.rules.tool_config import (
    OxlintRead,
    StrykerConfig,
    StrykerFields,
    oxlint_wanted,
)
from standards_typescript.rules.tool_output import KnipJson, OxlintReport
from standards_typescript.rules.typescript_layers import Mapped
from standards_typescript.rules.typescript_mutation import MutationRun
from standards_typescript.rules.typescript_stale import (
    Audit,
    KnipReport,
    LintAudit,
    LintReport,
    LintRule,
)
lazy from standards_typescript.rules.tool_config import OxlintSetup
lazy from standards_typescript.rules.typescript_measure import Record

KINDS = typescript_gate.KINDS


def known(wanted: Sequence[Wanted]) -> Records:
    return schemas.known(KINDS, wanted)


def staged(want: Callable[[Records], Sequence[Wanted]]) -> Records:
    return schemas.staged(KINDS, want)


def manifests(
    texts: Mapping[str, str],
) -> FrozenOrderedDict[str, PackageManifest | Malformed]:
    return FrozenOrderedDict(
        (path, decode_json(text, PackageManifest))
        for path, text in texts.items()
    )


def measures_known(text: str) -> Records:
    return known(typescript_measure.wanted(text))


def layer_maps(
    texts: Mapping[str, str],
) -> FrozenOrderedDict[str, Sequence[Mapped] | Malformed]:
    return FrozenOrderedDict(
        (path, decode_json(text, list[Mapped])) for path, text in texts.items()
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


def typescript_api_run(measures: str, exceptions: Exceptions) -> Outcome:
    return typescript_api.run(measures, exceptions, measures_known(measures))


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


def typescript_records(text: str) -> FrozenList[shell.Function | shell.Failure]:
    return typescript_shell.typescript_records(text, measures_known(text))


def typescript_run(measures: str, exceptions: Exceptions) -> Outcome:
    return typescript_shell.typescript_run(
        measures, exceptions, measures_known(measures)
    )


def typescript_share_run(measures: str, exceptions: Exceptions) -> Outcome:
    return typescript_shell.typescript_share_run(
        measures, exceptions, measures_known(measures)
    )


def entry_run(measures: str, packages: Mapping[str, str]) -> Outcome:
    return typescript_entry.run(
        measures, manifests(packages), measures_known(measures)
    )


def layers_of(
    files: Sequence[str], texts: Mapping[str, str], *, ui: bool = False
) -> Outcome:
    return typescript_layers.run(files, manifests(texts), ui=ui)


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


def policy_run(asked: Policy, texts: Mapping[str, str]) -> Outcome:
    standard = typescript_gate.STANDARD_POLICY
    held = staged(partial(standard_wanted, asked, standard, texts))
    return standard_run(asked, standard, texts, held)
