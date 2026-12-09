import ast
from dataclasses import dataclass, replace
from itertools import starmap
from typing import TYPE_CHECKING, Final, final

from checks.base.exceptions import STR001, STR002
from checks.base.imports import Source, resolve, source
from checks.base.values import required
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from standards_python.rules.data_index import imported_module
from standards_python.rules.python_source import (
    Finding,
    Rule,
    completed,
    dotted,
    parameters,
)

if TYPE_CHECKING:
    from collections.abc import Container, Iterator, Mapping, Sequence

    from checks.base.exceptions import Exceptions
    from checks.base.values import Outcome

type Function = ast.FunctionDef | ast.AsyncFunctionDef

RECEIVERS: Final = FrozenOrderedSet(("self", "cls"))


TRIVIAL_WRAPPER: Final = Rule(STR001, "adds no behaviour; inline it")
COGNITIVE_COMPLEXITY: Final = Rule(STR002, "flatten it")
COGNITIVE_LIMIT: Final = 10


@final
@dataclass(frozen=True, slots=True)
class Definition:
    name: str
    node: Function | ast.ClassDef
    owner: ast.ClassDef | None


@final
@dataclass(frozen=True, slots=True)
class Module:
    path: str
    name: str
    imports: FrozenOrderedDict[str, str]
    definitions: FrozenList[Definition]


def modules_imported(statement: ast.Import) -> Iterator[tuple[str, str]]:
    yield from (imported_module(alias) for alias in statement.names)


def names_imported(
    statement: ast.ImportFrom, origin: Source
) -> Iterator[tuple[str, str]]:
    resolved = resolve(statement, origin)
    for alias in statement.names:
        name = f"{resolved}.{alias.name}" if resolved else alias.name
        yield alias.asname or alias.name, name


def imported(statement: ast.stmt, origin: Source) -> Iterator[tuple[str, str]]:
    match statement:
        case ast.Import():
            yield from modules_imported(statement)
        case ast.ImportFrom():
            yield from names_imported(statement, origin)
        case _:
            pass


def bindings(
    body: Sequence[ast.stmt], origin: Source
) -> Iterator[tuple[str, str | None]]:
    for statement in body:
        if isinstance(
            statement, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        ):
            yield statement.name, None
        else:
            yield from imported(statement, origin)


def imports_bound(
    body: Sequence[ast.stmt], origin: Source
) -> FrozenOrderedDict[str, str]:
    last = FrozenOrderedDict(bindings(body, origin))
    return FrozenOrderedDict(
        (name, bound) for name, bound in last.items() if bound is not None
    )


def definitions(
    body: Sequence[ast.stmt], prefix: str, owner: ast.ClassDef | None
) -> Iterator[Definition]:
    for statement in body:
        match statement:
            case ast.ClassDef():
                name = f"{prefix}.{statement.name}"
                yield Definition(name, statement, None)
                yield from definitions(statement.body, name, statement)
            case ast.FunctionDef() | ast.AsyncFunctionDef():
                name = f"{prefix}.{statement.name}"
                yield Definition(name, statement, owner)
                yield from definitions(statement.body, name, None)
            case _:
                pass


def parsed(path: str, text: str) -> Module:
    tree = ast.parse(text, filename=path)
    origin = source(path)
    imports = imports_bound(tree.body, origin)
    name = origin.module
    return Module(
        path, name, imports, FrozenList(definitions(tree.body, name, None))
    )


def candidates(name: str, module: Module) -> Iterator[str]:
    root, _, rest = name.partition(".")
    if root in module.imports:
        origin = required(module.imports, root)
        yield f"{origin}.{rest}" if rest else origin
    else:
        yield name
        if not rest:
            yield f"{module.name}.{name}"


def returned(function: Function) -> ast.expr | None:
    statements = FrozenList(
        statement
        for statement in function.body
        if not (
            isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Constant)
            and isinstance(statement.value.value, str)
        )
    )
    only = next(iter(statements)) if len(statements) == 1 else None
    return only.value if isinstance(only, ast.Return) else None


def forwarded(definition: Definition, function: Function) -> FrozenList[str]:
    return FrozenList(
        parameter.arg
        for parameter in parameters(function.args)
        if not (definition.owner and parameter.arg in RECEIVERS)
    )


def calls_through(
    value: ast.Call,
    definition: Definition,
    module: Module,
    symbols: Container[str],
) -> bool:
    name = dotted(value.func)
    target = (
        next((c for c in candidates(name, module) if c in symbols), None)
        if name is not None
        else None
    )
    return target is not None and target != definition.name


def kept(definition: Definition, function: Function) -> bool:
    name = function.name
    owner = definition.owner
    return (
        bool(function.decorator_list)
        or (name.startswith("__") and name.endswith("__"))
        or bool(owner and (owner.bases or owner.keywords))
    )


def passes_exactly(call: ast.Call, names: Sequence[str]) -> bool:
    arguments = FrozenList(
        argument.id for argument in call.args if isinstance(argument, ast.Name)
    )
    return (
        bool(names)
        and not call.keywords
        and len(arguments) == len(call.args)
        and sorted(arguments) == sorted(names)
    )


def trivial_wrapper(
    definition: Definition,
    function: Function,
    module: Module,
    symbols: Container[str],
) -> Finding | None:
    value = returned(function)
    names = forwarded(definition, function)
    wraps = (isinstance(value, ast.Name) and value.id in names) or (
        isinstance(value, ast.Call)
        and passes_exactly(value, names)
        and calls_through(value, definition, module, symbols)
    )
    if kept(definition, function) or not wraps:
        return None
    rule = TRIVIAL_WRAPPER
    message = f"`{function.name}` {rule.advice}"
    return Finding(function.lineno, function.col_offset, rule.code, message)


def scored(nodes: Sequence[ast.AST], nesting: int) -> int:
    return sum(cognitive(node, nesting) for node in nodes)


def clause(body: Sequence[ast.stmt], nesting: int) -> int:
    return 1 + nesting + scored(body, nesting + 1) if body else 0


def alternatives(branch: ast.If, nesting: int) -> int:
    match branch.orelse:
        case (ast.If(col_offset=column) as chained,) if (
            column == branch.col_offset
        ):
            heads = (chained.test, *chained.body)
            return (
                1
                + nesting
                + scored(heads, nesting + 1)
                + alternatives(chained, nesting)
            )
        case body:
            return clause(body, nesting)


def flow_break(node: ast.AST, nesting: int) -> int | None:
    match node:
        case ast.If(test=test, body=body):
            heads = (test, *body)
            tail = alternatives(node, nesting + 1)
        case (
            ast.For(target=target, iter=iterable, body=body, orelse=orelse)
            | ast.AsyncFor(
                target=target, iter=iterable, body=body, orelse=orelse
            )
        ):
            heads = (target, iterable, *body)
            tail = clause(orelse, nesting + 1)
        case ast.While(test=test, body=body, orelse=orelse):
            heads = (test, *body)
            tail = clause(orelse, nesting + 1)
        case ast.ExceptHandler() | ast.IfExp():
            heads = FrozenList(ast.iter_child_nodes(node))
            tail = 0
        case _:
            return None
    return 1 + nesting + scored(heads, nesting + 1) + tail


def cognitive(node: ast.AST, nesting: int) -> int:
    match node:
        case ast.BoolOp(values=values):
            return len(values) - 1 + scored(values, nesting)
        case ast.Break() | ast.Continue():
            return 1
        case (
            ast.Try(body=body, handlers=handlers, orelse=orelse, finalbody=end)
            | ast.TryStar(
                body=body, handlers=handlers, orelse=orelse, finalbody=end
            )
        ):
            return scored((*body, *handlers, *end), nesting) + clause(
                orelse, nesting
            )
        case _:
            score = flow_break(node, nesting)
            return (
                score
                if score is not None
                else scored(FrozenList(ast.iter_child_nodes(node)), nesting)
            )


def cognitive_complexity(function: Function) -> Finding | None:
    returns = filter(None, (function.returns,))
    parts = (function.args, *function.body, *returns, *function.type_params)
    score = scored(parts, 0)
    if score <= COGNITIVE_LIMIT:
        return None
    rule = COGNITIVE_COMPLEXITY
    message = (
        f"`{function.name}` has cognitive complexity {score},"
        f" above {COGNITIVE_LIMIT}; {rule.advice}"
    )
    return Finding(function.lineno, function.col_offset, rule.code, message)


def function_findings(
    definition: Definition, module: Module, symbols: Container[str]
) -> Iterator[Finding]:
    function = definition.node
    if isinstance(function, ast.ClassDef):
        return
    qualifier = definition.name.removeprefix(f"{module.name}.")
    found = filter(
        None,
        (
            trivial_wrapper(definition, function, module, symbols),
            cognitive_complexity(function),
        ),
    )
    yield from (replace(finding, scope=qualifier) for finding in found)


def findings(module: Module, symbols: Container[str]) -> FrozenList[Finding]:
    return FrozenList(
        finding
        for definition in module.definitions
        for finding in function_findings(definition, module, symbols)
    )


def run(sources: Mapping[str, str], exceptions: Exceptions) -> Outcome:
    modules = FrozenList(starmap(parsed, sources.items()))
    symbols = FrozenOrderedSet(
        definition.name
        for module in modules
        for definition in module.definitions
    )
    found = FrozenOrderedDict(
        (module.path, findings(module, symbols)) for module in modules
    )
    return completed("structure", found, exceptions)
