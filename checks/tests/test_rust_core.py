import json
lazy from collections.abc import Mapping, Sequence

from ordered.types import FrozenList

from checks.core.rust_core import (
    BUILDS_NO_STD,
    NO_POINTER,
    TESTS_ONLY,
    UNCONDITIONAL,
    request,
)
from checks.core.rust_core import run as execute
from checks.core.values import Inputs, Outcome, Request
from tests.helpers import (
    assert_findings_name_the_fix,
    entry,
    inputs,
    prepared,
    ran,
    reads,
)


def run(arguments: Sequence[str], given: Inputs) -> Outcome:
    return ran(request, execute, arguments, given)


ROOT = "C:\\work"
CORE_ROOT = "core/src/lib.rs"
SHELL_ROOT = "io/src/lib.rs"


def package(
    name: str, kind: str, layer: str | None = None
) -> Mapping[str, object]:
    return {
        "name": name,
        "targets": [
            {"kind": [kind], "src_path": f"{ROOT}\\{name}\\src\\lib.rs"},
            {"kind": ["test"], "src_path": f"{ROOT}\\{name}\\tests\\it.rs"},
        ],
        "metadata": {"standards": {"layer": layer}}
        if layer is not None
        else None,
    }


METADATA = json.dumps({
    "workspace_root": ROOT,
    "packages": [
        package("core", "lib"),
        package("io", "lib", layer="shell"),
        package("app", "bin"),
    ],
})
FILES = (CORE_ROOT, "core/src/a.rs", "core/README.md", SHELL_ROOT)
ARGUMENTS = ("m.json", "d.jsonl", *FILES)
CLEAN = "#![no_std]\n"


def diagnostic(
    message: str,
    *,
    level: str = "warning",
    code: str | None = "clippy::disallowed_types",
    owner: str = "core",
    file: str | None = CORE_ROOT,
) -> str:
    return json.dumps({
        "reason": "compiler-message",
        "target": {"src_path": f"{ROOT}\\{owner}\\src\\lib.rs"},
        "message": {
            "level": level,
            "message": message,
            "code": {"code": code} if code is not None else None,
            "spans": [{"file_name": file, "line_start": 7, "is_primary": True}]
            if file is not None
            else [],
        },
    })


def checked(
    *diagnostics: str,
    root: str = CLEAN,
    other: str = "",
    exceptions: str | None = None,
) -> Outcome:
    texts = {
        "m.json": METADATA,
        "d.jsonl": "\n".join(diagnostics),
        CORE_ROOT: root,
        "core/src/a.rs": other,
    }
    if exceptions is not None:
        texts |= {"exceptions.toml": exceptions}
    outcome = run(ARGUMENTS, inputs(texts))
    assert_findings_name_the_fix(outcome)
    return outcome


def test_request_reads_the_core_sources_once_the_metadata_is_known() -> None:
    fixed = ("exceptions.toml", "m.json", "d.jsonl")
    assert reads(request(ARGUMENTS, Inputs())) == Request(FrozenList(fixed))
    known = prepared(request, ARGUMENTS, inputs({"m.json": METADATA}))
    assert reads(request(ARGUMENTS, known)) == Request(
        FrozenList((*fixed, CORE_ROOT, "core/src/a.rs"))
    )


def test_a_clean_core_passes() -> None:
    assert checked(json.dumps({"reason": "build-finished"}), "noise") == (
        Outcome(FrozenList(("no_std: core",)))
    )
    empty = json.dumps({"workspace_root": ROOT, "packages": []})
    assert run(("m.json", "d.jsonl"), inputs({"m.json": empty})) == Outcome(
        FrozenList(("no libraries",))
    )


def test_the_root_declares_no_std_unconditionally() -> None:
    assert checked(root="#![cfg_attr(not(test), no_std)]\n").status == 0
    assert (
        checked(root="// #![no_std]\n#![no_std] // pure // core\n").status == 0
    )
    for root in ("", '#![cfg_attr(not(target_os = "none"), no_std)]\n'):
        assert checked(root=root).lines == (
            f"{CORE_ROOT}:1: {UNCONDITIONAL}",
            "Found 1 issues",
        )


def test_std_is_for_tests_only() -> None:
    allowed = "#[cfg(test)]\n\nextern crate std;\n#[cfg(test)] extern crate std;\n// extern crate std;\n"
    assert checked(other=allowed).status == 0
    gated = '#[cfg(feature = "std")]\nextern crate std as host;\n'
    assert checked(other=gated).lines == (
        f"core/src/a.rs:2: {TESTS_ONLY}",
        "Found 1 issues",
    )
    apart = "#[cfg(test)]\nfn f() {}\nextern crate std;\n"
    first_line, *_ = checked(other=apart).lines
    assert first_line == f"core/src/a.rs:3: {TESTS_ONLY}"
    first = "extern crate std;\nfn f() {}\n#[cfg(test)]\n"
    first_line, *_ = checked(other=first).lines
    assert first_line == f"core/src/a.rs:1: {TESTS_ONLY}"


def test_core_libraries_use_no_pointers() -> None:
    box = diagnostic("use of a disallowed type `alloc::boxed::Box`")
    assert checked(box, box).lines == (
        f"{CORE_ROOT}:7: uses `alloc::boxed::Box`; fix: {NO_POINTER}",
        "Found 1 issues",
    )
    ignored = (
        diagnostic("use of a disallowed type `alloc::rc::Rc`", owner="io"),
        diagnostic("use of a disallowed type `core::cell::Cell`"),
        diagnostic("use of `alloc::sync::Arc`", code="clippy::other"),
        diagnostic("use of a disallowed type", code=None),
        diagnostic("use of a disallowed type `alloc::sync::Arc`", file=None),
    )
    assert checked(*ignored).status == 0


def test_a_box_exception_covers_a_file() -> None:
    arc = diagnostic("use of a disallowed type `alloc::sync::Arc`")
    assert checked(arc, exceptions=entry(CORE_ROOT, "box")).status == 0
    assert checked(arc, exceptions=entry(CORE_ROOT, "api")).status == 1


def test_build_errors_are_reported() -> None:
    error = diagnostic(
        "can't find crate for `std`", level="error", code="E0463"
    )
    assert checked(error).lines == (
        f"{CORE_ROOT}:7: can't find crate for `std`; fix: {BUILDS_NO_STD}",
        "Found 1 issues",
    )
    assert checked(diagnostic("aborting", level="error", file=None)).status == 0
    unsourced = diagnostic(
        "can't find crate for `std`", level="error", file="clippy.toml"
    )
    first_line, *_ = checked(unsourced).lines
    assert first_line == (
        f"{CORE_ROOT}:1: can't find crate for `std`; fix: {BUILDS_NO_STD}"
    )
    lineless = error.replace('"line_start": 7', '"line_start": null')
    first_line, *_ = checked(lineless).lines
    assert first_line == (
        f"{CORE_ROOT}:0: can't find crate for `std`; fix: {BUILDS_NO_STD}"
    )


def test_findings_sort_by_line() -> None:
    text = "\nextern crate std;" + "\n" * 9 + "extern crate std;\n"
    assert checked(other=text).lines == (
        f"core/src/a.rs:2: {TESTS_ONLY}",
        f"core/src/a.rs:11: {TESTS_ONLY}",
        "Found 2 issues",
    )


def test_every_core_library_is_named() -> None:
    metadata = json.dumps({
        "workspace_root": ROOT,
        "packages": [package("core", "lib"), package("wire", "rlib")],
    })
    texts = {"m.json": metadata, CORE_ROOT: CLEAN, "wire/src/lib.rs": CLEAN}
    assert run(("m.json", "d.jsonl"), inputs(texts)).lines == (
        "no_std: core wire",
    )


def test_a_completed_core_check_reports_a_stale_box_exception() -> None:
    texts = {
        "m.json": METADATA,
        "d.jsonl": "",
        CORE_ROOT: CLEAN,
        "exceptions.toml": entry("core/**/*.rs", "box"),
    }
    completed = run((*ARGUMENTS, "--completed"), inputs(texts))
    first, *_ = completed.lines
    assert completed.status == 1
    assert "exceptions.toml (core/**/*.rs, box)" in first
    assert run(ARGUMENTS, inputs(texts)).status == 0
    texts |= {"d.jsonl": diagnostic("use of a disallowed type `alloc::rc::Rc`")}
    assert run((*ARGUMENTS, "--completed"), inputs(texts)).status == 0
