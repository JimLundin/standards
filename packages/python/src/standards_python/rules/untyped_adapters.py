import ast
from typing import Final
lazy from collections.abc import Iterator, Mapping

from checks.base.exceptions import RECORD_FORMAT, Issue
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
lazy from checks.base.comments import Source

ADVICE: Final = (
    "untyped decoder; fix: supply a schema that "
    "declares the payload and its field types"
)
ANNOTATED: Final = FrozenOrderedSet((
    "typing.Annotated",
    "typing_extensions.Annotated",
))
TYPE_ADAPTERS: Final = FrozenOrderedSet((
    "pydantic.TypeAdapter",
    "pydantic.type_adapter.TypeAdapter",
))
MSGSPEC: Final = FrozenOrderedSet(
    f"msgspec.{codec}.{name}"
    for codec in ("json", "msgpack", "yaml", "toml")
    for name in ("decode", "Decoder")
)
DECODERS: Final = TYPE_ADAPTERS | MSGSPEC
BARE_TYPES: Final = FrozenOrderedSet((
    "collections.abc.Mapping",
    "collections.abc.Sequence",
    "dict",
    "frozenset",
    "list",
    "object",
    "set",
    "tuple",
    "typing.Any",
    "typing.Dict",
    "typing.FrozenSet",
    "typing.List",
    "typing.Mapping",
    "typing.Sequence",
    "typing.Set",
    "typing.Tuple",
    "typing_extensions.Any",
))


def bindings(node: ast.AST) -> FrozenList[tuple[str, str]]:
    match node:
        case ast.Import(names=aliases):
            return FrozenList(
                (alias.asname, alias.name)
                for alias in aliases
                if alias.asname is not None
            )
        case ast.ImportFrom(module=module, names=aliases, level=0):
            return FrozenList(
                (alias.asname or alias.name, f"{module}.{alias.name}")
                for alias in aliases
            )
        case _:
            return FrozenList()


def imported_names(tree: ast.AST) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        pair for node in ast.walk(tree) for pair in bindings(node)
    )


def qualified(node: ast.expr, names: Mapping[str, str]) -> str:
    match node:
        case ast.Attribute(value=base, attr=attribute):
            return f"{qualified(base, names)}.{attribute}"
        case _:
            name = ast.unparse(node)
            return names.get(name, name)


def untyped(node: ast.expr, names: Mapping[str, str]) -> bool:
    match node:
        case ast.BinOp(left=left, op=ast.BitOr(), right=right):
            return untyped(left, names) or untyped(right, names)
        case ast.Subscript(value=base, slice=arguments):
            if qualified(base, names) in ANNOTATED and isinstance(
                arguments, ast.Tuple
            ):
                first = next(iter(arguments.elts), None)
                return first is None or untyped(first, names)
            return untyped(arguments, names)
        case ast.Tuple(elts=arguments):
            return any(untyped(argument, names) for argument in arguments)
        case _:
            return qualified(node, names) in BARE_TYPES


def schema_of(call: ast.Call, name: str) -> ast.expr | None:
    if name in TYPE_ADAPTERS or name.endswith(".Decoder"):
        first = next(iter(call.args), None)
        if first is not None:
            return first
    return next(
        (keyword.value for keyword in call.keywords if keyword.arg == "type"),
        None,
    )


def untyped_calls(tree: ast.Module) -> Iterator[ast.Call]:
    names = imported_names(tree)
    calls = (node for node in ast.walk(tree) if isinstance(node, ast.Call))
    for call in calls:
        name = qualified(call.func, names)
        if name not in DECODERS:
            continue
        schema = schema_of(call, name)
        if schema is None or untyped(schema, names):
            yield call


def issues(sources: Mapping[str, Source]) -> Iterator[Issue]:
    yield from (
        Issue(
            f"{path}:{call.lineno}",
            f"[{RECORD_FORMAT}] {ADVICE}",
            RECORD_FORMAT,
        )
        for path, source in sources.items()
        if isinstance(source.syntax, ast.Module)
        and ("TypeAdapter" in source.text or "msgspec" in source.text)
        for call in untyped_calls(source.syntax)
    )
