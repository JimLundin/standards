import ast
from typing import TYPE_CHECKING

from ordered import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.core.data_index import subscriptions
from checks.core.exceptions import exceptions_in
from checks.core.python_source import (
    Finding,
    Rule,
    name_of,
    parameters,
    reported,
    unquoted,
)
from checks.core.values import Inputs, Outcome, required, summarized

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence


UNFROZEN_DATACLASS = Rule(
    "IMM001", "dataclass is not frozen=True; fix: pass `frozen=True` to it"
)
MUTABLE_ANNOTATION = Rule(
    "IMM002",
    "in a parameter or field; fix: use Sequence, Mapping, an Ordered type from ordered, or FrozenList, FrozenOrderedSet or FrozenOrderedDict",
)
MUTABLE_GLOBAL = Rule(
    "IMM003",
    "mutable module-level value; fix: use a tuple, FrozenList or FrozenOrderedDict",
)
HASH_ORDERED_SET = Rule(
    "IMM004", "iterates in hash order, which changes per process"
)
UNORDERED_ANNOTATION = Rule(
    "IMM005",
    "promises no order; fix: use OrderedSet or OrderedCollection from ordered, or Container for membership only",
)
UNNAMED_COLLECTION = Rule("IMM006", "has a name in ordered")
RAW_ELEMENT_ACCESS = Rule(
    "IMM007",
    "raw element access; fix: use a named field, mapping lookup, iteration, or unpacking",
)
UNORDERED_TYPES = FrozenOrderedSet((
    "AbstractSet",
    "Collection",
    "FrozenSet",
    "Set",
    "frozenset",
    "set",
))
NAMED_COLLECTIONS = FrozenOrderedDict({
    "MappingProxyType": "FrozenOrderedDict[K, V]",
    "frozendict": "FrozenOrderedDict[K, V]",
})
ITEM_AND_ELLIPSIS = 2
SET_CONSTRUCTORS = FrozenOrderedSet(("set", "frozenset"))
MUTABLE_TYPES = FrozenOrderedSet((
    "list",
    "dict",
    "set",
    "bytearray",
    "MutableSequence",
    "MutableMapping",
    "MutableSet",
    "List",
    "Dict",
    "Set",
    "DefaultDict",
    "OrderedDict",
    "Counter",
    "Deque",
    "defaultdict",
    "deque",
))
MUTABLE_VALUES = (ast.List, ast.Dict, ast.ListComp, ast.DictComp)
MUTABLE_CONSTRUCTORS = FrozenOrderedSet(("list", "dict", "bytearray"))


def is_unfrozen_dataclass(decorator: ast.expr) -> bool:
    if name_of(decorator) != "dataclass":
        return False
    match decorator:
        case ast.Call(keywords=keywords):
            return not any(
                keyword.arg == "frozen"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value is True
                for keyword in keywords
            )
        case _:
            return True


def mutable_type(annotation: ast.expr) -> ast.expr | None:
    return next(
        (
            node
            for node in ast.walk(annotation)
            if isinstance(node, ast.Name | ast.Attribute)
            and name_of(node) in MUTABLE_TYPES
        ),
        None,
    )


def is_mutable_value(value: ast.expr | None) -> bool:
    return isinstance(value, MUTABLE_VALUES) or (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Name)
        and value.func.id in MUTABLE_CONSTRUCTORS
    )


def annotations(tree: ast.Module) -> Iterator[ast.expr]:
    for node in ast.walk(tree):
        match node:
            case (
                ast.FunctionDef(args=arguments)
                | ast.AsyncFunctionDef(args=arguments)
            ):
                yield from (
                    parameter.annotation
                    for parameter in parameters(arguments)
                    if parameter.annotation is not None
                )
            case ast.ClassDef(body=body):
                yield from (
                    statement.annotation
                    for statement in body
                    if isinstance(statement, ast.AnnAssign)
                )
            case _:
                pass


def node_annotations(node: ast.AST) -> Iterator[ast.expr]:
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        yield from filter(
            None,
            (
                *(parameter.annotation for parameter in parameters(node.args)),
                node.returns,
            ),
        )
    if isinstance(node, ast.AnnAssign) and name_of(node.target) != "__slots__":
        yield node.annotation
    if isinstance(node, ast.TypeAlias):
        yield node.value
    if isinstance(node, ast.TypeVar) and node.bound is not None:
        yield node.bound


def every_annotation(tree: ast.Module) -> Iterator[ast.expr]:
    for node in ast.walk(tree):
        yield from node_annotations(node)


def annotation_nodes(
    annotation: ast.expr, anchor: ast.expr | None = None
) -> Iterator[tuple[ast.expr, ast.expr]]:
    for node in ast.walk(annotation):
        yield from annotation_node(node, anchor)


def annotation_node(
    node: ast.AST, anchor: ast.expr | None
) -> Iterator[tuple[ast.expr, ast.expr]]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        for parsed in unquoted(node.value):
            yield from annotation_nodes(parsed, anchor or node)
    elif isinstance(node, ast.expr):
        yield node, anchor or node


def is_homogeneous_tuple(node: ast.expr) -> bool:
    match node:
        case ast.Subscript(value=value, slice=ast.Tuple(elts=elements)):
            return (
                name_of(value) == "tuple"
                and len(elements) == ITEM_AND_ELLIPSIS
                and isinstance(last := next(reversed(elements)), ast.Constant)
                and last.value is Ellipsis
            )
        case _:
            return False


def membership_sets(tree: ast.Module) -> FrozenOrderedSet[int]:
    return FrozenOrderedSet(
        id(right)
        for node in ast.walk(tree)
        if isinstance(node, ast.Compare)
        for operator, right in zip(node.ops, node.comparators, strict=True)
        if isinstance(operator, ast.In | ast.NotIn)
        if isinstance(right, ast.Set)
    )


def built_set(node: ast.expr) -> str:
    match node:
        case ast.Set():
            return "a set literal"
        case ast.SetComp():
            return "a set comprehension"
        case ast.Call(func=ast.Name(id=name) as func) if (
            name in SET_CONSTRUCTORS
        ):
            return f"`{name_of(func)}()`"
        case _:
            return ""


def hash_ordered_sets(tree: ast.Module) -> Iterator[Finding]:
    rule = HASH_ORDERED_SET
    tested = membership_sets(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.expr) or id(node) in tested:
            continue
        built = built_set(node)
        if built:
            message = f"{built} {rule.advice}; fix: use FrozenOrderedSet"
            yield Finding(node.lineno, node.col_offset, rule.code, message)


def unordered_annotation(node: ast.expr, place: ast.expr) -> Finding | None:
    name = name_of(node) if isinstance(node, ast.Name | ast.Attribute) else None
    if name is not None and name in UNORDERED_TYPES:
        rule = UNORDERED_ANNOTATION
        message = f"`{name}` {rule.advice}"
    elif (
        name is not None
        and (collection := NAMED_COLLECTIONS.get(name)) is not None
    ):
        rule = UNNAMED_COLLECTION
        message = f"`{name}` {rule.advice}; fix: use {collection}"
    elif is_homogeneous_tuple(node):
        rule = UNNAMED_COLLECTION
        message = f"`tuple[T, ...]` {rule.advice}; fix: use FrozenList[T]"
    else:
        return None
    return Finding(place.lineno, place.col_offset, rule.code, message)


def unordered_annotations(tree: ast.Module) -> Iterator[Finding]:
    yield from filter(
        None,
        (
            unordered_annotation(node, place)
            for annotation in every_annotation(tree)
            for node, place in annotation_nodes(annotation)
        ),
    )


def unfrozen_dataclasses(tree: ast.Module) -> Iterator[Finding]:
    rule = UNFROZEN_DATACLASS
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            yield from (
                Finding(
                    decorator.lineno,
                    decorator.col_offset,
                    rule.code,
                    rule.advice,
                )
                for decorator in node.decorator_list
                if is_unfrozen_dataclass(decorator)
            )


def mutable_annotations(tree: ast.Module) -> Iterator[Finding]:
    rule = MUTABLE_ANNOTATION
    for annotation in annotations(tree):
        found = mutable_type(annotation)
        if found is not None:
            message = f"mutable type `{name_of(found)}` {rule.advice}"
            yield Finding(found.lineno, found.col_offset, rule.code, message)


def mutable_globals(tree: ast.Module) -> Iterator[Finding]:
    rule = MUTABLE_GLOBAL
    yield from (
        Finding(statement.lineno, statement.col_offset, rule.code, rule.advice)
        for statement in tree.body
        if isinstance(statement, ast.Assign | ast.AnnAssign)
        and is_mutable_value(statement.value)
    )


def findings(tree: ast.Module) -> FrozenList[Finding]:
    return FrozenList((
        *unfrozen_dataclasses(tree),
        *mutable_annotations(tree),
        *mutable_globals(tree),
        *hash_ordered_sets(tree),
        *unordered_annotations(tree),
        *(
            Finding(
                node.lineno,
                node.col_offset,
                RAW_ELEMENT_ACCESS.code,
                RAW_ELEMENT_ACCESS.advice,
            )
            for node in subscriptions(tree, FrozenList(every_annotation(tree)))
        ),
    ))


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    exceptions = exceptions_in(inputs)
    return summarized(
        FrozenList(
            line
            for path in arguments
            for tree in (
                ast.parse(required(inputs.texts, path), filename=path),
            )
            for line in reported(path, findings(tree), exceptions)
        )
    )
