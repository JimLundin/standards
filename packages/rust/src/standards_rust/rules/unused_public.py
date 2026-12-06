from dataclasses import dataclass
from enum import Enum
from pathlib import PurePosixPath
lazy from collections.abc import Iterator, Mapping, Sequence

from checks.base.stale import Finding as ExceptionFinding
from checks.base.stale import reported, stale_issues
from checks.base.values import Finding as Reported
from checks.base.values import Outcome, Verdict, required
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
lazy from checks.base.exceptions import Exceptions

from standards_rust.rules.catalog import UNUSED_PUBLIC
from standards_rust.rules.public_items import PublicItem, UnreadDocument
from standards_rust.rules.scip import Document, Occurrence, Symbol, base
from standards_rust.rules.scip import symbol as parsed

TEST_FOLDERS = FrozenOrderedSet(("tests", "benches"))
NOT_STARTED = 127
UNKNOWN_BINARY = "Unknown binary 'rust-analyzer'"
NO_CARGO = Verdict("skipped", "cargo not installed", "install cargo")
NO_ANALYZER = Verdict(
    "skipped",
    "rust-analyzer not installed",
    "rustup component add rust-analyzer",
)
NO_LIBRARIES = Verdict("passed", "no unpublished libraries")
UNINDEXED = Verdict(
    "failed",
    (
        "rust-analyzer could not index the workspace, or rustdoc could not"
        " document a library; see the log"
    ),
)


class Use(Enum):
    OUTSIDE = "outside"
    INSIDE = "inside"
    NONE = "none"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class Library:
    package: str
    root: str
    items: FrozenList[PublicItem] | UnreadDocument


@dataclass(frozen=True, slots=True)
class Reference:
    package: str
    path: str
    occurrence: Occurrence


type Grouped[K] = FrozenOrderedDict[K, FrozenList[str]]


def compact(text: str) -> str:
    return "".join(text.split())


def in_tests(path: str, root: str) -> bool:
    inner = PurePosixPath(path)
    if root and inner.is_relative_to(root):
        inner = inner.relative_to(root)
    folders = FrozenOrderedSet(inner.parent.parts)
    return bool(TEST_FOLDERS & folders)


def package_of(roots: Mapping[str, str], path: str) -> str:
    file = PurePosixPath(path)
    found = (
        (len(PurePosixPath(root).parts), package)
        for package, root in roots.items()
        if not root or file.is_relative_to(root)
    )
    _, package = max(found, default=(0, ""))
    return package


def grouped[K](pairs: Sequence[tuple[K, str]]) -> Grouped[K]:
    found: dict[K, dict[str, None]] = {}
    for key, value in pairs:
        _ = found.setdefault(key, {}).setdefault(value, None)
    return FrozenOrderedDict(
        (key, FrozenList(values)) for key, values in found.items()
    )


@dataclass(frozen=True, slots=True)
class Workspace:
    roots: FrozenOrderedDict[str, str]
    texts: FrozenOrderedDict[str, str]
    symbols: FrozenOrderedDict[str, Symbol]
    references: FrozenOrderedDict[str, FrozenList[Reference]]
    definitions: Grouped[tuple[str, int]]
    named: Grouped[str]
    implementers: Grouped[str]

    def symbol(self, name: str) -> Symbol:
        return required(self.symbols, name)

    def uses(self, name: str) -> FrozenList[Reference]:
        return FrozenList(
            reference
            for reference in self.references.get(name, FrozenList())
            if not reference.occurrence.defines
            and not reference.occurrence.imports
            and not in_tests(
                reference.path, self.roots.get(reference.package, "")
            )
        )

    def called(self, reference: Reference, name: str) -> bool:
        lines = self.texts.get(reference.path, "").splitlines()
        line = next(iter(lines[reference.occurrence.line :]), "")
        start = reference.occurrence.column + len(self.symbol(name).name)
        return line[start:].lstrip().startswith("(")

    def constructions(self, name: str) -> FrozenList[Reference]:
        return FrozenList(
            reference
            for reference in self.uses(name)
            if self.called(reference, name)
        )


def listed_references(
    documents: Sequence[Document], roots: Mapping[str, str]
) -> FrozenOrderedDict[str, FrozenList[Reference]]:
    found: dict[str, list[Reference]] = {}
    for document in documents:
        package = package_of(roots, document.path)
        for occurrence in document.occurrences:
            found.setdefault(occurrence.symbol, []).append(
                Reference(package, document.path, occurrence)
            )
    return FrozenOrderedDict(
        (name, FrozenList(listed)) for name, listed in found.items()
    )


def implementing_packages(
    symbols: Mapping[str, Symbol], references: Mapping[str, Sequence[Reference]]
) -> Grouped[str]:
    return grouped(
        FrozenList(
            (base(implementation.trait), reference.package)
            for name, found in symbols.items()
            if (implementation := found.implementation) is not None
            and implementation.trait
            for reference in references.get(name, ())
            if reference.occurrence.defines
        )
    )


def workspace(
    documents: Sequence[Document],
    roots: FrozenOrderedDict[str, str],
    texts: FrozenOrderedDict[str, str],
) -> Workspace:
    symbols = FrozenOrderedDict(
        (occurrence.symbol, found)
        for document in documents
        for occurrence in document.occurrences
        if (found := parsed(occurrence.symbol)) is not None
    )
    references = listed_references(documents, roots)
    definitions = grouped(
        FrozenList(
            ((document.path, occurrence.line), occurrence.symbol)
            for document in documents
            for occurrence in document.occurrences
            if occurrence.defines and occurrence.symbol in symbols
        )
    )
    return Workspace(
        roots,
        texts,
        symbols,
        references,
        definitions,
        grouped(
            FrozenList((found.name, name) for name, found in symbols.items())
        ),
        implementing_packages(symbols, references),
    )


def owner_matches(item: PublicItem, found: Symbol) -> bool:
    implementation = found.implementation
    if item.trait_item or implementation is None:
        return implementation is None and (
            not item.owner or found.owner == item.owner
        )
    if implementation.trait:
        return False
    if "<" in item.owner:
        return compact(implementation.target) == compact(item.owner)
    return base(implementation.target) == item.owner


def defined(space: Workspace, item: PublicItem) -> FrozenList[str]:
    lines = sorted(
        range(item.begin - 1, item.end), key=lambda at: at != item.begin - 1
    )
    found = FrozenOrderedSet(
        name
        for line in lines
        for name in space.definitions.get((item.path, line), ())
        if space.symbol(name).name == item.name
        and owner_matches(item, space.symbol(name))
    )
    return FrozenList(found)[:1]


def expanded(
    space: Workspace, item: PublicItem, package: str
) -> FrozenList[str]:
    return FrozenList(
        name
        for name in space.named.get(item.name, ())
        if (found := space.symbol(name)).package == package
        and found.last.suffix not in {"/", "["}
        and owner_matches(item, found)
    )


def implemented(space: Workspace, item: PublicItem) -> FrozenList[str]:
    return FrozenList(
        name
        for name in space.named.get(item.name, ())
        if (implementation := space.symbol(name).implementation) is not None
        and base(implementation.trait) == item.owner
    )


def implemented_elsewhere(
    space: Workspace, item: PublicItem, package: str
) -> bool:
    return any(
        found != package for found in space.implementers.get(item.owner, ())
    )


def owner_symbols(
    space: Workspace, item: PublicItem, package: str
) -> FrozenList[str]:
    return FrozenList(
        name
        for name in space.named.get(item.owner, ())
        if (found := space.symbol(name)).package == package
        and found.implementation is None
        and found.last.suffix == "#"
    )


def item_references(
    space: Workspace, item: PublicItem, symbols: Sequence[str]
) -> FrozenList[Reference]:
    through_impls = implemented(space, item) if item.trait_item else ()
    return FrozenList(
        reference
        for name in (*symbols, *through_impls)
        for reference in space.uses(name)
    )


def tuple_references(
    space: Workspace, item: PublicItem, package: str
) -> FrozenList[Reference]:
    owners = owner_symbols(space, item, package) if item.tuple_field else ()
    return FrozenList(
        reference for name in owners for reference in space.constructions(name)
    )


def symbols_of(
    space: Workspace, item: PublicItem, package: str
) -> FrozenList[str] | None:
    found = defined(space, item) or expanded(space, item, package)
    return found if len(found) <= 1 else None


def use_of(space: Workspace, item: PublicItem, package: str) -> Use:
    symbols = symbols_of(space, item, package)
    if symbols is None:
        return Use.UNKNOWN
    found = (
        *item_references(space, item, symbols),
        *tuple_references(space, item, package),
    )
    elsewhere = item.trait_item and implemented_elsewhere(space, item, package)
    if elsewhere or any(reference.package != package for reference in found):
        return Use.OUTSIDE
    return Use.INSIDE if found else Use.NONE


def qualified(item: PublicItem) -> str:
    return f"{base(item.owner)}::{item.name}" if item.owner else item.name


def rule_of(item: PublicItem) -> str:
    return f"{UNUSED_PUBLIC}:{qualified(item)}"


def message(item: PublicItem, use: Use, package: str) -> str:
    name = f"`{qualified(item)}`"
    exception = f"an `{rule_of(item)}` exception with its reason"
    match use:
        case Use.INSIDE:
            return (
                f"{name} is public but used only inside `{package}`; fix:"
                f" narrow it to `pub(crate)` or less, or, if it stays"
                f" public on purpose, {exception}"
            )
        case Use.UNKNOWN:
            return (
                f"{name} is written inside a macro body that several types"
                f" expand, so its uses are unknown; fix: define it outside"
                f" the macro, or {exception}"
            )
        case _:
            return (
                f"{name} is public but no code outside tests uses it; fix:"
                f" delete it or narrow its visibility, or, if only code a"
                f" derive generates or a serde string attribute reads it,"
                f" {exception}"
            )


@dataclass(frozen=True, slots=True)
class Finding:
    path: str
    line: int
    message: str
    rule: str

    def reported(self) -> Reported:
        return Reported(self.rule, self.message, self.path, self.line)


def unread(library: Library, version: int | None) -> Finding:
    text = (
        f"rustdoc JSON format {version} for `{library.package}` is"
        f" untested; fix: check public_items.py against it and add"
        f" {version} to FORMATS"
    )
    return Finding(library.root or ".", 0, text, UNUSED_PUBLIC)


def library_findings(space: Workspace, library: Library) -> Iterator[Finding]:
    if isinstance(library.items, UnreadDocument):
        yield unread(library, library.items.version)
        return
    for item in library.items:
        use = use_of(space, item, library.package)
        if use is not Use.OUTSIDE:
            yield Finding(
                item.path,
                item.begin,
                message(item, use, library.package),
                rule_of(item),
            )


def findings(
    space: Workspace, libraries: Sequence[Library]
) -> FrozenList[Finding]:
    return FrozenList(
        sorted(
            FrozenOrderedSet(
                finding
                for library in libraries
                for finding in library_findings(space, library)
            ),
            key=lambda found: (found.path, found.line, found.rule),
        )
    )


def run(
    space: Workspace,
    libraries: Sequence[Library],
    exceptions: Exceptions,
    *,
    completed: bool,
) -> Outcome:
    found = findings(space, libraries)
    entries = FrozenList(
        entry
        for entry in exceptions.entries
        if entry.rule.startswith(f"{UNUSED_PUBLIC}:")
    )
    stale = (
        stale_issues(
            entries,
            FrozenList(
                ExceptionFinding(finding.path, finding.rule)
                for finding in found
            ),
        )
        if completed
        else FrozenList()
    )
    return reported(
        FrozenList(
            finding.reported()
            for finding in found
            if not exceptions.covers(finding.rule, finding.path)
        ),
        stale,
    )


def stopped(
    statuses: Mapping[str, int], indexed: int, log: str
) -> Verdict | None:
    if not statuses:
        return NO_LIBRARIES
    if NOT_STARTED in statuses.values():
        return NO_CARGO
    if indexed == NOT_STARTED or (indexed and UNKNOWN_BINARY in log):
        return NO_ANALYZER
    if indexed or all(statuses.values()):
        return UNINDEXED
    return None


def settled(checked: Verdict, statuses: Mapping[str, int]) -> Verdict:
    if any(statuses.values()):
        return Verdict("failed", UNINDEXED.reason, findings=checked.findings)
    return checked
