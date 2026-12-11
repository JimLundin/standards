import ast
from ast import (
    AST,
    Attribute,
    Call,
    Constant,
    Import,
    ImportFrom,
    Load,
    Module,
    Name,
    Store,
    parse,
    walk,
)
from typing import Final
lazy from collections.abc import Container, Iterator, Mapping, Sequence

from checks.base.schema import Wanted
from checks.rules.repository.drift import (
    Configuration,
    Snapshot,
    ceilings,
    drift,
    extra,
    hidden_settings,
    intensity,
    missing,
    present,
    recorded,
    refusal,
)
from std.collections import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from std.result import Err, Ok, Result
from std.schema import Malformed
lazy from checks.base.exceptions import Issue
lazy from std.schema import TomlValue

from standards_python.rules.catalog import PYTHON_RULES
from standards_python.rules.pyproject import (
    PYPROJECT,
    Basedpyright,
    Pylint,
    Ruff,
    RuffLint,
    TidyImports,
    import_contracts,
    import_linter,
    load_pyproject,
    mutmut_cli_args,
    mutmut_of,
    pytest_addopts,
    tools_of,
)
lazy from standards_python.rules.pyproject import ImportLinter, PythonTools

WEAK: Final = FrozenOrderedSet((
    "off",
    "none",
    "info",
    "information",
    "hint",
    "warn",
    "warning",
    "allow",
))


def limits(lint: RuffLint) -> FrozenOrderedDict[str, int]:
    return FrozenOrderedDict(
        (name, value)
        for name, value in lint.get("pylint", Pylint()).items()
        if isinstance(value, int)
    )


def ruff_drift(standard: Ruff, *, project: Ruff) -> Iterator[Issue]:
    path, key = "pyproject.toml", "tool.ruff.lint"
    standard_lint = standard.get("lint", RuffLint())
    project_lint = project.get("lint", RuffLint())
    yield from missing(
        path,
        key=f"{key}.select",
        standard=standard_lint.get("select", ()),
        project=project_lint.get("select", ()),
    )
    yield from extra(
        path,
        key=f"{key}.ignore",
        project=project_lint.get("ignore", ()),
        standard=standard_lint.get("ignore", ()),
    )
    standard_files = standard_lint.get(
        "per-file-ignores", FrozenOrderedDict[str, Sequence[str]]()
    )
    for glob, rules in project_lint.get(
        "per-file-ignores", FrozenOrderedDict[str, Sequence[str]]()
    ).items():
        yield from extra(
            path,
            key=f"{key}.per-file-ignores.{glob}",
            project=rules,
            standard=standard_files.get(glob, ()),
        )
    banned = "flake8-tidy-imports"
    standard_tidy = standard_lint.get(banned, TidyImports())
    project_tidy = project_lint.get(banned, TidyImports())
    yield from missing(
        path,
        key=f"{key}.{banned}.banned-api",
        standard=FrozenList(standard_tidy.get("banned-api", ())),
        project=FrozenList(project_tidy.get("banned-api", ())),
    )
    yield from ceilings(
        path,
        prefix=f"{key}.pylint",
        standard=limits(standard_lint),
        project=limits(project_lint),
    )
    hidden = FrozenList(("extend-ignore", "extend-per-file-ignores", "exclude"))
    yield from present(path, data=project_lint, keys=hidden, prefix=key)
    yield from present(
        path,
        data=project,
        keys=FrozenList(("exclude", "extend-exclude")),
        prefix="tool.ruff",
    )
    if standard.get("preview") is True and project.get("preview") is not True:
        yield drift(
            path,
            key="tool.ruff.preview",
            problem="tool.ruff.preview is off",
            fix="set it to true",
        )


def basedpyright_drift(
    standard: Basedpyright, *, project: Basedpyright
) -> Iterator[Issue]:
    path, key = "pyproject.toml", "tool.basedpyright"
    mode = "typeCheckingMode"
    if project.get(mode) != standard.get(mode):
        wanted = standard.get(mode)
        yield drift(
            path,
            key=f"{key}.{mode}",
            problem=f"{key}.{mode} is not `{wanted}`",
            fix=f"set it to `{wanted}`",
        )
    yield from (
        drift(
            path,
            key=f"{key}.{name}",
            problem=f"{key}.{name} weakens a check",
            fix=f"remove {key}.{name}",
        )
        for name, value in project.items()
        if name not in standard
        and (value is False or (isinstance(value, str) and value in WEAK))
    )
    yield from present(
        path, data=project, keys=FrozenList(("exclude", "ignore")), prefix=key
    )


def max_examples(argument: ast.keyword) -> int | None:
    match argument:
        case ast.keyword(
            arg="max_examples", value=Constant(value=int(examples))
        ):
            return examples
        case _:
            return None


def profiles(node: AST) -> FrozenList[tuple[str, int]]:
    match node:
        case Call(
            func=Attribute(attr="register_profile"),
            args=[Constant(value=str(name)), *_],
            keywords=keywords,
        ):
            return FrozenList(
                (name, examples)
                for keyword in keywords
                if (examples := max_examples(keyword)) is not None
            )
        case _:
            return FrozenList()


def hypothesis_profiles(text: str | None) -> FrozenOrderedDict[str, int]:
    if text is None:
        return FrozenOrderedDict()
    return FrozenOrderedDict(
        profile for node in walk(parse(text)) for profile in profiles(node)
    )


def layered(data: ImportLinter) -> bool:
    return any(
        contract.get("type") == "layers" and contract.get("exhaustive", False)
        for contract in import_contracts(data)
    )


def parsed(text: str) -> Module:
    try:
        return parse(text)
    except SyntaxError:
        return Module()


def binds_all(text: str) -> bool:
    return any(
        isinstance(node, Name)
        and node.id == "__all__"
        and isinstance(node.ctx, Store)
        for node in walk(parsed(text))
    )


def hides(alias: ast.alias, *, read: Container[str], package: bool) -> bool:
    return alias.asname == alias.name or (
        package and alias.asname is not None and alias.asname not in read
    )


def hiding_aliases(file: str, *, text: str) -> Iterator[ast.alias]:
    module = parsed(text)
    read = FrozenOrderedSet(
        node.id
        for node in walk(module)
        if isinstance(node, Name) and isinstance(node.ctx, Load)
    )
    _, _, filename = file.rpartition("/")
    package = filename == "__init__.py"
    return (
        alias
        for node in walk(module)
        if isinstance(node, (Import, ImportFrom))
        for alias in node.names
        if hides(alias, read=read, package=package)
    )


CONFIG: Final = "config"
PYTHON_STANDARD: Final = f"{CONFIG}/pyproject.toml"
CONFTEST_STANDARD: Final = f"{CONFIG}/conftest.py"
RULES_CONFIG: Final = f"{CONFIG}/rules/sgconfig.yml"
RULE_FOLDERS: Final = FrozenList((
    f"{CONFIG}/rules/rules",
    f"{CONFIG}/rules-core/rules",
))
RULES_CORE_CONFIG: Final = f"{CONFIG}/rules-core/sgconfig.yml"


def unused_drift(
    snapshot: Snapshot, *, vulture: Mapping[str, TomlValue] | None
) -> Iterator[Issue]:
    path = "pyproject.toml"
    if vulture is not None:
        yield refusal(
            path,
            problem="tool.vulture would take code out of unused, and vulture never reads it",
            fix="remove tool.vulture, or name the items it kept in an `unused` exception",
        )
    yield from (
        refusal(
            file,
            problem="__all__ would keep its names out of unused",
            fix="remove __all__, or name a library's public items in an `unused` exception",
        )
        for file, text in snapshot.project.items()
        if file.endswith((".py", ".pyw")) and binds_all(text)
    )
    yield from (
        refusal(
            file,
            problem=f"`{alias.name} as {alias.asname}` would keep {alias.name} out of unused",
            fix="import it without `as`, or name a library's public items in an `unused` exception",
        )
        for file, text in snapshot.project.items()
        if file.endswith((".py", ".pyw"))
        for alias in hiding_aliases(file, text=text)
    )


def python_drift(snapshot: Snapshot) -> Result[FrozenList[Issue], Malformed]:
    path = "pyproject.toml"
    standard_path = PYTHON_STANDARD
    standard = load_pyproject(
        recorded(
            snapshot,
            schema=PYPROJECT,
            source=snapshot.standards.get(standard_path),
        ),
        path=standard_path,
    )
    if isinstance(standard, Err):
        return standard
    project = load_pyproject(
        recorded(snapshot, schema=PYPROJECT, source=snapshot.project.get(path))
    )
    if isinstance(project, Err):
        return project
    return Ok(
        value=FrozenList(
            pyproject_drift(
                snapshot,
                standard=tools_of(standard.value),
                project=tools_of(project.value),
            )
        )
    )


def pyproject_drift(
    snapshot: Snapshot, *, standard: PythonTools, project: PythonTools
) -> Iterator[Issue]:
    path = "pyproject.toml"
    if ruff := project.get("ruff"):
        yield from ruff_drift(standard.get("ruff", Ruff()), project=ruff)
    if basedpyright := project.get("basedpyright"):
        yield from basedpyright_drift(
            standard.get("basedpyright", Basedpyright()), project=basedpyright
        )
    yield from unused_drift(snapshot, vulture=project.get("vulture"))
    yield from missing(
        path,
        key="tool.pytest.addopts",
        standard=pytest_addopts(standard),
        project=pytest_addopts(project),
    )
    mutmut = mutmut_of(project)
    yield from hidden_settings(
        path,
        prefix="tool.mutmut",
        settings=(
            ("do_not_mutate", mutmut.get("do_not_mutate", ())),
            ("only_mutate", mutmut.get("only_mutate", ())),
            (
                "do_not_mutate_patterns",
                mutmut.get("do_not_mutate_patterns", ()),
            ),
        ),
    )
    yield from missing(
        path,
        key="tool.mutmut.pytest_add_cli_args",
        standard=mutmut_cli_args(mutmut_of(standard)),
        project=mutmut_cli_args(mutmut),
    )
    if layered(import_linter(standard)) and not layered(import_linter(project)):
        yield drift(
            path,
            key="tool.importlinter.layers",
            problem="tool.importlinter lacks an exhaustive layers contract",
            fix="add a `layers` contract with `exhaustive = true`",
        )
    conftests = FrozenList(
        file for file in snapshot.files if file.endswith("conftest.py")
    )
    profiles = FrozenOrderedDict(
        (name, value)
        for file in conftests
        for name, value in hypothesis_profiles(
            snapshot.project.get(file)
        ).items()
    )
    yield from intensity(
        next(iter(conftests), "tests/conftest.py"),
        key="hypothesis",
        setting="max_examples",
        standard=hypothesis_profiles(snapshot.standards.get(CONFTEST_STANDARD)),
        project=profiles,
    )


def python_wanted(snapshot: Snapshot) -> FrozenList[Wanted]:
    return FrozenList(
        Wanted(schema=PYPROJECT, text=source)
        for source in (
            snapshot.standards.get(PYTHON_STANDARD),
            snapshot.project.get("pyproject.toml"),
        )
        if source is not None
    )


PYTHON: Final = Configuration(
    extensions=FrozenList((".py", ".pyw")),
    project=FrozenList(("pyproject.toml",)),
    standards=FrozenList((PYTHON_STANDARD, CONFTEST_STANDARD)),
    rules=PYTHON_RULES,
    rule_folders=RULE_FOLDERS,
)
