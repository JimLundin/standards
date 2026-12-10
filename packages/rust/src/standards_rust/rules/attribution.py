from dataclasses import field
from pathlib import PurePosixPath
from typing import Final, assert_never, final
lazy from collections.abc import Mapping, Sequence

from checks.base.schema import Malformed, all_decoded
from checks.base.stale import STALE
from checks.base.values import DRIVE, Finding, Verdict, normalized, required
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Err, Ok
lazy from checks.base.markup import XmlElement
lazy from checks.base.schema import Records

from standards_rust.rules.cargo import (
    Artifact,
    CargoMetadata,
    CompilerMessage,
    Package,
    cargo_records,
    dependents,
    owner,
    relative,
    workspace,
)

TESTS: Final = FrozenOrderedSet(("test",))
ANALYSES: Final = FrozenOrderedSet(("core", "api"))
REACHED_ONLY_WHERE_BUILT: Final = FrozenOrderedSet(("lint", "core"))
FOUND_WHERE_OWNED: Final = FrozenOrderedSet(("mutation",))
TEST_FAILURES: Final = FrozenOrderedSet(("failure", "error"))
ERROR: Final = "error"


@final
@record
class Evidence:
    built: str = ""
    records: Records = field(default_factory=FrozenOrderedDict)
    findings: Sequence[Finding] | None = None
    tests: XmlElement | None = None
    undocumented: Sequence[str] = ()


def owners(
    paths: Sequence[str], *, root: str, packages: Sequence[Package]
) -> FrozenOrderedDict[str, str] | None:
    inside = FrozenOrderedDict(
        (path, relative(path, root=root)) for path in paths
    )
    found = FrozenOrderedDict(
        (path, owner(place, packages=packages))
        for path, place in inside.items()
        if not outside(place)
    )
    if len(found) != len(inside) or None in found.values():
        return None
    return FrozenOrderedDict(
        (path, package.name) for path, package in found.items() if package
    )


def outside(path: str) -> bool:
    return (
        PurePosixPath(path).is_absolute()
        or path.startswith("../")
        or DRIVE.match(path) is not None
    )


def compiled(
    evidence: Evidence,
) -> FrozenList[Artifact | CompilerMessage] | Malformed:
    found = all_decoded(
        FrozenList(cargo_records(evidence.built, records=evidence.records))
    )
    if isinstance(found, Err):
        return found.error
    return found.value


def built_packages(
    records: Sequence[Artifact | CompilerMessage],
    *,
    packages: Sequence[Package],
    root: str,
) -> FrozenOrderedSet[str]:
    manifests = FrozenOrderedDict(
        (f"{package.path}/Cargo.toml".removeprefix("/"), package.name)
        for package in packages
    )
    return FrozenOrderedSet(
        name
        for artifact in records
        if isinstance(artifact, Artifact)
        if (name := manifests.get(relative(artifact.manifest_path, root=root)))
        is not None
    )


def failed_targets(
    records: Sequence[Artifact | CompilerMessage],
) -> FrozenList[str]:
    return FrozenList(
        record.target.src_path
        for record in records
        if isinstance(record, CompilerMessage) and record.message.level == ERROR
    )


def found_paths(findings: Sequence[Finding]) -> FrozenList[str] | None:
    if any(
        finding.rule == STALE or finding.path is None for finding in findings
    ):
        return None
    return FrozenList(finding.path for finding in findings if finding.path)


def binary_package(binary: str) -> str:
    package, _, _ = binary.partition("::")
    return package


def failed_case(case: XmlElement) -> bool:
    failures = (child.tag in TEST_FAILURES for child in case.children)
    return case.tag == "testcase" and any(failures)


def tests_failed(
    report: XmlElement | None, *, packages: Sequence[Package]
) -> FrozenOrderedSet[str] | None:
    if report is None:
        return None
    members = FrozenOrderedSet(package.name for package in packages)
    binaries = FrozenOrderedSet(
        binary_package(suite.attribute("name"))
        for suite in report.children
        if suite.tag == "testsuite"
        for case in suite.children
        if failed_case(case)
    )
    return None if any(name not in members for name in binaries) else binaries


def unbuilt(
    records: Sequence[Artifact | CompilerMessage],
    *,
    packages: Sequence[Package],
    root: str,
) -> FrozenOrderedSet[str]:
    built = built_packages(records, packages=packages, root=root)
    return FrozenOrderedSet(
        package.name for package in packages if package.name not in built
    )


def analysed(
    check: str, *, evidence: Evidence, packages: Sequence[Package], root: str
) -> FrozenOrderedSet[str] | Malformed | None:
    records = compiled(evidence)
    if isinstance(records, Malformed):
        return records
    findings = evidence.findings if check in ANALYSES else ()
    paths = found_paths(findings) if findings is not None else None
    targets = failed_targets(records)
    named = (
        owners((*targets, *paths), root=root, packages=packages)
        if paths is not None
        else None
    )
    if named is None:
        return None
    broken = FrozenOrderedSet(evidence.undocumented) | FrozenOrderedSet(
        required(named, key=path) for path in targets
    )
    failing = dependents(broken, packages=packages) | FrozenOrderedSet(
        required(named, key=path) for path in paths or ()
    )
    if check not in REACHED_ONLY_WHERE_BUILT:
        return failing
    return failing | unbuilt(records, packages=packages, root=root)


def owning(
    paths: Sequence[str], *, root: str, packages: Sequence[Package]
) -> FrozenOrderedSet[str] | None:
    named = owners(paths, root=root, packages=packages)
    return (
        FrozenOrderedSet(required(named, key=path) for path in paths)
        if named is not None
        else None
    )


def found_in(
    findings: Sequence[Finding], *, packages: Sequence[Package], root: str
) -> FrozenOrderedSet[str] | None:
    paths = found_paths(findings)
    return (
        owning(paths, root=root, packages=packages)
        if paths is not None
        else None
    )


def failed_or_unreached(
    check: str, *, evidence: Evidence, metadata: CargoMetadata
) -> FrozenOrderedSet[str] | Malformed | None:
    match found := workspace(metadata):
        case Ok(value=packages):
            return failed_among(
                check, evidence=evidence, packages=packages, root=metadata.root
            )
        case Err():
            return None
        case _:
            assert_never(found)


def failed_among(
    check: str, *, evidence: Evidence, packages: Sequence[Package], root: str
) -> FrozenOrderedSet[str] | Malformed | None:
    if check in TESTS:
        return tests_failed(evidence.tests, packages=packages)
    found = evidence.findings
    if check in FOUND_WHERE_OWNED:
        return (
            found_in(found, packages=packages, root=normalized(root))
            if found is not None
            else None
        )
    return (
        analysed(
            check, evidence=evidence, packages=packages, root=normalized(root)
        )
        if check in ANALYSES | REACHED_ONLY_WHERE_BUILT
        else None
    )


def unfinished(statuses: Mapping[str, int]) -> FrozenList[str]:
    return FrozenList(name for name, status in statuses.items() if status)


def analysis_findings(checked: Verdict | None) -> Sequence[Finding] | None:
    if checked is None:
        return None
    finished = checked.status == "passed" or bool(checked.findings)
    return checked.findings if finished else None


def passed(
    check: str,
    *,
    status: str,
    evidence: Evidence,
    selected: Sequence[str],
    metadata: CargoMetadata,
) -> FrozenList[str] | Malformed:
    if status == "0":
        return FrozenList(selected)
    failing = failed_or_unreached(check, evidence=evidence, metadata=metadata)
    if isinstance(failing, Malformed):
        return failing

    if failing is None or not any(name in failing for name in selected):
        return FrozenList()
    return FrozenList(name for name in selected if name not in failing)
