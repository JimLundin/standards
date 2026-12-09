import ast
import re
from typing import Final
lazy from collections.abc import Iterator, Mapping, Sequence

from checks.base.imports import Source, imported, source
from checks.base.values import within
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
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
    "ordered",
    "pydantic",
    "random",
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
LAYER: Final = re.compile(r"[\w.]+")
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


def shell_paths(
    pyproject: Pyproject | Malformed | None, paths: Sequence[str]
) -> FrozenList[str]:
    cores = core_modules(pyproject)
    containers = FrozenList(
        container
        for contract in layer_contracts(pyproject)
        for container in contract.containers
    )
    return FrozenList(
        path
        for path in paths
        if within(source(path).module, containers) and in_shell(path, cores)
    )


def in_shell(path: str, cores: Sequence[str]) -> bool:
    return bool(cores) and not within(source(path).module, cores)


def type_checking(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def guarded_imports(block: ast.If) -> FrozenOrderedSet[tuple[int, int]]:
    return FrozenOrderedSet(
        (node.lineno, node.col_offset)
        for statement in block.body
        for node in ast.walk(statement)
        if isinstance(node, ast.Import | ast.ImportFrom)
    )


def typing_only(tree: ast.Module) -> FrozenOrderedSet[tuple[int, int]]:
    return FrozenOrderedSet(
        position
        for block in ast.walk(tree)
        if isinstance(block, ast.If) and type_checking(block.test)
        for position in guarded_imports(block)
    )


def pure_members(members: Sequence[str], pure: Sequence[str]) -> bool:
    return bool(members) and all(
        member in PURE_NAMES or within(member, pure) for member in members
    )


def pure_import(name: str, members: Sequence[str], pure: Sequence[str]) -> bool:
    return within(name, pure) or pure_members(members, pure)


def import_findings(
    tree: ast.Module, origin: Source, pure: Sequence[str]
) -> Iterator[Finding]:
    typed = typing_only(tree)
    yield from (
        Finding(
            node.lineno,
            node.col_offset,
            "PUR001",
            (
                f"the core imports `{name}`; fix: import it in the shell and"
                f" pass its results into the core, or, if `{name}` is pure, a"
                f" `PUR001:{name}` exception with its reason"
            ),
            scope=name,
        )
        for node, name, members in imported(tree, origin)
        if (node.lineno, node.col_offset) not in typed
        and not pure_import(name, members, pure)
    )


def effect_builtin(node: ast.Name) -> bool:
    return isinstance(node.ctx, ast.Load) and node.id in EFFECT_BUILTINS


def builtin_findings(tree: ast.Module) -> Iterator[Finding]:
    yield from (
        Finding(
            node.lineno,
            node.col_offset,
            "PUR002",
            f"the core uses the builtin `{node.id}`; fix: {SHELL_EFFECT}",
        )
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and effect_builtin(node)
    )


def ports(tree: ast.Module) -> FrozenOrderedSet[str]:
    return FrozenOrderedSet(
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
        and (
            any(
                isinstance(base, ast.Name | ast.Attribute)
                and name_of(base) in PORT_BASES
                for base in node.bases
            )
            or any(
                keyword.arg == "metaclass"
                and isinstance(keyword.value, ast.Name | ast.Attribute)
                and name_of(keyword.value) == "ABCMeta"
                for keyword in node.keywords
            )
        )
    )


def names(annotation: ast.expr | None) -> Iterator[str]:
    if annotation is None:
        return
    for node in ast.walk(annotation):
        yield from node_names(node)


def node_names(node: ast.AST) -> Iterator[str]:
    match node:
        case ast.Constant(value=str() as text):
            for parsed in unquoted(text):
                yield from names(parsed)
        case ast.Name():
            yield node.id
        case ast.Attribute():
            yield node.attr
        case _:
            pass


def is_public(name: str) -> bool:
    return not name.startswith("_") or (
        name.startswith("__") and name.endswith("__")
    )


def parameter_annotations(node: ast.FunctionDef) -> Iterator[ast.expr | None]:
    yield from (argument.annotation for argument in parameters(node.args))


def bounds(node: ast.FunctionDef | ast.ClassDef) -> Iterator[ast.expr | None]:
    for parameter in node.type_params:
        if isinstance(parameter, ast.TypeVar):
            yield parameter.bound


type ApiInput = tuple[str, ast.stmt, Iterator[ast.expr | None]]


def api_inputs(
    body: Sequence[ast.stmt], *, in_class: bool = False
) -> Iterator[ApiInput]:
    for node in body:
        yield from api_input(node, in_class=in_class)


def api_input(node: ast.stmt, *, in_class: bool) -> Iterator[ApiInput]:
    if isinstance(node, ast.FunctionDef) and is_public(node.name):
        yield (
            node.name,
            node,
            iter((*parameter_annotations(node), *bounds(node))),
        )
    elif isinstance(node, ast.ClassDef) and is_public(node.name):
        yield node.name, node, bounds(node)
        yield from api_inputs(node.body, in_class=True)
    elif (
        in_class
        and isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and is_public(node.target.id)
    ):
        yield node.target.id, node, iter((node.annotation,))


def api_findings(
    tree: ast.Module, local_ports: FrozenOrderedSet[str]
) -> Iterator[Finding]:
    forbidden = EFFECT_TYPES | local_ports
    for name, node, annotations in api_inputs(tree.body):
        taken = dict.fromkeys(
            found
            for annotation in annotations
            for found in names(annotation)
            if found in forbidden
        )
        yield from (
            Finding(
                node.lineno,
                node.col_offset,
                "PUR003",
                f"`{name}` takes `{found}`; {ONLY_DATA}",
            )
            for found in taken
        )
    yield from (
        Finding(
            node.lineno,
            node.col_offset,
            "PUR003",
            f"`{node.name}` is async; fix: {AWAIT_IN_THE_SHELL}",
        )
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef)
    )


def check(
    trees: Mapping[str, ast.Module],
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
                *import_findings(tree, source(path), pure),
                *builtin_findings(tree),
                *api_findings(tree, local_ports),
            )),
        )
        for path, tree in trees.items()
    )


def in_core(path: str, cores: Sequence[str]) -> bool:
    return within(source(path).module, cores)


def core_paths(
    pyproject: Pyproject | Malformed | None, paths: Sequence[str]
) -> FrozenList[str]:
    cores = core_modules(pyproject)
    return FrozenList(path for path in paths if in_core(path, cores))


def run(
    pyproject: Pyproject | Malformed | None,
    sources: Mapping[str, str],
    exceptions: Exceptions,
    trusted: Sequence[str] = (),
) -> Outcome:
    cores = core_modules(pyproject)
    trees = FrozenOrderedDict(
        (path, ast.parse(text, filename=path))
        for path, text in sources.items()
        if in_core(path, cores)
    )
    return completed("purity", check(trees, cores, trusted), exceptions)
