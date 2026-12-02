lazy from collections.abc import Sequence

from ordered import FrozenList

from checks.base.values import (
    Inputs,
    Outcome,
    Request,
    operands,
    summarized,
    text,
)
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

RUN_MAIN = "runMain"
CREATE_ROOT = "createRoot"
LIMIT = 1


def beyond(items: Sequence[Entry], scope: str, call: str) -> FrozenList[str]:
    return FrozenList(
        f"{item.path}:{item.line}: {scope} calls {call} {len(items)} times (limit {LIMIT})"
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


def runtime(package: Package, items: Sequence[Entry]) -> FrozenList[str]:
    folder = package.folder or "."
    name = "NodeRuntime.runMain"
    if not items and not package.library:
        return FrozenList((
            f"{manifest(package.folder)}: {folder} requires one {name}",
        ))
    return beyond(items, folder, name)


def react(package: Package, items: Sequence[Entry]) -> FrozenList[str]:
    folder = package.folder or "."
    if not items:
        return FrozenList((
            f"{manifest(package.folder)}: {folder} requires one createRoot",
        ))
    return beyond(items, folder, CREATE_ROOT) + FrozenList(
        f"{item.path}:{item.line}: render RegistryProvider around the app"
        for item in items
        if not item.provider
    )


def folders(manifests: Sequence[str]) -> FrozenList[str]:
    return FrozenList(
        "" if path == "package.json" else path.removesuffix("/package.json")
        for path in manifests
    )


def request(arguments: Sequence[str], _inputs: Inputs) -> Request:
    return Request(operands(arguments))


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    measures, *manifests = operands(arguments)
    measured = records(text(inputs.texts, measures))
    items = entries(measured)
    issues: list[str] = [
        f"{item.path}: {item.error}"
        for item in measured
        if isinstance(item, Failure) and item.layer in OUTER_LAYERS
    ]
    for folder in folders(manifests):
        package = package_at(inputs.texts, folder)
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
    return summarized(issues, f"{mains} {RUN_MAIN}, {roots} {CREATE_ROOT}")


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
