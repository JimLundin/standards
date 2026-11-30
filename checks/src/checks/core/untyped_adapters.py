import ast
lazy from collections.abc import Iterator, Mapping

from ordered import FrozenOrderedDict, FrozenOrderedSet

from checks.core.exceptions import RECORD_FORMAT, Exceptions, Issue
lazy from checks.core.comments import Source

ADVICE = (
    "untyped decoder; fix: supply a schema that "
    "declares the payload and its field types"
)
ANNOTATED = FrozenOrderedSet((
    "typing.Annotated",
    "typing_extensions.Annotated",
))
TYPE_ADAPTERS = FrozenOrderedSet((
    "pydantic.TypeAdapter",
    "pydantic.type_adapter.TypeAdapter",
))
MSGSPEC = FrozenOrderedSet(
    f"msgspec.{codec}.{name}"
    for codec in ("json", "msgpack", "yaml", "toml")
    for name in ("decode", "Decoder")
)
DECODERS = TYPE_ADAPTERS | MSGSPEC
BARE_TYPES = FrozenOrderedSet((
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


def imported_names(tree: ast.AST) -> FrozenOrderedDict[str, str]:
    imports = FrozenOrderedDict[str, str]()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports |= FrozenOrderedDict(
                (alias.asname, alias.name)
                for alias in node.names
                if alias.asname is not None
            )
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            imports |= FrozenOrderedDict(
                (alias.asname or alias.name, f"{node.module}.{alias.name}")
                for alias in node.names
            )
    return imports


def qualified(node: ast.expr, names: Mapping[str, str]) -> str:
    match node:
        case ast.Name(id=name):
            return names.get(name, name)
        case ast.Attribute(value=base, attr=attribute):
            return f"{qualified(base, names)}.{attribute}"
        case _:
            return ""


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


def issues(
    sources: Mapping[str, Source], exceptions: Exceptions
) -> Iterator[Issue]:
    yield from (
        Issue(
            f"{path}:{call.lineno}",
            f"[{RECORD_FORMAT}] {ADVICE}",
            RECORD_FORMAT,
        )
        for path, source in sources.items()
        if isinstance(source.syntax, ast.Module)
        and not exceptions.covers(RECORD_FORMAT, path)
        and ("TypeAdapter" in source.text or "msgspec" in source.text)
        for call in untyped_calls(source.syntax)
    )
