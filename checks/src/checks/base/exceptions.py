from dataclasses import field
from re import compile as regex
from typing import Final, TypedDict, assert_never, final
lazy from collections.abc import Mapping, Sequence

from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record
from standards_runtime.results import Err, Ok, Result

from checks.base.items import listed
from checks.base.schema import (
    JsonValue,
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
lazy from checks.base.items import FindingItem

EXCEPTIONS: Final = "exceptions.toml"
FIELDS: Final = FrozenOrderedSet(("path", "rule", "reason"))
NAMES: Final = "names"
FLAKY: Final = "flaky"
MUTATION: Final = "mutation"
COMMENT: Final = "comment"
RECORD_FORMAT: Final = "record-format"
MODE: Final = "mode"
SHELL_SCRIPT: Final = "shell-script"
YAML_CONFIG: Final = "yaml-config"
PARTS: Final = "parts"
MARKDOWN: Final = "markdown"
UNUSED: Final = "unused"
STR001: Final = "STR001"
STR002: Final = "STR002"
STRUCTURE_CODES: Final = FrozenOrderedSet((STR001, STR002))
RULES: Final = "rules"
PURITY: Final = regex(r"PUR\d{3}(?::[\w.]+)?")
STRUCTURE_KEY: Final = regex(r"(STR\d{3})(?::([^:]+))?")
NAMED: Final = FrozenOrderedSet((
    FLAKY,
    MUTATION,
    COMMENT,
    RECORD_FORMAT,
    MODE,
    SHELL_SCRIPT,
    YAML_CONFIG,
    PARTS,
    MARKDOWN,
    UNUSED,
))
RULE_KEY: Final = regex(
    rf"(?!(?:{'|'.join(NAMED)})$)[a-z][a-z0-9]*(?:-[a-z0-9]+)*"
)


def qualified_key(code: str, *, qualifier: str) -> str:
    return f"{code}:{qualifier}" if qualifier else code


@final
@record
class StructureKey:
    code: str
    qualifier: str = ""

    def written(self) -> str:
        return qualified_key(self.code, qualifier=self.qualifier)

    def display(self) -> str:
        return self.code

    def covers(self, found: StructureKey) -> bool:
        return self.code == found.code and (
            not self.qualifier or self.qualifier == found.qualifier
        )


@final
@record
class RuleKey:
    rule_id: str

    def written(self) -> str:
        return self.rule_id

    def display(self) -> str:
        return self.rule_id


type PythonExceptionKey = StructureKey | RuleKey
type ExceptionKey = str | PythonExceptionKey


def read_python_key(rule: str) -> PythonExceptionKey | None:
    if match := STRUCTURE_KEY.fullmatch(rule):
        code, qualifier = match.groups(default="")
        if qualifier and not all(
            part.isidentifier() for part in qualifier.split(".")
        ):
            return None
        return StructureKey(code=code, qualifier=qualifier)
    if RULE_KEY.fullmatch(rule):
        return RuleKey(rule_id=rule)
    return None


def python_finding_key(code: str, *, scope: str) -> ExceptionKey:
    match code:
        case _ if code == RULES:
            return RuleKey(rule_id=scope)
        case _ if code in STRUCTURE_CODES:
            return StructureKey(code=code, qualifier=scope)
        case _:
            return qualified_key(code, qualifier=scope)


def python_key_covers(key: PythonExceptionKey, *, found: ExceptionKey) -> bool:
    other = read_python_key(found) if isinstance(found, str) else found
    if isinstance(key, StructureKey) and isinstance(other, StructureKey):
        return key.covers(other)
    return key == other


def purity_covers(excepted: str, *, found: str) -> bool:
    code, _, qualifier = excepted.partition(":")
    found_code, _, found_qualifier = found.partition(":")
    return code == found_code and (
        not qualifier or within(found_qualifier, roots=(qualifier,))
    )


def rule_covers(excepted: str, *, found: ExceptionKey) -> bool:
    key = read_python_key(excepted)
    if key is not None:
        return python_key_covers(key, found=found)
    if isinstance(found, str) and PURITY.fullmatch(excepted):
        return purity_covers(excepted, found=found)
    return excepted == found


@final
@record
class ExceptionEntry:
    path: str
    rule: str
    reason: str
    names: FrozenList[str] = field(default_factory=FrozenList)

    def covers(
        self, rule: ExceptionKey, *, path: str, item: FindingItem
    ) -> bool:
        return (
            rule_covers(self.rule, found=rule)
            and matches(path, glob=self.path)
            and (not self.names or listed(item, names=self.names))
        )


@final
@record
class Issue:
    path: str
    message: str
    rule: str = ""
    entry: str = ""


@final
@record
class Exceptions:
    entries: FrozenList[ExceptionEntry]
    problems: FrozenList[Issue]
    skipped: FrozenOrderedSet[str] = field(default_factory=FrozenOrderedSet)

    def covers(
        self, rule: ExceptionKey, *, path: str, item: FindingItem
    ) -> bool:
        return any(
            rule_covers(skipped, found=rule) for skipped in self.skipped
        ) or any(
            entry.covers(rule, path=path, item=item) for entry in self.entries
        )

    def paths(self, rule: str) -> FrozenList[str]:
        return FrozenList(
            entry.path
            for entry in self.entries
            if rule_covers(entry.rule, found=rule)
        )


class Excepted(TypedDict, closed=True):
    exceptions: Exceptions


def parse_names(
    where: str, *, names: Sequence[str] | None
) -> Result[FrozenList[str], Issue]:
    texts = FrozenList(item.strip() for item in names or ())
    if texts and all(texts):
        return Ok(value=texts)
    return Err(
        error=Issue(
            path=EXCEPTIONS,
            message=(
                f"{where} needs `names` as a list of item names such as"
                " `Class.method`; fix: give each name as a non-empty string,"
                " or remove `names`"
            ),
        )
    )


def trimmed_field(value: str | None) -> str:
    return (value or "").strip()


def parse_entry(
    index: int, *, entry: ExceptionFields | None
) -> Result[ExceptionEntry, Issue]:
    fields = entry or ExceptionFields()
    where = f"exception {index + 1}"
    if unknown := sorted(
        key for key in fields if key not in FIELDS and key != NAMES
    ):
        keys = ", ".join(unknown)
        return Err(
            error=Issue(
                path=EXCEPTIONS,
                message=(
                    f"{where} has unknown keys: {keys}; fix: remove them,"
                    " leaving only path, rule, reason and names"
                ),
            )
        )
    path = trimmed_field(fields.get("path"))
    rule = trimmed_field(fields.get("rule"))
    reason = trimmed_field(fields.get("reason"))
    if not (path and rule and reason):
        return Err(
            error=Issue(
                path=EXCEPTIONS,
                message=(
                    f"{where} needs a path, a rule and a reason; fix: give it"
                    " a non-empty `path`, `rule` and `reason`"
                ),
            )
        )
    if NAMES not in fields:
        return Ok(value=ExceptionEntry(path=path, rule=rule, reason=reason))
    match named := parse_names(where, names=fields.get("names")):
        case Ok(value=names):
            return Ok(
                value=ExceptionEntry(
                    path=path, rule=rule, reason=reason, names=names
                )
            )
        case Err():
            return named
        case _:
            assert_never(named)


class ExceptionFields(TypedDict, total=False, extra_items=TomlValue):
    path: Recoverable[str]
    rule: Recoverable[str]
    reason: Recoverable[str]
    names: Recoverable[Sequence[str]]


class ExceptionDocument(TypedDict, total=False, extra_items=TomlValue):
    exception: Sequence[Recoverable[ExceptionFields]]


EXCEPTION_DOCUMENT: Final[Schema[ExceptionDocument]] = Schema(
    name="ExceptionDocument", form="toml"
)


def load(document: Result[ExceptionDocument, Malformed] | None) -> Exceptions:
    if isinstance(document, Err):
        problem = Issue(
            path=EXCEPTIONS,
            message=f"invalid TOML: {document.error.message}; fix: correct the TOML where the error points",
        )
        return Exceptions(entries=FrozenList(), problems=FrozenList((problem,)))
    data = document.value if document is not None else ExceptionDocument()
    results = FrozenList(
        parse_entry(index, entry=entry)
        for index, entry in enumerate(data.get("exception", ()))
    )
    entries = FrozenList(
        result.value for result in results if isinstance(result, Ok)
    )
    problems = FrozenList(
        result.error for result in results if isinstance(result, Err)
    )
    unknown = FrozenList(
        Issue(path=EXCEPTIONS, message=f"unknown table `{key}`; fix: remove it")
        for key in data
        if key != "exception"
    )
    return Exceptions(
        entries=entries, problems=problems + unknown + repeated(entries)
    )


def repeated(entries: Sequence[ExceptionEntry]) -> FrozenList[Issue]:
    rules = FrozenList(entry.rule for entry in entries)
    return FrozenList(
        Issue(
            path=EXCEPTIONS,
            message=(
                f"rule `{rule}` has {rules.count(rule)} exceptions, so the rule"
                " is shaped wrong; fix: reshape the rule or the code until it"
                " needs at most one"
            ),
        )
        for rule in FrozenOrderedSet(rules)
        if rules.count(rule) > 1
    )


def named(entries: Sequence[ExceptionEntry]) -> FrozenList[ExceptionEntry]:
    return FrozenList(
        entry for entry in entries if entry.names and entry.rule == UNUSED
    )


def mixed_unused(
    entries: Sequence[ExceptionEntry], *, paths: Sequence[str]
) -> bool:
    python = FrozenList(
        (path, side_of(path)) for path in paths if language_of(path) == "python"
    )
    return any(
        len(
            FrozenOrderedSet(
                side for path, side in python if matches(path, glob=entry.path)
            )
        )
        == len(SIDES)
        for entry in entries
        if entry.rule == UNUSED and not entry.names
    )


def rule_file(rules: str, *, key: RuleKey) -> str:
    return f"{rules}/{key.rule_id}.yml"


def rule_files(
    rules: str, *, banned: Sequence[str]
) -> FrozenOrderedDict[RuleKey, str]:
    return FrozenOrderedDict(
        (RuleKey(rule_id=rule), rule_file(rules, key=RuleKey(rule_id=rule)))
        for rule in banned
    )


class RuleMatcher(TypedDict, total=False, extra_items=JsonValue):
    kind: str
    any: Sequence[RuleMatcher]
    all: Sequence[RuleMatcher]


class RuleDefinition(TypedDict, extra_items=JsonValue):
    id: str
    rule: RuleMatcher


RULE_DEFINITION: Final[Schema[RuleDefinition]] = Schema(
    name="RuleDefinition", form="yaml"
)


def rule_wanted(
    files: Mapping[RuleKey, str], *, texts: Mapping[str, str]
) -> FrozenList[Wanted]:
    return FrozenList(
        Wanted(schema=RULE_DEFINITION, text=source)
        for path in files.values()
        if (source := texts.get(path)) is not None
    )


def defines_rule(
    definition: Result[RuleDefinition, Malformed], *, key: RuleKey
) -> bool:
    return (
        isinstance(definition, Ok) and definition.value.get("id") == key.rule_id
    )


def rule_definitions(
    files: Mapping[RuleKey, str], *, texts: Mapping[str, str], records: Records
) -> FrozenOrderedSet[RuleKey]:
    return FrozenOrderedSet(
        key
        for key, path in files.items()
        if (source := texts.get(path)) is not None
        and defines_rule(
            decoded(records, schema=RULE_DEFINITION, source=source), key=key
        )
    )
