from ordered.types import FrozenList, FrozenOrderedSet

from checks.base.schema import Malformed
from checks.rules.docs.doc_links import scope_of
from checks.rules.docs.placement import (
    ROOT_FILES,
    DocsDocument,
    DocsFields,
    Placement,
    load,
    misplaced,
    relative,
)

INDEX = "".join(
    f"100644 a 0\t{path}\0"
    for path in (
        "AGENTS.md",
        "CLAUDE.md",
        "LICENSE.md",
        "README.md",
        "docs/a/b.md",
        "docsearch.md",
        "pkg/README.md",
        "pkg/docs/notes.md",
        "pkg/main.py",
    )
)


def test_the_defaults_allow_the_root_files_the_docs_folder_and_part_readmes() -> (
    None
):
    found = misplaced(scope_of(INDEX, ""), Placement(), FrozenList(("pkg",)))

    assert [head for head, _, _ in (line.partition(":") for line in found)] == [
        "docsearch.md",
        "pkg/docs/notes.md",
    ]


def test_a_part_gate_reports_its_own_paths_and_keeps_its_readme() -> None:
    found = misplaced(scope_of(INDEX, "pkg/"), Placement(), FrozenList())

    assert [head for head, _, _ in (line.partition(":") for line in found)] == [
        "docs/notes.md"
    ]


def test_the_root_part_owns_the_root_readme() -> None:
    placement = Placement("docs", FrozenOrderedSet[str]())
    found = misplaced(scope_of(INDEX, ""), placement, FrozenList(("pkg", ".")))

    assert "README.md" not in "".join(found)
    assert any(line.startswith("AGENTS.md:") for line in found)


def test_no_table_gives_the_defaults() -> None:
    assert load(None).placement == Placement("docs", ROOT_FILES)
    assert load(DocsDocument()).problems == ()


def test_a_table_replaces_the_folder_and_the_files() -> None:
    placed = load(DocsDocument(docs=DocsFields(folder="guide", files=["A.md"])))

    assert placed.placement == Placement("guide", FrozenOrderedSet(("A.md",)))
    assert placed.problems == ()


def test_malformed_toml_and_a_docs_value_that_is_no_table_fail() -> None:
    assert load(Malformed("Invalid TOML")).placement == Placement()
    assert load(DocsDocument(docs=None)).placement == Placement()
    assert load(Malformed("Invalid TOML at line 1, column 2")).problems == (
        (
            "checks.toml: Invalid TOML at line 1, column 2; fix: correct the TOML there"
        ),
    )
    assert load(DocsDocument(docs=None)).problems == (
        (
            "checks.toml: [docs] is not a table; fix: write it as `[docs]`"
            " with `folder` and `files`"
        ),
    )


def test_only_plain_relative_paths_count() -> None:
    assert relative("docs")
    assert relative("docs/guide")
    for path in ("", ".", "/docs", "../docs", "a/../b", "a\\b", "a//b", 3):
        assert not relative(path), path


def test_unknown_keys_fail_together_and_leave_the_defaults() -> None:
    placed = load(DocsDocument(docs=DocsFields(folder="guide", why=1, how=2)))

    assert placed.placement == Placement()
    assert placed.problems == (
        (
            "checks.toml: [docs] has unknown keys: how, why; fix: remove"
            " them, keeping `folder` and `files`"
        ),
    )
