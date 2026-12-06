import ast
import re
from typing import TYPE_CHECKING

from checks.base.values import within
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet
lazy from checks.base.schema import Malformed

from standards_python.rules.pyproject import Pyproject, UvSource, load_pyproject
from standards_python.rules.python_source import (
    Finding,
    Source,
    completed,
    name_of,
    parameters,
    resolve,
    source,
    unquoted,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from checks.base.exceptions import Exceptions
    from checks.base.values import Outcome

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
DISTRIBUTION = re.compile(r"[-_.]+")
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


def distribution(name: str) -> str:
    return DISTRIBUTION.sub("-", name).lower()


def dependency_roots(
    pyproject: Pyproject | Malformed | None, members: Mapping[str, str]
) -> FrozenList[str]:
    named = FrozenOrderedDict(
        (distribution(name), path) for name, path in members.items()
    )
    return FrozenList(
        root
        for name, declared in load_pyproject(pyproject).tool.uv.sources.items()
        for entry in (
            (declared,) if isinstance(declared, UvSource) else declared
        )
        for root in source_root(entry, named.get(distribution(name)))
    )


def workspace_sourced(pyproject: Pyproject | Malformed | None) -> bool:
    return any(
        entry.workspace
        for declared in load_pyproject(pyproject).tool.uv.sources.values()
        for entry in (
            (declared,) if isinstance(declared, UvSource) else declared
        )
    )


def source_root(entry: UvSource, member: str | None) -> Iterator[str]:
    if entry.path:
        yield entry.path
    elif entry.workspace and member is not None:
        yield member


def in_shell(path: str, cores: Sequence[str]) -> bool:
    return bool(cores) and not within(source(path).module, cores)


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
    tree: ast.Module, origin: Source, pure: Sequence[str]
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
        if not within(name, pure)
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
        yield from node_names(node)


def node_names(node: ast.AST) -> Iterator[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        for parsed in unquoted(node.value):
            yield from names(parsed)
    elif isinstance(node, ast.Name):
        yield node.id
    elif isinstance(node, ast.Attribute):
        yield node.attr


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
        if within(source(path).module, cores)
    )
    return completed("purity", check(trees, cores, trusted), exceptions)
