from typing import Final
lazy from collections.abc import Iterator, Mapping

from checks.base.exceptions import Issue
from checks.base.schema import EMPTY_MAPPING, Records, Wanted, accepted, decoded
from checks.base.values import required, text
from checks.rules.repository.drift import (
    Configuration,
    Snapshot,
    drift,
    missing,
    present,
    refusal,
)
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.results import Err, Ok
lazy from checks.base.comments import Source

from standards_rust.rules.catalog import RUST_RULES
from standards_rust.rules.clippy import CLIPPY, clippy_config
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
RANKS: Final = FrozenOrderedDict({
    "allow": ALLOW_RANK,
    "warn": 1,
    "expect": 1,
    "deny": DENY_RANK,
    "forbid": 3,
})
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


def priority(value: Lint) -> int:
    return value.get("priority", 0) if isinstance(value, Mapping) else 0


def overridden(lints: Mapping[str, Lint], *, value: Lint) -> bool:
    return any(
        required(RANKS, key=level(other)) > ALLOW_RANK
        and priority(other) > priority(value)
        for other in lints.values()
    )


def rust_lint_problem(
    key: str, *, value: Lint, setting: Lint | None, actual: Mapping[str, Lint]
) -> Iterator[Issue]:
    needed = required(RANKS, key=level(value))
    current = RANKS.get(level(setting)) if setting is not None else None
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
            if name not in wanted
            and required(RANKS, key=level(value)) < DENY_RANK
        )


def clippy_drift(
    standard_source: str | None, *, project_source: str, records: Records
) -> Iterator[Issue]:
    standard = clippy_config(
        accepted(records, schema=CLIPPY, source=standard_source or "")
    )
    project = clippy_config(
        accepted(records, schema=CLIPPY, source=project_source)
    )
    for key, wanted, actual in (
        (
            "disallowed-types",
            standard.disallowed_types,
            project.disallowed_types,
        ),
        (
            "disallowed-methods",
            standard.disallowed_methods,
            project.disallowed_methods,
        ),
        (
            "disallowed-macros",
            standard.disallowed_macros,
            project.disallowed_macros,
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


def rust_drift(snapshot: Snapshot) -> Iterator[Issue]:
    fragment = cargo_lints(
        accepted(
            snapshot.records,
            schema=CARGO_MANIFEST,
            source=snapshot.standards.get(CARGO_FRAGMENT) or "",
        )
    )
    if lints := cargo_lints(
        accepted(
            snapshot.records,
            schema=CARGO_MANIFEST,
            source=snapshot.project.get("Cargo.toml") or "",
        )
    ):
        yield from rust_lint_drift(fragment, project=lints)
    clippy = project_clippy(snapshot)
    if clippy is not None:
        yield from clippy_drift(
            snapshot.standards.get(CLIPPY_STANDARD),
            project_source=clippy,
            records=snapshot.records,
        )
    yield from present(
        MUTANTS,
        data=accepted(
            snapshot.records,
            schema=MUTANTS_CONFIG,
            source=text(snapshot.project, path=MUTANTS),
        ),
        keys=FrozenList((
            "exclude_globs",
            "exclude_re",
            "examine_globs",
            "examine_re",
        )),
        prefix="mutants",
    )
    if nextest_retries(
        accepted(
            snapshot.records,
            schema=NEXTEST_CONFIG,
            source=snapshot.project.get(NEXTEST) or "",
        )
    ):
        yield Issue(
            path=NEXTEST,
            message=(
                "retries hide failing tests; fix: remove them and make each test"
                " deterministic, or, if one can't be, a `flaky` exception naming"
                " it with its reason"
            ),
            rule="drift:nextest.retries",
        )
    match proptest_cases(
        accepted(
            snapshot.records,
            schema=CARGO_CONFIG,
            source=snapshot.project.get(CARGO_SETTINGS) or "",
        )
    ):
        case Ok(value=int() as cases) if cases < PROPTEST_CASES:
            yield drift(
                CARGO_SETTINGS,
                key="env.PROPTEST_CASES",
                problem=f"PROPTEST_CASES is below {PROPTEST_CASES}",
                fix=f"set it to at least {PROPTEST_CASES}",
            )
        case Err(error=uncounted):
            yield refusal(
                CARGO_SETTINGS,
                problem=uncounted.message,
                fix=f"set it to a whole number of at least {PROPTEST_CASES}",
            )
        case _:
            return


def rust_sources(
    snapshot: Snapshot, *, parsed: Mapping[str, Source]
) -> Iterator[Issue]:
    standard = snapshot.standards.get(CLIPPY_STANDARD, "")
    bans = clippy_config(
        decoded(snapshot.records, schema=CLIPPY, source=standard)
    )
    yield from source_issues(parsed)
    yield from type_issues(parsed, bans=bans.disallowed_types)
    yield from assertion_issues(parsed)
    yield from test_module_issues(parsed)


RUST: Final = Configuration(
    extensions=FrozenList((".rs",)),
    project=RUST_FILES,
    standards=FrozenList((CARGO_FRAGMENT, CLIPPY_STANDARD)),
    rules=RUST_RULES,
    rule_folder=f"{CONFIG}/rules/rules",
)
