import re
from dataclasses import replace
from functools import partial
from pathlib import Path
lazy from collections.abc import Callable, Iterable, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks import decoder
from checks.core.cargo import METADATA, metadata_from
from checks.core.exceptions import ExceptionDocument, Exceptions, load
from checks.core.values import (
    Inputs,
    Malformed,
    Outcome,
    Request,
    Wanted,
    accepted,
)
from checks.schemas import decoded, gathered, settled
lazy from checks.core.cargo import CargoMetadata
lazy from checks.core.exceptions import Issue
lazy from checks.core.values import Records, Schema

STANDARDS = next(
    folder
    for folder in Path(__file__).resolve().parents
    if (folder / "lib.sh").is_file()
)


def entry(path: str, rule: str, reason: str = "r") -> str:
    return f'[[exception]]\npath = "{path}"\nrule = "{rule}"\nreason = "{reason}"\n'


def inputs(texts: Mapping[str, str], stdin: str = "", cwd: str = "") -> Inputs:
    return Inputs(FrozenOrderedDict(texts), stdin, cwd)


def valid[T](record: T | Malformed) -> T:
    assert not isinstance(record, Malformed), record.message
    return record


def parsed_json[T](text: str, schema: type[T]) -> T:
    return valid(decoder.decode_json(text, schema))


def parsed_toml[T](text: str, schema: type[T]) -> T:
    return valid(decoder.decode_toml(text, schema))


def exceptions_of(text: str | None) -> Exceptions:
    if text is None:
        return load(None)
    return load(decoder.decode_toml(text, ExceptionDocument))


def metadata_of(text: str) -> CargoMetadata:
    return metadata_from(accepted(known(METADATA, text), METADATA, text))


def known(schema: Schema[object], *texts: str) -> Records:
    return decoded(
        FrozenList(Wanted(schema, text) for text in texts), FrozenOrderedDict()
    )


def staged(
    want: Callable[[Records], Sequence[Wanted]], records: Records | None = None
) -> Records:
    held = (
        records if records is not None else FrozenOrderedDict[Wanted, object]()
    )
    found = decoded(want(held), held)
    if len(found) == len(held):
        return held
    return staged(want, found)


def held(
    texts: Mapping[str, str], paths: Sequence[str]
) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (path, text) for path in paths if (text := texts.get(path)) is not None
    )


def prepared(
    prepare: Callable[[Sequence[str], Inputs], Request],
    arguments: Sequence[str],
    given: Inputs,
) -> Inputs:
    read = gathered(
        prepare,
        partial(held, given.texts),
        arguments,
        Inputs(cwd=given.cwd),
        FrozenOrderedSet[str](),
    )
    known = settled(prepare, arguments, replace(read, stdin=given.stdin))
    return replace(given, records=known.records)


def ran(
    prepare: Callable[[Sequence[str], Inputs], Request],
    execute: Callable[[Sequence[str], Inputs], Outcome],
    arguments: Sequence[str],
    given: Inputs,
) -> Outcome:
    return execute(arguments, prepared(prepare, arguments, given))


def reads(found: Request) -> Request:
    return Request(found.paths, found.stdin)


def lines(outcome: Outcome) -> FrozenList[str]:
    return outcome.lines


FIX = "; fix: "
ESCAPE = re.compile(r"exception")
ALTERNATIVE = re.compile(r"\bor\b")


def assert_names_the_fix(message: str) -> None:
    wrong, separator, change = message.partition(FIX)
    assert wrong.strip(), message
    assert separator, message
    assert change.strip(), message
    assert "exceptions.toml" not in wrong, message
    escape = ESCAPE.search(change)
    if escape is not None:
        assert ALTERNATIVE.search(change[: escape.start()]), message


def assert_each_names_the_fix(issues: Iterable[Issue]) -> None:
    for issue in issues:
        assert_names_the_fix(issue.message)


def assert_lines_name_the_fix(found: Iterable[str]) -> None:
    for line in found:
        assert_names_the_fix(line)


def assert_findings_name_the_fix(outcome: Outcome) -> None:
    assert_lines_name_the_fix(outcome.lines[:-1] if outcome.status else ())
