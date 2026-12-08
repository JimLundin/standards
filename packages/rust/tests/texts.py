from functools import partial
lazy from collections.abc import Callable, Mapping, Sequence

from checks.base.schema import valid
from checks.gates.shared import standard_run, standard_wanted
from checks.runtime import schemas
from checks.runtime.decoder import decode_json, decode_toml, optional
from checks.runtime.markup import decode_xml
from ordered.types import FrozenList, FrozenOrderedDict
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Malformed, Records, Wanted
lazy from checks.base.values import Outcome
lazy from checks.rules.repository import shell
lazy from checks.rules.repository.policy import Policy

from standards_rust.gates import rust as rust_gate
from standards_rust.rules import (
    cargo,
    clippy,
    rust_api,
    rust_config,
    rust_layers,
    rust_test_evidence,
)
from standards_rust.rules import shell as cargo_shell
from standards_rust.rules import tool_output as rust_output
from standards_rust.rules.cargo import (
    Artifact,
    CargoMetadata,
    MetadataPayload,
    cargo_wanted,
)
from standards_rust.rules.clippy import ClippyPayload
from standards_rust.rules.rust_config import CargoConfig
from standards_rust.rules.rust_core import CoreRun
from standards_rust.rules.rust_test_evidence import (
    Mutant,
    MutantsRun,
    MutationReport,
    NextestList,
)
lazy from standards_rust.rules.cargo import CompilerMessage
lazy from standards_rust.rules.clippy import ClippyConfig
lazy from standards_rust.rules.rust_layers import Layers

KINDS = rust_gate.KINDS


def known(wanted: Sequence[Wanted]) -> Records:
    return schemas.known(KINDS, wanted)


def staged(want: Callable[[Records], Sequence[Wanted]]) -> Records:
    return schemas.staged(KINDS, want)


def metadata(text: str | None) -> MetadataPayload | Malformed | None:
    return optional(decode_json, text, MetadataPayload)


def cargo_known(text: str) -> Records:
    return staged(partial(cargo_wanted, text))


def policy_run(asked: Policy, texts: Mapping[str, str]) -> Outcome:
    standard = rust_gate.STANDARD_POLICY
    held = staged(partial(standard_wanted, asked, standard, texts))
    return standard_run(asked, standard, texts, held)


def decisions_known(text: str | None) -> Records:
    return known(cargo_shell.wanted(text))


def measured_of(metadata_text: str, measures: str) -> cargo_shell.Measured:
    return cargo_shell.Measured(
        metadata(metadata_text), measures, decisions_known(measures)
    )


def shell_measured(
    line: str, roots: Mapping[str, bool], root: str
) -> shell.Function | shell.Failure:
    return cargo_shell.measured(
        valid(decode_json(line, cargo_shell.DecisionRecord)), roots, root
    )


def shell_records(
    lines: Sequence[str], found: CargoMetadata
) -> FrozenList[shell.Function | shell.Failure]:
    text = "\n".join(lines)
    return cargo_shell.records(text, found, decisions_known(text))


def clippy_config(text: str) -> ClippyConfig:
    return clippy.clippy_config(decode_toml(text, ClippyPayload))


def proptest_cases(text: str | None) -> int | None:
    return rust_config.proptest_cases(decode_toml(text or "", CargoConfig))


def layers_run(text: str | None) -> Outcome:
    return rust_layers.run(metadata(text))


def layered(text: str | None) -> Layers:
    return rust_layers.layered(metadata(text))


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


def cargo_records(
    lines: Sequence[str],
) -> FrozenList[Artifact | CompilerMessage]:
    text = "\n".join(lines)
    return FrozenList(cargo.cargo_records(text, cargo_known(text)))


def nextest_run(report: str) -> rust_test_evidence.NextestRun:
    return rust_test_evidence.nextest_run(decode_xml(report))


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


def core_run(
    metadata: CargoMetadata, diagnostics: str | None, *, completed: bool
) -> CoreRun:
    return CoreRun(
        metadata, diagnostics, completed, cargo_known(diagnostics or "")
    )
