import ast
from typing import TYPE_CHECKING

from ordered import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.core.comments import named_children, node_text
from checks.core.exceptions import RECORD_FORMAT, Issue

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from checks.core.comments import Source, SyntaxNode
    from checks.core.exceptions import Exceptions

WRITES = FrozenOrderedSet((
    "std::fs::write",
    "fs.writeFile",
    "fs.writeFileSync",
    "fs.promises.writeFile",
))
READS = FrozenOrderedSet((
    "std::fs::read_to_string",
    "fs.readFile",
    "fs.readFileSync",
    "fs.promises.readFile",
))
TRIMS = FrozenOrderedSet(("strip", "rstrip", "trim", "trim_end", "trimEnd"))
JOINS = FrozenOrderedSet(("join",))
SPLITS = FrozenOrderedSet((
    "split",
    "splitn",
    "rsplit",
    "split_once",
    "rsplit_once",
))
WRAPPERS = FrozenOrderedSet((
    "await_expression",
    "parenthesized_expression",
    "try_expression",
))
DELIMITERS = FrozenOrderedSet((",", "|", ";", ":", "=", "\t", r"\t"))


def python_delimiter(node: ast.expr) -> bool:
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value in DELIMITERS
    )


def python_join(node: ast.expr) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "join"
        and python_delimiter(node.func.value)
    )


def python_read(node: ast.expr) -> bool:
    while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr == "read_text":
            return True
        if node.func.attr not in TRIMS:
            break
        node = node.func.value
    return False


def python_match(call: ast.Call) -> bool:
    if not isinstance(call.func, ast.Attribute):
        return False
    if call.func.attr == "write_text":
        return any(python_join(arg) for arg in call.args[:1]) or any(
            item.arg == "data" and python_join(item.value)
            for item in call.keywords
        )
    return (
        call.func.attr in SPLITS
        and (
            any(python_delimiter(arg) for arg in call.args[:1])
            or any(
                item.arg == "sep" and python_delimiter(item.value)
                for item in call.keywords
            )
        )
        and python_read(call.func.value)
    )


def python_lines(tree: ast.Module) -> Iterator[int]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and python_match(node):
            yield node.lineno


def unwrapped(node: SyntaxNode) -> SyntaxNode:
    while node.type in WRAPPERS:
        match node.named_children:
            case [child]:
                node = child
            case _:
                break
    return node


def function(node: SyntaxNode) -> SyntaxNode | None:
    return (
        node.child_by_field_name("function")
        if node.type == "call_expression"
        else None
    )


def method(node: SyntaxNode) -> tuple[str, SyntaxNode | None]:
    callee = function(node)
    if callee is not None:
        receiver = (
            callee.child_by_field_name("value")
            if callee.type == "field_expression"
            else callee.child_by_field_name("object")
        )
        member = (
            callee.child_by_field_name("field")
            if callee.type == "field_expression"
            else callee.child_by_field_name("property")
        )
        if member is not None:
            return node_text(member), receiver
    return "", None


def arguments(node: SyntaxNode) -> FrozenList[SyntaxNode]:
    found = node.child_by_field_name("arguments")
    return FrozenList() if found is None else FrozenList(found.named_children)


def delimiter(node: SyntaxNode) -> bool:
    return (
        node.type in {"string", "string_literal", "char_literal"}
        and node_text(node)[1:-1] in DELIMITERS
    )


def separated(node: SyntaxNode, names: FrozenOrderedSet[str]) -> bool:
    name, _ = method(node)
    position = int(name == "splitn")
    return name in names and any(
        delimiter(arg) for arg in arguments(node)[position : position + 1]
    )


def reads_file(node: SyntaxNode, bindings: Mapping[str, str]) -> bool:
    node = unwrapped(node)
    name, receiver = method(node)
    while name in TRIMS and receiver is not None:
        node = unwrapped(receiver)
        name, receiver = method(node)
    callee = function(node)
    return callee is not None and bound_path(callee, bindings) in READS


def matches_tree(node: SyntaxNode, bindings: Mapping[str, str]) -> bool:
    callee = function(node)
    if callee is None:
        return False
    if bound_path(callee, bindings) in WRITES:
        return any(
            separated(unwrapped(arg), JOINS) for arg in arguments(node)[1:2]
        )
    _, receiver = method(node)
    return (
        receiver is not None
        and separated(node, SPLITS)
        and reads_file(receiver, bindings)
    )


def bound_path(callee: SyntaxNode, bindings: Mapping[str, str]) -> str:
    text = node_text(callee)
    if text.startswith("std::fs::"):
        return text
    separator = "::" if callee.type == "scoped_identifier" else "."
    base, delimiter, suffix = text.partition(separator)
    resolved = bindings.get(base, "")
    return f"{resolved}{delimiter}{suffix}" if resolved else ""


def rust_imports(
    node: SyntaxNode, prefix: str = ""
) -> Iterator[tuple[str, str]]:
    path = node.child_by_field_name("path")
    if node.type == "scoped_use_list" and path is not None:
        entries = node.child_by_field_name("list")
        if entries is not None:
            for entry in entries.named_children:
                yield from rust_imports(entry, f"{prefix}{node_text(path)}::")
        return
    alias = node.child_by_field_name("alias")
    target = node_text(node if path is None or alias is None else path)
    if target == "self":
        base = prefix.removesuffix("::")
    else:
        base = f"{prefix}{target}"
    if base in {"std::fs", *READS, *WRITES}:
        _, _, name = base.rpartition("::")
        yield name if alias is None else node_text(alias), base


def node_module(text: str) -> str:
    match text.removeprefix("node:"):
        case "fs":
            return "fs"
        case "fs/promises":
            return "fs.promises"
        case _:
            return ""


def typescript_imports(node: SyntaxNode) -> Iterator[tuple[str, str]]:
    source = node.child_by_field_name("source")
    if source is None or any(child.type == "type" for child in node.children):
        return
    module = node_module(node_text(source)[1:-1])
    if not module:
        return
    for child in named_children(node):
        match child.type, child.named_children:
            case "import_clause", [name, *_] if name.type == "identifier":
                yield node_text(name), module
            case "namespace_import", [name]:
                yield node_text(name), module
            case "import_specifier", _:
                name = child.child_by_field_name("name")
                alias = child.child_by_field_name("alias")
                if name is not None and not any(
                    token.type == "type" for token in child.children
                ):
                    yield (
                        node_text(name if alias is None else alias),
                        f"{module}.{node_text(name)}",
                    )
            case _:
                pass


def import_bindings(node: SyntaxNode) -> Iterator[tuple[str, str]]:
    match node.type:
        case "use_declaration":
            argument = node.child_by_field_name("argument")
            if argument is not None:
                yield from rust_imports(argument)
        case "import_statement":
            yield from typescript_imports(node)
        case _:
            pass


def lines(source: Source) -> Iterator[int]:
    syntax = source.syntax
    if isinstance(syntax, ast.Module):
        yield from python_lines(syntax)
    elif syntax is not None:
        bindings = FrozenOrderedDict(
            binding
            for child in syntax.named_children
            for binding in import_bindings(child)
        )
        yield from (
            node.start_point.row + 1
            for node in named_children(syntax)
            if matches_tree(node, bindings)
        )


def record_format_issues(
    sources: Mapping[str, Source], exceptions: Exceptions
) -> Iterator[Issue]:
    for file, source in sources.items():
        if not exceptions.covers(RECORD_FORMAT, file):
            yield from (
                Issue(
                    f"{file}:{line}",
                    (
                        "[record-format] handwritten delimited file record;"
                        " fix: use a codec with a declared record type"
                    ),
                    RECORD_FORMAT,
                )
                for line in sorted(FrozenOrderedSet(lines(source)))
            )
