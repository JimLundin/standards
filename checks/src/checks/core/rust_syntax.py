import ast
from typing import TYPE_CHECKING

from ordered import FrozenOrderedDict, FrozenOrderedSet

from checks.core.comments import named_children, node_text
from checks.core.exceptions import RECORD_FORMAT, Issue

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from checks.core.clippy import ClippyBan
    from checks.core.comments import Source, SyntaxNode
    from checks.core.exceptions import Exceptions


def path_of(node: SyntaxNode) -> str:
    name = node.child_by_field_name("name")
    path = node.child_by_field_name("path")
    if node.type == "scoped_identifier" and name is not None:
        prefix = f"{path_of(path)}::" if path is not None else ""
        return f"{prefix}{path_of(name)}"
    return node_text(node).removeprefix("r#")


def use_entries(
    node: SyntaxNode, prefix: str = ""
) -> Iterator[tuple[str, str]]:
    path = node.child_by_field_name("path")
    match node.type:
        case "use_list":
            for child in node.named_children:
                yield from use_entries(child, prefix)
        case "scoped_use_list":
            group = node.child_by_field_name("list")
            if path is not None and group is not None:
                yield from use_entries(group, f"{prefix}{path_of(path)}::")
        case "use_wildcard":
            child = next(iter(node.named_children), None)
            imported = (
                f"{prefix}{path_of(child)}"
                if child is not None
                else prefix.removesuffix("::")
            )
            yield "*", imported
        case _:
            alias = node.child_by_field_name("alias")
            target = path_of(node if alias is None or path is None else path)
            imported = (
                prefix.removesuffix("::")
                if target == "self"
                else f"{prefix}{target}"
            )
            _, _, member = imported.rpartition("::")
            name = path_of(alias) if alias is not None else member
            yield name, imported


def rust_imports(node: SyntaxNode) -> Iterator[tuple[str, str]]:
    argument = node.child_by_field_name("argument")
    if node.type == "use_declaration" and argument is not None:
        yield from use_entries(argument)


def type_references(syntax: SyntaxNode) -> Iterator[tuple[int, str]]:
    for node in named_children(syntax):
        line = node.start_point.row + 1
        match node.type:
            case "use_declaration":
                for _, imported in rust_imports(node):
                    yield line, imported
                    parent, _, _ = imported.rpartition("::")
                    yield line, parent
            case "scoped_identifier":
                path = node.child_by_field_name("path")
                if path is not None:
                    yield line, path_of(path)
            case _:
                continue


def explain_ban(ban: ClippyBan) -> str:
    reason = ban.options.get("reason")
    fix = reason if isinstance(reason, str) else "fix: choose an allowed type"
    return f"uses a disallowed type `{ban.path}`; {fix}"


def type_issues(
    sources: Mapping[str, Source],
    bans: Sequence[ClippyBan],
    exceptions: Exceptions,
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
            and not exceptions.covers(RECORD_FORMAT, file)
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
