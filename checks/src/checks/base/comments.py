import ast
from dataclasses import dataclass, field
from io import StringIO
from itertools import groupby
from tokenize import COMMENT, TokenError, generate_tokens
from typing import TYPE_CHECKING, Literal

import tree_sitter_rust
import tree_sitter_typescript
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from tree_sitter import Language, Node, Parser

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

type SyntaxNode = Node

type Kind = Literal["line", "block", "doc", "docstring"]

SOURCES = FrozenOrderedDict({
    "python": FrozenList((".py", ".pyw")),
    "rust": FrozenList((".rs",)),
    "typescript": FrozenList((
        ".ts",
        ".tsx",
        ".mts",
        ".cts",
        ".js",
        ".jsx",
        ".mjs",
    )),
})
RUST = Language(tree_sitter_rust.language())
TYPESCRIPT = Language(tree_sitter_typescript.language_typescript())
TSX = Language(tree_sitter_typescript.language_tsx())
WITHOUT_JSX = FrozenList((".ts", ".mts", ".cts"))
RUST_COMMENTS = FrozenOrderedSet(("line_comment", "block_comment"))
DOC_MARKERS = FrozenOrderedSet((
    "outer_doc_comment_marker",
    "inner_doc_comment_marker",
))
ATTRIBUTES = FrozenOrderedSet(("attribute_item", "inner_attribute_item"))
BEFORE_ITEM = FrozenOrderedSet(("attribute_item", *RUST_COMMENTS))
STATEMENTS = FrozenOrderedSet(("expression_statement", "let_declaration"))
UNSAFE = "unsafe_block"
DOCUMENTED = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


@dataclass(frozen=True, slots=True)
class Comment:
    line: int
    kind: Kind
    text: str
    precedes: str = ""


@dataclass(frozen=True, slots=True)
class Attribute:
    line: int
    name: str
    arguments: str


@dataclass(frozen=True, slots=True)
class Source:
    text: str
    comments: FrozenList[Comment]
    attributes: FrozenList[Attribute]
    test_modules: FrozenList[int] = field(default_factory=FrozenList)
    syntax: ast.Module | Node | None = field(
        default=None, compare=False, repr=False
    )

    @property
    def complete(self) -> bool:
        return isinstance(self.syntax, ast.Module) or (
            self.syntax is not None and not self.syntax.has_error
        )


def is_source(language: str, file: str) -> bool:
    return file.endswith(tuple(SOURCES.get(language, FrozenList())))


def python_syntax(text: str) -> ast.Module | None:
    try:
        return ast.parse(text)
    except SyntaxError:
        return None


def python_docstrings(text: str, tree: ast.Module) -> Iterator[Comment]:
    lines = text.splitlines()
    for node in ast.walk(tree):
        if not isinstance(node, DOCUMENTED) or not node.body:
            continue
        first = next(iter(node.body))
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            start, end = first.lineno - 1, (first.end_lineno or first.lineno)
            source = "\n".join(lines[start:end])
            yield Comment(first.lineno, "docstring", source.strip())


def python_comments(text: str) -> Iterator[Comment]:
    try:
        tokens = FrozenList(generate_tokens(StringIO(text).readline))
    except SyntaxError, TokenError:
        return
    yield from (
        Comment(line, "line", token.string.strip())
        for token in tokens
        if token.type == COMMENT
        and not (token.start == (1, 0) and token.string.startswith("#!"))
        for line, _ in (token.start,)
    )


def node_text(node: Node) -> str:
    return (node.text or b"").decode()


def named_children(node: Node) -> Iterator[Node]:
    yield node
    for child in node.named_children:
        yield from named_children(child)


def has_doc_marker(node: Node) -> bool:
    return any(child.type in DOC_MARKERS for child in node.named_children)


def opens_unsafe(statement: Node) -> bool:
    return any(
        node.type == UNSAFE
        and node.start_point.row == statement.start_point.row
        for node in named_children(statement)
    )


def preceded(comment: Node) -> str:
    sibling = comment.next_named_sibling
    while sibling is not None and sibling.type in RUST_COMMENTS:
        sibling = sibling.next_named_sibling
    if sibling is None:
        return ""
    if sibling.type in STATEMENTS and opens_unsafe(sibling):
        return UNSAFE
    return sibling.type


def rust_comment(node: Node) -> Comment:
    line, text = node.start_point.row + 1, node_text(node).strip()
    if has_doc_marker(node):
        return Comment(line, "doc", text)
    kind = "line" if node.type == "line_comment" else "block"
    return Comment(line, kind, text, precedes=preceded(node))


def attribute_of(node: Node) -> Node:
    return next(
        child for child in node.named_children if child.type == "attribute"
    )


def rust_attribute(node: Node) -> Attribute:
    path, *rest = attribute_of(node).named_children
    arguments = "".join(
        node_text(child) for child in rest if child.type == "token_tree"
    )
    return Attribute(node.start_point.row + 1, node_text(path), arguments)


def predicates(tree: Node) -> Iterator[FrozenList[Node]]:
    for comma, tokens in groupby(tree.children[1:-1], key=is_comma):
        if not comma:
            yield FrozenList(tokens)


def is_comma(node: Node) -> bool:
    return node.type == ","


def requires_test(predicate: Sequence[Node]) -> bool:
    match predicate:
        case (identifier,) if (
            identifier.type == "identifier" and node_text(identifier) == "test"
        ):
            return True
        case (identifier, tree) if (
            identifier.type == "identifier"
            and node_text(identifier) == "all"
            and tree.type == "token_tree"
        ):
            return any(map(requires_test, predicates(tree)))
        case _:
            return False


def is_test_only(node: Node) -> bool:
    match attribute_of(node).named_children:
        case [path, tree] if node_text(path) == "cfg":
            return any(map(requires_test, predicates(tree)))
        case _:
            return False


def outer_attributes(item: Node) -> Iterator[Node]:
    sibling = item.prev_named_sibling
    while sibling is not None and sibling.type in BEFORE_ITEM:
        yield sibling
        sibling = sibling.prev_named_sibling


def is_inline_test_module(node: Node) -> bool:
    body = node.child_by_field_name("body")
    if node.type != "mod_item" or body is None:
        return False
    outer = (
        sibling
        for sibling in outer_attributes(node)
        if sibling.type == "attribute_item"
    )
    inner = (
        child
        for child in body.named_children
        if child.type == "inner_attribute_item"
    )
    return any(map(is_test_only, (*outer, *inner)))


def rust_source(text: str) -> Source:
    tree = Parser(RUST).parse(text.encode())
    nodes = FrozenList(named_children(tree.root_node))
    return Source(
        text,
        FrozenList(
            rust_comment(node) for node in nodes if node.type in RUST_COMMENTS
        ),
        FrozenList(
            rust_attribute(node) for node in nodes if node.type in ATTRIBUTES
        ),
        FrozenList(
            node.start_point.row + 1
            for node in nodes
            if is_inline_test_module(node)
        ),
        syntax=tree.root_node,
    )


def typescript_kind(text: str) -> Kind:
    if text.startswith("//"):
        return "line"
    return "doc" if text.startswith("/**") and text != "/**/" else "block"


def typescript_comments(root: Node) -> Iterator[Comment]:
    for node in named_children(root):
        if node.type == "comment":
            body = node_text(node).strip()
            yield Comment(node.start_point.row + 1, typescript_kind(body), body)


def typescript_syntax(file: str, text: str) -> SyntaxNode:
    grammar = TYPESCRIPT if file.endswith(tuple(WITHOUT_JSX)) else TSX
    return Parser(grammar).parse(text.encode()).root_node


def parse(file: str, text: str) -> Source:
    if is_source("rust", file):
        return rust_source(text)
    if is_source("python", file):
        tree = python_syntax(text)
        docstrings = python_docstrings(text, tree) if tree is not None else ()
        found = FrozenList(
            sorted(
                (*python_comments(text), *docstrings),
                key=lambda comment: comment.line,
            )
        )
        return Source(text, found, FrozenList(), syntax=tree)
    if is_source("typescript", file):
        root = typescript_syntax(file, text)
        return Source(
            text,
            FrozenList(typescript_comments(root)),
            FrozenList(),
            syntax=root,
        )
    return Source(text, FrozenList(), FrozenList())


def comments(file: str, text: str) -> Iterator[Comment]:
    yield from parse(file, text).comments


def sources(
    language: str, texts: Mapping[str, str]
) -> FrozenOrderedDict[str, Source]:
    return FrozenOrderedDict(
        (file, parse(file, text))
        for file, text in texts.items()
        if is_source(language, file)
    )
