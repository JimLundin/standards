from ast import (
    AST,
    AnnAssign,
    AsyncFunctionDef,
    Attribute,
    ClassDef,
    Constant,
    FunctionDef,
    If,
    Import,
    ImportFrom,
    Load,
    Module,
    Name,
    TypeVar,
    expr,
    parse,
    stmt,
    walk,
)
from re import compile as regex
from typing import Final, final
lazy from collections.abc import Iterator, Mapping, Sequence

from checks.base.imports import Source, imported, source
from checks.base.sides import side_of
from checks.base.values import within
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
    OrderedSet,
)
from standards_runtime.records import record
lazy from checks.base.exceptions import Exceptions
lazy from checks.base.schema import Malformed
lazy from checks.base.values import Outcome

from standards_python.rules.pyproject import (
    ImportContract,
    Pyproject,
    load_pyproject,
)
from standards_python.rules.python_source import (
    Finding,
    completed,
    name_of,
    parameters,
    unquoted,
)

PURE_MODULES: Final = FrozenOrderedSet((
    "__future__",
    "abc",
    "ast",
    "base64",
    "binascii",
    "bisect",
    "calendar",
    "cmath",
    "collections",
    "contextlib",
    "copy",
    "dataclasses",
    "datetime",
    "decimal",
    "defusedxml",
    "difflib",
    "enum",
    "fnmatch",
    "fractions",
    "functools",
    "graphlib",
    "hashlib",
    "heapq",
    "hmac",
    "html",
    "ipaddress",
    "itertools",
    "json",
    "keyword",
    "markdown_it",
    "math",
    "numbers",
    "operator",
    "standards_runtime",
    "pydantic",
    "re",
    "shlex",
    "statistics",
    "string",
    "struct",
    "textwrap",
    "tomli_w",
    "tomllib",
    "tree_sitter",
    "tree_sitter_rust",
    "tree_sitter_typescript",
    "types",
    "typing",
    "unicodedata",
    "urllib.parse",
    "uuid",
    "xml.parsers.expat",
    "zlib",
))
PURE_NAMES: Final = FrozenOrderedSet((
    "io.StringIO",
    "pathlib.PurePath",
    "pathlib.PurePosixPath",
    "pathlib.PureWindowsPath",
    "tokenize.COMMENT",
    "tokenize.TokenError",
    "tokenize.generate_tokens",
))
EFFECT_BUILTINS: Final = FrozenOrderedSet((
    "__import__",
    "breakpoint",
    "compile",
    "eval",
    "exec",
    "exit",
    "globals",
    "help",
    "input",
    "open",
    "quit",
))
EFFECT_TYPES: Final = FrozenOrderedSet((
    "AsyncGenerator",
    "AsyncIterable",
    "AsyncIterator",
    "Awaitable",
    "BinaryIO",
    "Callable",
    "Coroutine",
    "Generator",
    "IO",
    "Iterable",
    "Iterator",
    "TextIO",
    "Type",
    "type",
))
PORT_BASES: Final = FrozenOrderedSet(("ABC", "Protocol"))
LAYER: Final = regex(r"[\w.]+")
AWAIT_IN_THE_SHELL: Final = "make it a plain `def` and await in the shell"
SHELL_EFFECT: Final = "call it in the shell and pass its result into the core"
ONLY_DATA: Final = (
    "fix: take the plain values it would give, and keep it in the shell, or,"
    " if it can't apply, a `PUR003` exception with its reason"
)


def layer_contracts(
    pyproject: Pyproject | Malformed | None,
) -> FrozenList[ImportContract]:
    contracts = load_pyproject(pyproject).tool.importlinter.contracts
    return FrozenList(
        contract for contract in contracts if contract.type == "layers"
    )


def contract_cores(contract: ImportContract) -> FrozenList[str]:
    layers = FrozenList(
        found.group()
        for found in LAYER.finditer(next(reversed(contract.layers), ""))
    )
    return FrozenList(
        f"{container}.{layer}"
        for container in contract.containers
        for layer in layers
    )


def core_modules(pyproject: Pyproject | Malformed | None) -> FrozenList[str]:
    return FrozenList(
        core
        for contract in layer_contracts(pyproject)
        for core in contract_cores(contract)
    )


def product_paths(
    pyproject: Pyproject | Malformed | None, *, paths: Sequence[str]
) -> FrozenList[str]:
    if load_pyproject(pyproject).tool.standards.test_support:
        return FrozenList()
    return FrozenList(path for path in paths if side_of(path) == "sources")


def shell_paths(
    pyproject: Pyproject | Malformed | None, *, paths: Sequence[str]
) -> FrozenList[str]:
    cores = core_modules(pyproject)
    containers = FrozenList(
        container
        for contract in layer_contracts(pyproject)
        for container in contract.containers
    )
    return FrozenList(
        path
        for path in product_paths(pyproject, paths=paths)
        if within(source(path).module, roots=containers)
        and in_shell(path, cores=cores)
    )


def in_shell(path: str, *, cores: Sequence[str]) -> bool:
    return bool(cores) and not within(source(path).module, roots=cores)


def type_checking(test: expr) -> bool:
    return (isinstance(test, Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, Attribute) and test.attr == "TYPE_CHECKING"
    )


def guarded_imports(block: If) -> FrozenOrderedSet[tuple[int, int]]:
    return FrozenOrderedSet(
        (node.lineno, node.col_offset)
        for statement in block.body
        for node in walk(statement)
        if isinstance(node, Import | ImportFrom)
    )


def typing_only(tree: Module) -> FrozenOrderedSet[tuple[int, int]]:
    return FrozenOrderedSet(
        position
        for block in walk(tree)
        if isinstance(block, If) and type_checking(block.test)
        for position in guarded_imports(block)
    )


def pure_members(members: Sequence[str], *, pure: Sequence[str]) -> bool:
    return bool(members) and all(
        member in PURE_NAMES or within(member, roots=pure) for member in members
    )


def pure_import(
    name: str, *, members: Sequence[str], pure: Sequence[str]
) -> bool:
    return within(name, roots=pure) or pure_members(members, pure=pure)


def import_findings(
    tree: Module, *, origin: Source, pure: Sequence[str]
) -> Iterator[Finding]:
    typed = typing_only(tree)
    yield from (
        Finding(
            line=found.statement.lineno,
            column=found.statement.col_offset,
            code="PUR001",
            message=(
                f"the core imports `{found.module}`; fix: import it in the"
                " shell and pass its results into the core, or, if"
                f" `{found.module}` is pure, a `PUR001:{found.module}`"
                " exception with its reason"
            ),
            scope=found.module,
        )
        for found in imported(tree, origin=origin)
        if (found.statement.lineno, found.statement.col_offset) not in typed
        and not pure_import(found.module, members=found.members, pure=pure)
    )


def effect_builtin(node: Name) -> bool:
    return isinstance(node.ctx, Load) and node.id in EFFECT_BUILTINS


def builtin_findings(tree: Module) -> Iterator[Finding]:
    yield from (
        Finding(
            line=node.lineno,
            column=node.col_offset,
            code="PUR002",
            message=f"the core uses the builtin `{node.id}`; fix: {SHELL_EFFECT}",
        )
        for node in walk(tree)
        if isinstance(node, Name) and effect_builtin(node)
    )


def callback(node: ClassDef) -> bool:
    members = FrozenList(
        member.name for member in node.body if isinstance(member, FunctionDef)
    )
    return members == ("__call__",)


def port(node: ClassDef) -> bool:
    return not callback(node) and (
        any(
            isinstance(base, Name | Attribute) and name_of(base) in PORT_BASES
            for base in node.bases
        )
        or any(
            keyword.arg == "metaclass"
            and isinstance(keyword.value, Name | Attribute)
            and name_of(keyword.value) == "ABCMeta"
            for keyword in node.keywords
        )
    )


def ports(tree: Module) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        node.name
        for node in walk(tree)
        if isinstance(node, ClassDef) and port(node)
    )


def names(annotation: expr | None) -> Iterator[str]:
    if annotation is None:
        return
    for node in walk(annotation):
        yield from node_names(node)


def node_names(node: AST) -> Iterator[str]:
    match node:
        case Constant(value=str() as text):
            for parsed in unquoted(text):
                yield from names(parsed)
        case Name():
            yield node.id
        case Attribute():
            yield node.attr
        case _:
            pass


def is_public(name: str) -> bool:
    return not name.startswith("_") or (
        name.startswith("__") and name.endswith("__")
    )


def parameter_annotations(node: FunctionDef) -> Iterator[expr | None]:
    yield from (argument.annotation for argument in parameters(node.args))


def bounds(node: FunctionDef | ClassDef) -> Iterator[expr | None]:
    for parameter in node.type_params:
        if isinstance(parameter, TypeVar):
            yield parameter.bound


@final
@record
class ApiInput:
    name: str
    node: stmt
    annotations: FrozenList[expr | None]


def api_inputs(
    body: Sequence[stmt], *, in_class: bool = False
) -> Iterator[ApiInput]:
    for node in body:
        yield from api_input(node, in_class=in_class)


def api_input(node: stmt, *, in_class: bool) -> Iterator[ApiInput]:
    if isinstance(node, FunctionDef) and is_public(node.name):
        yield ApiInput(
            name=node.name,
            node=node,
            annotations=FrozenList((
                *parameter_annotations(node),
                *bounds(node),
            )),
        )
    elif isinstance(node, ClassDef) and is_public(node.name):
        yield ApiInput(
            name=node.name, node=node, annotations=FrozenList(bounds(node))
        )
        yield from api_inputs(node.body, in_class=True)
    elif (
        in_class
        and isinstance(node, AnnAssign)
        and isinstance(node.target, Name)
        and is_public(node.target.id)
    ):
        yield ApiInput(
            name=node.target.id,
            node=node,
            annotations=FrozenList((node.annotation,)),
        )


def api_findings(
    tree: Module, *, local_ports: OrderedSet[str]
) -> Iterator[Finding]:
    forbidden = EFFECT_TYPES | local_ports
    for given in api_inputs(tree.body):
        taken = dict.fromkeys(
            found
            for annotation in given.annotations
            for found in names(annotation)
            if found in forbidden
        )
        yield from (
            Finding(
                line=given.node.lineno,
                column=given.node.col_offset,
                code="PUR003",
                message=f"`{given.name}` takes `{found}`; {ONLY_DATA}",
            )
            for found in taken
        )
    yield from (
        Finding(
            line=node.lineno,
            column=node.col_offset,
            code="PUR003",
            message=f"`{node.name}` is async; fix: {AWAIT_IN_THE_SHELL}",
        )
        for node in walk(tree)
        if isinstance(node, AsyncFunctionDef)
    )


def check(
    trees: Mapping[str, Module],
    *,
    cores: Sequence[str],
    trusted: Sequence[str] = (),
) -> FrozenOrderedDict[str, FrozenList[Finding]]:
    pure = FrozenList((*PURE_MODULES, *cores, *trusted))
    local_ports = FrozenOrderedSet(
        name for tree in trees.values() for name in ports(tree)
    )
    return FrozenOrderedDict(
        (
            path,
            FrozenList((
                *import_findings(tree, origin=source(path), pure=pure),
                *builtin_findings(tree),
                *api_findings(tree, local_ports=local_ports),
            )),
        )
        for path, tree in trees.items()
    )


def in_core(path: str, *, cores: Sequence[str]) -> bool:
    return within(source(path).module, roots=cores)


def core_paths(
    pyproject: Pyproject | Malformed | None, *, paths: Sequence[str]
) -> FrozenList[str]:
    cores = core_modules(pyproject)
    return FrozenList(
        path
        for path in product_paths(pyproject, paths=paths)
        if in_core(path, cores=cores)
    )


def run(
    pyproject: Pyproject | Malformed | None,
    *,
    sources: Mapping[str, str],
    exceptions: Exceptions,
    trusted: Sequence[str] = (),
) -> Outcome:
    cores = core_modules(pyproject)
    core = FrozenOrderedSet(core_paths(pyproject, paths=FrozenList(sources)))
    trees = FrozenOrderedDict(
        (path, parse(text, filename=path))
        for path, text in sources.items()
        if path in core
    )
    return completed(
        "purity",
        found=check(trees, cores=cores, trusted=trusted),
        exceptions=exceptions,
    )
