import json
lazy from collections.abc import Mapping

import pytest
from checks.base.values import Verdict
from checks.runtime.decoder import decode_json
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.fixes import assert_findings_name_the_fix
from standards_testkit.helpers import entry, load

from standards_rust.rules.public_items import (
    PublicDocument,
    PublicItem,
    UnreadDocument,
    public_items,
)
from standards_rust.rules.scip import Document, Occurrence
from standards_rust.rules.unused_public import (
    NO_ANALYZER,
    NO_CARGO,
    NO_LIBRARIES,
    UNINDEXED,
    Library,
    findings,
    run,
    settled,
    stopped,
    workspace,
)

LIBRARY = "a/src/lib.rs"
APP = "b/src/main.rs"
ROOTS = FrozenOrderedDict({"a": "a", "b": "b"})
TEXTS = FrozenOrderedDict({APP: "let w = a::Wrap(4);\nlet t: a::Tuple = x;\n"})


def name(descriptors: str, package: str = "a") -> str:
    return f"rust-analyzer cargo {package} 0.1.0 {descriptors}"


def at(
    line: int, descriptors: str, roles: int = 0, column: int = 0
) -> Occurrence:
    return Occurrence(line, column, name(descriptors), roles)


DOCUMENTS = (
    Document(
        LIBRARY,
        FrozenList((
            at(0, "lib/only_tests().", 1),
            at(1, "lib/Point#", 1),
            at(1, "lib/Point#x.", 1),
            at(2, "lib/Point#x."),
            at(3, "lib/Speak#", 1),
            at(3, "lib/Speak#speak().", 1),
            at(4, "lib/Other#", 1),
            at(4, "lib/Other#other().", 1),
            at(5, "lib/Wrap#", 1),
            at(6, "lib/Tuple#", 1),
            at(7, "lib/G1#", 1),
            at(7, "lib/G2#", 1),
            at(8, "lib/one/", 1),
            at(9, "lib/imported().", 1),
            at(10, "local 1", 1),
        )),
    ),
    Document(
        APP,
        FrozenList((
            at(0, "lib/Wrap#", column=11),
            at(1, "lib/Tuple#", column=10),
            at(2, "lib/Point#"),
            at(3, "lib/impl#[Dog][Speak]speak()."),
            at(3, "lib/Speak#"),
            at(4, "lib/impl#[G1]get()."),
            at(5, "lib/one/helper()."),
            at(5, "lib/two/helper()."),
            at(6, "lib/imported().", 2),
            at(7, "lib/Other#"),
            Occurrence(8, 0, name("main/impl#[Cat][Other]other().", "b"), 1),
            at(9, "lib/`Bounded<u8, MIN, MAX>`#", 0),
            at(9, "lib/impl#[`Bounded<u8, MIN, MAX>`]get()."),
        )),
    ),
    Document("a/tests/only.rs", FrozenList((at(0, "lib/only_tests()."),))),
)


def item(
    item_name: str,
    line: int,
    owner: str = "",
    *,
    trait_item: bool = False,
    tuple_field: bool = False,
) -> PublicItem:
    return PublicItem(
        item_name, LIBRARY, line, line, owner, trait_item, tuple_field
    )


ITEMS = FrozenList((
    item("only_tests", 1),
    item("Point", 2),
    item("x", 2, "Point"),
    item("speak", 4, "Speak", trait_item=True),
    item("other", 5, "Other", trait_item=True),
    item("0", 6, "Wrap", tuple_field=True),
    item("0", 7, "Tuple", tuple_field=True),
    item("get", 8, "G1"),
    item("get", 8, "G2"),
    item("helper", 9),
    item("imported", 10),
    item("get", 11, "Bounded<u8, MIN, MAX>"),
    item("get", 11, "Bounded<u16, MIN, MAX>"),
))


def checked(
    items: FrozenList[PublicItem] | UnreadDocument = ITEMS,
) -> FrozenList[tuple[str, int]]:
    space = workspace(DOCUMENTS, ROOTS, TEXTS)
    return FrozenList(
        (found.rule, found.line)
        for found in findings(space, (Library("a", "a", items),))
    )


def test_findings_report_items_no_other_crate_uses() -> None:
    assert checked() == (
        ("unused-public:only_tests", 1),
        ("unused-public:Point::x", 2),
        ("unused-public:Tuple::0", 7),
        ("unused-public:G2::get", 8),
        ("unused-public:helper", 9),
        ("unused-public:imported", 10),
        ("unused-public:Bounded::get", 11),
    )


def test_findings_say_how_each_item_is_used() -> None:
    space = workspace(DOCUMENTS, ROOTS, TEXTS)
    messages = FrozenOrderedDict(
        (found.rule, found.message)
        for found in findings(space, (Library("a", "a", ITEMS),))
    )
    assert "used only inside `a`" in messages.get("unused-public:Point::x", "")
    assert "no code outside tests" in messages.get(
        "unused-public:only_tests", ""
    )
    assert "uses are unknown" in messages.get("unused-public:helper", "")


def test_findings_report_an_unread_rustdoc_format() -> None:
    assert checked(UnreadDocument(99)) == (("unused-public", 0),)


def test_run_honours_exceptions_and_reports_stale_ones() -> None:
    space = workspace(DOCUMENTS, ROOTS, TEXTS)
    libraries = (Library("a", "a", ITEMS),)
    exceptions = load(
        entry(LIBRARY, "unused-public:only_tests")
        + entry(LIBRARY, "unused-public:Gone")
    )
    outcome = run(space, libraries, exceptions, completed=True)
    rules = [found.rule for found in outcome.findings]
    assert "unused-public:only_tests" not in rules
    assert "stale-exception" in rules
    assert_findings_name_the_fix(
        run(space, libraries, load(None), completed=True)
    )
    unfinished = run(space, libraries, exceptions, completed=False)
    assert "stale-exception" not in [
        found.rule for found in unfinished.findings
    ]


@pytest.mark.parametrize(
    ("statuses", "indexed", "log", "expected"),
    [
        ({}, 0, "", NO_LIBRARIES),
        ({"a": 127}, 0, "", NO_CARGO),
        ({"a": 0}, 127, "", NO_ANALYZER),
        ({"a": 0}, 1, "error: Unknown binary 'rust-analyzer'", NO_ANALYZER),
        ({"a": 0}, 1, "error", UNINDEXED),
        ({"a": 1}, 0, "", UNINDEXED),
        ({"a": 0, "b": 1}, 0, "", None),
    ],
)
def test_stopped_names_why_the_unit_cannot_run(
    statuses: Mapping[str, int],
    indexed: int,
    log: str,
    expected: Verdict | None,
) -> None:
    assert stopped(statuses, indexed, log) == expected


def test_settled_fails_when_a_library_was_not_documented() -> None:
    passed = Verdict("passed")
    assert settled(passed, {"a": 0}) == passed
    assert settled(passed, {"a": 0, "b": 1}).status == "failed"


def span(line: int, end: int | None = None) -> dict[str, object]:
    return {"filename": LIBRARY, "begin": [line, 1], "end": [end or line, 9]}


def entry_of(
    kind: str, details: object, item_name: str | None = None, **extra: object
) -> dict[str, object]:
    return {
        "crate_id": 0,
        "name": item_name,
        "span": span(1),
        "visibility": "public",
        "inner": {kind: details},
        **extra,
    }


def resolved(path: str, *arguments: object) -> object:
    angle = {"angle_bracketed": {"args": list(arguments), "constraints": []}}
    return {"resolved_path": {"path": path, "id": 9, "args": angle}}


RUSTDOC = FrozenOrderedDict({
    "1": entry_of("function", {}, "free"),
    "2": entry_of(
        "struct", {"kind": {"plain": {"fields": [3, 4]}}, "impls": []}, "Point"
    ),
    "3": entry_of("struct_field", {}, "x"),
    "4": entry_of("struct_field", {}, "y", visibility="default"),
    "5": entry_of("struct", {"kind": {"tuple": [6, None]}}, "Wrap"),
    "6": entry_of("struct_field", {}, "0"),
    "7": entry_of("enum", {"variants": [8]}, "Mode"),
    "8": entry_of("variant", {"kind": "plain"}, "On", visibility="default"),
    "10": entry_of("trait", {"items": [11]}, "Speak"),
    "11": entry_of("function", {}, "speak", visibility="default"),
    "12": entry_of(
        "impl",
        {
            "for": resolved(
                "crate::Bounded",
                {"type": {"primitive": "u8"}},
                {"const": {"expr": "MIN"}},
                {"type": {"generic": "MAX"}},
                {"lifetime": "'a"},
                {"type": {"borrowed_ref": {"type": {"slice": {"tuple": []}}}}},
                {"infer": {}},
            ),
            "trait": None,
            "items": [13, 14],
            "is_synthetic": False,
            "blanket_impl": None,
        },
        visibility="default",
    ),
    "13": entry_of("function", {}, "get"),
    "14": entry_of("function", {}, "hidden", visibility="crate"),
    "15": entry_of(
        "impl",
        {"for": resolved("Wrap"), "trait": {"path": "Clone"}, "items": [16]},
    ),
    "16": entry_of("function", {}, "clone", visibility="default"),
    "17": {**entry_of("function", {}, "foreign"), "crate_id": 1},
    "18": {**entry_of("function", {}, "std"), "span": {"filename": "/rustc/x"}},
    "19": entry_of("module", {}, "inner"),
    "20": entry_of("union", {"fields": [21]}, "Bits"),
    "21": entry_of("struct_field", {}, "raw"),
})


def test_public_items_lists_each_public_item_and_its_owner() -> None:
    document = decode_json(json.dumps({"index": dict(RUSTDOC)}), PublicDocument)
    assert isinstance(document, PublicDocument)
    found = sorted(
        (listed.owner, listed.name, listed.trait_item, listed.tuple_field)
        for listed in public_items(document.index)
    )
    assert found == sorted([
        ("", "free", False, False),
        ("", "Point", False, False),
        ("Point", "x", False, False),
        ("", "Wrap", False, False),
        ("Wrap", "0", False, True),
        ("", "Mode", False, False),
        ("Mode", "On", False, False),
        ("", "Speak", False, False),
        ("Speak", "speak", True, False),
        ("Bounded<u8, MIN, MAX, 'a, &[?], ?>", "get", False, False),
        ("", "Bits", False, False),
        ("Bits", "raw", False, False),
    ])
