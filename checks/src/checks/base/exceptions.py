import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import TypedDict
lazy from collections.abc import Container, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.package_json import MANIFEST
from checks.base.schema import (
    Malformed,
    Records,
    Recoverable,
    Schema,
    TomlValue,
    Wanted,
    decoded,
)
from checks.base.sides import SIDES, language_of, side_of
from checks.base.values import matches, within

EXCEPTIONS = "exceptions.toml"
FIELDS = FrozenOrderedSet(("path", "rule", "reason"))
NAMES = "names"
API = "api"
SHELL = "shell"
FLAKY = "flaky"
BOX = "box"
MUTATION = "mutation"
COMMENT = "comment"
RECORD_FORMAT = "record-format"
MODE = "mode"
SHELL_SCRIPT = "shell-script"
EVERY_LANGUAGE = FrozenOrderedSet((
    MUTATION,
    COMMENT,
    RECORD_FORMAT,
    MODE,
    SHELL_SCRIPT,
))
UNUSED = "unused"
RUST_RULES = FrozenOrderedSet((API, SHELL, FLAKY, BOX))
TYPESCRIPT_RULES = FrozenOrderedSet((API, SHELL))
SECTIONED = FrozenOrderedDict({
    "rust": RUST_RULES,
    "python": FrozenOrderedSet((SHELL,)),
})
UNPATHED = FrozenOrderedSet(("drift", FLAKY))
STR001 = "STR001"
STR002 = "STR002"
STRUCTURE_CODES = FrozenOrderedSet((STR001, STR002))
SLOP = "slop"
SLOP_RULES = "python/slop/rules"
IMMUTABILITY = re.compile(r"IMM\d{3}")
PURITY = re.compile(r"PUR\d{3}(?::[\w.]+)?")
STRUCTURE_KEY = re.compile(r"(STR\d{3})(?::([^:]+))?")
SLOP_KEY = re.compile(rf"{SLOP}:([\w-]+)")
RUST_LINT = re.compile(r"(?:clippy::)?[a-z_]+")
OXLINT_PLUGIN = r"(?:@[\w-]+/[\w-]+|@[\w-]+|[\w-]+)"
OXLINT = re.compile(rf"lint/({OXLINT_PLUGIN}/[\w-]+)")
WORKFLOWS = re.compile(r"workflows/[a-z0-9-]+(?:/SC\d+)?")
KNIP_PATTERN = re.compile(r"[*+\\(|{^$]")
TYPESCRIPT_PURITY = re.compile(r"purity:((?:@[\w.-]+/)?[\w.-]+(?:/[\w.-]+)*)")


def qualified_key(code: str, qualifier: str) -> str:
    return f"{code}:{qualifier}" if qualifier else code


@dataclass(frozen=True, slots=True)
class StructureKey:
    code: str
    qualifier: str = ""

    def written(self) -> str:
        return qualified_key(self.code, self.qualifier)

    def display(self) -> str:
        return self.code

    def covers(self, found: StructureKey) -> bool:
        return self.code == found.code and (
            not self.qualifier or self.qualifier == found.qualifier
        )


@dataclass(frozen=True, slots=True)
class SlopKey:
    rule_id: str

    def written(self) -> str:
        return qualified_key(SLOP, self.rule_id)

    def display(self) -> str:
        return self.rule_id


type PythonExceptionKey = StructureKey | SlopKey
type ExceptionKey = str | PythonExceptionKey


def read_python_key(rule: str) -> PythonExceptionKey | None:
    if match := STRUCTURE_KEY.fullmatch(rule):
        code, qualifier = match.groups(default="")
        if qualifier and not all(
            part.isidentifier() for part in qualifier.split(".")
        ):
            return None
        return StructureKey(code, qualifier)
    if match := SLOP_KEY.fullmatch(rule):
        return SlopKey(match.group(1))
    return None


def python_finding_key(code: str, scope: str) -> ExceptionKey:
    match code:
        case _ if code == SLOP:
            return SlopKey(scope)
        case _ if code in STRUCTURE_CODES:
            return StructureKey(code, scope)
        case _:
            return qualified_key(code, scope)


def reserved_python_rule(rule: str) -> bool:
    return rule == SLOP or rule.startswith(("STR", f"{SLOP}:"))


def python_key_covers(key: PythonExceptionKey, found: ExceptionKey) -> bool:
    other = read_python_key(found) if isinstance(found, str) else found
    if isinstance(key, StructureKey) and isinstance(other, StructureKey):
        return key.covers(other)
    return key == other


def purity_covers(excepted: str, found: str) -> bool:
    code, _, qualifier = excepted.partition(":")
    found_code, _, found_qualifier = found.partition(":")
    return code == found_code and (
        not qualifier or within(found_qualifier, (qualifier,))
    )


def rule_covers(excepted: str, found: ExceptionKey) -> bool:
    key = read_python_key(excepted)
    if key is not None:
        return python_key_covers(key, found)
    if isinstance(found, str) and PURITY.fullmatch(excepted):
        return purity_covers(excepted, found)
    return excepted == found


@dataclass(frozen=True, slots=True)
class ExceptionEntry:
    path: str
    rule: str
    reason: str
    names: FrozenList[str] = field(default_factory=FrozenList)

    def covers(self, rule: ExceptionKey, path: str) -> bool:
        return rule_covers(self.rule, rule) and matches(path, self.path)

    def rule_text(self) -> str:
        key = read_python_key(self.rule)
        return key.written() if key is not None else self.rule


@dataclass(frozen=True, slots=True)
class Issue:
    path: str
    message: str
    rule: str = ""
    entry: str = ""


@dataclass(frozen=True, slots=True)
class Exceptions:
    entries: FrozenList[ExceptionEntry]
    problems: FrozenList[Issue]

    def covers(self, rule: ExceptionKey, path: str) -> bool:
        return any(entry.covers(rule, path) for entry in self.entries)

    def paths(self, rule: str) -> FrozenList[str]:
        return FrozenList(
            entry.path
            for entry in self.entries
            if rule_covers(entry.rule, rule)
        )


def parse_names(
    where: str, rule: str, names: Sequence[str] | None
) -> FrozenList[str] | Issue:
    if rule != UNUSED:
        return Issue(
            EXCEPTIONS,
            (
                f"{where} names items, which only rule `unused` takes; fix:"
                " remove `names`"
            ),
        )
    texts = FrozenList(item.strip() for item in names or ())
    if texts and all(texts):
        return texts
    return Issue(
        EXCEPTIONS,
        (
            f"{where} needs `names` as a list of item names such as"
            " `Class.method`; fix: give each name as a non-empty string,"
            " or remove `names`"
        ),
    )


def trimmed_field(value: str | None) -> str:
    return (value or "").strip()


def parse_entry(
    index: int, entry: ExceptionFields | None
) -> ExceptionEntry | Issue:
    fields = entry or ExceptionFields()
    where = f"exception {index + 1}"
    unknown = sorted(
        key for key in fields if key not in FIELDS and key != NAMES
    )
    if unknown:
        keys = ", ".join(unknown)
        return Issue(
            EXCEPTIONS,
            (
                f"{where} has unknown keys: {keys}; fix: remove them, leaving"
                " only path, rule, reason and names"
            ),
        )
    path = trimmed_field(fields.get("path"))
    rule = trimmed_field(fields.get("rule"))
    reason = trimmed_field(fields.get("reason"))
    if not (path and rule and reason):
        return Issue(
            EXCEPTIONS,
            (
                f"{where} needs a path, a rule and a reason; fix: give it a non-empty"
                " `path`, `rule` and `reason`"
            ),
        )
    if NAMES not in fields:
        return ExceptionEntry(path, rule, reason)
    names = parse_names(where, rule, fields.get("names"))
    if isinstance(names, Issue):
        return names
    return ExceptionEntry(path, rule, reason, names)


class ExceptionFields(TypedDict, total=False, extra_items=TomlValue):
    path: Recoverable[str]
    rule: Recoverable[str]
    reason: Recoverable[str]
    names: Recoverable[Sequence[str]]


class ExceptionDocument(TypedDict, total=False, extra_items=TomlValue):
    exception: Sequence[Recoverable[ExceptionFields]]


EXCEPTION_DOCUMENT: Schema[ExceptionDocument] = Schema(
    "ExceptionDocument", "toml"
)


def load(document: ExceptionDocument | Malformed | None) -> Exceptions:
    if isinstance(document, Malformed):
        problem = Issue(
            EXCEPTIONS,
            f"invalid TOML: {document.message}; fix: correct the TOML where the error points",
        )
        return Exceptions(FrozenList(), FrozenList((problem,)))
    data = document if document is not None else ExceptionDocument()
    entries: FrozenList[ExceptionEntry] = FrozenList()
    problems: FrozenList[Issue] = FrozenList()
    for index, exception in enumerate(data.get("exception", ())):
        result = parse_entry(index, exception)
        if isinstance(result, Issue):
            problems += (result,)
        else:
            entries += (result,)
    unknown = FrozenList(
        Issue(EXCEPTIONS, f"unknown table `{key}`; fix: remove it")
        for key in data
        if key != "exception"
    )
    return Exceptions(entries, problems + unknown)


def named(entries: Sequence[ExceptionEntry]) -> FrozenList[ExceptionEntry]:
    return FrozenList(
        entry for entry in entries if entry.names and entry.rule == UNUSED
    )


def mixed_unused(
    entries: Sequence[ExceptionEntry], paths: Sequence[str]
) -> bool:
    python = FrozenList(
        (path, side_of(path)) for path in paths if language_of(path) == "python"
    )
    return any(
        len(
            FrozenOrderedSet(
                side for path, side in python if matches(path, entry.path)
            )
        )
        == len(SIDES)
        for entry in entries
        if entry.rule == UNUSED and not entry.names
    )


def oxlint_rule(rule: str) -> str:
    found = OXLINT.fullmatch(rule)
    return found.group(1) if found else ""


def kind(language: str, rule: str) -> str:
    if (
        rule in EVERY_LANGUAGE
        or rule in SECTIONED.get(language, ())
        or WORKFLOWS.fullmatch(rule)
    ):
        section, _, _ = rule.partition("/")
        return section
    if rule.startswith("drift:"):
        return "drift"
    if language == "python":
        return python_kind(rule)
    if language == "rust" and RUST_LINT.fullmatch(rule):
        return "attribute"
    if language == "typescript":
        return typescript_kind(rule)
    return ""


def typescript_kind(rule: str) -> str:
    if rule in TYPESCRIPT_RULES:
        return rule
    if oxlint_rule(rule):
        return "oxlint"
    if TYPESCRIPT_PURITY.fullmatch(rule):
        return "purity"
    return UNUSED if rule == UNUSED else ""


def python_kind(rule: str) -> str:
    if IMMUTABILITY.fullmatch(rule):
        return "immutability"
    if PURITY.fullmatch(rule):
        return "purity"
    match read_python_key(rule):
        case StructureKey():
            return "structure"
        case SlopKey():
            return SLOP
        case _ if reserved_python_rule(rule):
            return ""
        case _:
            return UNUSED if rule == UNUSED else "ruff"


def slop_rule_file(standards: str, key: SlopKey) -> str:
    return f"{standards}/{SLOP_RULES}/{key.rule_id}.yml"


def slop_rule_files(
    standards: str, exceptions: Exceptions
) -> FrozenOrderedDict[SlopKey, str]:
    return FrozenOrderedDict(
        (key, slop_rule_file(standards, key))
        for entry in exceptions.entries
        if isinstance(key := read_python_key(entry.rule), SlopKey)
    )


class SlopDefinition(TypedDict):
    id: str


SLOP_DEFINITION: Schema[SlopDefinition] = Schema("SlopDefinition", "yaml")


def slop_wanted(
    files: Mapping[SlopKey, str], texts: Mapping[str, str]
) -> FrozenList[Wanted]:
    return FrozenList(
        Wanted(SLOP_DEFINITION, source)
        for path in files.values()
        if (source := texts.get(path)) is not None
    )


def defines_slop_rule(
    definition: SlopDefinition | Malformed, key: SlopKey
) -> bool:
    return (
        not isinstance(definition, Malformed)
        and definition.get("id") == key.rule_id
    )


def slop_definitions(
    files: Mapping[SlopKey, str], texts: Mapping[str, str], records: Records
) -> FrozenOrderedSet[SlopKey]:
    return FrozenOrderedSet(
        key
        for key, path in files.items()
        if (source := texts.get(path)) is not None
        and defines_slop_rule(decoded(records, SLOP_DEFINITION, source), key)
    )


def python_rule_is_known(rule: str, slop: Container[SlopKey]) -> bool:
    match read_python_key(rule):
        case StructureKey(code=code):
            return code in STRUCTURE_CODES
        case SlopKey() as key:
            return key in slop
        case _:
            return True


def supported_kind(language: str, rule: str, slop: Container[SlopKey]) -> str:
    if language == "python" and not python_rule_is_known(rule, slop):
        return ""
    return kind(language, rule)


def invalidity(
    language: str,
    entry: ExceptionEntry,
    files: Sequence[str],
    attributes: Container[tuple[str, str]],
    slop: Container[SlopKey],
) -> str:
    rule_kind = supported_kind(language, entry.rule, slop)
    matched = FrozenList(file for file in files if matches(file, entry.path))
    if not rule_kind:
        return (
            f"unknown rule for {language}; fix: name a rule the {language}"
            " checks print, or remove the entry"
        )
    if rule_kind not in UNPATHED and not matched:
        return (
            "path matches no tracked file; fix: point the path at a tracked"
            " file, or remove the entry"
        )
    typescript = next(
        (file for file in matched if language_of(file) == "typescript"), None
    )
    if entry.names and typescript is not None:
        return (
            "names items, which only Python's unused checks and knip's"
            f" package.json checks read, and its path covers `{typescript}`;"
            " fix: narrow the path to Python files or one package.json, or"
            " remove `names`"
        )
    manifests = FrozenList(
        file for file in matched if PurePosixPath(file).name == MANIFEST
    )
    if entry.names and manifests:
        return manifest_names(entry, manifests)
    if rule_kind == "attribute" and not any(
        (file, entry.rule) in attributes for file in matched
    ):
        return "no matching #[expect] attribute; fix: remove the entry"
    return ""


def manifest_names(entry: ExceptionEntry, manifests: Sequence[str]) -> str:
    if manifests != (entry.path,):
        covered = ", ".join(f"`{file}`" for file in manifests)
        return (
            "names a package.json's binaries and dependencies, which knip"
            f" ignores in one workspace, and its path covers {covered}; fix:"
            " point the path at one package.json"
        )
    pattern = next(
        (name for name in entry.names if KNIP_PATTERN.search(name)), None
    )
    if pattern is not None:
        return (
            f"names `{pattern}`, which knip reads as a pattern; fix: name the"
            " binary or dependency exactly"
        )
    return ""


def validate(
    language: str,
    exceptions: Exceptions,
    files: Sequence[str],
    attributes: Container[tuple[str, str]],
    slop: Container[SlopKey] = (),
) -> FrozenList[Issue]:
    return exceptions.problems + FrozenList(
        Issue(f"{EXCEPTIONS} ({entry.path}, {entry.rule_text()})", message)
        for entry in exceptions.entries
        if (message := invalidity(language, entry, files, attributes, slop))
    )
