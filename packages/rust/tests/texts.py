from functools import partial
from typing import Final
lazy from collections.abc import Mapping, Sequence

from checks.base.schema import all_decoded
from checks.gates.shared import standard_run, standard_wanted
from checks.runtime.decoder import decode_json, decode_toml, optional
from checks.runtime.markup import decode_xml
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Ok, Result
from standards_testkit.helpers import ok, present
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Malformed, Records
lazy from checks.base.values import Outcome
lazy from checks.rules.repository.policy import Policy

from standards_rust.gates import rust as rust_gate
from standards_rust.rules import (
    cargo,
    clippy,
    rust_api,
    rust_config,
    rust_core,
    rust_layers,
    rust_test_evidence,
)
from standards_rust.rules import tool_output as rust_output
from standards_rust.rules.cargo import (
    Artifact,
    CargoMetadata,
    Library,
    MetadataPayload,
    Package,
    cargo_wanted,
)
from standards_rust.rules.clippy import ClippyPayload
from standards_rust.rules.rust_config import CargoConfig, UncountedCases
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

KINDS: Final = rust_gate.KINDS
known: Final = rust_gate.known
staged: Final = rust_gate.staged


def metadata(text: str | None) -> MetadataPayload | Malformed | None:
    return optional(decode_json, text=text, schema=MetadataPayload)


def read_metadata(text: str | None) -> CargoMetadata:
    return present(cargo.metadata_of(metadata(text)))


def workspace(metadata: CargoMetadata) -> FrozenList[Package]:
    found = cargo.workspace(metadata)
    assert isinstance(found, Ok)
    return found.value


def core_libraries(metadata: CargoMetadata) -> FrozenList[Library]:
    found = rust_core.libraries(metadata)
    assert isinstance(found, Ok)
    return found.value


def cargo_known(text: str) -> Records:
    return staged(partial(cargo_wanted, text))


def policy_run(asked: Policy, texts: Mapping[str, str]) -> Outcome:
    standard = rust_gate.STANDARD_POLICY
    held = staged(
        partial(standard_wanted, asked, standard=standard, found=texts)
    )
    return ok(standard_run(asked, standard=standard, found=texts, held=held))


def clippy_config(text: str) -> ClippyConfig:
    return clippy.clippy_config(
        present(decode_toml(text, schema=ClippyPayload))
    )


def proptest_cases(text: str | None) -> Result[int | None, UncountedCases]:
    return rust_config.proptest_cases(
        present(decode_toml(text or "", schema=CargoConfig))
    )


def layers_run(text: str | None) -> Outcome:
    found = rust_layers.run(metadata(text))
    assert isinstance(found, Ok)
    return found.value


def layered(text: str | None) -> Layers:
    return rust_layers.layered(metadata(text))


def compiler_messages(text: str) -> FrozenList[CompilerMessage]:
    return ok(rust_output.compiler_messages(text, records=cargo_known(text)))


def api_run(
    documented: Sequence[str | None],
    exceptions: Exceptions,
    *,
    completed: bool = False,
) -> Outcome:
    return ok(
        rust_api.run(
            documented,
            exceptions=exceptions,
            records=staged(partial(rust_api.wanted, documented)),
            completed=completed,
        )
    )


def cargo_records(
    lines: Sequence[str],
) -> FrozenList[Artifact | CompilerMessage]:
    text = "\n".join(lines)
    return ok(
        all_decoded(
            FrozenList(cargo.cargo_records(text, records=cargo_known(text)))
        )
    )


def nextest_run(report: str) -> rust_test_evidence.NextestRun:
    return rust_test_evidence.nextest_run(present(decode_xml(report)))


def flaky_run(
    report: str, listings: Mapping[str, str], exceptions: Exceptions
) -> Outcome:
    return ok(
        rust_test_evidence.flaky_run(
            present(decode_xml(report)),
            listings=FrozenOrderedDict(
                (glob, decode_json(text, schema=NextestList))
                for glob, text in listings.items()
            ),
            exceptions=exceptions,
        )
    )


def mutants_run(
    mutants: str, outcomes: str | None, eligible: str | None
) -> MutantsRun:
    return MutantsRun(
        mutants=decode_json(mutants, schema=Sequence[Mutant]),
        outcomes=optional(decode_json, text=outcomes, schema=MutationReport),
        eligible=optional(decode_json, text=eligible, schema=Sequence[Mutant]),
    )


def core_run(
    metadata: CargoMetadata, diagnostics: str | None, *, completed: bool
) -> CoreRun:
    return CoreRun(
        metadata=metadata,
        diagnostics=diagnostics,
        completed=completed,
        records=cargo_known(diagnostics or ""),
    )
