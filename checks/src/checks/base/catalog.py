from dataclasses import dataclass
from pathlib import PurePosixPath
from re import DOTALL, Pattern
from re import compile as regex
from typing import Final, final
lazy from collections.abc import Callable, Container, Sequence

from ordered.types import FrozenList, FrozenOrderedSet

from checks.base.exceptions import (
    COMMENT,
    EXCEPTIONS,
    FLAKY,
    MARKDOWN,
    MODE,
    MUTATION,
    PARTS,
    RECORD_FORMAT,
    RULE_KEY,
    RULES,
    SHELL_SCRIPT,
    UNUSED,
    YAML_CONFIG,
    ExceptionEntry,
    Exceptions,
    Issue,
    RuleKey,
)
from checks.base.mutation import MUTATION_SCORE
from checks.base.package_json import MANIFEST
from checks.base.sides import language_of
from checks.base.values import matches

WORKFLOWS: Final = regex(r"workflows/[a-z0-9-]+(?:/SC\d+)?")
DRIFT: Final = regex(r"drift:.*", DOTALL)
UNPATHED: Final = FrozenOrderedSet(("drift", FLAKY))
NAMING: Final = FrozenOrderedSet((RULES, UNUSED))
KNIP_PATTERN: Final = regex(r"[*+\\(|{^$]")


@final
@dataclass(frozen=True, slots=True)
class Rule:
    kind: str
    statement: str
    exceptable: bool = True

    def accepts(self, rule: str) -> bool:
        return rule == self.kind


@final
@dataclass(frozen=True, slots=True)
class Family:
    kind: str
    statement: str
    pattern: Pattern[str]
    exceptable: bool = True

    def accepts(self, rule: str) -> bool:
        return self.pattern.fullmatch(rule) is not None


RULE_FAMILY: Final = Family(
    RULES, "Code avoids the shapes the ast-grep rules ban.", RULE_KEY
)


type Entry = Rule | Family
type Known = Callable[[str, Container[RuleKey]], bool]


def known_to_entries(_rule: str, _defined: Container[RuleKey]) -> bool:
    return True


CORE: Final[FrozenList[Entry]] = FrozenList((
    Rule(
        MUTATION,
        f"Tests kill at least {MUTATION_SCORE}% of each unit's counted mutants.",
    ),
    Rule(COMMENT, "Source files hold no comments."),
    Rule(RECORD_FORMAT, "A record format is read and written typed."),
    Rule(MODE, "A tracked file's execute bit matches its shebang."),
    Rule(SHELL_SCRIPT, "A project's scripts are Python, not shell."),
    Rule(YAML_CONFIG, "A project's configuration is TOML, not YAML."),
    Rule(PARTS, "Every tracked source file belongs to a declared part."),
    Rule(
        MARKDOWN,
        (
            "A repository keeps only its few Markdown files, each within"
            " budget, and its agent skills' files under .agents/skills."
        ),
        exceptable=False,
    ),
    Family(
        "workflows",
        "Workflows pass actionlint and the run-step rules.",
        WORKFLOWS,
    ),
    Family("drift", "Shipped tool configuration equals the standards'.", DRIFT),
))


@final
@dataclass(frozen=True, slots=True)
class Catalog:
    language: str
    entries: FrozenList[Entry]
    known: Known = known_to_entries

    def entry(self, rule: str) -> Entry | None:
        return next(
            (entry for entry in self.entries if entry.accepts(rule)), None
        )

    def kind(self, rule: str) -> str:
        found = self.entry(rule)
        return found.kind if found is not None else ""

    def exceptable(self, rule: str) -> bool:
        found = self.entry(rule)
        return found is not None and found.exceptable


def catalog(
    language: str, entries: Sequence[Entry], known: Known = known_to_entries
) -> Catalog:
    return Catalog(language, CORE + FrozenList(entries), known)


def supported_kind(
    catalog: Catalog, rule: str, defined: Container[RuleKey]
) -> str:
    kind = catalog.kind(rule) if catalog.known(rule, defined) else ""
    return "" if kind == RULES and RuleKey(rule) not in defined else kind


def rule_problem(
    catalog: Catalog, rule: str, defined: Container[RuleKey]
) -> str:
    language = catalog.language
    if not supported_kind(catalog, rule, defined):
        return (
            f"unknown rule for {language}; fix: name a rule the {language}"
            " checks print, or remove the entry"
        )
    if not catalog.exceptable(rule):
        return (
            "names a rule no exception can cover; fix: change the code to"
            " pass the rule, and remove the entry"
        )
    return ""


def names_problem(
    entry: ExceptionEntry, rule_kind: str, matched: Sequence[str]
) -> str:
    if not entry.names:
        return ""
    if rule_kind not in NAMING:
        return (
            "names items, but only ast-grep rules and `unused` name the item"
            " of a finding; fix: remove `names`"
        )
    typescript = next(
        (file for file in matched if language_of(file) == "typescript"), None
    )
    if entry.rule == UNUSED and typescript is not None:
        return (
            "names items, which `unused` reads only in Python files and one"
            f" package.json, and its path covers `{typescript}`; fix: narrow"
            " the path to Python files or one package.json, or remove `names`"
        )
    manifests = FrozenList(
        file for file in matched if PurePosixPath(file).name == MANIFEST
    )
    return manifest_names(entry, manifests) if manifests else ""


def invalidity(
    catalog: Catalog,
    entry: ExceptionEntry,
    files: Sequence[str],
    attributes: Container[tuple[str, str]],
    defined: Container[RuleKey],
) -> str:
    if problem := rule_problem(catalog, entry.rule, defined):
        return problem
    rule_kind = catalog.kind(entry.rule)
    matched = FrozenList(file for file in files if matches(file, entry.path))
    if rule_kind not in UNPATHED and not matched:
        return (
            "path matches no tracked file; fix: point the path at a tracked"
            " file, or remove the entry"
        )
    if problem := names_problem(entry, rule_kind, matched):
        return problem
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
    catalog: Catalog,
    exceptions: Exceptions,
    files: Sequence[str],
    attributes: Container[tuple[str, str]],
    defined: Container[RuleKey] = (),
) -> FrozenList[Issue]:
    return exceptions.problems + FrozenList(
        Issue(f"{EXCEPTIONS} ({entry.path}, {entry.rule})", message)
        for entry in exceptions.entries
        if (message := invalidity(catalog, entry, files, attributes, defined))
    )
