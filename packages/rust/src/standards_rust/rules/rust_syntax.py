import ast
from typing import TYPE_CHECKING

from checks.base.comments import named_children
from checks.base.exceptions import RECORD_FORMAT, Issue
from checks.rules.repository.use_paths import path_of, rust_imports
from ordered.types import FrozenOrderedDict, FrozenOrderedSet

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from checks.base.comments import Source, SyntaxNode

    from standards_rust.rules.clippy import ClippyBan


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


def type_issues(
    sources: Mapping[str, Source], bans: Sequence[ClippyBan]
) -> Iterator[Issue]:
    messages = FrozenOrderedDict(
        (ban.path, explain_ban(ban))
        for ban in bans
        if ban.path.startswith(("serde_", "toml::", "ciborium::", "rmpv::"))
    )
    for file, source in sources.items():
        if (
            file.endswith(".rs")
            and source.syntax is not None
            and not isinstance(source.syntax, ast.Module)
        ):
            yield from (
                Issue(
                    f"{file}:{line}",
                    f"[{RECORD_FORMAT}] {message}",
                    RECORD_FORMAT,
                )
                for line, path in FrozenOrderedSet(
                    type_references(source.syntax)
                )
                if (message := messages.get(path)) is not None
            )
