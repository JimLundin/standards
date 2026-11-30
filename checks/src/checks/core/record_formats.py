import ast
from typing import TYPE_CHECKING

from ordered import FrozenOrderedSet
from tree_sitter import Parser

from checks.core.comments import (
    RUST,
    TSX,
    TYPESCRIPT,
    WITHOUT_JSX,
    named_children,
    node_text,
)
from checks.core.exceptions import RECORD_FORMAT, Issue

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from tree_sitter import Node

    from checks.core.comments import Source
    from checks.core.exceptions import Exceptions

WRITES = FrozenOrderedSet((
    "fs::write",
    "std::fs::write",
    "fs.writeFile",
    "fs.writeFileSync",
    "fs.promises.writeFile",
))
READS = FrozenOrderedSet((
    "fs::read_to_string",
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
        and any(python_delimiter(arg) for arg in call.args[:1])
        and python_read(call.func.value)
    )


def python_lines(text: str) -> Iterator[int]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and python_match(node):
            yield node.lineno


def unwrapped(node: Node) -> Node:
    while node.type in WRAPPERS and node.named_child_count == 1:
        node = node.named_children[0]
    return node


def function(node: Node) -> Node | None:
    return (
        node.child_by_field_name("function")
        if node.type == "call_expression"
        else None
    )


def method(node: Node) -> tuple[str, Node | None]:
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


def arguments(node: Node) -> list[Node]:
    found = node.child_by_field_name("arguments")
    return found.named_children if found is not None else []


def delimiter(node: Node) -> bool:
    return (
        node.type in {"string", "string_literal", "char_literal"}
        and node_text(node)[1:-1] in DELIMITERS
    )


def separated(node: Node, names: FrozenOrderedSet[str]) -> bool:
    name, _ = method(node)
    position = int(name == "splitn")
    return name in names and any(
        delimiter(arg) for arg in arguments(node)[position : position + 1]
    )


def reads_file(node: Node) -> bool:
    node = unwrapped(node)
    name, receiver = method(node)
    while name in TRIMS and receiver is not None:
        node = unwrapped(receiver)
        name, receiver = method(node)
    callee = function(node)
    return callee is not None and node_text(callee) in READS


def matches_tree(node: Node) -> bool:
    callee = function(node)
    if callee is None:
        return False
    if node_text(callee) in WRITES:
        return any(
            separated(unwrapped(arg), JOINS) for arg in arguments(node)[1:2]
        )
    _, receiver = method(node)
    return (
        receiver is not None
        and separated(node, SPLITS)
        and reads_file(receiver)
    )


def lines(language: str, file: str, text: str) -> Iterator[int]:
    if language == "python":
        yield from python_lines(text)
        return
    grammar = (
        RUST
        if language == "rust"
        else (TYPESCRIPT if file.endswith(tuple(WITHOUT_JSX)) else TSX)
    )
    tree = Parser(grammar).parse(text.encode())
    yield from (
        node.start_point.row + 1
        for node in named_children(tree.root_node)
        if matches_tree(node)
    )


def record_format_issues(
    language: str, sources: Mapping[str, Source], exceptions: Exceptions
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
                for line in sorted(
                    FrozenOrderedSet(lines(language, file, source.text))
                )
            )
