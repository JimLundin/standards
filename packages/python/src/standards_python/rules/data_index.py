import ast
from functools import reduce
from itertools import chain, islice
from typing import Final
lazy from collections.abc import Iterator, Mapping, Sequence

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

type Bindings = Mapping[str, str]

TYPE_BUILTINS: Final = FrozenOrderedSet((
    "dict",
    "frozenset",
    "list",
    "set",
    "tuple",
    "type",
))
TYPE_ARGUMENT_BUILTINS: Final = TYPE_BUILTINS | FrozenOrderedSet((
    "bool",
    "bytes",
    "complex",
    "float",
    "int",
    "object",
    "str",
))
TYPE_MODULES: Final = FrozenOrderedSet((
    "builtins",
    "collections",
    "collections.abc",
    "contextlib",
    "ordered.types",
    "types",
    "typing",
    "typing_extensions",
))
TYPE_REFERENCES: Final = FrozenOrderedSet((
    "class",
    "concurrent.futures.Future",
    "re.Match",
))
REGEX_RESULTS: Final = FrozenOrderedDict[str, str]((
    ("re.compile", "pattern"),
    ("re.finditer", "matches"),
    ("pattern.finditer", "matches"),
    *(
        (f"{owner}.{method}", "match")
        for owner in ("re", "pattern")
        for method in ("fullmatch", "match", "search")
    ),
))
MATCH_TYPES: Final = FrozenOrderedSet(("re.Match", "typing.Match"))
PATTERN_TYPES: Final = FrozenOrderedSet(("re.Pattern", "typing.Pattern"))
TYPE_ALIASES: Final = FrozenOrderedSet((
    "typing.TypeAlias",
    "typing_extensions.TypeAlias",
))
CASTS: Final = FrozenOrderedSet(("typing.cast", "typing_extensions.cast"))
COMPREHENSIONS: Final = (
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
)
FUNCTIONS: Final = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
LEXICAL_SCOPES: Final = (ast.ClassDef, *FUNCTIONS, *COMPREHENSIONS)


def reference(node: ast.expr | None, bindings: Bindings) -> str:
    match node:
        case ast.Name(id=name):
            builtin = "class" if name in TYPE_BUILTINS else ""
            return bindings.get(name, builtin)
        case ast.Attribute(value=base, attr=attribute):
            return f"{reference(base, bindings)}.{attribute}"
        case ast.Subscript(value=base):
            return (
                "class" if is_type_reference(reference(base, bindings)) else ""
            )
        case _:
            return ""


def is_type_reference(name: str) -> bool:
    parent, _, _ = name.rpartition(".")
    return name in TYPE_REFERENCES or parent in TYPE_MODULES


def regex_value(node: ast.expr | None, bindings: Bindings) -> str:
    match node:
        case ast.Name(id=name):
            return bindings.get(name, "")
        case ast.Call(func=callee):
            return REGEX_RESULTS.get(reference(callee, bindings), "")
        case _:
            return ""


def regex_annotation(node: ast.expr | None, bindings: Bindings) -> str:
    match node:
        case ast.Subscript(value=base):
            return regex_annotation(base, bindings)
        case ast.BinOp(left=left, op=ast.BitOr(), right=right):
            return regex_annotation(left, bindings) or regex_annotation(
                right, bindings
            )
        case _:
            name = reference(node, bindings)
            if name in MATCH_TYPES:
                return "match"
            return "pattern" if name in PATTERN_TYPES else ""


def bound_targets(node: ast.expr, value: str) -> Iterator[tuple[str, str]]:
    match node:
        case ast.Name():
            yield node.id, value
        case ast.Tuple() | ast.List():
            for element in node.elts:
                yield from bound_targets(element, "")
        case ast.Starred():
            yield from bound_targets(node.value, "")
        case _:
            pass


def imported_module(alias: ast.alias) -> tuple[str, str]:
    if alias.asname:
        return alias.asname, alias.name
    local, _, _ = alias.name.partition(".")
    return local, local


def assigned_value(node: ast.expr, bindings: Bindings) -> str:
    return (
        "class"
        if is_type_reference(reference(node, bindings))
        else regex_value(node, bindings)
    )


def declarations(node: ast.AST) -> Iterator[tuple[str, str]]:
    match node:
        case ast.Import():
            yield from (imported_module(alias) for alias in node.names)
        case ast.ImportFrom():
            yield from (
                (alias.asname or alias.name, f"{node.module}.{alias.name}")
                for alias in node.names
            )
        case ast.ClassDef():
            yield node.name, "class"
        case ast.TypeAlias():
            yield from bound_targets(node.name, "class")
        case _:
            pass


def assignments(node: ast.AST, bindings: Bindings) -> Iterator[tuple[str, str]]:
    match node:
        case ast.FunctionDef(name=name) | ast.AsyncFunctionDef(name=name):
            yield name, ""
        case ast.Assign(targets=targets, value=expression):
            value = assigned_value(expression, bindings)
            yield from chain.from_iterable(
                bound_targets(target, value) for target in targets
            )
        case ast.NamedExpr(target=target, value=expression):
            yield from bound_targets(
                target, assigned_value(expression, bindings)
            )
        case ast.AnnAssign(
            target=target, annotation=annotation, value=expression
        ):
            value = regex_annotation(annotation, bindings) or regex_value(
                expression, bindings
            )
            yield from bound_targets(target, value)
        case (
            ast.For(target=target, iter=items)
            | ast.AsyncFor(target=target, iter=items)
            | ast.comprehension(target=target, iter=items)
        ):
            value = "match" if regex_value(items, bindings) == "matches" else ""
            yield from bound_targets(target, value)
        case _:
            yield from declarations(node)


def lexical_nodes(node: ast.AST) -> Iterator[ast.AST]:
    for child in ast.iter_child_nodes(node):
        yield child
        if not isinstance(
            child,
            ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda,
        ):
            yield from lexical_nodes(child)


type Scope = FrozenOrderedDict[str, str]


def type_parameters(node: ast.AST) -> Iterator[tuple[str, str]]:
    if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
        yield from (
            (parameter.name, "class")
            for parameter in node.type_params
            if isinstance(
                parameter, ast.TypeVar | ast.ParamSpec | ast.TypeVarTuple
            )
        )


def parameter_bindings(
    node: ast.AST, visible: Bindings
) -> Iterator[tuple[str, str]]:
    if isinstance(node, FUNCTIONS):
        yield from (
            (child.arg, regex_annotation(child.annotation, visible))
            for child in ast.walk(node.args)
            if isinstance(child, ast.arg)
        )


def bound(scope: tuple[Scope, Scope], child: ast.AST) -> tuple[Scope, Scope]:
    declared, visible = scope
    binding = FrozenOrderedDict(
        (name, value if declared.get(name, value) == value else "")
        for name, value in assignments(child, visible)
    )
    return declared | binding, visible | binding


def scoped_bindings(node: ast.AST, outer: Bindings) -> Bindings:
    nodes = FrozenList(lexical_nodes(node))
    declared = FrozenOrderedDict((
        *chain.from_iterable(map(declarations, nodes)),
        *type_parameters(node),
    ))
    visible = FrozenOrderedDict(outer) | declared
    parameters = FrozenOrderedDict(parameter_bindings(node, visible))
    _, found = reduce(
        bound, nodes, (declared | parameters, visible | parameters)
    )
    return found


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
    match node:
        case ast.ClassDef():
            yield from node.bases
        case ast.Assign(value=ast.Subscript() as value):
            yield value
        case ast.AnnAssign():
            yield from alias_values(node, bindings)
        case ast.Call():
            yield from call_type_contexts(node, bindings)
        case _:
            pass


def alias_values(node: ast.AnnAssign, bindings: Bindings) -> Iterator[ast.expr]:
    if (
        node.value is not None
        and reference(node.annotation, bindings) in TYPE_ALIASES
    ):
        yield node.value


def call_type_contexts(
    node: ast.Call, bindings: Bindings
) -> Iterator[ast.expr]:
    if reference(node.func, bindings) in CASTS:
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
    if isinstance(node, (ast.Module, *LEXICAL_SCOPES)):
        bindings = scoped_bindings(node, bindings)
    if contexts := FrozenList(type_contexts(node, bindings)):
        annotations |= FrozenOrderedSet(
            id(part)
            for context in contexts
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
