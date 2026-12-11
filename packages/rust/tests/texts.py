from functools import partial
from typing import Final
lazy from collections.abc import Mapping, Sequence

from checks.languages.shared import standard_run, standard_wanted
from checks.runtime.markup import decode_xml
from standards_testkit.helpers import ok
from std.collections import FrozenList, FrozenOrderedDict
from std.decode import decode_json, decode_toml
from std.result import Ok, Result
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Records
lazy from checks.base.values import Outcome
lazy from checks.rules.repository.policy import Policy
lazy from std.schema import Malformed

from standards_rust.languages import rust
from standards_rust.rules import (
    api,
    cargo,
    clippy,
    config,
    evidence,
    layering,
    tool_output,
)
from standards_rust.rules.cargo import (
    Artifact,
    CargoMetadata,
    MetadataPayload,
    cargo_wanted,
)
from standards_rust.rules.clippy import ClippyPayload
from standards_rust.rules.config import CargoConfig
from standards_rust.rules.core_crates import CoreRun
from standards_rust.rules.evidence import (
    Mutant,
    MutantsRun,
    MutationReport,
    NextestList,
)
lazy from standards_rust.rules.cargo import CompilerMessage
lazy from standards_rust.rules.clippy import ClippyConfig
lazy from standards_rust.rules.layering import Layers

DECODERS: Final = rust.DECODERS
known: Final = rust.known
staged: Final = rust.staged


def metadata(text: str | None) -> Result[MetadataPayload, Malformed] | None:
    return (
        decode_json(text, schema=MetadataPayload) if text is not None else None
    )


def read_metadata(text: str | None) -> CargoMetadata:
    return ok(cargo.metadata_of(metadata(text)))


def cargo_known(text: str) -> Records:
    return staged(partial(cargo_wanted, text))


def policy_run(asked: Policy, texts: Mapping[str, str]) -> Outcome:
    standard = rust.STANDARD_POLICY
    held = staged(
        partial(standard_wanted, asked, standard=standard, found=texts)
    )
    return ok(standard_run(asked, standard=standard, found=texts, held=held))


def clippy_config(text: str) -> ClippyConfig:
    return clippy.clippy_config(ok(decode_toml(text, schema=ClippyPayload)))


def proptest_cases(text: str | None) -> Result[int | None, Malformed]:
    return config.proptest_cases(
        ok(decode_toml(text or "", schema=CargoConfig))
    )


def layers_run(text: str | None) -> Outcome:
    found = layering.run(metadata(text))
    assert isinstance(found, Ok)
    return found.value


def layered(text: str | None) -> Layers:
    return layering.layered(metadata(text))


def compiler_messages(text: str) -> FrozenList[CompilerMessage]:
    return ok(tool_output.compiler_messages(text, records=cargo_known(text)))


def api_run(
    documented: Sequence[str | None],
    exceptions: Exceptions,
    *,
    completed: bool = False,
) -> Outcome:
    return ok(
        api.run(
            documented,
            exceptions=exceptions,
            records=staged(partial(api.wanted, documented)),
            completed=completed,
        )
    )


def cargo_records(
    lines: Sequence[str],
) -> FrozenList[Artifact | CompilerMessage]:
    text = "\n".join(lines)
    return ok(cargo.cargo_records(text, records=cargo_known(text)))


def nextest_run(report: str) -> evidence.NextestRun:
    return evidence.nextest_run(ok(decode_xml(report)))


def flaky_run(
    report: str, listings: Mapping[str, str], exceptions: Exceptions
) -> Outcome:
    return ok(
        evidence.flaky_run(
            ok(decode_xml(report)),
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
        outcomes=decode_json(outcomes, schema=MutationReport)
        if outcomes is not None
        else None,
        eligible=decode_json(eligible, schema=Sequence[Mutant])
        if eligible is not None
        else None,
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
