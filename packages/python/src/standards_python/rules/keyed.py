import ast
lazy from collections.abc import Mapping

from ordered.types import FrozenOrderedSet


def typed_dict(node: ast.ClassDef) -> bool:
    return any(
        (isinstance(base, ast.Name) and base.id == "TypedDict")
        or (isinstance(base, ast.Attribute) and base.attr == "TypedDict")
        for base in node.bases
    )


def fields(node: ast.ClassDef) -> FrozenOrderedSet[tuple[int, str]]:
    return FrozenOrderedSet(
        (statement.lineno, target.id)
        for statement in node.body
        if isinstance(statement, ast.AnnAssign)
        and isinstance(target := statement.target, ast.Name)
    )


def key_fields(tree: ast.Module) -> FrozenOrderedSet[tuple[int, str]]:
    return FrozenOrderedSet(
        field
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef) and typed_dict(node)
        for field in fields(node)
    )


def strings(tree: ast.Module) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    )


def keyed(sources: Mapping[str, str]) -> FrozenOrderedSet[tuple[str, int, str]]:
    trees = {path: ast.parse(text) for path, text in sources.items()}
    named = FrozenOrderedSet(
        text for tree in trees.values() for text in strings(tree)
    )
    return FrozenOrderedSet(
        (path, line, name)
        for path, tree in trees.items()
        for line, name in key_fields(tree)
        if name in named
    )
