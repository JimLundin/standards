import ast
from dataclasses import dataclass
from typing import final
lazy from collections.abc import Mapping

from ordered.types import FrozenOrderedSet


@final
@dataclass(frozen=True, slots=True)
class KeyedField:
    path: str
    line: int
    name: str


def typed_dict(node: ast.ClassDef) -> bool:
    return any(
        (isinstance(base, ast.Name) and base.id == "TypedDict")
        or (isinstance(base, ast.Attribute) and base.attr == "TypedDict")
        for base in node.bases
    )


def key_fields(tree: ast.Module) -> FrozenOrderedSet[tuple[int, str]]:
    return FrozenOrderedSet(
        (statement.lineno, statement.target.id)
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef) and typed_dict(node)
        for statement in node.body
        if isinstance(statement, ast.AnnAssign)
        and isinstance(statement.target, ast.Name)
    )


def strings(tree: ast.Module) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    )


def keyed(sources: Mapping[str, str]) -> FrozenOrderedSet[KeyedField]:
    trees = {path: ast.parse(text) for path, text in sources.items()}
    named = FrozenOrderedSet(
        text for tree in trees.values() for text in strings(tree)
    )
    return FrozenOrderedSet(
        KeyedField(path, line, name)
        for path, tree in trees.items()
        for line, name in key_fields(tree)
        if name in named
    )
