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
from typing import cast
lazy from collections.abc import Callable, Sequence

from ordered.types import FrozenList, FrozenOrderedDict

from checks.base.schema import InvalidInputError, Malformed, valid
from checks.base.values import Outcome, required
from checks.plan import verification
from checks.plan.arguments import (
    Flags,
    arguments_of,
    refused,
    rejection,
    selection_of,
)
from checks.plan.budget import CEILING_VARIABLE, ceiling_of
from checks.plan.parts import (
    PartDocument,
    gate_command,
    gate_outcome,
    matrix_entry,
)
from checks.plan.parts import load as load_parts
from checks.plan.results import RunResult, UnitResult
from checks.plan.suites import SUITES
from checks.plan.summary import Entry, summary
from checks.plan.tools import due
from checks.plan.verification import VerificationPlan, projected
from checks.rules.repository.actions import PUSH_AS, authorized, not_pushed
from checks.runtime import notes, process
from checks.runtime.decoder import decode_json, decode_toml, optional
from checks.runtime.git import changes, repository, resolved
from checks.runtime.package import Package, Run, Subcommand
from checks.runtime.pins import (
    RUNTIME,
    interpreter,
    read_pins,
    selected,
    standards,
    unpinned,
)
from checks.runtime.queue import merge_main, settle
from checks.runtime.runner import Host
from checks.runtime.runner import run as run_gate
from checks.runtime.stale_caches import delete_stale
from checks.runtime.stream import answer
lazy from checks.plan.arguments import Arguments
lazy from checks.plan.parts import Part, Parts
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


def subcommands() -> FrozenOrderedDict[str, Subcommand]:
    return FrozenOrderedDict(
        (command.name, command)
        for language in languages()
        for command in package_of(language).commands
    )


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
    found = resolved(arguments.project, base)
    if found is None:
        parser.error(
            f"--duplication-base cannot resolve {base} to a git commit"
        )
    return replace(arguments, duplication_base=found)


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
    declared = found.tools(home.as_posix())
    return due(FrozenList((*RUNTIME, *declared)), tier)


def told(text: str) -> None:
    _ = sys.stdout.write(text)
    _ = sys.stdout.flush()


def host(pins: Pins) -> Host:
    return Host(
        environment=FrozenOrderedDict(os.environ),
        interpreter=interpreter(pins),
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
    os.environ.update(selected(pins))
    os.chdir(arguments.project)
    message = unpinned(
        gate_tools(found, arguments.tier, home), pins, home
    ) or found.unready(home.as_posix(), pins.versions)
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
    pushing = commands.add_parser(
        "push-passes",
        help=f"push the recorded passes to origin, as {PUSH_AS} if set",
    )
    _ = pushing.add_argument(
        "bundles",
        nargs="?",
        default="",
        help="folder of pass bundles that gates wrote, merged in first",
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
    listed = commands.add_parser(
        "parts",
        help=f"[github]: print the parts that {SUITES} declares, as JSON",
    )
    _ = listed.add_argument(
        "output",
        nargs="?",
        choices=("json", "github"),
        default="json",
        help="github appends parts=JSON to $GITHUB_OUTPUT",
    )
    every = commands.add_parser(
        "gate-all",
        help=f"TIER: run the gate of each part that {SUITES} declares",
    )
    _ = every.add_argument("tier", choices=("commit", "step", "release"))
    summarised = commands.add_parser(
        "summary",
        help="[FILE]: summarise a gate run's JSON Lines, from stdin by default",
    )
    _ = summarised.add_argument("source", nargs="?", default="-")
    stale = commands.add_parser(
        "stale-caches",
        help="FAMILY: delete this ref's GitHub caches of a key family",
    )
    _ = stale.add_argument("family")
    _ = commands.add_parser(
        "queue-merge",
        help="BRANCH: merge main into the queued branch, push it, print commit=",
    ).add_argument("branch")
    settling = commands.add_parser(
        "queue-settle",
        help="BRANCH CONCLUSION URL: land, gate again or drop a gated branch",
    )
    _ = settling.add_argument("branch")
    _ = settling.add_argument("conclusion", choices=("success", "failure"))
    _ = settling.add_argument("url")
    for command in subcommands().values():
        found = commands.add_parser(
            command.name, help=command.summary, add_help=False
        )
        _ = found.add_argument("given", nargs=REMAINDER)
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


def push_passes(bundles: str) -> int:
    if token := os.environ.get(PUSH_AS):
        os.environ.update(authorized(os.environ, token))
    failed = notes.shared(repository("."), bundles)
    if failed is None:
        return 0
    _ = sys.stderr.write(not_pushed(failed.operation, failed.diagnostic))
    return 1


def stale_caches(family: str) -> int:
    return written(
        delete_stale(
            required(os.environ, "GITHUB_REPOSITORY"),
            family,
            required(os.environ, "GITHUB_REF"),
        )
    )


def written(done: Outcome) -> int:
    output = sys.stderr if done.status else sys.stdout
    _ = output.write("".join(f"{line}\n" for line in done.lines))
    return done.status


def queue_settle(asked: Commanded) -> int:
    repository = required(os.environ, "GITHUB_REPOSITORY")
    passed = asked.conclusion == "success"
    return written(settle(repository, asked.branch, asked.url, passed=passed))


def entry(line: str) -> Entry | None:
    decoded = (decode_json(line, schema) for schema in (UnitResult, RunResult))
    return next((e for e in decoded if not isinstance(e, Malformed)), None)


def summarise(source: str) -> int:
    text = (
        sys.stdin.read()
        if source == "-"
        else Path(source).read_text(encoding="utf-8")
    )
    return written(
        summary(FrozenList(entry(line) for line in text.splitlines()))
    )


def read_parts() -> Parts | None:
    path = Path(SUITES)
    text = path.read_text(encoding="utf-8") if path.is_file() else None
    loaded = load_parts(optional(decode_toml, text, PartDocument), languages())
    if loaded.problems:
        _ = sys.stderr.write("".join(f"{line}\n" for line in loaded.problems))
        return None
    return loaded


def parts(output: str) -> int:
    loaded = read_parts()
    if loaded is None:
        return 2
    entries = [matrix_entry(part) for part in loaded.entries]
    listed = json.dumps(entries, separators=(",", ":"))
    if output != "github":
        _ = sys.stdout.write(f"{listed}\n")
        return 0
    target = Path(required(os.environ, "GITHUB_OUTPUT"))
    with target.open("a", encoding="utf-8") as written:
        _ = written.write(f"parts={listed}\n")
    return 0


def gated(part: Part, tier: str) -> int:
    told(f"checks gate-all: {part.language} {part.path}\n")
    command = gate_command(part, tier)
    return process.streamed(
        sys.executable, "-I", "-m", "checks", "gate", *command
    )


def gate_all(tier: str) -> int:
    loaded = read_parts()
    if loaded is None:
        return 2
    statuses = FrozenList(gated(part, tier) for part in loaded.entries)
    outcome = gate_outcome(loaded.entries, statuses)
    _ = sys.stderr.write("".join(f"{line}\n" for line in outcome.lines))
    return outcome.status


@dataclass(frozen=True, slots=True)
class Commanded:
    command: str
    given: Sequence[str] = ()
    status: str = ""
    family: str = ""
    language: str = ""
    tier: str = ""
    project: str = ""
    commit: str = ""
    require_passes: str = ""
    output: str = ""
    source: str = ""
    bundles: str = ""
    branch: str = ""
    conclusion: str = ""
    url: str = ""


def checkout() -> tuple[str, str]:
    return resolved(".", "HEAD") or "", "\n".join(changes("."))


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


def reported(commanded: Commanded) -> int:
    match commanded.command:
        case "parts":
            return parts(commanded.output)
        case "gate-all":
            return gate_all(commanded.tier)
        case "summary":
            return summarise(commanded.source)
        case _:
            return verify_plan(commanded.status)


def dispatched(commanded: Commanded) -> int:
    match commanded.command:
        case "push-passes":
            return push_passes(commanded.bundles)
        case "verify-tier":
            return verify_tier(commanded)
        case "stale-caches":
            return stale_caches(commanded.family)
        case "queue-merge":
            return written(merge_main(commanded.branch))
        case "queue-settle":
            return queue_settle(commanded)
        case _:
            return reported(commanded)


def forwarded(commanded: Commanded, unknown: Sequence[str]) -> int | None:
    arguments = (*unknown, *commanded.given)
    if commanded.command == "gate":
        return gate(arguments)
    named = subcommands()
    if commanded.command not in named:
        return None
    command = required(named, commanded.command)
    return command.run(arguments, sys.stdout.write, sys.stderr.write)


def commanded_by(given: Sequence[str]) -> int:
    found = parser()
    parsed, unknown = found.parse_known_args(given)
    commanded = valid(decode_json(json.dumps(vars(parsed)), Commanded))
    if (status := forwarded(commanded, unknown)) is not None:
        return status
    if unknown:
        found.error(f"unrecognized arguments: {' '.join(unknown)}")
    return dispatched(commanded)


def main() -> int:
    _, *given = sys.argv
    return commanded_by(given)
