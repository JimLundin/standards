import ast
from typing import TYPE_CHECKING

from checks.base.comments import named_children, node_text
from checks.base.exceptions import RECORD_FORMAT, Issue
from checks.rules.repository.use_paths import path_of, rust_imports
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from checks.base.comments import Source, SyntaxNode

    from standards_rust.rules.clippy import ClippyBan

ASSERT_COMPARISON = "assert-comparison"
ASSERTIONS = FrozenOrderedSet(("assert", "debug_assert"))
LOOSER = FrozenOrderedSet(("&&", "||", "|", "..", "..=", "="))


def use_references(node: SyntaxNode, line: int) -> Iterator[tuple[int, str]]:
    for _, imported in rust_imports(node):
        yield line, imported
        parent, _, _ = imported.rpartition("::")
        yield line, parent


def type_references(syntax: SyntaxNode) -> Iterator[tuple[int, str]]:
    for node in named_children(syntax):
        line = node.start_point.row + 1
        if node.type == "use_declaration":
            yield from use_references(node, line)
        elif node.type == "scoped_identifier":
            path = node.child_by_field_name("path")
            if path is not None:
                yield line, path_of(path)


def explain_ban(ban: ClippyBan) -> str:
    reason = ban.options.get("reason")
    fix = reason if isinstance(reason, str) else "fix: choose an allowed type"
    return f"uses a disallowed type `{ban.path}`; {fix}"


def rust_trees(
    sources: Mapping[str, Source],
) -> Iterator[tuple[str, SyntaxNode]]:
    for file, source in sources.items():
        if (
            file.endswith(".rs")
            and source.syntax is not None
            and not isinstance(source.syntax, ast.Module)
        ):
            yield file, source.syntax


def type_issues(
    sources: Mapping[str, Source], bans: Sequence[ClippyBan]
) -> Iterator[Issue]:
    messages = FrozenOrderedDict(
        (ban.path, explain_ban(ban))
        for ban in bans
        if ban.path.startswith(("serde_", "toml::", "ciborium::", "rmpv::"))
    )
    for file, syntax in rust_trees(sources):
        yield from (
            Issue(
                f"{file}:{line}", f"[{RECORD_FORMAT}] {message}", RECORD_FORMAT
            )
            for line, path in FrozenOrderedSet(type_references(syntax))
            if (message := messages.get(path)) is not None
        )


def macro_name(node: SyntaxNode) -> str:
    if node.type == "scoped_identifier":
        name = node.child_by_field_name("name")
        return node_text(name) if name is not None else ""
    return node_text(node) if node.type == "identifier" else ""


def condition(arguments: SyntaxNode) -> FrozenList[str]:
    tokens = FrozenList(node_text(child) for child in arguments.children[1:-1])
    return FrozenList(tokens[: tokens.index(",")]) if "," in tokens else tokens


def compares_unequal(arguments: SyntaxNode) -> bool:
    tokens = condition(arguments)
    return tokens.count("!=") == 1 and LOOSER.isdisjoint(tokens)


def assertions(node: SyntaxNode) -> Iterator[tuple[str, SyntaxNode]]:
    children = node.children
    for name, bang, arguments in zip(
        children, children[1:], children[2:], strict=False
    ):
        macro = macro_name(name)
        if (
            macro in ASSERTIONS
            and bang.type == "!"
            and arguments.type == "token_tree"
        ):
            yield macro, arguments


def assertion_issue(file: str, macro: str, arguments: SyntaxNode) -> Issue:
    shown = f"use `{macro}_ne!(a, b)`, which shows both values"
    message = f"`{macro}!(a != b)` reports only that it failed; {shown}"
    return Issue(
        f"{file}:{arguments.start_point.row + 1}",
        f"[{ASSERT_COMPARISON}] {message}",
        ASSERT_COMPARISON,
    )


def assertion_issues(sources: Mapping[str, Source]) -> Iterator[Issue]:
    for file, syntax in rust_trees(sources):
        yield from (
            assertion_issue(file, macro, arguments)
            for node in named_children(syntax)
            for macro, arguments in assertions(node)
            if compares_unequal(arguments)
        )
