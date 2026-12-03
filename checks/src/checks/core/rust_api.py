from dataclasses import dataclass
lazy from collections.abc import Iterator, Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.core.cargo import (
    CargoMetadata,
    is_library,
    metadata_at,
    metadata_document,
)
from checks.core.exceptions import (
    API,
    EXCEPTIONS,
    EXCEPTIONS_FILE,
    exceptions_in,
)
from checks.core.rustdoc import (
    Crate,
    FunctionPointer,
    Item,
    TraitBound,
    TraitObject,
    UnsupportedFormat,
    crate_wanted,
    read_crate,
)
from checks.core.stale import Finding as ExceptionFinding
from checks.core.stale import stale_issues
from checks.core.values import (
    Inputs,
    Outcome,
    Request,
    operands,
    posix,
    summarized,
)

ALLOWED = FrozenOrderedSet((
    "core::borrow::Borrow",
    "core::clone::Clone",
    "core::cmp::Eq",
    "core::cmp::Ord",
    "core::cmp::PartialEq",
    "core::cmp::PartialOrd",
    "core::convert::AsRef",
    "core::convert::From",
    "core::convert::Into",
    "core::convert::TryFrom",
    "core::convert::TryInto",
    "core::default::Default",
    "core::fmt::Debug",
    "core::fmt::Display",
    "core::hash::Hash",
    "core::marker::Copy",
    "core::marker::Send",
    "core::marker::Sized",
    "core::marker::Sync",
))
ONLY_DATA = (
    "; fix: take the plain values it would give, and keep the trait, closure"
    " or future in the shell, or, if it can't apply, an `api` exception with"
    " its reason"
)


@dataclass(frozen=True, slots=True)
class Finding:
    path: str
    line: int
    message: str = ""
    rule: str = ""


def problems(item: Item, crate: Crate) -> Iterator[str]:
    if item.async_function:
        yield "is async"
    for effect in item.effects:
        match effect:
            case TraitObject(traits):
                names = ", ".join(map(crate.trait_name, traits))
                yield f"takes a trait object `dyn {names}`"
            case FunctionPointer():
                yield "takes a function pointer"
            case TraitBound(trait):
                name = crate.trait_name(trait)
                if name not in ALLOWED:
                    yield f"is bounded by `{name}`"


def crate_findings(crate: Crate | UnsupportedFormat) -> Iterator[Finding]:
    if isinstance(crate, UnsupportedFormat):
        version = crate.version
        message = (
            f"rustdoc JSON format {version} is untested; fix: check"
            f" rustdoc.py against it and add {version} to FORMATS"
        )
        yield Finding("rustdoc.py", 0, message)
        return
    for item in crate.items:
        for message in dict.fromkeys(problems(item, crate)):
            yield Finding(
                item.path, item.line, f"`{item.name}` {message}{ONLY_DATA}", API
            )


def documents(
    metadata: CargoMetadata, packages: Sequence[str]
) -> FrozenList[str]:
    if metadata.target_directory is None:
        return FrozenList()
    folder = f"{posix(metadata.target_directory)}/doc"
    return FrozenList(
        f"{folder}/{target.name.replace('-', '_')}.json"
        for package in metadata.packages
        if package.name in packages
        for target in package.targets
        if target.name is not None and is_library(target)
    )


def request(arguments: Sequence[str], inputs: Inputs) -> Request:
    metadata_path, *packages = operands(arguments)
    decoding = FrozenList((EXCEPTIONS_FILE, metadata_document(metadata_path)))
    if metadata_path not in inputs.texts:
        return Request(
            FrozenList((EXCEPTIONS, metadata_path)), documents=decoding
        )
    crates = documents(metadata_at(inputs, metadata_path), packages)
    return Request(
        FrozenList((EXCEPTIONS, metadata_path, *crates)),
        documents=decoding,
        wanted=FrozenList(
            wanted
            for crate in crates
            for wanted in crate_wanted(inputs.texts.get(crate), inputs.records)
        ),
    )


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    exceptions = exceptions_in(inputs)
    metadata_path, *packages = operands(arguments)
    metadata = metadata_at(inputs, metadata_path)
    crates = FrozenList(
        read_crate(inputs.texts.get(document), inputs.records)
        for document in documents(metadata, packages)
    )
    findings = FrozenOrderedSet(
        finding for crate in crates for finding in crate_findings(crate)
    )
    stale = (
        stale_issues(
            FrozenList(
                entry for entry in exceptions.entries if entry.rule == API
            ),
            FrozenList(
                ExceptionFinding(finding.path, finding.rule)
                for finding in findings
            ),
        )
        if "--completed" in arguments
        and crates
        and all(isinstance(crate, Crate) for crate in crates)
        else FrozenList()
    )
    return summarized(
        FrozenList(
            f"{finding.path}:{finding.line}: {finding.message}"
            for finding in sorted(
                findings, key=lambda f: (f.path, f.line, f.message)
            )
            if not exceptions.covers(finding.rule, finding.path)
        )
        + FrozenList(f"{issue.path}: {issue.message}" for issue in stale)
    )
