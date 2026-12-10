from typing import Final, assert_never
lazy from collections.abc import Iterator, Mapping

from checks.base.exceptions import Issue
from checks.base.schema import EMPTY_MAPPING, Malformed, Wanted, decoded
from checks.base.values import text
from checks.rules.repository.drift import (
    Configuration,
    Snapshot,
    drift,
    missing,
    present,
    refusal,
)
from standards_runtime.collections import FrozenList
from standards_runtime.results import Err, Ok, Result, collected
lazy from checks.base.comments import Source

from standards_rust.rules.catalog import RUST_RULES
from standards_rust.rules.clippy import CLIPPY, ClippyPayload, clippy_config
from standards_rust.rules.policy import source_issues, test_module_issues
from standards_rust.rules.rust_config import (
    CARGO_CONFIG,
    CARGO_MANIFEST,
    MUTANTS_CONFIG,
    NEXTEST_CONFIG,
    cargo_lints,
    nextest_retries,
    proptest_cases,
)
from standards_rust.rules.rust_syntax import assertion_issues, type_issues
lazy from standards_rust.rules.rust_config import CargoLints, Lint, LintLevel

ALLOW_RANK: Final = 0
DENY_RANK: Final = 2
PROPTEST_CASES: Final = 16

RUST_FILES: Final = FrozenList((
    "Cargo.toml",
    "clippy.toml",
    ".clippy.toml",
    ".cargo/mutants.toml",
    ".cargo/config.toml",
    ".config/nextest.toml",
))


def level(value: Lint) -> LintLevel:
    return value if isinstance(value, str) else value.get("level")


def rank(level: LintLevel) -> int:
    match level:
        case "allow":
            return ALLOW_RANK
        case "warn" | "expect":
            return 1
        case "deny":
            return DENY_RANK
        case "forbid":
            return 3
        case _:
            assert_never(level)


def priority(value: Lint) -> int:
    return value.get("priority", 0) if isinstance(value, Mapping) else 0


def overridden(lints: Mapping[str, Lint], *, value: Lint) -> bool:
    return any(
        rank(level(other)) > ALLOW_RANK and priority(other) > priority(value)
        for other in lints.values()
    )


def rust_lint_problem(
    key: str, *, value: Lint, setting: Lint | None, actual: Mapping[str, Lint]
) -> Iterator[Issue]:
    needed = rank(level(value))
    current = rank(level(setting)) if setting is not None else None
    if needed == ALLOW_RANK and (
        setting is None
        or current != needed
        or overridden(actual, value=setting)
    ):
        yield drift(
            "Cargo.toml",
            key=key,
            problem=f"{key} is stricter than the standard's `allow`",
            fix="set it to `allow`, at a priority no lower than any stricter entry",
        )
    elif current is None or current < needed:
        yield drift(
            "Cargo.toml",
            key=key,
            problem=f"{key} is weaker than `{level(value)}`",
            fix=f"set it to `{level(value)}`",
        )


def rust_lint_drift(
    standard: CargoLints, *, project: CargoLints
) -> Iterator[Issue]:
    for group, wanted, actual in (
        (
            "rust",
            standard.get("rust", EMPTY_MAPPING),
            project.get("rust", EMPTY_MAPPING),
        ),
        (
            "clippy",
            standard.get("clippy", EMPTY_MAPPING),
            project.get("clippy", EMPTY_MAPPING),
        ),
    ):
        key = f"lints.{group}"
        for name, value in wanted.items():
            yield from rust_lint_problem(
                f"{key}.{name}",
                value=value,
                setting=actual.get(name),
                actual=actual,
            )
        yield from (
            drift(
                "Cargo.toml",
                key=f"{key}.{name}",
                problem=f"{key}.{name} relaxes a lint",
                fix="remove it",
            )
            for name, value in actual.items()
            if name not in wanted and rank(level(value)) < DENY_RANK
        )


def clippy_drift(
    standard: ClippyPayload, *, project: ClippyPayload
) -> Iterator[Issue]:
    wanted_config = clippy_config(standard)
    actual_config = clippy_config(project)
    for key, wanted, actual in (
        (
            "disallowed-types",
            wanted_config.disallowed_types,
            actual_config.disallowed_types,
        ),
        (
            "disallowed-methods",
            wanted_config.disallowed_methods,
            actual_config.disallowed_methods,
        ),
        (
            "disallowed-macros",
            wanted_config.disallowed_macros,
            actual_config.disallowed_macros,
        ),
    ):
        yield from missing(
            "clippy.toml",
            key=key,
            standard=FrozenList(entry.path for entry in wanted),
            project=FrozenList(entry.path for entry in actual),
        )


CONFIG: Final = "packages/rust/config"
CARGO_FRAGMENT: Final = f"{CONFIG}/Cargo.fragment.toml"
CLIPPY_STANDARD: Final = f"{CONFIG}/clippy.toml"
MUTANTS: Final = ".cargo/mutants.toml"
NEXTEST: Final = ".config/nextest.toml"
CARGO_SETTINGS: Final = ".cargo/config.toml"


def project_clippy(snapshot: Snapshot) -> str | None:
    return snapshot.project.get(
        "clippy.toml", snapshot.project.get(".clippy.toml")
    )


def rust_wanted(snapshot: Snapshot) -> FrozenList[Wanted]:
    clippy = project_clippy(snapshot)
    return FrozenList((
        Wanted(
            schema=CARGO_MANIFEST,
            text=snapshot.standards.get(CARGO_FRAGMENT) or "",
        ),
        Wanted(
            schema=CARGO_MANIFEST, text=snapshot.project.get("Cargo.toml") or ""
        ),
        Wanted(
            schema=CLIPPY, text=snapshot.standards.get(CLIPPY_STANDARD) or ""
        ),
        *((Wanted(schema=CLIPPY, text=clippy),) if clippy is not None else ()),
        Wanted(
            schema=MUTANTS_CONFIG, text=text(snapshot.project, path=MUTANTS)
        ),
        Wanted(schema=NEXTEST_CONFIG, text=snapshot.project.get(NEXTEST) or ""),
        Wanted(
            schema=CARGO_CONFIG, text=snapshot.project.get(CARGO_SETTINGS) or ""
        ),
    ))


def lint_drift(snapshot: Snapshot) -> Result[FrozenList[Issue], Malformed]:
    fragment = decoded(
        snapshot.records,
        schema=CARGO_MANIFEST,
        source=snapshot.standards.get(CARGO_FRAGMENT) or "",
    )
    if isinstance(fragment, Err):
        return fragment
    manifest = decoded(
        snapshot.records,
        schema=CARGO_MANIFEST,
        source=snapshot.project.get("Cargo.toml") or "",
    )
    if isinstance(manifest, Err):
        return manifest
    lints = cargo_lints(manifest.value)
    return Ok(
        value=FrozenList(
            rust_lint_drift(cargo_lints(fragment.value), project=lints)
            if lints
            else ()
        )
    )


def clippy_drifts(snapshot: Snapshot) -> Result[FrozenList[Issue], Malformed]:
    standard = decoded(
        snapshot.records,
        schema=CLIPPY,
        source=snapshot.standards.get(CLIPPY_STANDARD) or "",
    )
    if isinstance(standard, Err):
        return standard
    clippy = project_clippy(snapshot)
    if clippy is None:
        return Ok(value=FrozenList())
    project = decoded(snapshot.records, schema=CLIPPY, source=clippy)
    if isinstance(project, Err):
        return project
    return Ok(
        value=FrozenList(clippy_drift(standard.value, project=project.value))
    )


def mutants_drift(snapshot: Snapshot) -> Result[FrozenList[Issue], Malformed]:
    mutants = decoded(
        snapshot.records,
        schema=MUTANTS_CONFIG,
        source=text(snapshot.project, path=MUTANTS),
    )
    if isinstance(mutants, Err):
        return mutants
    return Ok(
        value=FrozenList(
            present(
                MUTANTS,
                data=mutants.value,
                keys=FrozenList((
                    "exclude_globs",
                    "exclude_re",
                    "examine_globs",
                    "examine_re",
                )),
                prefix="mutants",
            )
        )
    )


def nextest_drift(snapshot: Snapshot) -> Result[FrozenList[Issue], Malformed]:
    nextest = decoded(
        snapshot.records,
        schema=NEXTEST_CONFIG,
        source=snapshot.project.get(NEXTEST) or "",
    )
    if isinstance(nextest, Err):
        return nextest
    if not nextest_retries(nextest.value):
        return Ok(value=FrozenList())
    return Ok(
        value=FrozenList((
            Issue(
                path=NEXTEST,
                message=(
                    "retries hide failing tests; fix: remove them and make each"
                    " test deterministic, or, if one can't be, a `flaky`"
                    " exception naming it with its reason"
                ),
                rule="drift:nextest.retries",
            ),
        ))
    )


def proptest_drift(snapshot: Snapshot) -> Result[FrozenList[Issue], Malformed]:
    settings = decoded(
        snapshot.records,
        schema=CARGO_CONFIG,
        source=snapshot.project.get(CARGO_SETTINGS) or "",
    )
    if isinstance(settings, Err):
        return settings
    match proptest_cases(settings.value):
        case Ok(value=int() as cases) if cases < PROPTEST_CASES:
            return Ok(
                value=FrozenList((
                    drift(
                        CARGO_SETTINGS,
                        key="env.PROPTEST_CASES",
                        problem=f"PROPTEST_CASES is below {PROPTEST_CASES}",
                        fix=f"set it to at least {PROPTEST_CASES}",
                    ),
                ))
            )
        case Err(error=uncounted):
            return Ok(
                value=FrozenList((
                    refusal(
                        CARGO_SETTINGS,
                        problem=uncounted.message,
                        fix=f"set it to a whole number of at least {PROPTEST_CASES}",
                    ),
                ))
            )
        case _:
            return Ok(value=FrozenList())


RUST_DRIFTS: Final = (
    lint_drift,
    clippy_drifts,
    mutants_drift,
    nextest_drift,
    proptest_drift,
)


def rust_drift(snapshot: Snapshot) -> Result[FrozenList[Issue], Malformed]:
    found = collected(part(snapshot) for part in RUST_DRIFTS)
    if isinstance(found, Err):
        return found
    return Ok(
        value=FrozenList(issue for issues in found.value for issue in issues)
    )


def rust_sources(
    snapshot: Snapshot, *, parsed: Mapping[str, Source]
) -> Iterator[Issue]:
    standard = decoded(
        snapshot.records,
        schema=CLIPPY,
        source=snapshot.standards.get(CLIPPY_STANDARD) or "",
    )
    if isinstance(standard, Err):
        return
    bans = clippy_config(standard.value)
    yield from source_issues(parsed)
    yield from type_issues(parsed, bans=bans.disallowed_types)
    yield from assertion_issues(parsed)
    yield from test_module_issues(parsed)


RUST: Final = Configuration(
    extensions=FrozenList((".rs",)),
    project=RUST_FILES,
    standards=FrozenList((CARGO_FRAGMENT, CLIPPY_STANDARD)),
    rules=RUST_RULES,
    rule_folders=FrozenList((
        f"{CONFIG}/rules/rules",
        f"{CONFIG}/rules-core/rules",
    )),
)
