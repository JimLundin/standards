import ast
from typing import TYPE_CHECKING

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.base.comments import named_children, node_text
from checks.base.exceptions import RECORD_FORMAT, Issue
from checks.base.values import required
from checks.rules.repository.use_paths import rust_imports

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from checks.base.comments import Source, SyntaxNode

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
    "non_null_expression",
    "parenthesized_expression",
    "reference_expression",
    "try_expression",
))
NODE_MODULES = FrozenOrderedDict({"fs": "fs", "fs/promises": "fs.promises"})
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
    while (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in TRIMS
    ):
        node = node.func.value
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "read_text"
    )


def python_written(call: ast.Call) -> bool:
    return any(python_join(arg) for arg in call.args[:1]) or any(
        item.arg == "data" and python_join(item.value) for item in call.keywords
    )


def python_split(call: ast.Call) -> bool:
    return any(python_delimiter(arg) for arg in call.args[:1]) or any(
        item.arg == "sep" and python_delimiter(item.value)
        for item in call.keywords
    )


def python_match(call: ast.Call) -> bool:
    callee = call.func
    return isinstance(callee, ast.Attribute) and (
        (callee.attr == "write_text" and python_written(call))
        or (
            callee.attr in SPLITS
            and python_split(call)
            and python_read(callee.value)
        )
    )


def python_lines(tree: ast.Module) -> Iterator[int]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and python_match(node):
            yield node.lineno


def unwrapped(node: SyntaxNode) -> SyntaxNode:
    while node.type in WRAPPERS:
        node = next(reversed(node.named_children))
    return node


def function(node: SyntaxNode) -> SyntaxNode | None:
    callee = node.child_by_field_name("function")
    if callee is not None and callee.type == "generic_function":
        return callee.child_by_field_name("function")
    return callee


def method(node: SyntaxNode) -> tuple[str | None, SyntaxNode | None]:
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
    return None, None


def arguments(node: SyntaxNode) -> FrozenList[SyntaxNode]:
    return FrozenList(
        argument
        for found in node.children_by_field_name("arguments")
        for argument in found.named_children
    )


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


def bound_path(callee: SyntaxNode, bindings: Mapping[str, str]) -> str | None:
    text = node_text(callee)
    if text.startswith("std::fs::"):
        return text
    separator = "::" if callee.type == "scoped_identifier" else "."
    base, delimiter, suffix = text.partition(separator)
    if base not in bindings:
        return None
    return f"{required(bindings, base)}{delimiter}{suffix}"


def typescript_imports(node: SyntaxNode) -> Iterator[tuple[str, str]]:
    source = node.child_by_field_name("source")
    if source is None or any(child.type == "type" for child in node.children):
        return
    specifier = node_text(source)[1:-1].removeprefix("node:")
    if specifier not in NODE_MODULES:
        return
    module = required(NODE_MODULES, specifier)
    for child in named_children(node):
        if child.type in {"import_clause", "namespace_import"}:
            yield from (
                (node_text(name), module)
                for name in child.named_children
                if name.type == "identifier"
            )
        elif child.type == "import_specifier":
            yield from specifier_binding(child, module)


def specifier_binding(
    child: SyntaxNode, module: str
) -> Iterator[tuple[str, str]]:
    name = child.child_by_field_name("name")
    alias = child.child_by_field_name("alias")
    if name is not None and not any(
        token.type == "type" for token in child.children
    ):
        yield (
            node_text(alias if alias is not None else name),
            f"{module}.{node_text(name)}",
        )


def import_bindings(node: SyntaxNode) -> Iterator[tuple[str, str]]:
    if node.type == "use_declaration":
        yield from (
            (name, path)
            for name, path in rust_imports(node)
            if path in {"std::fs", *READS, *WRITES}
        )
    elif node.type == "import_statement":
        yield from typescript_imports(node)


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


def record_format_issues(sources: Mapping[str, Source]) -> Iterator[Issue]:
    for file, source in sources.items():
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
