from json import dumps
from typing import Final
lazy from collections.abc import Mapping, Sequence

import pytest
from checks.base.schema import JsonValue, Wanted
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_testkit.fixes import assert_findings_name_the_fix
from standards_testkit.helpers import entry, load

from standards_rust.rules.rust_api import documents
from standards_rust.rules.rustdoc import OBJECT_PAYLOAD, unchecked
from tests.texts import api_run as run
from tests.texts import read_metadata

ONLY_DATA: Final = (
    "; fix: take the plain values it would give, and keep the trait, closure"
    " or future in the shell, or, if it can't apply, an `api` exception with"
    " its reason"
)
PATHS: Final = FrozenOrderedDict({
    "1": {"path": ["demo", "Store"], "crate_id": 0},
    "2": {"path": ["core", "clone", "Clone"], "crate_id": 1},
    "3": {"path": ["core", "ops", "function", "Fn"], "crate_id": 1},
    "4": {
        "path": ["core", "iter", "traits", "iterator", "Iterator"],
        "crate_id": 1,
    },
    "5": {"path": ["core", "convert", "From"], "crate_id": 1},
    "9": {"path": [1, 2], "crate_id": 1},
})


def pointer() -> Mapping[str, object]:
    return {"function_pointer": {}}


def bound(trait: str, path: str = "", args: object = None) -> object:
    return {"trait_bound": {"trait": {"id": trait, "path": path, "args": args}}}


def dyn(*traits: str) -> object:
    return {
        "dyn_trait": {"traits": [{"trait": {"id": trait}} for trait in traits]}
    }


def generics(*params: object, where: Sequence[object] = ()) -> object:
    return {"params": FrozenList(params), "where_predicates": FrozenList(where)}


def param(name: str, *bounds: object) -> object:
    return {"name": name, "kind": {"type": {"bounds": FrozenList(bounds)}}}


def span(line: int, filename: str = "core/src/lib.rs") -> object:
    return {"filename": filename, "begin": [line, 1]}


def function(
    name: str,
    at: object,
    inputs: Sequence[object] = (),
    types: object = None,
    *,
    is_async: bool = False,
) -> object:
    signature = {"inputs": [["x", kind] for kind in inputs], "output": dyn()}
    details = {
        "sig": signature,
        "generics": types or generics(),
        "header": {"is_async": is_async},
    }
    return {
        "crate_id": 0,
        "name": name,
        "span": at,
        "inner": {"function": details},
    }


def item(name: str | None, line: int, **inner: object) -> object:
    return {"crate_id": 0, "name": name, "span": span(line), "inner": inner}


def implementation(
    line: int, items: Sequence[str] = (), **details: object
) -> object:
    return item(
        None,
        line,
        impl={"generics": generics(), "items": FrozenList(items), **details},
    )


def document(index: Mapping[str, object], version: int = 61) -> str:
    return dumps({
        "format_version": version,
        "index": {**index},
        "paths": {**PATHS},
    })


METADATA: Final = dumps({
    "target_directory": "C:\\work\\target",
    "packages": [
        {
            "name": "demo-core",
            "targets": [{"name": "demo-core", "kind": ["lib"]}],
        },
        {"name": "io", "targets": [{"name": "io", "kind": ["rlib", "cdylib"]}]},
        {"name": "app", "targets": [{"name": "app", "kind": ["bin"]}]},
    ],
})
DOC: Final = "C:/work/target/doc/demo_core.json"


def check(
    index: Mapping[str, object],
    exceptions: str = "",
    version: int = 61,
    *,
    completed: bool = True,
) -> FrozenList[str]:
    outcome = run(
        (document(index, version),), load(exceptions), completed=completed
    )
    if not any(line.startswith("exceptions.toml (") for line in outcome.lines):
        assert_findings_name_the_fix(outcome)
    return outcome.lines


def test_documents_for_the_named_library_packages() -> None:
    assert documents(
        read_metadata(METADATA), packages=("demo-core", "io", "app")
    ) == (DOC, "C:/work/target/doc/io.json")


def test_data_only_api_passes() -> None:
    vector = {
        "resolved_path": {
            "path": "Vec",
            "args": {
                "angle_bracketed": {"args": [{"type": {"primitive": "u8"}}]}
            },
        }
    }
    index = {
        "10": function("plain", span(3), [vector]),
        "11": function(
            "cloned",
            span(4),
            [{"generic": "T"}],
            generics(param("T", bound("2"))),
        ),
        "12": {
            "crate_id": 1,
            "name": "foreign",
            "inner": {"function": {"header": {"is_async": True}}},
        },
    }
    assert check(index) == ("All checks passed",)


def test_every_way_to_hand_the_core_an_effect() -> None:
    callback = {
        "impl_trait": [
            bound("3", args={"parenthesized": {"inputs": [pointer()]}})
        ]
    }
    lines_bound = {"bound_predicate": {"bounds": [bound("4")]}}
    index = {
        "20": function(
            "port",
            span(5),
            [{"generic": "S"}],
            generics(param("S", bound("1"))),
        ),
        "21": function(
            "dyn_port", span(6), [{"borrowed_ref": {"type": dyn("1", "2")}}]
        ),
        "22": function("callback", span(7), [callback]),
        "23": function("pointer", span(8), [pointer()]),
        "24": function("later", span(9), is_async=True),
        "25": function("lines", span(10), (), generics(where=[lines_bound])),
        "26": function(
            "unknown", span(11), [{"impl_trait": [bound("99", path="Mystery")]}]
        ),
        "27": function(
            "odd", span(12), [{"impl_trait": [bound("9", path="Odd")]}]
        ),
        "30": item("clock", 13, struct_field=pointer()),
        "31": item(
            "Engine", 14, struct={"generics": generics(param("S", bound("1")))}
        ),
        "32": {
            "crate_id": 0,
            "name": "Clock",
            "span": span(2, "core/src/types.rs"),
            "inner": {
                "type_alias": {"generics": generics(), "type": pointer()}
            },
        },
    }
    assert check(index) == (
        f"core/src/lib.rs:5: `port` is bounded by `demo::Store`{ONLY_DATA}",
        f"core/src/lib.rs:6: `dyn_port` takes a trait object `dyn demo::Store, core::clone::Clone`{ONLY_DATA}",
        f"core/src/lib.rs:7: `callback` is bounded by `core::ops::function::Fn`{ONLY_DATA}",
        f"core/src/lib.rs:7: `callback` takes a function pointer{ONLY_DATA}",
        f"core/src/lib.rs:8: `pointer` takes a function pointer{ONLY_DATA}",
        f"core/src/lib.rs:9: `later` is async{ONLY_DATA}",
        f"core/src/lib.rs:10: `lines` is bounded by `core::iter::traits::iterator::Iterator`{ONLY_DATA}",
        f"core/src/lib.rs:11: `unknown` is bounded by `Mystery`{ONLY_DATA}",
        f"core/src/lib.rs:12: `odd` is bounded by `Odd`{ONLY_DATA}",
        f"core/src/lib.rs:13: `clock` takes a function pointer{ONLY_DATA}",
        f"core/src/lib.rs:14: `Engine` is bounded by `demo::Store`{ONLY_DATA}",
        f"core/src/types.rs:2: `Clock` takes a function pointer{ONLY_DATA}",
        "Found 12 issues",
    )


def test_an_unknown_trait_without_a_path_is_named_unknown() -> None:
    index = {"20": function("port", span(5), [dyn("99")])}
    assert check(index) == (
        f"core/src/lib.rs:5: `port` takes a trait object `dyn <unknown trait>`{ONLY_DATA}",
        "Found 1 issues",
    )


def test_only_types_outside_function_pointers_are_decoded() -> None:
    traits: JsonValue = {"traits": []}
    inside: JsonValue = {
        "function_pointer": {"sig": {"inputs": [{"dyn_trait": traits}]}}
    }
    assert not FrozenList(unchecked(inside))
    assert FrozenList(unchecked([{"dyn_trait": traits}, inside])) == (
        Wanted(schema=OBJECT_PAYLOAD, text=dumps(traits)),
    )


def test_impls() -> None:
    boxed_fn = {"angle_bracketed": {"args": [{"type": dyn("3")}]}}
    index = {
        "1": item("Store", 19, trait={"generics": generics()}),
        "40": implementation(20, ("41",), trait={"id": "5", "args": boxed_fn}),
        "41": function("from", span(21), [dyn()]),
        "42": implementation(22, generics=generics(param("I", bound("4")))),
        "43": implementation(
            23,
            ("44",),
            is_synthetic=True,
            generics=generics(param("T", bound("4"))),
        ),
        "44": function("synthetic_method", span(24), [pointer()]),
        "45": implementation(
            25,
            ("46",),
            blanket_impl={"generic": "T"},
            generics=generics(param("T", bound("4"))),
        ),
        "46": function("blanket_method", span(26), [pointer()]),
        "47": implementation(27, ("48",), trait={"id": "1"}),
        "48": function("load", span(28), [pointer()]),
        "50": {
            "crate_id": 1,
            "inner": {"impl": {"trait": {"id": "2"}, "items": ["51"]}},
        },
        "51": function("not_foreign_impl_member", span(29), [pointer()]),
    }
    assert check(index) == (
        f"core/src/lib.rs:20: `impl` takes a trait object `dyn core::ops::function::Fn`{ONLY_DATA}",
        f"core/src/lib.rs:22: `impl` is bounded by `core::iter::traits::iterator::Iterator`{ONLY_DATA}",
        f"core/src/lib.rs:28: `load` takes a function pointer{ONLY_DATA}",
        f"core/src/lib.rs:29: `not_foreign_impl_member` takes a function pointer{ONLY_DATA}",
        "Found 4 issues",
    )


def test_findings_are_deduplicated_and_sorted() -> None:
    index = {
        "60": function("z", span(1, "b.rs"), [pointer(), pointer()]),
        "61": function("a", span(9), [pointer()]),
        "62": function("b", span(3), [pointer()]),
        "63": function("y", span(3), [pointer()]),
    }
    assert check(index)[:-1] == (
        f"b.rs:1: `z` takes a function pointer{ONLY_DATA}",
        f"core/src/lib.rs:3: `b` takes a function pointer{ONLY_DATA}",
        f"core/src/lib.rs:3: `y` takes a function pointer{ONLY_DATA}",
        f"core/src/lib.rs:9: `a` takes a function pointer{ONLY_DATA}",
    )


def test_missing_spans_and_names() -> None:
    index = {
        "70": {"crate_id": 0, "inner": {"struct_field": pointer()}},
        "71": {
            "crate_id": 0,
            "name": "x",
            "span": {"filename": "a.rs", "begin": ["1"]},
            "inner": {"struct_field": pointer()},
        },
        "72": {
            "crate_id": 0,
            "name": "y",
            "span": {"filename": "a.rs", "begin": ()},
            "inner": {"struct_field": pointer()},
        },
    }
    assert check(index)[:-1] == (
        f"?:0: `impl` takes a function pointer{ONLY_DATA}",
        f"a.rs:0: `x` takes a function pointer{ONLY_DATA}",
        f"a.rs:0: `y` takes a function pointer{ONLY_DATA}",
    )


EXCEPTED_INDEX: Final = FrozenOrderedDict({
    "80": function("a", span(1), [pointer()]),
    "81": function("b", span(2, "core/src/other.rs"), [pointer()]),
})


def test_an_api_exception_covers_matching_files_only() -> None:
    assert check(EXCEPTED_INDEX, entry("core/src/lib.rs", rule="api")) == (
        f"core/src/other.rs:2: `b` takes a function pointer{ONLY_DATA}",
        "Found 1 issues",
    )


@pytest.mark.parametrize(
    "exceptions",
    [
        entry("core/src/lib.rs", rule="shell"),
        entry("core/**", rule="flaky"),
        "",
    ],
)
def test_other_exceptions_leave_api_findings(exceptions: str) -> None:
    assert len(check(EXCEPTED_INDEX, exceptions)) == 3


def test_no_exceptions_file_covers_nothing() -> None:
    assert len(run((document(EXCEPTED_INDEX),), load(None)).lines) == 3


def test_untested_format() -> None:
    assert check({}, version=62) == (
        "rustdoc.py:0: rustdoc JSON format 62 is untested; fix: check rustdoc.py against it and add 62 to FORMATS",
        "Found 1 issues",
    )


def test_an_api_exception_stays_live_until_the_last_match_disappears() -> None:
    entries = entry("core/**/*.rs", rule="api") + entry(
        "core/src/lib.rs", rule="api"
    )
    assert check(EXCEPTED_INDEX, entries) == ("All checks passed",)
    broad, exact, summary = check({}, entries)
    assert "exceptions.toml (core/**/*.rs, api)" in broad
    assert "exceptions.toml (core/src/lib.rs, api)" in exact
    assert summary == "Found 2 issues"
    assert next(reversed(check({}, entries, version=62))) == "Found 1 issues"
    assert check({}, entries, completed=False) == ("All checks passed",)
    assert check({}) == ("All checks passed",)


def test_an_untested_format_is_an_api_finding() -> None:
    found = run((document({}, 62),), load("")).findings
    assert FrozenList(finding.rule for finding in found) == ("api",)
