from functools import partial
lazy from collections.abc import Callable, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict
from standards_python.gates import python as python_gate
from standards_python.rules.mutmut import MutmutMetadata, MutmutRun
from standards_rust.gates import rust as rust_gate
from standards_rust.rules import clippy, rust_config
from standards_rust.rules import shell as cargo_shell
from standards_rust.rules.cargo import (
    CargoMetadata,
    MetadataPayload,
    cargo_wanted,
)
from standards_rust.rules.clippy import ClippyPayload
from standards_rust.rules.rust_config import CargoConfig
from standards_typescript.gates import typescript as typescript_gate
from standards_typescript.rules import shell as typescript_shell
from standards_typescript.rules import (
    tool_config,
    typescript_api,
    typescript_measure,
)
from standards_typescript.rules.tool_config import (
    OxlintRead,
    StrykerConfig,
    StrykerFields,
    oxlint_wanted,
)
from standards_typescript.rules.typescript_layers import Mapped
lazy from standards_rust.rules.clippy import ClippyConfig
lazy from standards_typescript.rules.tool_config import OxlintSetup

from checks.base.package_json import PackageManifest
from checks.base.schema import valid
from checks.base.values import required
from checks.gates.shared import standard_run, standard_wanted
from checks.rules.repository import rust_shell, workflows
from checks.runtime import schemas
from checks.runtime.decoder import decode_json, decode_toml, optional
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Malformed, Records, Wanted
lazy from checks.base.values import Outcome
lazy from checks.rules.repository.policy import Policy

KINDS = python_gate.KINDS | rust_gate.KINDS | typescript_gate.KINDS


def known(wanted: Sequence[Wanted]) -> Records:
    return schemas.known(KINDS, wanted)


def staged(want: Callable[[Records], Sequence[Wanted]]) -> Records:
    return schemas.staged(KINDS, want)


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


def workflows_run(
    errors: str, exceptions: Exceptions, files: Mapping[str, str] | None = None
) -> Outcome:
    given = files or {}
    return workflows.run(
        errors, given, exceptions, known(workflows.wanted(errors, given))
    )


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


def mutmut_run(log: str, texts: Mapping[str, str]) -> MutmutRun:
    return MutmutRun(
        log,
        FrozenOrderedDict(
            (path, decode_json(text, MutmutMetadata))
            for path, text in texts.items()
        ),
    )


def exclusions(text: str | None) -> FrozenList[str] | None:
    return rust_shell.exclusions(optional(decode_json, text, Sequence[str]))
