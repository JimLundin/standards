lazy from collections.abc import Sequence

from ordered.types import FrozenList

from checks.base.stale import reported
from checks.base.values import Finding, Outcome
from checks.rules.typescript.typescript_layers import (
    OUTER_LAYERS,
    Layer,
    Package,
    manifest,
    package_at,
)
from checks.rules.typescript.typescript_measure import (
    Entry,
    Failure,
    entries,
    records,
)
lazy from checks.base.package_json import Manifests
lazy from checks.base.schema import Records

RUN_MAIN = "runMain"
CREATE_ROOT = "createRoot"
LIMIT = 1
ENTRY = "entry"


def beyond(
    items: Sequence[Entry], scope: str, call: str
) -> FrozenList[Finding]:
    return FrozenList(
        Finding(
            ENTRY,
            f"{scope} calls {call} {len(items)} times (limit {LIMIT})",
            item.path,
            item.line,
        )
        for item in items
        if len(items) > LIMIT
    )


def in_package(
    items: Sequence[Entry], package: Package, call: str
) -> FrozenList[Entry]:
    return FrozenList(
        item
        for item in items
        if item.root == (package.folder or ".") and item.entry == call
    )


def runtime(package: Package, items: Sequence[Entry]) -> FrozenList[Finding]:
    folder = package.folder or "."
    name = "NodeRuntime.runMain"
    if not items and not package.library:
        return FrozenList((
            Finding(
                ENTRY, f"{folder} requires one {name}", manifest(package.folder)
            ),
        ))
    return beyond(items, folder, name)


def react(package: Package, items: Sequence[Entry]) -> FrozenList[Finding]:
    folder = package.folder or "."
    if not items:
        return FrozenList((
            Finding(
                ENTRY,
                f"{folder} requires one createRoot",
                manifest(package.folder),
            ),
        ))
    return beyond(items, folder, CREATE_ROOT) + FrozenList(
        Finding(
            ENTRY,
            "render RegistryProvider around the app",
            item.path,
            item.line,
        )
        for item in items
        if not item.provider
    )


def folders(manifests: Sequence[str]) -> FrozenList[str]:
    return FrozenList(
        "" if path == "package.json" else path.removesuffix("/package.json")
        for path in manifests
    )


def run(measures: str, manifests: Manifests, known: Records) -> Outcome:
    measured = records(measures, known)
    items = entries(measured)
    issues: list[Finding] = [
        Finding(ENTRY, item.error, item.path)
        for item in measured
        if isinstance(item, Failure) and item.layer in OUTER_LAYERS
    ]
    for folder in folders(FrozenList(manifests)):
        package = package_at(manifests, folder)
        if isinstance(package, Package):
            match package.layer:
                case Layer.CORE:
                    continue
                case Layer.SHELL:
                    issues.extend(
                        runtime(package, in_package(items, package, RUN_MAIN))
                    )
                case Layer.UI:
                    issues.extend(
                        react(package, in_package(items, package, CREATE_ROOT))
                    )
    mains = sum(item.entry == RUN_MAIN for item in items)
    roots = sum(item.entry == CREATE_ROOT for item in items)
    return reported(
        issues, passing=f"{mains} {RUN_MAIN}, {roots} {CREATE_ROOT}"
    )


def mounts(items: Sequence[Entry]) -> FrozenList[str]:
    roots = FrozenList(
        item
        for item in items
        if item.layer == Layer.UI and item.entry == CREATE_ROOT
    )
    return FrozenList(
        item.path
        for item in roots
        if item.provider
        and sum(other.root == item.root for other in roots) == LIMIT
    )
