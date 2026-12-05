import io
import json
import os
import sys
import tempfile
import time
from argparse import REMAINDER, ArgumentParser
from contextlib import redirect_stdout
from dataclasses import dataclass, replace
from importlib.metadata import entry_points
from pathlib import Path
from typing import Literal, cast
lazy from collections.abc import Callable, Sequence

from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.schema import InvalidInputError, valid
from checks.base.values import required
from checks.gates import typescript
from checks.plan import verification
from checks.plan.arguments import (
    Flags,
    arguments_of,
    refused,
    rejection,
    selection_of,
)
from checks.plan.budget import CEILING_VARIABLE, ceiling_of
from checks.plan.tools import due
from checks.plan.verification import VerificationPlan, projected
from checks.rules.repository.actions import PUSH_AS, authorized, not_pushed
from checks.rules.rust.target_cache import TARGET
from checks.rules.typescript.tsgolint import (
    HeadlessPayload,
    MergedConfig,
    Overlay,
    ResolvedConfig,
    compiler_scope,
    overlay,
)
from checks.runtime import notes, process
from checks.runtime.caches import delete_stale
from checks.runtime.decoder import decode_json
from checks.runtime.git import git, repository
from checks.runtime.keying import Package, Run
from checks.runtime.mtimes import keyed, record, restore
from checks.runtime.pins import (
    RUNTIME,
    python_folder,
    read_pins,
    standards,
    unpinned,
)
from checks.runtime.revision import commit
from checks.runtime.runner import Host
from checks.runtime.runner import run as run_gate
from checks.runtime.stream import answer
lazy from checks.plan.arguments import Arguments
lazy from checks.plan.results import Tier
lazy from checks.plan.tools import Tool
lazy from checks.runtime.pins import Pins

LANGUAGES = "standards.languages"


def languages() -> FrozenList[str]:
    return FrozenList(sorted(entry_points(group=LANGUAGES).names))


def declared(found: object, source: str) -> Package:
    if isinstance(found, Package):
        return found
    message = (
        f"{source} is no language package; fix: register a Package under"
        f" {LANGUAGES}"
    )
    raise InvalidInputError(message)


def package_of(language: str) -> Package:
    (point,) = entry_points(group=LANGUAGES, name=language)
    load = cast("Callable[[], object]", point.load)
    return declared(load(), point.value)


def read(paths: FrozenList[str]) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict(
        (path, Path(path).read_bytes().decode().replace("\r\n", "\n"))
        for path in paths
        if Path(path).is_file()
    )


def overlaid(config: str, original: str) -> Overlay:
    scope = compiler_scope(
        os.environ.get("STANDARDS_COMPILER_FILES"),
        os.environ.get("STANDARDS_COMPILER_RESOLVED"),
    )
    found = read(FrozenList((config, original, scope.included, scope.resolved)))
    return Overlay(
        merged_path=config,
        merged=decode_json(required(found, config), MergedConfig),
        original=required(found, original),
        included=required(found, scope.included),
        resolved=decode_json(required(found, scope.resolved), ResolvedConfig),
        cwd=str(Path.cwd()),
    )


def tsgolint(config: str, original: str, command: Sequence[str]) -> int:
    try:
        outcome = overlay(
            overlaid(config, original),
            decode_json(sys.stdin.read(), HeadlessPayload),
        )
    except InvalidInputError as error:
        _ = sys.stderr.write(f"{typescript.TSGOLINT}: {error}\n")
        return 1
    for payload in outcome.lines:
        if status := process.pipe(payload.encode(), *command):
            return status
    return outcome.status


def gate_usage() -> str:
    return (
        f"checks gate {{{','.join(languages())}}} [commit|step|release]"
        " [--no-cache|--verify|--verify-plan|--affected|--plan]"
        " [--checks=NAME,...]"
        " [--suite=NAME|--suites=NAME,...] [--duplication-base=REV] [project]"
    )


def gate_parser() -> ArgumentParser:
    parser = ArgumentParser(
        prog="checks gate", usage=gate_usage(), allow_abbrev=False
    )
    _ = parser.add_argument("language", choices=languages())
    _ = parser.add_argument("words", nargs="*")
    for flag in (
        "--no-cache",
        "--verify",
        "--verify-plan",
        "--affected",
        "--plan",
    ):
        _ = parser.add_argument(flag, action="store_true")
    _ = parser.add_argument("--checks", metavar="NAME,...")
    _ = parser.add_argument("--suite", metavar="NAME")
    _ = parser.add_argument("--suites", metavar="NAME,...")
    _ = parser.add_argument("--duplication-base", metavar="REV")
    return parser


def based(parser: ArgumentParser, arguments: Arguments) -> Arguments:
    base = arguments.duplication_base
    if base is None:
        return arguments
    resolved = commit(arguments.project, base)
    if resolved is None:
        parser.error(
            f"--duplication-base cannot resolve {base} to a git commit"
        )
    return replace(arguments, duplication_base=resolved)


def gate_arguments(argv: Sequence[str]) -> Arguments:
    parser = gate_parser()
    parsed = vars(parser.parse_intermixed_args(argv))
    flags = valid(decode_json(json.dumps(parsed), Flags))
    if message := rejection(flags):
        parser.error(message)
    arguments = arguments_of(flags)
    folder = Path(arguments.project).is_dir()
    if message := refused(arguments, os.environ, folder=folder):
        parser.error(message)
    return based(parser, arguments)


def gate_tools(found: Package, tier: Tier, home: Path) -> FrozenList[Tool]:
    declared = found.plan.tools(home.as_posix())
    return due(FrozenList((*RUNTIME, *declared)), tier)


def told(text: str) -> None:
    _ = sys.stdout.write(text)
    _ = sys.stdout.flush()


def host(pins: Pins) -> Host:
    return Host(
        environment=FrozenOrderedDict(os.environ),
        interpreter=python_folder(pins.python),
        clock=time.monotonic,
        present=process.present,
        execute=process.logged,
        write=told,
        tell=sys.stderr.write,
        ceiling=ceiling_of(os.environ.get(CEILING_VARIABLE)).seconds,
    )


def untried(arguments: Arguments, message: str) -> int:
    _ = sys.stderr.write(f"{message}\n")
    if arguments.mode == "verify-plan":
        answer(told, projected((), (message,)))
    return 2


def gate(argv: Sequence[str]) -> int:
    arguments = gate_arguments(argv)
    home = standards()
    try:
        pins = read_pins(home)
        found = package_of(arguments.language)
    except InvalidInputError as error:
        _ = sys.stderr.write(f"checks gate: {error}\n")
        return 2
    os.environ.update(UV_PYTHON=pins.python)
    os.chdir(arguments.project)
    message = unpinned(
        gate_tools(found, arguments.tier, home), pins, home
    ) or found.runtime.unready(home.as_posix(), pins.versions)
    if message:
        return untried(arguments, message)
    started = Run(
        package=found,
        selection=selection_of(arguments, os.environ),
        project=str(Path.cwd()),
        home=str(home),
        pins=pins.versions,
        logs=tempfile.mkdtemp(),
        duplication_base=arguments.duplication_base,
    )
    return run_gate(started, host(pins))


def launched(flags: Sequence[str]) -> int:
    binary = os.environ.get(typescript.TSGOLINT_BINARY)
    config = os.environ.get(typescript.MERGED_COMPILER)
    if not binary or not config:
        needed = (
            f"{typescript.TSGOLINT_BINARY} and {typescript.MERGED_COMPILER}"
        )
        _ = sys.stderr.write(
            f"{typescript.TSGOLINT}: run it through the TypeScript gate's lint, which sets {needed}\n"
        )
        return 2
    return tsgolint(config, typescript.COMPILER, (binary, *flags))


def parser() -> ArgumentParser:
    parser = ArgumentParser(
        prog="checks",
        description="The standards' gates and the checks they run.",
        allow_abbrev=False,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    gate_command = commands.add_parser(
        "gate",
        help="run a language's gate on a project",
        usage=gate_usage(),
        add_help=False,
    )
    _ = gate_command.add_argument("given", nargs=REMAINDER)
    plan = commands.add_parser(
        "verify-plan",
        help="github STATUS: write the plan on stdin as GitHub step outputs",
    )
    formats = plan.add_subparsers(dest="format", required=True)
    github = formats.add_parser(
        "github", help="write the plan as GitHub step outputs"
    )
    _ = github.add_argument(
        "status", help="the exit status of the gate that printed the plan"
    )
    mtimes = commands.add_parser(
        "mtimes",
        help="restore|record [TARGET]: date a cached Rust target's sources",
    )
    _ = mtimes.add_argument("mode", choices=("restore", "record"))
    _ = mtimes.add_argument("target", nargs="?", default=TARGET)
    key = commands.add_parser(
        "target-key",
        help="PREFIX: print a cached Rust target's key and its key family",
    )
    _ = key.add_argument("prefix")
    _ = commands.add_parser(
        "push-passes",
        help=f"push the recorded passes to origin, as {PUSH_AS} if set",
    )
    tier = commands.add_parser(
        "verify-tier",
        help="write the units of a tier without a pass to $GITHUB_OUTPUT",
    )
    _ = tier.add_argument("language", choices=languages())
    _ = tier.add_argument("tier", choices=("commit", "step", "release"))
    _ = tier.add_argument("project", nargs="?", default=".")
    _ = tier.add_argument("--commit", required=True)
    _ = tier.add_argument(
        "--require-passes", choices=("true", "false"), default="false"
    )
    stale = commands.add_parser(
        "stale-caches",
        help="FAMILY: delete this ref's GitHub caches of a key family",
    )
    _ = stale.add_argument("family")
    return parser


def verify_plan(status: str) -> int:
    try:
        outcome = verification.github(
            status, decode_json(sys.stdin.read(), VerificationPlan)
        )
    except InvalidInputError as error:
        _ = sys.stdout.write(f"verify-plan: {error}\n")
        return 1
    _ = sys.stdout.buffer.write(
        "".join(f"{line}\n" for line in outcome.lines).encode()
    )
    return outcome.status


def dated(mode: str, target: str) -> int:
    done = restore(".", target) if mode == "restore" else record(".", target)
    _ = sys.stdout.write("".join(f"{line}\n" for line in done.lines))
    return done.status


def target_key(prefix: str) -> int:
    done = keyed(".", prefix)
    output = sys.stderr if done.status else sys.stdout
    _ = output.write("".join(f"{line}\n" for line in done.lines))
    return done.status


def push_passes() -> int:
    if token := os.environ.get(PUSH_AS):
        os.environ.update(authorized(os.environ, token))
    failed = notes.push_recorded(repository("."))
    if failed is None:
        return 0
    _ = sys.stderr.write(not_pushed(failed.operation, failed.diagnostic))
    return 1


def stale_caches(family: str) -> int:
    done = delete_stale(
        required(os.environ, "GITHUB_REPOSITORY"),
        family,
        required(os.environ, "GITHUB_REF"),
    )
    output = sys.stderr if done.status else sys.stdout
    _ = output.write("".join(f"{line}\n" for line in done.lines))
    return done.status


type Command = Literal[
    "gate",
    "verify-plan",
    "verify-tier",
    "mtimes",
    "target-key",
    "push-passes",
    "stale-caches",
]


@dataclass(frozen=True, slots=True)
class Commanded:
    command: Command
    given: Sequence[str] = ()
    status: str = ""
    mode: str = ""
    target: str = ""
    prefix: str = ""
    family: str = ""
    language: str = ""
    tier: str = ""
    project: str = ""
    commit: str = ""
    require_passes: str = ""


def checkout() -> tuple[str, str]:
    head = git(".", "rev-parse", "HEAD").stdout.strip()
    status = git(".", "status", "--porcelain", "--untracked-files=all")
    return head, status.stdout


def planned(asked: Commanded) -> tuple[int, str]:
    printed = io.StringIO()
    with redirect_stdout(printed):
        status = gate((
            asked.language,
            asked.tier,
            "--verify-plan",
            asked.project,
        ))
    return status, printed.getvalue()


def verified(asked: Commanded, output: Path) -> int:
    status, plan = planned(asked)
    try:
        outcome = verification.github(
            str(status), decode_json(plan, VerificationPlan)
        )
    except InvalidInputError as error:
        _ = sys.stderr.write(verification.invalid(error))
        return 2
    done = verification.ended(status, required=asked.require_passes == "true")
    if done is None:
        with output.open("a", encoding="utf-8") as written:
            _ = written.write(verification.outputs(outcome))
    return done or 0


def verify_tier(asked: Commanded) -> int:
    output = Path(required(os.environ, "GITHUB_OUTPUT")).resolve()
    if message := verification.unclean(asked.commit, *checkout()):
        _ = sys.stderr.write(message)
        return 2
    return verified(asked, output)


def dispatched(commanded: Commanded) -> int:
    match commanded.command:
        case "mtimes":
            return dated(commanded.mode, commanded.target)
        case "target-key":
            return target_key(commanded.prefix)
        case "push-passes":
            return push_passes()
        case "verify-tier":
            return verify_tier(commanded)
        case "stale-caches":
            return stale_caches(commanded.family)
        case _:
            return verify_plan(commanded.status)


def commanded_by(given: Sequence[str]) -> int:
    found = parser()
    parsed, unknown = found.parse_known_args(given)
    commanded = valid(decode_json(json.dumps(vars(parsed)), Commanded))
    if commanded.command == "gate":
        return gate((*unknown, *commanded.given))
    if unknown:
        found.error(f"unrecognized arguments: {' '.join(unknown)}")
    return dispatched(commanded)


def main() -> int:
    program, *given = sys.argv
    if Path(program).stem == typescript.TSGOLINT:
        return launched(given)
    return commanded_by(given)
