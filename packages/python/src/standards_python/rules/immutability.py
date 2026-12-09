from ast import (
    AST,
    AnnAssign,
    Assign,
    AsyncFunctionDef,
    Attribute,
    Call,
    ClassDef,
    Compare,
    Constant,
    Dict,
    DictComp,
    FunctionDef,
    In,
    List,
    ListComp,
    Module,
    Name,
    NotIn,
    Set,
    SetComp,
    Subscript,
    Tuple,
    TypeAlias,
    TypeVar,
    expr,
    parse,
    walk,
)
from ast import arguments as signature_arguments
from itertools import compress
from typing import Final
lazy from collections.abc import Iterator, Mapping

from standards_runtime.ordered import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.values import Outcome

from standards_python.rules.data_index import subscriptions
from standards_python.rules.python_source import (
    Finding,
    Rule,
    completed,
    name_of,
    parameters,
    unquoted,
)

UNFROZEN_DATACLASS: Final = Rule(
    "IMM001", "dataclass is not frozen=True; fix: pass `frozen=True` to it"
)
MUTABLE_ANNOTATION: Final = Rule(
    "IMM002",
    "in a parameter or field; fix: use Sequence, Mapping, an Ordered type from standards_runtime.ordered, or FrozenList, FrozenOrderedSet or FrozenOrderedDict",
)
MUTABLE_GLOBAL: Final = Rule(
    "IMM003",
    "mutable module-level value; fix: use a tuple, FrozenList or FrozenOrderedDict",
)
HASH_ORDERED_SET: Final = Rule(
    "IMM004", "iterates in hash order, which changes per process"
)
UNORDERED_ANNOTATION: Final = Rule(
    "IMM005",
    "promises no order; fix: use OrderedSet or OrderedCollection from standards_runtime.ordered, or Container for membership only",
)
UNNAMED_COLLECTION: Final = Rule(
    "IMM006", "has a name in standards_runtime.ordered"
)
RAW_ELEMENT_ACCESS: Final = Rule(
    "IMM007",
    "raw element access; fix: use a named field, mapping lookup, iteration, or unpacking",
)
UNORDERED_TYPES: Final = FrozenOrderedSet((
    "AbstractSet",
    "Collection",
    "FrozenSet",
    "Set",
    "frozenset",
    "set",
))
NAMED_COLLECTIONS: Final = FrozenOrderedDict({
    "MappingProxyType": "FrozenOrderedDict[K, V]",
    "frozendict": "FrozenOrderedDict[K, V]",
})
ITEM_AND_ELLIPSIS: Final = 2
SET_CONSTRUCTORS: Final = FrozenOrderedSet(("set", "frozenset"))
SET_BUILDERS: Final = FrozenOrderedDict[type[expr], str]({
    Set: "a set literal",
    SetComp: "a set comprehension",
})
MUTABLE_TYPES: Final = FrozenOrderedSet((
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
MUTABLE_VALUES: Final = (List, Dict, ListComp, DictComp)
MUTABLE_CONSTRUCTORS: Final = FrozenOrderedSet(("list", "dict", "bytearray"))


def is_unfrozen_dataclass(decorator: expr) -> bool:
    if name_of(decorator) != "dataclass":
        return False
    match decorator:
        case Call(keywords=keywords):
            return not any(
                keyword.arg == "frozen"
                and isinstance(keyword.value, Constant)
                and keyword.value.value is True
                for keyword in keywords
            )
        case _:
            return True


def mutable_type(annotation: expr) -> expr | None:
    return next(
        (
            node
            for node in walk(annotation)
            if isinstance(node, Name | Attribute)
            and name_of(node) in MUTABLE_TYPES
        ),
        None,
    )


def is_mutable_value(value: expr | None) -> bool:
    return isinstance(value, MUTABLE_VALUES) or (
        isinstance(value, Call)
        and isinstance(value.func, Name)
        and value.func.id in MUTABLE_CONSTRUCTORS
    )


def annotations(tree: Module) -> Iterator[expr]:
    for node in walk(tree):
        match node:
            case FunctionDef() | AsyncFunctionDef():
                yield from (
                    parameter.annotation
                    for parameter in parameters(node.args)
                    if parameter.annotation is not None
                )
            case ClassDef():
                yield from (
                    statement.annotation
                    for statement in node.body
                    if isinstance(statement, AnnAssign)
                )
            case _:
                pass


def node_annotations(node: AST) -> Iterator[expr]:
    if isinstance(node, FunctionDef | AsyncFunctionDef):
        yield from filter(
            None,
            (
                *(parameter.annotation for parameter in parameters(node.args)),
                node.returns,
            ),
        )
    if isinstance(node, AnnAssign) and name_of(node.target) != "__slots__":
        yield node.annotation
    if isinstance(node, TypeAlias):
        yield node.value
    if isinstance(node, TypeVar) and node.bound is not None:
        yield node.bound


def every_annotation(tree: Module) -> Iterator[expr]:
    for node in walk(tree):
        yield from node_annotations(node)


def annotation_nodes(
    annotation: expr, *, anchor: expr | None = None
) -> Iterator[tuple[expr, expr]]:
    for node in walk(annotation):
        yield from annotation_node(node, anchor=anchor)


def annotation_node(
    node: AST, *, anchor: expr | None
) -> Iterator[tuple[expr, expr]]:
    if isinstance(node, Constant) and isinstance(node.value, str):
        for parsed in unquoted(node.value):
            yield from annotation_nodes(parsed, anchor=anchor or node)
    elif isinstance(node, expr):
        yield node, anchor or node


def is_homogeneous_tuple(node: expr) -> bool:
    if not isinstance(node, Subscript) or not isinstance(node.slice, Tuple):
        return False
    elements = node.slice.elts
    return (
        name_of(node.value) == "tuple"
        and len(elements) == ITEM_AND_ELLIPSIS
        and isinstance(last := next(reversed(elements)), Constant)
        and last.value is Ellipsis
    )


def membership_sets(tree: Module) -> FrozenOrderedSet[int]:
    return FrozenOrderedSet(
        id(right)
        for node in walk(tree)
        if isinstance(node, Compare)
        for right in compress(
            node.comparators,
            (isinstance(operator, In | NotIn) for operator in node.ops),
        )
        if isinstance(right, Set)
    )


def built_set(node: expr) -> str:
    if (
        isinstance(node, Call)
        and isinstance(node.func, Name)
        and node.func.id in SET_CONSTRUCTORS
    ):
        return f"`{node.func.id}()`"
    return SET_BUILDERS.get(type(node)) or ""


def hash_ordered_sets(tree: Module) -> Iterator[Finding]:
    rule = HASH_ORDERED_SET
    tested = membership_sets(tree)
    for node in walk(tree):
        if not isinstance(node, expr) or id(node) in tested:
            continue
        built = built_set(node)
        if not built:
            continue
        message = f"{built} {rule.advice}; fix: use FrozenOrderedSet"
        yield Finding(node.lineno, node.col_offset, rule.code, message)


def unordered_annotation(node: expr, *, place: expr) -> Finding | None:
    name = name_of(node) if isinstance(node, Name | Attribute) else None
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


def unordered_annotations(tree: Module) -> Iterator[Finding]:
    yield from filter(
        None,
        (
            unordered_annotation(node, place=place)
            for annotation in every_annotation(tree)
            for node, place in annotation_nodes(annotation)
        ),
    )


def unfrozen_dataclasses(tree: Module) -> Iterator[Finding]:
    rule = UNFROZEN_DATACLASS
    for node in walk(tree):
        if isinstance(node, ClassDef):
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


def mutable_annotations(tree: Module) -> Iterator[Finding]:
    rule = MUTABLE_ANNOTATION
    for annotation in annotations(tree):
        found = mutable_type(annotation)
        if found is None:
            continue
        message = f"mutable type `{name_of(found)}` {rule.advice}"
        yield Finding(found.lineno, found.col_offset, rule.code, message)


def mutable_globals(tree: Module) -> Iterator[Finding]:
    rule = MUTABLE_GLOBAL
    yield from (
        Finding(statement.lineno, statement.col_offset, rule.code, rule.advice)
        for statement in tree.body
        if isinstance(statement, Assign | AnnAssign)
        and is_mutable_value(statement.value)
    )


def is_field_lookup(node: AST, *, receiver: str) -> bool:
    match node:
        case Subscript(value=Attribute(value=Name(id=name))):
            return name == receiver
        case _:
            return False


def own_lookups(owner: ClassDef) -> Iterator[int]:
    for method in owner.body:
        match method:
            case FunctionDef(
                name="__getitem__",
                args=signature_arguments(args=[receiver, *_]),
            ):
                yield from (
                    id(node)
                    for node in walk(method)
                    if is_field_lookup(node, receiver=receiver.arg)
                )
            case _:
                pass


def raw_element_accesses(tree: Module) -> Iterator[Finding]:
    rule = RAW_ELEMENT_ACCESS
    own = FrozenOrderedSet(
        lookup
        for owner in walk(tree)
        if isinstance(owner, ClassDef)
        for lookup in own_lookups(owner)
    )
    yield from (
        Finding(node.lineno, node.col_offset, rule.code, rule.advice)
        for node in subscriptions(
            tree, annotations=FrozenList(every_annotation(tree))
        )
        if id(node) not in own
    )


def findings(tree: Module) -> FrozenList[Finding]:
    return FrozenList((
        *unfrozen_dataclasses(tree),
        *mutable_annotations(tree),
        *mutable_globals(tree),
        *hash_ordered_sets(tree),
        *unordered_annotations(tree),
        *raw_element_accesses(tree),
    ))


def run(sources: Mapping[str, str], *, exceptions: Exceptions) -> Outcome:
    found = FrozenOrderedDict(
        (path, findings(parse(text, filename=path)))
        for path, text in sources.items()
    )
    return completed("immutability", found=found, exceptions=exceptions)
