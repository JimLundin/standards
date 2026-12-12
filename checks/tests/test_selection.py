from dataclasses import replace
from pathlib import PurePosixPath
from typing import Final, NamedTuple
lazy from collections.abc import Mapping, Sequence

from standards_testkit.fixes import assert_lines_name_the_fix
from standards_testkit.helpers import NO_REPOSITORY, PINS, load_command_checks
from standards_testkit.keyed import NO_COMMAND_CHECKS, TRUE
from std.collections import FrozenList, FrozenOrderedDict, FrozenOrderedSet
from std.result import Ok

import checks.plan.keys
from checks.base.git_index import Entry, Snapshot
from checks.base.values import Failed, Finding, Passed, Reason, Skipped, Verdict
from checks.plan.command_checks import CommandCheck, CommandChecks
from checks.plan.declaration import Check, Command, Context, Probe, Sources
from checks.plan.keys import Facts
from checks.plan.results import Kind, Status
from checks.plan.selection import (
    Passes,
    Plan,
    Project,
    Scoped,
    Selection,
    chosen_checks,
    credited,
    plan,
    recordable,
    run_scopes,
    unchanged,
)
from checks.runtime.stream import CheckLine, check_line
lazy from checks.plan.selection import Stage

MEMBERS: Final = FrozenList(("proto", "client", "app"))
COMMIT: Final = Selection()
VERIFY: Final = Selection(mode="verify")
CONTEXT: Final = Context(
    project="/project",
    standards="/standards",
    pins=PINS,
    snapshot=NO_REPOSITORY,
    logs="/logs",
)
HERE: Final = Context(
    project="/here",
    standards="/standards",
    pins=PINS,
    snapshot=NO_REPOSITORY,
    logs="/logs",
)


def here(context: Context) -> bool:
    return context == HERE


def unasked(context: Context) -> bool:
    raise AssertionError(context)


def unkeyed(context: Context) -> str | None:
    raise AssertionError(context)


def check(name: str) -> Check:
    return Check(name=name, scope="project", run=TRUE)


def batch(check: str, *packages: str) -> Check:
    return Check(
        name=check, scope="packages", run=TRUE, packages=FrozenList(packages)
    )


def command_check(name: str) -> CommandCheck:
    return CommandCheck(name=name, command=FrozenList((f"tools/{name}.sh",)))


def project(
    *command_checks: CommandCheck, problems: Sequence[str] = ()
) -> Project:
    return Project(
        language="rust",
        members=MEMBERS,
        command_checks=CommandChecks(
            entries=FrozenList(command_checks), problems=FrozenList(problems)
        ),
        context=CONTEXT,
    )


def passes(
    keys: Mapping[tuple[str, str], str], recorded: Sequence[str] = ()
) -> Passes:
    return Passes(
        keys=FrozenOrderedDict(keys), recorded=FrozenOrderedSet(recorded)
    )


def planned(
    arguments: Selection,
    checks: Sequence[Check],
    proof: Passes,
    within: Project | None = None,
) -> Plan:
    found = plan(
        arguments, project=within or project(), checks=checks, passes=proof
    )
    assert_lines_name_the_fix(found.errors)
    return found


class Action(NamedTuple):
    name: str
    scope: str
    key: str | None
    action: str


def actions(found: Plan) -> FrozenList[Action]:
    return FrozenList(
        Action(name, scoped.scope, scoped.key, scoped.action)
        for name, scopes in (
            *((check.declared.name, check.scopes) for check in found.checks),
            *(
                (command_check.declared.name, command_check.scopes)
                for command_check in found.command_checks
            ),
        )
        for scoped in scopes
    )


def running(found: Plan) -> FrozenList[tuple[str, FrozenList[str]]]:
    return FrozenList(
        (name, selected)
        for name, selected in (
            *((check.declared.name, check.selected) for check in found.checks),
            *(
                (command_check.declared.name, command_check.selected)
                for command_check in found.command_checks
            ),
        )
        if selected is not None
    )


def results(found: Plan) -> FrozenList[CheckLine]:
    return FrozenList(
        check_line(result)
        for check in (*found.checks, *found.command_checks)
        for result in check.results
    )


def result(
    name: str, scope: str, key: str | None, status: Status, kind: Kind = "check"
) -> CheckLine:
    return CheckLine(
        language="rust",
        kind=kind,
        check=name,
        scope=scope,
        key=key,
        status=status,
        reason=None,
        logged=None,
        findings=(),
    )


def sourced(
    check: str, available: Probe, run: Command | Verdict = TRUE
) -> Check:
    return Check(
        name=check,
        scope="project",
        run=run,
        sources=Sources(
            host="host", available=available, proven=unasked, inputs=unkeyed
        ),
    )


def test_checks_selects_the_named_checks_in_the_declared_order() -> None:
    checks = (check("format"), check("lint"), check("types"))
    arguments = replace(COMMIT, checks=FrozenList(("types", "format")))
    found = planned(arguments, checks, passes(FrozenOrderedDict()))
    assert running(found) == (("format", (".",)), ("types", (".",)))


def test_an_empty_checks_selection_plans_no_check_and_is_no_error() -> None:
    arguments = replace(COMMIT, checks=FrozenList())
    found = planned(
        arguments,
        (check("lint"),),
        passes(FrozenOrderedDict()),
        project(command_check("e")),
    )
    assert found.errors == ()
    assert found.checks == ()
    assert running(found) == (("e", ("e",)),)


def test_an_unknown_check_is_an_error_naming_the_checks_before_any_runs() -> (
    None
):
    checks = (check("format"), check("mutation"))
    arguments = replace(COMMIT, checks=FrozenList(("format", "nope", "typo")))
    found = planned(
        arguments,
        checks,
        passes(FrozenOrderedDict()),
        project(command_check("example")),
    )
    assert found == Plan(
        errors=FrozenList((
            (
                "the part names the check nope, which rust has none of; fix:"
                " name one of format, mutation"
            ),
            (
                "the part names the check typo, which rust has none of; fix:"
                " name one of format, mutation"
            ),
        ))
    )


def test_an_unknown_check_of_a_language_without_checks_names_no_alternative() -> (
    None
):
    arguments = replace(VERIFY, checks=FrozenList(("nope",)))
    assert planned(arguments, (), passes(FrozenOrderedDict())).errors == (
        (
            "the part names the check nope, which rust has none of; fix: name one of "
        ),
    )


def test_a_problem_of_checks_toml_is_an_error_before_any_check_runs() -> None:
    problem = "checks.toml: check 1 has no command; fix: set `command`"
    within = project(command_check("a"), problems=(problem,))
    assert planned(
        COMMIT, (check("lint"),), passes(FrozenOrderedDict()), within
    ) == Plan(errors=FrozenList((problem,)))


def test_a_recorded_key_proves_a_project_check_and_nothing_runs() -> None:
    found = planned(
        COMMIT,
        (check("lint"), check("types")),
        passes(
            FrozenOrderedDict[tuple[str, str], str]({
                ("lint", "."): "k1",
                ("types", "."): "k2",
            }),
            ("k1",),
        ),
    )
    assert actions(found) == (
        ("lint", ".", "k1", "recorded"),
        ("types", ".", "k2", "run"),
    )
    assert running(found) == (("types", (".",)),)


def test_a_check_without_a_key_runs_and_has_no_key() -> None:
    found = planned(
        COMMIT,
        (check("lint"), batch("test")),
        passes(FrozenOrderedDict(), ("k1",)),
    )
    assert actions(found) == (
        ("lint", ".", None, "run"),
        ("test", "proto", None, "run"),
        ("test", "client", None, "run"),
        ("test", "app", None, "run"),
    )


def test_a_recorded_sources_key_proves_the_project_where_it_is_available() -> (
    None
):
    keys = FrozenOrderedDict[tuple[str, str], str]({
        ("api", "."): "k1",
        ("api", "@sources"): "k2",
    })
    proof = passes(keys, ("k2",))
    checks = (sourced("api", here),)
    proven = planned(COMMIT, checks, proof, replace(project(), context=HERE))
    assert actions(proven) == (("api", ".", "k1", "recorded"),)
    assert running(proven) == ()
    elsewhere = planned(COMMIT, checks, proof)
    assert actions(elsewhere) == (("api", ".", "k1", "run"),)
    verified = planned(VERIFY, checks, proof)
    assert actions(verified) == (("api", ".", "k1", "unproven"),)


def test_the_sources_are_not_asked_about_unless_only_their_key_is_recorded() -> (
    None
):
    keys = FrozenOrderedDict[tuple[str, str], str]({
        ("api", "."): "k1",
        ("api", "@sources"): "k2",
    })
    checks = (sourced("api", unasked),)
    recorded = planned(COMMIT, checks, passes(keys, ("k1", "k2")))
    assert actions(recorded) == (("api", ".", "k1", "recorded"),)
    unrecorded = planned(COMMIT, checks, passes(keys, ("k3",)))
    assert actions(unrecorded) == (("api", ".", "k1", "run"),)
    unkeyed = planned(
        COMMIT,
        checks,
        passes(
            FrozenOrderedDict[tuple[str, str], str]({("api", "."): "k1"}),
            ("k2",),
        ),
    )
    assert actions(unkeyed) == (("api", ".", "k1", "run"),)
    other = replace(COMMIT, checks=FrozenList(("lint",)))
    unchosen = planned(other, (*checks, check("lint")), passes(keys, ("k2",)))
    assert running(unchosen) == (("lint", (".",)),)


def test_a_check_that_declares_no_sources_is_not_proven_by_a_sources_key() -> (
    None
):
    keys = FrozenOrderedDict[tuple[str, str], str]({
        ("lint", "."): "k1",
        ("lint", "@sources"): "k2",
    })
    found = planned(COMMIT, (check("lint"),), passes(keys, ("k2",)))
    assert actions(found) == (("lint", ".", "k1", "run"),)


def test_a_sources_key_proves_no_package_and_no_command_check() -> None:
    keys = FrozenOrderedDict[tuple[str, str], str]({
        ("lint", "proto"): "k1",
        ("lint", "@sources"): "k2",
        ("command", "a"): "k3",
        ("command", "@sources"): "k2",
    })
    packaged = replace(sourced("lint", unasked), scope="packages")
    found = planned(
        COMMIT,
        (replace(packaged, packages=FrozenList(("proto",))),),
        passes(keys, ("k2",)),
        project(command_check("a")),
    )
    assert actions(found) == (
        ("lint", "proto", "k1", "run"),
        ("a", "a", "k3", "run"),
    )


def test_verifying_reports_each_scope_without_a_recorded_pass_as_unproven() -> (
    None
):
    keys = FrozenOrderedDict[tuple[str, str], str]({
        ("lint", "."): "k1",
        ("types", "."): "k2",
        ("command", "a"): "k3",
        ("command", "b"): "k4",
    })
    given = (
        (check("lint"), check("types")),
        passes(keys, ("k2", "k4")),
        project(command_check("a"), command_check("b")),
    )
    found = planned(VERIFY, *given)
    assert actions(found) == (
        ("lint", ".", "k1", "unproven"),
        ("types", ".", "k2", "recorded"),
        ("a", "a", "k3", "unproven"),
        ("b", "b", "k4", "recorded"),
    )
    assert running(found) == ()
    assert results(found) == (
        result("lint", ".", "k1", "unproven"),
        result("types", ".", "k2", "recorded"),
        result("a", "a", "k3", "unproven", "command"),
        result("b", "b", "k4", "recorded", "command"),
    )


def test_a_verification_plan_of_a_scope_without_a_key_is_an_error() -> None:
    found = planned(
        VERIFY,
        (check("lint"), batch("test", "proto")),
        passes(
            FrozenOrderedDict[tuple[str, str], str]({("lint", "."): "k1"}),
            ("k1",),
        ),
        project(command_check("a")),
    )
    assert found == Plan(
        errors=FrozenList((
            (
                "could not determine the key of proto for test; fix: plan in a"
                " Git worktree, where each check has a key"
            ),
            (
                "could not determine the key of a for a; fix: plan in a Git"
                " worktree, where each check has a key"
            ),
        ))
    )


def test_a_package_check_selects_the_packages_without_a_recorded_pass() -> None:
    keys = FrozenOrderedDict[tuple[str, str], str]({
        ("lint", "proto"): "k1",
        ("lint", "client"): "k2",
        ("lint", "app"): "k3",
    })
    found = planned(COMMIT, (batch("lint"),), passes(keys, ("k2",)))
    assert actions(found) == (
        ("lint", "proto", "k1", "run"),
        ("lint", "client", "k2", "recorded"),
        ("lint", "app", "k3", "run"),
    )
    assert running(found) == (("lint", ("proto", "app")),)
    assert results(found) == (result("lint", "client", "k2", "recorded"),)


def test_a_package_check_covers_only_the_packages_it_names() -> None:
    found = planned(
        COMMIT, (batch("core", "client", "proto"),), passes(FrozenOrderedDict())
    )
    assert running(found) == (("core", ("client", "proto")),)


def test_a_package_check_with_every_pass_recorded_does_not_run() -> None:
    keys = FrozenOrderedDict[tuple[str, str], str]({
        ("lint", "proto"): "k1",
        ("lint", "client"): "k2",
    })
    found = planned(
        COMMIT, (batch("lint", "proto", "client"),), passes(keys, ("k1", "k2"))
    )
    assert actions(found) == (
        ("lint", "proto", "k1", "recorded"),
        ("lint", "client", "k2", "recorded"),
    )
    assert running(found) == ()


def test_a_package_check_of_no_package_runs_once_and_verifies_as_nothing() -> (
    None
):
    empty = Project(
        language="rust",
        members=FrozenList(),
        command_checks=NO_COMMAND_CHECKS,
        context=CONTEXT,
    )
    checks = (batch("lint"),)
    assert running(
        planned(COMMIT, checks, passes(FrozenOrderedDict()), empty)
    ) == (("lint", ()),)
    verified = planned(VERIFY, checks, passes(FrozenOrderedDict()), empty)
    assert verified.errors == ()
    assert actions(verified) == ()
    assert running(verified) == ()


def test_verifying_a_package_check_reports_only_its_unrecorded_packages() -> (
    None
):
    keys = FrozenOrderedDict[tuple[str, str], str]({
        ("lint", "proto"): "k1",
        ("lint", "client"): "k2",
    })
    found = planned(
        VERIFY, (batch("lint", "proto", "client"),), passes(keys, ("k1",))
    )
    assert actions(found) == (
        ("lint", "proto", "k1", "recorded"),
        ("lint", "client", "k2", "unproven"),
    )
    assert running(found) == ()


def test_a_check_declared_failed_cannot_be_planned_from_recorded_passes() -> (
    None
):
    checks = (
        check("lint"),
        Check(
            name="core",
            scope="project",
            run=Verdict(status=Failed(reason=Reason(text="no metadata"))),
        ),
        Check(
            name="fork",
            scope="project",
            run=Verdict(
                status=Skipped(reason=Reason(text="none", fix="use it"))
            ),
        ),
        Check(name="bare", scope="project", run=Verdict(status=Failed())),
    )
    proof = passes(
        FrozenOrderedDict[tuple[str, str], str]({("lint", "."): "k1"})
    )
    unprovable = "failed without running, so no recorded pass can prove it:"
    repair = "fix: repair what the check names, then verify again"
    core = f"core {unprovable} no metadata; {repair}"
    fork = f"fork {unprovable} none; fix: use it"
    bare = f"bare {unprovable} no reason given; {repair}"
    assert planned(VERIFY, checks[:1], proof).errors == ()
    found = planned(VERIFY, checks, proof)
    assert found == Plan(errors=FrozenList((core, fork, bare)))
    unkeyed = planned(VERIFY, checks, passes(FrozenOrderedDict()))
    first, *rest = unkeyed.errors
    assert first.startswith("could not determine the key of . for lint")
    assert FrozenList(rest) == found.errors


def test_a_declared_verdict_is_never_keyed_looked_up_or_run() -> None:
    verdict = Verdict(status=Skipped(reason=Reason(text="no uv.lock")))
    checks = (replace(sourced("types", unasked, verdict), scope="packages"),)
    proof = passes(
        FrozenOrderedDict[tuple[str, str], str]({
            ("types", "."): "k1",
            ("types", "@sources"): "k2",
        }),
        ("k1", "k2"),
    )
    for arguments in (COMMIT, VERIFY):
        found = planned(arguments, checks, proof)
        assert actions(found) == (("types", ".", None, "declared"),)
        assert running(found) == ()
        assert results(found) == (
            replace(
                result("types", ".", None, "skipped"),
                reason=Reason(text="no uv.lock", fix=None),
            ),
        )


def declared(verdict: Verdict) -> CheckLine:
    found = planned(
        COMMIT,
        (Check(name="types", scope="project", run=verdict),),
        passes(FrozenOrderedDict()),
    )
    (only,) = results(found)
    return only


def test_a_declared_verdict_reports_its_status_reason_and_findings() -> None:
    finding = Finding(
        rule="doc-links",
        message="broken link",
        path=PurePosixPath("README.md"),
        line=3,
    )
    verdict = Verdict(
        status=Failed(reason=Reason(text="cargo metadata failed", fix=None)),
        findings=FrozenList((finding,)),
    )
    assert declared(verdict) == replace(
        result("types", ".", None, "failed"),
        reason=Reason(text="cargo metadata failed", fix=None),
        findings=(finding,),
    )


CHECKS_TOML: Final = """
[[check]]
name = "scrub"
command = ["tools/scrub.py", "--check"]
"""


def test_planning_reads_the_keys_and_command_checks_the_language_derives() -> (
    None
):
    entry = Entry(path="src/app.py", mode="100644", blob="a" * 40)
    snapshot = Snapshot(
        root="/project",
        prefix="",
        tree="tree",
        index=FrozenList((entry,)),
        worktree=FrozenList((entry,)),
        ignored=FrozenList(),
    )
    facts = Facts(
        language="python",
        standards="tree",
        toolchain="uv 0.13.8",
        generated="",
        packages=FrozenOrderedDict(),
        exceptions=None,
    )
    declared = (check("format"), check("lint"))
    keys_found = checks.plan.keys.keys(
        facts,
        context=replace(CONTEXT, snapshot=Ok(snapshot)),
        declared=declared,
        command_checks=load_command_checks(
            CHECKS_TOML, language="python", packages=FrozenList()
        ),
    )
    assert not keys_found.errors
    keys = keys_found.keys
    within = Project(
        language="python",
        members=FrozenList(),
        command_checks=load_command_checks(
            CHECKS_TOML, language="python", packages=FrozenList()
        ),
        context=CONTEXT,
    )
    lint, scrub = (keys.get(("lint", ".")), keys.get(("command", "scrub")))
    assert lint is not None
    assert scrub is not None
    found = planned(VERIFY, declared, passes(keys, (lint, scrub)), within)
    assert actions(found) == (
        ("format", ".", keys.get(("format", ".")), "unproven"),
        ("lint", ".", lint, "recorded"),
        ("scrub", "scrub", scrub, "recorded"),
    )
    assert len(FrozenOrderedSet(keys.values())) == len(keys)


def test_the_chosen_checks_are_the_named_checks() -> None:
    lint, types, format_ = check("lint"), check("types"), check("format")
    checks = (lint, types, format_)
    assert chosen_checks(COMMIT, checks=checks) == checks
    named = Selection(checks=FrozenList(("format", "types")))
    assert chosen_checks(named, checks=checks) == (types, format_)
    assert chosen_checks(COMMIT, checks=()) == ()


def stage_running(stage: Stage) -> FrozenList[str]:
    checks = (check("rules"), check("test"), check("lint"), check("mutation"))
    found = planned(
        Selection(stage=stage),
        checks,
        passes(FrozenOrderedDict()),
        project(command_check("cases")),
    )
    return FrozenList(name for name, _ in running(found))


def test_the_fast_stage_runs_what_the_slow_stage_leaves() -> None:
    assert stage_running("fast") == ("rules", "lint")
    assert stage_running("slow") == ("test", "mutation", "cases")
    assert stage_running("all") == (
        "rules",
        "test",
        "lint",
        "mutation",
        "cases",
    )


def test_a_failed_verdict_that_passed_the_scope_credits_it() -> None:
    failed = Verdict(
        status=Failed(reason=Reason(text="a is broken", fix="fix a")),
        findings=FrozenList((
            Finding(
                rule="broken",
                message="a is broken",
                path=PurePosixPath("a.py"),
                line=1,
            ),
        )),
        passed=FrozenList(("b",)),
    )
    assert credited(failed, scope="b") == Verdict(status=Passed())
    assert credited(failed, scope="a") == failed
    skipped = Skipped(reason=Reason(text="not run"))
    assert (
        credited(replace(failed, status=skipped), scope="b").status == skipped
    )
    passed = Verdict(status=Passed(), passed=FrozenList(("b",)))
    assert credited(passed, scope="b") is passed


def test_a_failed_scope_reports_only_the_findings_the_verdict_gives_it() -> (
    None
):
    own = Finding(
        rule="mutation", message="a survived", path=PurePosixPath("a.py")
    )
    failed = Verdict(
        status=Failed(),
        findings=FrozenList((
            own,
            Finding(
                rule="mutation",
                message="c survived",
                path=PurePosixPath("c.py"),
            ),
        )),
        passed=FrozenList(("b",)),
        owned=FrozenOrderedDict({"a.py": FrozenList((own,))}),
    )
    assert credited(failed, scope="a.py") == replace(failed, findings=(own,))
    assert credited(failed, scope="b") == Verdict(status=Passed())
    assert credited(failed, scope="c.py") is failed


def test_a_passed_scope_keeps_the_findings_the_verdict_gives_it() -> None:
    own = Finding(
        rule="mutation", message="b survived", path=PurePosixPath("b.py")
    )
    owned = FrozenOrderedDict({"b.py": FrozenList((own,))})
    failed = Verdict(status=Failed(), passed=FrozenList(("b.py",)), owned=owned)
    assert credited(failed, scope="b.py") == Verdict(
        status=Passed(), findings=FrozenList((own,))
    )
    passed = Verdict(status=Passed(), findings=FrozenList((own,)), owned=owned)
    assert credited(passed, scope="b.py") == passed
    assert credited(passed, scope="c.py") is passed


type Placed = FrozenOrderedDict[tuple[str, str], str]

BEFORE: Final[Placed] = FrozenOrderedDict[tuple[str, str], str]({
    ("lint", "a"): "1",
    ("lint", "b"): "2",
    ("lint", "."): "3",
    ("lint", "@sources"): "4",
    ("types", "c"): "5",
})
NONE: Final[Placed] = FrozenOrderedDict()


def changed(**given: str) -> Placed:
    return BEFORE | FrozenOrderedDict[tuple[str, str], str]({
        ("lint", scope): key for scope, key in given.items()
    })


def test_a_key_is_unchanged_when_the_run_left_it_as_it_was() -> None:
    after = changed(b="9", d="6")
    found = unchanged(
        "lint", scopes=("a", "b", "c", "d", "."), before=BEFORE, after=after
    )
    assert found == FrozenOrderedDict({"a": "1", ".": "3"})
    assert unchanged(
        "types", scopes=("c", "a"), before=BEFORE, after=after
    ) == FrozenOrderedDict({"c": "5"})
    assert (
        unchanged("lint", scopes=("a",), before=BEFORE, after=NONE)
        == FrozenOrderedDict()
    )
    assert (
        unchanged("lint", scopes=("x",), before=NONE, after=NONE)
        == FrozenOrderedDict()
    )


def test_the_sources_key_is_recorded_right_after_the_project() -> None:
    found = recordable("lint", scopes=(".", "a"), before=BEFORE, after=BEFORE)
    assert found == ((".", "3"), ("@sources", "4"), ("a", "1"))
    assert recordable(
        "lint", scopes=("a", "b"), before=BEFORE, after=BEFORE
    ) == (("a", "1"), ("b", "2"))


def test_a_changed_key_records_no_pass() -> None:
    project = changed(**{".": "9"})
    assert recordable(
        "lint", scopes=(".", "a"), before=BEFORE, after=project
    ) == (("a", "1"),)
    sources = changed(**{"@sources": "9"})
    assert recordable("lint", scopes=(".",), before=BEFORE, after=sources) == (
        (".", "3"),
    )
    assert recordable("types", scopes=(".",), before=BEFORE, after=BEFORE) == ()


def test_run_scopes_keep_only_the_scopes_to_run() -> None:
    ran = Scoped(scope="client", key="k1", action="run")
    scopes = (Scoped(scope="proto", key="k0", action="recorded"), ran)
    assert run_scopes(scopes) == FrozenList((ran,))


def test_run_scopes_fall_back_to_the_whole_project() -> None:
    scopes = (Scoped(scope="proto", key="k0", action="recorded"),)
    assert run_scopes(scopes) == FrozenList((
        Scoped(scope=".", key=None, action="run"),
    ))
