import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import TypedDict
lazy from collections.abc import Container, Sequence

from ordered import FrozenList, FrozenOrderedSet

from checks.core.decoding import (
    DecodeError,
    Recoverable,
    TomlValue,
    decode_toml,
)
from checks.core.package_json import MANIFEST
from checks.core.sides import language_of
from checks.core.values import Inputs, matches, within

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
EVERY_LANGUAGE = FrozenOrderedSet((MUTATION, COMMENT, RECORD_FORMAT))
UNUSED = "unused"
RUST_RULES = FrozenOrderedSet((API, SHELL, FLAKY, BOX))
TYPESCRIPT_RULES = FrozenOrderedSet((API, SHELL))
UNPATHED = FrozenOrderedSet(("drift", FLAKY))
IMMUTABILITY = re.compile(r"IMM\d{3}")
PURITY = re.compile(r"PUR\d{3}(?::[\w.]+)?")
RUST_LINT = re.compile(r"(?:clippy::)?[a-z_]+")
OXLINT_PLUGIN = r"(?:@[\w-]+/[\w-]+|@[\w-]+|[\w-]+)"
OXLINT = re.compile(rf"lint/({OXLINT_PLUGIN}/[\w-]+)")
WORKFLOWS = re.compile(r"workflows/[a-z0-9-]+(?:/SC\d+)?")
KNIP_PATTERN = re.compile(r"[*+\\(|{^$]")
TYPESCRIPT_PURITY = re.compile(r"purity:((?:@[\w.-]+/)?[\w.-]+(?:/[\w.-]+)*)")


def rule_covers(excepted: str, found: str) -> bool:
    if not PURITY.fullmatch(excepted):
        return excepted == found
    code, _, prefix = excepted.partition(":")
    found_code, _, module = found.partition(":")
    return code == found_code and (not prefix or within(module, (prefix,)))


@dataclass(frozen=True, slots=True)
class ExceptionEntry:
    path: str
    rule: str
    reason: str
    names: FrozenList[str] = field(default_factory=FrozenList)

    def covers(self, rule: str, path: str) -> bool:
        return rule_covers(self.rule, rule) and matches(path, self.path)


@dataclass(frozen=True, slots=True)
class Issue:
    path: str
    message: str
    rule: str = ""


@dataclass(frozen=True, slots=True)
class Exceptions:
    entries: FrozenList[ExceptionEntry]
    problems: FrozenList[Issue]

    def covers(self, rule: str, path: str) -> bool:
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
    path = (fields.get("path") or "").strip()
    rule = (fields.get("rule") or "").strip()
    reason = (fields.get("reason") or "").strip()
    if path and rule and reason:
        names = (
            parse_names(where, rule, fields.get("names"))
            if NAMES in fields
            else FrozenList()
        )
        if isinstance(names, Issue):
            return names
        return ExceptionEntry(path, rule, reason, names)
    return Issue(
        EXCEPTIONS,
        (
            f"{where} needs a path, a rule and a reason; fix: give it a non-empty"
            " `path`, `rule` and `reason`"
        ),
    )


class ExceptionFields(TypedDict, total=False, extra_items=TomlValue):
    path: Recoverable[str]
    rule: Recoverable[str]
    reason: Recoverable[str]
    names: Recoverable[Sequence[str]]


class ExceptionDocument(TypedDict, total=False, extra_items=TomlValue):
    exception: Sequence[Recoverable[ExceptionFields]]


def load(text: str | None) -> Exceptions:
    try:
        data = (
            ExceptionDocument()
            if text is None
            else decode_toml(text, ExceptionDocument)
        )
    except DecodeError as error:
        problem = Issue(
            EXCEPTIONS,
            f"invalid TOML: {error}; fix: correct the TOML where the error points",
        )
        return Exceptions(FrozenList(), FrozenList((problem,)))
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


def exceptions_in(inputs: Inputs) -> Exceptions:
    return load(inputs.texts.get(EXCEPTIONS))


def oxlint_rule(rule: str) -> str:
    found = OXLINT.fullmatch(rule)
    return found.group(1) if found else ""


def kind(language: str, rule: str) -> str:
    if (
        rule in EVERY_LANGUAGE
        or (language == "rust" and rule in RUST_RULES)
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
    return UNUSED if rule == UNUSED else "ruff"


def invalidity(
    language: str,
    entry: ExceptionEntry,
    files: Sequence[str],
    attributes: Container[tuple[str, str]],
) -> str:
    rule_kind = kind(language, entry.rule)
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
) -> FrozenList[Issue]:
    return exceptions.problems + FrozenList(
        Issue(f"{EXCEPTIONS} ({entry.path}, {entry.rule})", message)
        for entry in exceptions.entries
        if (message := invalidity(language, entry, files, attributes))
    )
