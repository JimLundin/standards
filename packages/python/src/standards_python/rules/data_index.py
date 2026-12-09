from ast import (
    AST,
    AnnAssign,
    Assign,
    AsyncFor,
    AsyncFunctionDef,
    Attribute,
    BinOp,
    BitOr,
    Call,
    ClassDef,
    DictComp,
    For,
    FunctionDef,
    GeneratorExp,
    Import,
    ImportFrom,
    Lambda,
    List,
    ListComp,
    Module,
    Name,
    NamedExpr,
    ParamSpec,
    SetComp,
    Slice,
    Starred,
    Subscript,
    Tuple,
    TypeAlias,
    TypeVar,
    TypeVarTuple,
    arg,
    comprehension,
    expr,
    iter_child_nodes,
    walk,
)
from ast import alias as import_alias
from functools import reduce
from itertools import chain, islice
from typing import Final
lazy from collections.abc import Iterator, Mapping, Sequence

from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
    OrderedSet,
)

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
    "standards_runtime.collections",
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
COMPREHENSIONS: Final = (ListComp, SetComp, DictComp, GeneratorExp)
FUNCTIONS: Final = (FunctionDef, AsyncFunctionDef, Lambda)
LEXICAL_SCOPES: Final = (ClassDef, *FUNCTIONS, *COMPREHENSIONS)


def reference(node: expr | None, *, bindings: Bindings) -> str:
    match node:
        case Name(id=name):
            builtin = "class" if name in TYPE_BUILTINS else ""
            return bindings.get(name, builtin)
        case Attribute(value=base, attr=attribute):
            return f"{reference(base, bindings=bindings)}.{attribute}"
        case Subscript(value=base):
            return (
                "class"
                if is_type_reference(reference(base, bindings=bindings))
                else ""
            )
        case _:
            return ""


def is_type_reference(name: str) -> bool:
    parent, _, _ = name.rpartition(".")
    return name in TYPE_REFERENCES or parent in TYPE_MODULES


def regex_value(node: expr | None, *, bindings: Bindings) -> str:
    match node:
        case Name(id=name):
            return bindings.get(name, "")
        case Call(func=callee):
            return REGEX_RESULTS.get(reference(callee, bindings=bindings), "")
        case _:
            return ""


def regex_annotation(node: expr | None, *, bindings: Bindings) -> str:
    match node:
        case Subscript(value=base):
            return regex_annotation(base, bindings=bindings)
        case BinOp(left=left, op=BitOr(), right=right):
            return regex_annotation(
                left, bindings=bindings
            ) or regex_annotation(right, bindings=bindings)
        case _:
            name = reference(node, bindings=bindings)
            if name in MATCH_TYPES:
                return "match"
            return "pattern" if name in PATTERN_TYPES else ""


def bound_targets(node: expr, *, value: str) -> Iterator[tuple[str, str]]:
    match node:
        case Name():
            yield node.id, value
        case Tuple() | List():
            for element in node.elts:
                yield from bound_targets(element, value="")
        case Starred():
            yield from bound_targets(node.value, value="")
        case _:
            pass


def imported_module(alias: import_alias) -> tuple[str, str]:
    if alias.asname:
        return alias.asname, alias.name
    local, _, _ = alias.name.partition(".")
    return local, local


def assigned_value(node: expr, *, bindings: Bindings) -> str:
    return (
        "class"
        if is_type_reference(reference(node, bindings=bindings))
        else regex_value(node, bindings=bindings)
    )


def declarations(node: AST) -> Iterator[tuple[str, str]]:
    match node:
        case Import():
            yield from (imported_module(alias) for alias in node.names)
        case ImportFrom():
            yield from (
                (alias.asname or alias.name, f"{node.module}.{alias.name}")
                for alias in node.names
            )
        case ClassDef():
            yield node.name, "class"
        case TypeAlias():
            yield from bound_targets(node.name, value="class")
        case _:
            pass


def assignments(node: AST, *, bindings: Bindings) -> Iterator[tuple[str, str]]:
    match node:
        case FunctionDef(name=name) | AsyncFunctionDef(name=name):
            yield name, ""
        case Assign(targets=targets, value=expression):
            value = assigned_value(expression, bindings=bindings)
            yield from chain.from_iterable(
                bound_targets(target, value=value) for target in targets
            )
        case NamedExpr(target=target, value=expression):
            yield from bound_targets(
                target, value=assigned_value(expression, bindings=bindings)
            )
        case AnnAssign(target=target, annotation=annotation, value=expression):
            value = regex_annotation(
                annotation, bindings=bindings
            ) or regex_value(expression, bindings=bindings)
            yield from bound_targets(target, value=value)
        case (
            For(target=target, iter=items)
            | AsyncFor(target=target, iter=items)
            | comprehension(target=target, iter=items)
        ):
            value = (
                "match"
                if regex_value(items, bindings=bindings) == "matches"
                else ""
            )
            yield from bound_targets(target, value=value)
        case _:
            yield from declarations(node)


def lexical_nodes(node: AST) -> Iterator[AST]:
    for child in iter_child_nodes(node):
        yield child
        if not isinstance(
            child, ClassDef | FunctionDef | AsyncFunctionDef | Lambda
        ):
            yield from lexical_nodes(child)


type Scope = FrozenOrderedDict[str, str]


def type_parameters(node: AST) -> Iterator[tuple[str, str]]:
    if isinstance(node, ClassDef | FunctionDef | AsyncFunctionDef):
        yield from (
            (parameter.name, "class")
            for parameter in node.type_params
            if isinstance(parameter, TypeVar | ParamSpec | TypeVarTuple)
        )


def parameter_bindings(
    node: AST, *, visible: Bindings
) -> Iterator[tuple[str, str]]:
    if isinstance(node, FUNCTIONS):
        yield from (
            (child.arg, regex_annotation(child.annotation, bindings=visible))
            for child in walk(node.args)
            if isinstance(child, arg)
        )


def bound(scope: tuple[Scope, Scope], child: AST) -> tuple[Scope, Scope]:
    declared, visible = scope
    binding = FrozenOrderedDict(
        (name, value if declared.get(name, value) == value else "")
        for name, value in assignments(child, bindings=visible)
    )
    return declared | binding, visible | binding


def scoped_bindings(node: AST, *, outer: Bindings) -> Bindings:
    nodes = FrozenList(lexical_nodes(node))
    declared = FrozenOrderedDict((
        *chain.from_iterable(map(declarations, nodes)),
        *type_parameters(node),
    ))
    visible = FrozenOrderedDict(outer) | declared
    parameters = FrozenOrderedDict(parameter_bindings(node, visible=visible))
    _, found = reduce(
        bound, nodes, (declared | parameters, visible | parameters)
    )
    return found


def type_argument(node: expr, *, bindings: Bindings) -> bool:
    if isinstance(node, Tuple | List):
        return all(type_argument(item, bindings=bindings) for item in node.elts)
    if isinstance(node, BinOp) and isinstance(node.op, BitOr):
        return type_argument(node.left, bindings=bindings) and type_argument(
            node.right, bindings=bindings
        )
    if isinstance(node, Subscript):
        return is_type_reference(reference(node.value, bindings=bindings))
    if isinstance(node, Name) and node.id not in bindings:
        return node.id in TYPE_ARGUMENT_BUILTINS
    return is_type_reference(reference(node, bindings=bindings))


def imported_type_application(node: Subscript, *, bindings: Bindings) -> bool:
    base = reference(node.value, bindings=bindings)
    return (
        "." in base
        and not base.startswith(".")
        and type_argument(node.slice, bindings=bindings)
    )


def type_contexts(node: AST, *, bindings: Bindings) -> Iterator[expr]:
    match node:
        case ClassDef():
            yield from node.bases
        case Assign(value=Subscript() as value):
            yield value
        case AnnAssign():
            yield from alias_values(node, bindings=bindings)
        case Call():
            yield from call_type_contexts(node, bindings=bindings)
        case _:
            pass


def alias_values(node: AnnAssign, *, bindings: Bindings) -> Iterator[expr]:
    if (
        node.value is not None
        and reference(node.annotation, bindings=bindings) in TYPE_ALIASES
    ):
        yield node.value


def call_type_contexts(node: Call, *, bindings: Bindings) -> Iterator[expr]:
    if reference(node.func, bindings=bindings) in CASTS:
        yield from islice(node.args, 1)
        yield from (
            keyword.value for keyword in node.keywords if keyword.arg == "typ"
        )
    if isinstance(node.func, Subscript):
        yield node.func


def candidate(node: Subscript, *, bindings: Bindings) -> bool:
    if isinstance(node.slice, Slice):
        return False
    name = reference(node.value, bindings=bindings)
    return not (
        is_type_reference(name)
        or regex_value(node.value, bindings=bindings) == "match"
    )


def runtime_nodes(
    node: AST, *, bindings: Bindings, annotations: OrderedSet[int]
) -> Iterator[Subscript]:
    scoped = (
        scoped_bindings(node, outer=bindings)
        if isinstance(node, (Module, *LEXICAL_SCOPES))
        else bindings
    )
    annotated = annotations | FrozenOrderedSet(
        id(part)
        for context in type_contexts(node, bindings=scoped)
        for part in walk(context)
        if isinstance(part, Subscript)
        and imported_type_application(part, bindings=scoped)
    )
    if (
        isinstance(node, Subscript)
        and id(node) not in annotated
        and candidate(node, bindings=scoped)
    ):
        yield node
    for child in iter_child_nodes(node):
        yield from runtime_nodes(child, bindings=scoped, annotations=annotated)


def subscriptions(
    tree: Module, *, annotations: Sequence[expr]
) -> Iterator[Subscript]:
    return runtime_nodes(
        tree,
        bindings=FrozenOrderedDict(),
        annotations=FrozenOrderedSet(
            id(node) for annotation in annotations for node in walk(annotation)
        ),
    )
