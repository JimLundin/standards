import ast
import re
from typing import TYPE_CHECKING

from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.core.exceptions import EXCEPTIONS, EXCEPTIONS_FILE, exceptions_in
from checks.core.pyproject import PYPROJECT, load_pyproject
from checks.core.python_source import (
    Finding,
    Source,
    completed,
    name_of,
    parameters,
    resolve,
    source,
    unquoted,
)
from checks.core.values import (
    Document,
    Inputs,
    Outcome,
    Request,
    recorded,
    required,
    within,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from checks.core.pyproject import Pyproject
    from checks.core.values import Malformed

PURE_MODULES = FrozenOrderedSet((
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
    "math",
    "numbers",
    "operator",
    "ordered",
    "random",
    "re",
    "shlex",
    "statistics",
    "string",
    "struct",
    "textwrap",
    "tomllib",
    "types",
    "typing",
    "unicodedata",
    "urllib.parse",
    "uuid",
    "zlib",
))
PURE_NAMES = FrozenOrderedSet((
    "io.StringIO",
    "pathlib.PurePath",
    "pathlib.PurePosixPath",
    "pathlib.PureWindowsPath",
    "tokenize.COMMENT",
    "tokenize.TokenError",
    "tokenize.generate_tokens",
))
EFFECT_BUILTINS = FrozenOrderedSet((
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
EFFECT_TYPES = FrozenOrderedSet((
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
PORT_BASES = FrozenOrderedSet(("ABC", "Protocol"))
LAYER = re.compile(r"[\w.]+")
AWAIT_IN_THE_SHELL = "make it a plain `def` and await in the shell"
SHELL_EFFECT = "call it in the shell and pass its result into the core"
ONLY_DATA = (
    "fix: take the plain values it would give, and keep it in the shell, or,"
    " if it can't apply, a `PUR003` exception with its reason"
)


def core_modules(pyproject: Pyproject | Malformed | None) -> FrozenList[str]:
    contracts = load_pyproject(pyproject).tool.importlinter.contracts
    return FrozenList(
        f"{container}.{found.group()}"
        for contract in contracts
        if contract.type == "layers"
        for container in contract.containers
        for found in LAYER.finditer(next(reversed(contract.layers), ""))
    )


def imported(
    tree: ast.Module, origin: Source
) -> Iterator[tuple[ast.stmt, str, FrozenList[str]]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (
                (node, alias.name, FrozenList()) for alias in node.names
            )
        elif isinstance(node, ast.ImportFrom):
            module = resolve(node, origin)
            members = FrozenList(
                f"{module}.{alias.name}" for alias in node.names
            )
            yield node, module, members


def import_findings(
    tree: ast.Module, origin: Source, cores: Sequence[str]
) -> Iterator[Finding]:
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
        if not within(name, (*PURE_MODULES, *cores))
        and not (members and all(member in PURE_NAMES for member in members))
    )


def builtin_findings(tree: ast.Module) -> Iterator[Finding]:
    yield from (
        Finding(
            node.lineno,
            node.col_offset,
            "PUR002",
            f"the core uses the builtin `{node.id}`; fix: {SHELL_EFFECT}",
        )
        for node in ast.walk(tree)
        if isinstance(node, ast.Name)
        and isinstance(node.ctx, ast.Load)
        and node.id in EFFECT_BUILTINS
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
        match node:
            case ast.Constant(value=str() as text):
                for parsed in unquoted(text):
                    yield from names(parsed)
            case ast.Name(id=name) | ast.Attribute(attr=name):
                yield name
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
    trees: Mapping[str, ast.Module], cores: Sequence[str]
) -> FrozenOrderedDict[str, FrozenList[Finding]]:
    local_ports = FrozenOrderedSet(
        name for tree in trees.values() for name in ports(tree)
    )
    return FrozenOrderedDict(
        (
            path,
            FrozenList((
                *import_findings(tree, source(path), cores),
                *builtin_findings(tree),
                *api_findings(tree, local_ports),
            )),
        )
        for path, tree in trees.items()
    )


def request(arguments: Sequence[str], _inputs: Inputs) -> Request:
    return Request(
        FrozenList(("pyproject.toml", EXCEPTIONS, *arguments)),
        documents=FrozenList((
            Document("pyproject.toml", PYPROJECT),
            EXCEPTIONS_FILE,
        )),
    )


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    cores = core_modules(recorded(inputs, PYPROJECT, "pyproject.toml"))
    trees = FrozenOrderedDict(
        (path, ast.parse(required(inputs.texts, path), filename=path))
        for path in arguments
        if within(source(path).module, cores)
    )
    return completed("purity", check(trees, cores), exceptions_in(inputs))
