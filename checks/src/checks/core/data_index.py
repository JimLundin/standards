import ast
from itertools import islice
from typing import TYPE_CHECKING

from ordered import FrozenList, FrozenOrderedSet

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

type Bindings = Mapping[str, str]

TYPE_BUILTINS = FrozenOrderedSet((
    "dict",
    "frozenset",
    "list",
    "set",
    "tuple",
    "type",
))
TYPE_ARGUMENT_BUILTINS = TYPE_BUILTINS | FrozenOrderedSet((
    "bool",
    "bytes",
    "complex",
    "float",
    "int",
    "object",
    "str",
))
TYPE_MODULES = FrozenOrderedSet((
    "builtins",
    "collections",
    "collections.abc",
    "contextlib",
    "ordered",
    "types",
    "typing",
    "typing_extensions",
))
TYPE_REFERENCES = FrozenOrderedSet((
    "class",
    "concurrent.futures.Future",
    "re.Match",
))
REGEX_LOOKUPS = FrozenOrderedSet(("fullmatch", "match", "search"))
MATCH_TYPES = FrozenOrderedSet(("re.Match", "typing.Match"))
PATTERN_TYPES = FrozenOrderedSet(("re.Pattern", "typing.Pattern"))
COMPREHENSIONS = ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp
FUNCTIONS = ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda
LEXICAL_SCOPES = ast.ClassDef | FUNCTIONS | COMPREHENSIONS


def reference(node: ast.expr, bindings: Bindings) -> str:
    if isinstance(node, ast.Name):
        builtin = "class" if node.id in TYPE_BUILTINS else ""
        return bindings.get(node.id, builtin)
    if isinstance(node, ast.Attribute):
        return f"{reference(node.value, bindings)}.{node.attr}"
    if isinstance(node, ast.Subscript):
        name = reference(node.value, bindings)
        return "class" if is_type_reference(name) else ""
    return ""


def is_type_reference(name: str) -> bool:
    parent, _, _ = name.rpartition(".")
    return name in TYPE_REFERENCES or parent in TYPE_MODULES


def regex_value(node: ast.expr | None, bindings: Bindings) -> str:
    if isinstance(node, ast.Name):
        return bindings.get(node.id, "")
    if isinstance(node, ast.Call):
        parent, _, method = reference(node.func, bindings).rpartition(".")
        if parent == "re" and method == "compile":
            return "pattern"
        if parent in {"re", "pattern"} and method in REGEX_LOOKUPS:
            return "match"
        if parent in {"re", "pattern"} and method == "finditer":
            return "matches"
    return ""


def regex_annotation(node: ast.expr | None, bindings: Bindings) -> str:
    if isinstance(node, ast.Subscript):
        return regex_annotation(node.value, bindings)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return regex_annotation(node.left, bindings) or regex_annotation(
            node.right, bindings
        )
    if node is None:
        return ""
    name = reference(node, bindings)
    if name in MATCH_TYPES:
        return "match"
    return "pattern" if name in PATTERN_TYPES else ""


def bound_targets(node: ast.expr, value: str) -> Iterator[tuple[str, str]]:
    if isinstance(node, ast.Name):
        yield node.id, value
    if isinstance(node, ast.Tuple | ast.List):
        for element in node.elts:
            yield from bound_targets(element, "")
    if isinstance(node, ast.Starred):
        yield from bound_targets(node.value, "")


def imported(node: ast.Import | ast.ImportFrom) -> Iterator[tuple[str, str]]:
    for alias in node.names:
        if isinstance(node, ast.Import):
            local, _, _ = alias.name.partition(".")
            yield alias.asname or local, alias.name if alias.asname else local
        else:
            yield alias.asname or alias.name, f"{node.module}.{alias.name}"


def assignments(node: ast.AST, bindings: Bindings) -> Iterator[tuple[str, str]]:
    if isinstance(node, ast.Import | ast.ImportFrom):
        yield from imported(node)
    elif isinstance(node, ast.ClassDef):
        yield node.name, "class"
    elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        yield node.name, ""
    elif isinstance(node, ast.TypeAlias):
        yield from bound_targets(node.name, "class")
    elif isinstance(node, ast.Assign | ast.NamedExpr):
        name = reference(node.value, bindings)
        value = (
            "class"
            if is_type_reference(name)
            else regex_value(node.value, bindings)
        )
        targets = (
            node.targets if isinstance(node, ast.Assign) else (node.target,)
        )
        for target in targets:
            yield from bound_targets(target, value)
    elif isinstance(node, ast.AnnAssign):
        value = regex_annotation(node.annotation, bindings) or regex_value(
            node.value, bindings
        )
        yield from bound_targets(node.target, value)
    elif isinstance(node, ast.For | ast.AsyncFor | ast.comprehension):
        value = "match" if regex_value(node.iter, bindings) == "matches" else ""
        yield from bound_targets(node.target, value)


def lexical_nodes(node: ast.AST) -> Iterator[ast.AST]:
    for child in ast.iter_child_nodes(node):
        yield child
        if not isinstance(
            child,
            ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda,
        ):
            yield from lexical_nodes(child)


def scoped_bindings(node: ast.AST, outer: Bindings) -> Bindings:
    nodes = FrozenList(lexical_nodes(node))
    declared = {
        name: value
        for child in nodes
        if isinstance(
            child, ast.Import | ast.ImportFrom | ast.ClassDef | ast.TypeAlias
        )
        for name, value in assignments(child, outer)
    }
    if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
        declared.update(
            (parameter.name, "class")
            for parameter in node.type_params
            if isinstance(
                parameter, ast.TypeVar | ast.ParamSpec | ast.TypeVarTuple
            )
        )
    visible = dict(outer) | declared
    if isinstance(node, FUNCTIONS):
        parameters = (
            child for child in ast.walk(node.args) if isinstance(child, ast.arg)
        )
        for parameter in parameters:
            value = regex_annotation(parameter.annotation, visible)
            declared.update(((parameter.arg, value),))
        visible.update(declared)
    for child in nodes:
        for name, value in assignments(child, visible):
            previous = declared.get(name, value)
            binding = ((name, value if previous == value else ""),)
            declared.update(binding)
            visible.update(binding)
    return visible


def type_argument(node: ast.expr, bindings: Bindings) -> bool:
    if isinstance(node, ast.Tuple | ast.List):
        return all(type_argument(item, bindings) for item in node.elts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return type_argument(node.left, bindings) and type_argument(
            node.right, bindings
        )
    if isinstance(node, ast.Subscript):
        return is_type_reference(reference(node.value, bindings))
    if isinstance(node, ast.Name) and node.id not in bindings:
        return node.id in TYPE_ARGUMENT_BUILTINS
    return is_type_reference(reference(node, bindings))


def imported_type_application(node: ast.Subscript, bindings: Bindings) -> bool:
    base = reference(node.value, bindings)
    return (
        "." in base
        and not base.startswith(".")
        and type_argument(node.slice, bindings)
    )


def type_contexts(node: ast.AST, bindings: Bindings) -> Iterator[ast.expr]:
    if isinstance(node, ast.ClassDef):
        yield from node.bases
    if isinstance(node, ast.Assign) and isinstance(node.value, ast.Subscript):
        yield node.value
    if (
        isinstance(node, ast.AnnAssign)
        and node.value is not None
        and reference(node.annotation, bindings)
        in {"typing.TypeAlias", "typing_extensions.TypeAlias"}
    ):
        yield node.value
    if not isinstance(node, ast.Call):
        return
    name = reference(node.func, bindings)
    if name in {"typing.cast", "typing_extensions.cast"}:
        yield from islice(node.args, 1)
        yield from (
            keyword.value for keyword in node.keywords if keyword.arg == "typ"
        )
    if isinstance(node.func, ast.Subscript):
        yield node.func


def candidate(node: ast.Subscript, bindings: Bindings) -> bool:
    if isinstance(node.slice, ast.Slice):
        return False
    name = reference(node.value, bindings)
    return not (
        is_type_reference(name) or regex_value(node.value, bindings) == "match"
    )


def runtime_nodes(
    node: ast.AST, bindings: Bindings, annotations: FrozenOrderedSet[int]
) -> Iterator[ast.Subscript]:
    if isinstance(node, ast.Module | LEXICAL_SCOPES):
        bindings = scoped_bindings(node, bindings)
    if isinstance(node, ast.ClassDef | ast.Call | ast.Assign | ast.AnnAssign):
        annotations |= FrozenOrderedSet(
            id(part)
            for context in type_contexts(node, bindings)
            for part in ast.walk(context)
            if isinstance(part, ast.Subscript)
            and imported_type_application(part, bindings)
        )
    if (
        isinstance(node, ast.Subscript)
        and id(node) not in annotations
        and candidate(node, bindings)
    ):
        yield node
    for child in ast.iter_child_nodes(node):
        yield from runtime_nodes(child, bindings, annotations)


def subscriptions(
    tree: ast.Module, annotations: Sequence[ast.expr]
) -> Iterator[ast.Subscript]:
    return runtime_nodes(
        tree,
        {},
        FrozenOrderedSet(
            id(node)
            for annotation in annotations
            for node in ast.walk(annotation)
        ),
    )
