import pkgutil
from functools import partial
from importlib import import_module
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

import checks.core
from checks.core.exceptions import EXCEPTION_DOCUMENT, EXCEPTIONS_FILE
from checks.core.schema import JSON_TABLE, JSONC_TABLE, STRINGS
from checks.core.values import (
    Document,
    Inputs,
    Malformed,
    Request,
    Schema,
    Wanted,
    decoded,
)
from checks.schemas import KINDS, answered, asked, decode, gathered, settled
from checks.schemas import decoded as decoded_records
from tests.helpers import entry, held, inputs
lazy from checks.core.values import Records

LISTED = '["a", "b"]'
NESTED = '[["a"]]'


def members(module: str) -> FrozenList[object]:
    found: Mapping[str, object] = vars(import_module(module))
    return FrozenList(found.values())


def declared_schemas() -> FrozenList[Schema[object]]:
    return FrozenList(
        value
        for module in pkgutil.iter_modules(checks.core.__path__)
        for value in members(f"checks.core.{module.name}")
        if isinstance(value, Schema)
    )


def test_the_shell_knows_the_type_of_every_schema_the_core_declares() -> None:
    names = FrozenOrderedSet(schema.name for schema in declared_schemas())
    assert names == FrozenOrderedSet(KINDS)
    assert len(FrozenOrderedSet(declared_schemas())) == len(KINDS)


def test_a_schema_is_decoded_from_the_form_it_declares() -> None:
    assert decode(Wanted(STRINGS, LISTED)) == ["a", "b"]
    assert decode(Wanted(JSON_TABLE, '{"a": 1} // one')) == Malformed(
        "Invalid JSON for dict (1 validation error)"
    )
    assert decode(Wanted(JSONC_TABLE, '{"a": 1} // one')) == {"a": 1}
    document = decode(Wanted(EXCEPTION_DOCUMENT, entry("a.py", "comment")))
    assert document == {
        "exception": [{"path": "a.py", "rule": "comment", "reason": "r"}]
    }
    assert decode(Wanted(EXCEPTION_DOCUMENT, "[[exception]")) == Malformed(
        "Invalid TOML at line 1, column 12"
    )


def test_records_keep_what_is_known_and_add_what_is_wanted() -> None:
    first = Wanted(STRINGS, LISTED)
    stale: Records = FrozenOrderedDict({first: ("kept",)})
    second = Wanted(STRINGS, "[1]")
    records = decoded_records(FrozenList((first, second)), stale)
    assert records == {
        first: ("kept",),
        second: Malformed("Invalid JSON for list (1 validation error)"),
    }
    assert decoded(records, STRINGS, LISTED) == ("kept",)


def test_a_request_asks_for_the_documents_read_and_the_texts_it_names() -> None:
    found = Request(
        FrozenList(("plain.txt",)),
        documents=FrozenList((EXCEPTIONS_FILE, Document("gone", STRINGS))),
        wanted=FrozenList((Wanted(STRINGS, LISTED),)),
    )
    given = inputs({"exceptions.toml": "", "gone.txt": LISTED})
    assert asked(found, given) == (
        Wanted(EXCEPTION_DOCUMENT, ""),
        Wanted(STRINGS, LISTED),
    )
    assert answered(found, given).records == {
        Wanted(EXCEPTION_DOCUMENT, ""): {},
        Wanted(STRINGS, LISTED): ["a", "b"],
    }


def staged(_arguments: Sequence[str], known: Inputs) -> Request:
    listed = Document("listed.json", STRINGS)
    names = known.texts.get("listed.json")
    if names is None or Wanted(STRINGS, names) not in known.records:
        return Request(documents=FrozenList((listed,)))
    paths = decoded(known.records, STRINGS, names)
    return Request(
        FrozenList(() if isinstance(paths, Malformed) else paths),
        "stdin" in known.cwd,
        FrozenList((listed,)),
        FrozenList((Wanted(STRINGS, known.stdin or NESTED),)),
    )


def test_gathering_reads_and_decodes_until_a_request_asks_nothing_new() -> None:
    texts = {"listed.json": LISTED, "a": "A", "unasked": "U"}
    known = gathered(
        staged,
        partial(held, texts),
        (),
        Inputs(cwd="work"),
        FrozenOrderedSet[str](),
    )
    assert known.texts == {"listed.json": LISTED, "a": "A"}
    assert known.cwd == "work"
    assert known.records == {
        Wanted(STRINGS, LISTED): ["a", "b"],
        Wanted(STRINGS, NESTED): Malformed(
            "Invalid JSON for list (1 validation error)"
        ),
    }


def test_settling_decodes_what_a_request_wants_once_stdin_is_known() -> None:
    known = inputs({"listed.json": LISTED}, '["c"]')
    settled_inputs = settled(staged, (), known)
    assert settled_inputs.texts == known.texts
    assert settled_inputs.records == {
        Wanted(STRINGS, LISTED): ["a", "b"],
        Wanted(STRINGS, '["c"]'): ["c"],
    }
    assert settled(staged, (), settled_inputs) == settled_inputs
