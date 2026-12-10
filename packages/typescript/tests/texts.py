from functools import partial
from typing import Final
lazy from collections.abc import Mapping, Sequence

from checks.gates.shared import standard_run, standard_wanted
from checks.runtime.decoder import decode_json, optional
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Err, Result
from standards_testkit.helpers import manifests, ok
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Malformed
lazy from checks.base.values import Finding, Outcome
lazy from checks.rules.repository.policy import Policy

from standards_typescript.gates import typescript as typescript_gate
from standards_typescript.rules import knip as knip_rule
from standards_typescript.rules import (
    reports,
    tool_config,
    typescript_layers,
    typescript_mutation,
    typescript_stale,
)
from standards_typescript.rules import tool_output as typescript_output
from standards_typescript.rules.reports import VitestReport
from standards_typescript.rules.tool_config import (
    OxlintRead,
    StrykerConfig,
    StrykerFields,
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

KINDS: Final = typescript_gate.KINDS
known: Final = typescript_gate.known
staged: Final = typescript_gate.staged


def refusal[T](found: Result[T, Malformed]) -> str:
    assert isinstance(found, Err)
    return found.error.message


def layer_maps(
    texts: Mapping[str, str],
) -> FrozenOrderedDict[str, Result[Sequence[Mapped], Malformed]]:
    return FrozenOrderedDict(
        (path, decode_json(text, schema=Sequence[Mapped]))
        for path, text in texts.items()
    )


def stryker_config_of(
    text: str | None, *, path: str = "stryker.config.json"
) -> Result[StrykerConfig, Malformed]:
    return tool_config.stryker_config_of(
        optional(decode_json, text=text, schema=StrykerFields), path=path
    )


def mutation_exclusions(
    exceptions: Exceptions, texts: Mapping[str, str], *, audit: bool
) -> Result[FrozenList[str], Malformed]:
    return tool_config.mutation_exclusions(
        exceptions, layer_maps=layer_maps(texts), audit=audit
    )


def oxlint_read(texts: Mapping[str, str]) -> OxlintRead:
    return OxlintRead(
        texts=texts,
        manifests=manifests(
            FrozenOrderedDict(
                (path, text)
                for path, text in texts.items()
                if path.endswith("package.json")
            )
        ),
    )


def oxlint(text: str, status: int) -> Result[Outcome, Malformed]:
    return typescript_output.oxlint(
        decode_json(text, schema=OxlintReport), status=status
    )


def knip(text: str) -> Result[FrozenList[Finding], Malformed]:
    return typescript_output.knip(decode_json(text, schema=KnipJson))


def vitest_report(
    text: str | None, root: str
) -> Result[FrozenList[Finding], Malformed]:
    return reports.vitest_report(
        optional(decode_json, text=text, schema=VitestReport), root=root
    )


def layers_of(
    files: Sequence[str], texts: Mapping[str, str], *, ui: bool = False
) -> Result[Outcome, Malformed]:
    return typescript_layers.run(files, manifests=manifests(texts), ui=ui)


def knip_run(
    setup: knip_rule.KnipSetup, texts: Mapping[str, str], exceptions: Exceptions
) -> Result[Outcome, Malformed]:
    return knip_rule.run(
        setup,
        texts=texts,
        exceptions=exceptions,
        records=staged(partial(knip_rule.wanted, texts)),
    )


def audit(report: str, scope: str) -> Audit:
    return Audit(report=decode_json(report, schema=LintReport), scope=scope)


def lint_audit(
    main: Audit, imports: Audit | None, rules: str | None
) -> LintAudit:
    return LintAudit(
        main=main,
        imports=imports,
        untyped_rules=optional(decode_json, text=rules, schema=list[LintRule]),
    )


def mutation_run(
    report: str, scope: str, cwd: str, files: Sequence[str]
) -> MutationRun:
    return MutationRun(
        report=decode_json(report, schema=typescript_mutation.MutationReport),
        scope=decode_json(scope, schema=list[str]),
        cwd=cwd,
        files=FrozenList(files),
    )


def stale_knip(
    reports: Sequence[str], exceptions: Exceptions
) -> Result[Outcome, Malformed]:
    return typescript_stale.knip(
        FrozenList(
            decode_json(report, schema=KnipReport) for report in reports
        ),
        exceptions=exceptions,
    )


def policy_run(asked: Policy, texts: Mapping[str, str]) -> Outcome:
    standard = typescript_gate.STANDARD_POLICY
    held = staged(
        partial(standard_wanted, asked, standard=standard, found=texts)
    )
    return ok(standard_run(asked, standard=standard, found=texts, held=held))
