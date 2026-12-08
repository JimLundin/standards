import hashlib
import json
from pathlib import Path
lazy from collections.abc import Mapping, Sequence

import pygit2
import pytest
from checks.base.values import Finding, Verdict, required
from checks.cli import languages, package_of
from checks.plan.declaration import Command, Context
from checks.plan.units import pins_of
from checks.runtime.git import worktree
from checks.runtime.process import printed
from ordered.types import FrozenList
from standards_testkit.helpers import STANDARDS, entry
from standards_testkit.worktrees import repository, write
lazy from checks.plan.declaration import Step, Unit

from standards_rust.gates.rust import (
    BANS,
    CORE_TARGET,
    LANGUAGE,
    NO_CARGO,
    declared,
    described,
    lints,
)
from standards_rust.rules.rust_layers import UNLISTED
from standards_rust.rules.rustdoc import FORMATS
from standards_rust.rules.verdicts import NO_LIBRARIES, UNDESCRIBED

PINS = pins_of((STANDARDS / "tools.env").read_text(encoding="utf-8"))


def uninstalled(program: str, install: str) -> Verdict:
    return Verdict("skipped", f"{program} not installed", f"run {install}")


def cargo_installed(program: str, pin: str) -> Verdict:
    install = f"cargo install --locked {program}@{required(PINS, pin)}"
    return uninstalled(program, install)


NO_DECIDER = uninstalled(
    "rust-decisions",
    f"cargo install --locked --path {STANDARDS}/packages/rust/measure",
)
NO_NEXTEST = cargo_installed("cargo-nextest", "NEXTEST")
CARGO = """\
#!/bin/sh
printf '%s\\n' "$*" >>"$CALLS"
printf '%s %s\\n' "${RUSTC_WRAPPER:-none}" "${CLIPPY_CONF_DIR:-none}" \\
	>>"$ENVIRONMENTS"
case "$*" in
*"nextest run"*)
	printf '%s\\n' "${PROPTEST_CASES:-none}" >>"$PROPTESTS"
	for word in "$@"; do
		case $word in standards:*) config=${word#standards:} ;; esac
	done
	cp "$config" "$CONFIGS"
	junit=$(sed -n 's/^path = "\\(.*\\)"$/\\1/p' "$config")
	[ -z "${JUNIT:-}" ] || printf '%s' "$JUNIT" >"$junit"
	printf '%s' "${NEXTEST_LOG:-}" >&2
	exit "${NEXTEST_STATUS:-0}" ;;
*"nextest list"*) printf '%s' "$LISTED"; exit "${LIST_STATUS:-0}" ;;
*"mutants --workspace"*) printf '%s' "${ELIGIBLE:-[]}"; exit 0 ;;
*mutants*)
	printf '%s\n' "${PROPTEST_CASES:-none}" >>"$PROPTESTS"
	for word in "$@"; do
		[ "${previous:-}" != --output ] || output=$word
		previous=$word
	done
	mkdir -p "$output/mutants.out"
	printf '%s' "${MUTANTS:-[]}" >"$output/mutants.out/mutants.json"
	[ -z "${OUTCOMES:-}" ] ||
		printf '%s' "$OUTCOMES" >"$output/mutants.out/outcomes.json"
	exit "${MUTANTS_STATUS:-0}" ;;
*machete*) echo "unused: ${UNUSED:-none}"; exit "${MACHETE_STATUS:-0}" ;;
*" test "*)
	printf '%s\\n' "${PROPTEST_CASES:-none}" >>"$PROPTESTS"
	exit "${TEST_STATUS:-0}" ;;
*-V) echo "cargo 1.99.0-nightly" ;;
*metadata*) printf '%s' "$METADATA"; exit "${METADATA_STATUS:-0}" ;;
*clippy*) printf '%s' "$MESSAGES"; printf '%s' "$ERRORS" >&2
	exit "${CLIPPY_STATUS:-0}" ;;
*"rustdoc -q --lib -p ${UNDOCUMENTED:-none} "*) exit 1 ;;
*rustdoc*) exit "${RUSTDOC_STATUS:-0}" ;;
esac
"""
RUSTC = """\
#!/bin/sh
printf '%s\\n' "rustc $*" >>"$CALLS"
echo "rustc 1.99.0-nightly"
"""
SCCACHE = """\
#!/bin/sh
printf '%s\\n' "$*" >>"$SCCACHE_CALLS"
"""
NO_STD = "#![no_std]\n"
ORDER = (
    "exceptions",
    "workflows",
    "doc-links",
    "glossary",
    "mode",
    "parts",
    "format",
    "lint",
    "core",
    "api",
    "shell",
    "shell-share",
    "slop",
    "test",
    "test-release",
    "doctest",
    "mutation",
    "unused-dependencies",
    "unused-public",
    "duplication",
    "volume",
)


def package(
    root: Path,
    name: str,
    kind: str,
    dependencies: Sequence[str] = (),
    layer: str | None = None,
) -> dict[str, object]:
    source = "lib" if kind == "lib" else "main"
    return {
        "name": name,
        "id": name,
        "manifest_path": f"{root}/{name}/Cargo.toml",
        "targets": [
            {
                "name": name,
                "kind": [kind],
                "src_path": f"{root}/{name}/src/{source}.rs",
            }
        ],
        "dependencies": [
            {"path": f"{root}/{dependency}"} for dependency in dependencies
        ],
        "metadata": {"standards": {"layer": layer}} if layer else None,
    }


def metadata(root: Path, *, library: bool = True, layered: str = "app") -> str:
    packages = (
        package(
            root, "core", "lib", layer="shell" if layered == "core" else None
        ),
        package(
            root, "app", "bin", ("core",), "shell" if layered == "app" else None
        ),
    )
    return json.dumps({
        "workspace_root": str(root),
        "target_directory": f"{root}/target",
        "packages": list(packages if library else packages[1:]),
    })


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    work = repository(tmp_path, monkeypatch)
    monkeypatch.chdir(work)
    write(
        work,
        {
            "Cargo.toml": '[workspace]\nmembers = ["core", "app"]\n',
            "core/Cargo.toml": '[package]\nname = "core"\n',
            "core/src/lib.rs": NO_STD,
            "app/Cargo.toml": '[package]\nname = "app"\n',
            "app/src/main.rs": "fn main() {}\n",
        },
    )
    return work


@pytest.fixture
def tools(root: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = root.parent / "bin"
    write(folder, {"cargo": CARGO, "rustc": RUSTC, "sccache": SCCACHE})
    for name in ("cargo", "rustc", "sccache"):
        (folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:/usr/bin:/bin")
    for name in (
        "CALLS",
        "ENVIRONMENTS",
        "SCCACHE_CALLS",
        "PROPTESTS",
        "CONFIGS",
    ):
        monkeypatch.setenv(name, str(root.parent / name.lower()))
    monkeypatch.setenv("STANDARDS_CACHE", str(root.parent / "cache"))
    monkeypatch.setenv("METADATA", metadata(root))
    monkeypatch.delenv("RUSTC_WRAPPER", raising=False)
    for name in ("MESSAGES", "ERRORS"):
        monkeypatch.setenv(name, "")
    for name in ("JUNIT", "NEXTEST_LOG", "NEXTEST_STATUS", "TEST_STATUS"):
        monkeypatch.delenv(name, raising=False)
    return root


def reinstalled_cargo(project: Path) -> None:
    stub = project.parent / "bin/cargo"
    _ = stub.write_text(CARGO, encoding="utf-8")
    stub.chmod(0o755)


def context(project: Path) -> Context:
    return Context(
        str(project),
        str(STANDARDS),
        PINS,
        worktree(str(project)),
        str(project.parent / "logs"),
    )


def unit(given: Context, check: str) -> Unit:
    return next(found for found in declared(given) if found.check == check)


def stepped(given: Context, check: str) -> Step:
    match unit(given, check).run:
        case Command() | Verdict() as declared_run:
            raise AssertionError(declared_run)
        case step:
            for name in ("calls", "environments", "proptests"):
                Path(given.project).parent.joinpath(name).unlink(
                    missing_ok=True
                )
            return step


def ran(given: Context, check: str, selected: Sequence[str] = ()) -> Verdict:
    match unit(given, check).run:
        case Verdict() as verdict:
            return verdict
        case _:
            return stepped(given, check)(given, FrozenList(selected))


def recorded(project: Path, name: str) -> FrozenList[str]:
    found = project.parent / name
    if not found.is_file():
        return FrozenList()
    return FrozenList(found.read_text(encoding="utf-8").splitlines())


def log(given: Context, check: str) -> str:
    return Path(given.logs, f"{check}.log").read_text(encoding="utf-8")


def message(
    root: Path,
    text: str,
    *,
    code: str | None = "clippy::unwrap_used",
    file: str | None = "app/src/main.rs",
    level: str = "error",
) -> str:
    return json.dumps({
        "reason": "compiler-message",
        "target": {"src_path": f"{root}/app/src/main.rs"},
        "message": {
            "level": level,
            "message": text,
            "code": {"code": code} if code else None,
            "spans": [{"file_name": file, "line_start": 3, "is_primary": True}]
            if file
            else [],
            "rendered": f"{level}: {text}\n  --> {file}:3:5\n\n"
            if file
            else f"{level}: {text}\n\n",
        },
    })


def artifact(root: Path, name: str) -> str:
    return json.dumps({
        "reason": "compiler-artifact",
        "manifest_path": f"{root}/{name}/Cargo.toml",
    })


def test_the_rust_gate_is_declared() -> None:
    assert "rust" in languages()
    assert package_of("rust") is LANGUAGE
    assert LANGUAGE.language == "rust"
    assert LANGUAGE.runtime.unready("home", PINS) is None


def test_the_gate_declares_its_units_in_the_bash_gate_order(
    tools: Path,
) -> None:
    given = context(tools)
    units = declared(given)
    assert tuple(found.check for found in units) == ORDER
    scopes = {found.check: found.scope for found in units}
    assert scopes == {
        **dict.fromkeys(ORDER[:7], "project"),
        **dict.fromkeys(ORDER[7:11], "packages"),
        "shell-share": "project",
        "slop": "project",
        "test": "packages",
        "test-release": "packages",
        "doctest": "project",
        "mutation": "packages",
        **dict.fromkeys(ORDER[17:], "project"),
    }
    assert unit(given, "lint").packages == ()
    assert unit(given, "core").packages == ("core",)
    assert unit(given, "api").packages == ("core",)
    assert unit(given, "shell").packages == ()
    assert all(found.tier == "commit" for found in units[:13])
    assert not any(found.tools for found in units if found.check in ORDER[6:10])
    for check in ORDER[10:12]:
        assert unit(given, check).tools == ("RUST_DECISIONS",)
    assert unit(given, "shell-share").inputs is unit(given, "format").inputs
    assert unit(given, "slop").tools == ("AST_GREP",)
    assert all(found.tier == "release" for found in units[15:])
    assert unit(given, "mutation").tools == ("CARGO_MUTANTS",)
    assert unit(given, "unused-dependencies").tools == ("CARGO_MACHETE",)
    assert unit(given, "volume").tools == ("SCC",)


def test_core_and_api_report_the_libraries_they_cannot_check(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = context(tools)
    monkeypatch.setenv("METADATA", metadata(tools, library=False))
    assert ran(given, "core") == NO_LIBRARIES
    assert ran(given, "api") == NO_LIBRARIES
    monkeypatch.setenv("METADATA_STATUS", "101")
    assert ran(given, "core") == Verdict("failed", UNLISTED)
    assert ran(given, "api") == UNDESCRIBED
    (tools.parent / "bin/cargo").unlink()
    assert ran(given, "core") == NO_CARGO
    assert ran(given, "api") == NO_CARGO
    reinstalled_cargo(tools)
    monkeypatch.delenv("METADATA_STATUS")
    monkeypatch.setenv("METADATA", metadata(tools, layered="core"))
    core = ran(given, "core")
    assert core.status == "failed"
    assert core.reason is not None
    assert "app/Cargo.toml: has binaries but no no_std library" in core.reason
    assert ran(given, "api") == UNDESCRIBED
    monkeypatch.setenv("METADATA", "not json")
    core = ran(given, "core")
    assert core.reason is not None
    assert core.reason.startswith("core-libraries: ")


def test_the_toolchain_names_cargo_and_rustc_of_the_toolchain(
    tools: Path,
) -> None:
    given = context(tools)
    assert LANGUAGE.runtime.toolchain(given) == (
        "cargo 1.99.0-nightly\nrustc 1.99.0-nightly"
    )
    assert recorded(tools, "calls") == ("+nightly -V", "rustc +nightly -V")
    write(tools, {"rust-toolchain.toml": ""})
    _ = LANGUAGE.runtime.toolchain(given)
    assert recorded(tools, "calls")[2:] == ("-V", "rustc -V")
    generated = LANGUAGE.runtime.generated(given)
    assert generated is not None
    assert not generated


def test_each_package_is_keyed_by_its_own_files_and_its_dependencies(
    tools: Path,
) -> None:
    before = LANGUAGE.runtime.packages(context(tools))
    assert tuple(before) == ("core", "app")
    write(tools, {"app/src/main.rs": "fn main() { }\n"})
    app = LANGUAGE.runtime.packages(context(tools))
    assert required(app, "core") == required(before, "core")
    assert required(app, "app") != required(before, "app")
    write(tools, {"core/src/lib.rs": "#![no_std]\n\n"})
    core = LANGUAGE.runtime.packages(context(tools))
    assert required(core, "core") != required(app, "core")
    assert required(core, "app") != required(app, "app")


def test_packages_and_format_inputs_need_metadata_and_a_worktree(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = context(tools)
    inputs = unit(given, "format").inputs
    assert inputs is not None
    assert inputs(given)
    monkeypatch.setenv("METADATA", "not json")
    monkeypatch.setenv("METADATA_STATUS", "0")
    assert not LANGUAGE.runtime.packages(given)
    assert inputs(given) is None
    monkeypatch.setenv("METADATA_STATUS", "101")
    assert not LANGUAGE.runtime.packages(given)
    assert inputs(given)
    outside = Context(
        str(tools), str(STANDARDS), PINS, None, str(tools.parent / "logs")
    )
    assert not LANGUAGE.runtime.packages(outside)


def test_format_inputs_leave_out_the_files_a_suite_owns(tools: Path) -> None:
    write(
        tools,
        {
            "checks.toml": (
                '[[suite]]\nname = "docs"\ncommand = ["true"]\n'
                'owns = ["docs/**"]\n[[suite.when]]\ntier = "commit"\n'
            ),
            "docs/a.txt": "a\n",
        },
    )
    given = context(tools)
    inputs = unit(given, "format").inputs
    assert inputs is not None
    before = inputs(given)
    write(tools, {"docs/a.txt": "b\n"})
    assert inputs(context(tools)) == before
    write(tools, {"app/notes.txt": "b\n"})
    assert inputs(context(tools)) != before


def test_format_runs_cargo_fmt_with_the_standard_config_unless_one_is_kept(
    tools: Path,
) -> None:
    given = context(tools)
    config = (STANDARDS / "packages/rust/config/rustfmt.toml").as_posix()
    assert unit(given, "format").run == Command(
        FrozenList((
            "cargo",
            "+nightly",
            "fmt",
            "--check",
            "--",
            "--config-path",
            config,
        ))
    )
    write(tools, {".rustfmt.toml": "", "rust-toolchain": ""})
    assert unit(given, "format").run == Command(
        FrozenList(("cargo", "fmt", "--check"))
    )


def test_lints_come_from_the_fragment_unless_the_manifest_declares_them(
    root: Path,
) -> None:
    given = context(root)
    found = lints(given)
    assert found[:6] == (
        "-D",
        "warnings",
        "-D",
        "unsafe_code",
        "-D",
        "clippy::all",
    )
    assert found[-4:] == (
        "-A",
        "clippy::missing_errors_doc",
        "-A",
        "clippy::missing_panics_doc",
    )
    assert len(found) % 2 == 0
    write(root, {"Cargo.toml": "[workspace.lints.clippy]\nall = 'deny'\n"})
    assert lints(given) == BANS
    write(root, {"Cargo.toml": "[lints]\nworkspace = true\n"})
    assert lints(given) == BANS
    write(root, {"Cargo.toml": "not toml ["})
    assert lints(given) == found


def test_lint_reports_clippy_findings_from_its_json_messages(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unwrapped = message(tools, "used `unwrap()`")
    monkeypatch.setenv(
        "MESSAGES",
        "\n".join((
            artifact(tools, "core"),
            unwrapped,
            unwrapped,
            message(tools, "aborting due to 1 previous error", file=None),
            message(tools, "unused", code=None, level="warning"),
            message(tools, "noted", level="note"),
        )),
    )
    monkeypatch.setenv(
        "ERRORS", "error: could not compile `app` (bin) due to 1 error\n"
    )
    monkeypatch.setenv("CLIPPY_STATUS", "101")
    given = context(tools)
    assert ran(given, "lint", ("core", "app")) == Verdict(
        "failed",
        findings=FrozenList((
            Finding(
                "clippy::unwrap_used", "used `unwrap()`", "app/src/main.rs", 3
            ),
            Finding("rustc", "unused", "app/src/main.rs", 3),
        )),
        passed=FrozenList(("core",)),
    )
    written = log(given, "lint")
    assert (
        written.count("error: used `unwrap()`\n  --> app/src/main.rs:3:5") == 1
    )
    assert "could not compile `app`" in written
    (call,) = recorded(tools, "calls")
    clippy = (
        "+nightly clippy --workspace --keep-going --all-targets"
        " --message-format=json -- -D warnings"
    )
    assert call.startswith(clippy)
    folder = Path(given.logs, "lint")
    assert recorded(tools, "environments") == (f"sccache {folder.as_posix()}",)
    assert recorded(tools, "sccache_calls") == ("--start-server",)
    config = (folder / "clippy.toml").read_text(encoding="utf-8")
    assert "disallowed-types" in config
    assert "alloc::rc::Rc" not in config


def test_lint_names_no_path_for_a_finding_outside_the_project(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = context(tools)
    missing = "package `app` is missing `package.description` metadata"
    outside = Path(given.logs, "lint/clippy.toml").as_posix()
    monkeypatch.setenv(
        "MESSAGES",
        "\n".join((
            message(
                tools,
                missing,
                code="clippy::cargo_common_metadata",
                file=outside,
            ),
            message(tools, "beside", file="../other/src/lib.rs"),
        )),
    )
    monkeypatch.setenv("CLIPPY_STATUS", "101")
    assert ran(given, "lint", ("app",)).findings == (
        Finding("clippy::cargo_common_metadata", missing),
        Finding("clippy::unwrap_used", "beside"),
    )


def test_lint_builds_incrementally_without_sccache(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CARGO_INCREMENTAL", "1")
    assert ran(context(tools), "lint", ("core",)) == Verdict("passed")
    (environment,) = recorded(tools, "environments")
    assert environment.startswith("none ")
    assert not recorded(tools, "sccache_calls")


def test_lint_passes_with_the_wrapper_the_caller_set(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RUSTC_WRAPPER", "other")
    given = context(tools)
    assert ran(given, "lint", ("core",)) == Verdict("passed")
    (environment,) = recorded(tools, "environments")
    assert environment.startswith("other ")
    assert not recorded(tools, "sccache_calls")
    monkeypatch.setenv("MESSAGES", "{not json")
    assert ran(given, "lint") == Verdict("passed")
    monkeypatch.setenv("MESSAGES", '{"reason": "compiler-message"}')
    verdict = ran(given, "lint")
    assert verdict.status == "failed"
    assert log(given, "lint").startswith("lint: ")


def test_lint_runs_cargo_without_sccache_and_skips_without_cargo(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tools.parent / "bin/sccache").unlink()
    given = context(tools)
    monkeypatch.setenv("CLIPPY_STATUS", "101")
    assert ran(given, "lint", ("core",)) == Verdict("failed")
    (environment,) = recorded(tools, "environments")
    assert environment.startswith("none ")
    step = stepped(given, "lint")
    monkeypatch.setenv("PATH", str(tools / "nowhere"))
    assert step(given, FrozenList()) == NO_CARGO


def test_lint_uses_the_clippy_config_the_project_keeps(tools: Path) -> None:
    write(tools, {"clippy.toml": 'msrv = "1.80"\n'})
    given = context(tools)
    assert ran(given, "lint") == Verdict("passed")
    config = Path(given.logs, "lint/clippy.toml").read_text(encoding="utf-8")
    assert 'msrv = "1.80"' in config
    write(tools, {"clippy.toml": "not toml ["})
    verdict = ran(given, "lint")
    assert verdict.status == "failed"
    assert log(given, "lint").startswith("lint: ")


def core_folder(project: Path) -> Path:
    checkout = hashlib.sha256(project.resolve().as_posix().encode()).hexdigest()
    return project.parent / "cache/clippy" / checkout / "core"


def test_core_builds_the_libraries_for_the_no_std_target(tools: Path) -> None:
    given = context(tools)
    assert ran(given, "core", ("core",)) == Verdict("passed")
    *_, call = recorded(tools, "calls")
    assert call == (
        f"+nightly clippy --keep-going --lib --target {CORE_TARGET}"
        " --all-features --message-format=json -p core -- --cap-lints warn"
    )
    folder = core_folder(tools)
    *_, environment = recorded(tools, "environments")
    assert environment == f"sccache {folder.as_posix()}"
    assert "alloc::rc::Rc" in (folder / "clippy.toml").read_text("utf-8")
    assert log(given, "core").endswith("no_std: core\n")
    write(tools, {"core/src/lib.rs": "pub fn f() {}\n"})
    verdict = ran(context(tools), "core", ("core",))
    assert verdict.status == "failed"
    assert verdict.passed == ()
    assert "doesn't declare `#![no_std]`" in log(given, "core")


def test_core_reads_every_file_of_the_libraries(tools: Path) -> None:
    write(tools, {"core/src/extra.rs": "extern crate std;\n"})
    given = context(tools)
    assert ran(given, "core", ("core",)).status == "failed"
    assert "core/src/extra.rs:1: `extern crate std`" in log(given, "core")


def test_core_reports_a_stale_exception_only_when_the_build_completed(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {"exceptions.toml": entry("core/**/*.rs", "box")})
    stale = "exceptions.toml (core/**/*.rs, box)"
    given = context(tools)
    assert ran(given, "core", ("core",)).status == "failed"
    assert stale in log(given, "core")
    monkeypatch.setenv("CLIPPY_STATUS", "101")
    monkeypatch.setenv("MESSAGES", artifact(tools, "core"))
    Path(given.logs, "core.log").unlink()
    assert ran(given, "core", ("core",)).status == "failed"
    assert stale not in log(given, "core")


def test_core_names_the_target_to_install(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLIPPY_STATUS", "101")
    monkeypatch.setenv(
        "ERRORS", f"note: the `{CORE_TARGET}` target may not be installed\n"
    )
    given = context(tools)
    fix = f"rustup target add {CORE_TARGET}"
    assert ran(given, "core", ("core",)) == Verdict(
        "failed", f"the {CORE_TARGET} target may not be installed", fix
    )
    assert log(given, "core").endswith(f"{fix}\n")
    step = stepped(given, "core")
    monkeypatch.setenv("PATH", str(tools / "nowhere"))
    assert step(given, FrozenList()) == NO_CARGO


def test_core_credits_the_libraries_that_built(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tools, {".clippy.toml": "not toml ["})
    given = context(tools)
    verdict = ran(given, "core", ("core",))
    assert verdict.status == "failed"
    assert log(given, "core").startswith("core: ")
    (tools / ".clippy.toml").unlink()
    monkeypatch.setenv("CLIPPY_STATUS", "101")
    monkeypatch.setenv("MESSAGES", artifact(tools, "core"))
    monkeypatch.setenv("ERRORS", "error: could not compile `app` (bin)\n")
    assert ran(context(tools), "core", ("core", "app")) == Verdict(
        "failed", passed=FrozenList(("core",))
    )


def documented(project: Path, version: int) -> None:
    write(
        project,
        {
            "target/doc/core.json": json.dumps({
                "format_version": version,
                "index": {},
                "paths": {},
            })
        },
    )


def test_api_documents_each_library_as_rustdoc_json(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (version,) = FORMATS
    documented(tools, version)
    given = context(tools)
    assert ran(given, "api", ("core",)) == Verdict("passed")
    *_, call = recorded(tools, "calls")
    assert call == (
        "+nightly rustdoc -q --lib -p core -- -Zunstable-options"
        " --output-format json --document-hidden-items"
    )
    *_, environment = recorded(tools, "environments")
    assert environment == "sccache none"
    documented(tools, 0)
    verdict = ran(given, "api", ("core",))
    assert verdict.status == "failed"
    assert "rustdoc JSON format 0 is untested" in log(given, "api")
    monkeypatch.setenv("RUSTDOC_STATUS", "1")
    assert ran(given, "api", ("core",)) == Verdict("failed")
    assert log(given, "api").endswith("error: could not document `core`\n")
    step = stepped(given, "api")
    monkeypatch.setenv("PATH", str(tools / "nowhere"))
    assert step(given, FrozenList()) == NO_CARGO


def test_api_fails_when_a_library_cannot_be_documented(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (version,) = FORMATS
    documented(tools, version)
    monkeypatch.setenv(
        "METADATA",
        json.dumps({
            "workspace_root": str(tools),
            "target_directory": f"{tools}/target",
            "packages": [
                package(tools, "core", "lib"),
                package(tools, "base", "lib"),
                package(tools, "app", "bin", ("core",), "shell"),
            ],
        }),
    )
    monkeypatch.setenv("UNDOCUMENTED", "base")
    given = context(tools)
    assert unit(given, "api").packages == ("core", "base")
    assert ran(given, "api", ("core", "base")) == Verdict(
        "failed", passed=FrozenList(("core",))
    )
    assert log(given, "api").count("could not document") == 1


def installed() -> bool:
    listed = printed(
        ("rustup", "target", "list", "--toolchain", "nightly", "--installed"),
        ".",
    )
    return CORE_TARGET in listed.splitlines()


@pytest.mark.skipif(
    not installed(), reason=f"nightly with {CORE_TARGET} isn't installed"
)
def test_core_and_api_check_a_real_workspace(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STANDARDS_CACHE", str(root.parent / "cache"))
    write(
        root,
        {
            "Cargo.toml": (
                '[workspace]\nmembers = ["core", "app"]\nresolver = "3"\n'
            ),
            "core/Cargo.toml": (
                '[package]\nname = "kernel"\nversion = "0.1.0"\nedition = "2024"\n'
            ),
            "core/src/lib.rs": f"{NO_STD}pub const fn one() -> u8 {{ 1 }}\n",
            "app/Cargo.toml": (
                '[package]\nname = "app"\nversion = "0.1.0"\n'
                'edition = "2024"\n[package.metadata.standards]\n'
                'layer = "shell"\n[dependencies]\n'
                'kernel = { path = "../core" }\n'
            ),
            ".gitignore": "target\n",
        },
    )
    given = context(root)
    assert unit(given, "core").packages == ("kernel",)
    assert ran(given, "core", ("kernel",)) == Verdict("passed")
    assert ran(given, "api", ("kernel",)) == Verdict("passed")
    write(root, {"core/src/lib.rs": "extern crate std;\npub fn f() {}\n"})
    verdict = ran(context(root), "core", ("kernel",))
    assert verdict.status == "failed"
    assert "doesn't declare `#![no_std]`" in log(given, "core")


DECIDER = """\
#!/bin/sh
printf '%s\\n' "$*" >>"$DECISION_CALLS"
for root; do
	printf '{"path":"%s","root":"%s","line":1,"function":"main",' "$root" "$root"
	printf '"decisions":%s}\\n' "${DECISIONS:-1}"
done
echo "measured the roots" >&2
[ -z "${REWRITE:-}" ] || echo changed >>"$REWRITE"
exit "${DECIDE_STATUS:-0}"
"""


@pytest.fixture
def decider(tools: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    stub = tools.parent / "bin/rust-decisions"
    _ = stub.write_text(DECIDER, encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv("DECISION_CALLS", str(tools.parent / "decisions"))
    for name in ("DECISIONS", "REWRITE", "DECIDE_STATUS"):
        monkeypatch.delenv(name, raising=False)
    return tools


def shell_files(given: Context) -> Path:
    return Path(given.logs, "shell-files.json")


def test_shell_and_shell_share_share_one_measurement_of_every_root(
    decider: Path,
) -> None:
    given = context(decider)
    assert ran(given, "shell", ("core", "app")) == Verdict("passed")
    assert ran(given, "shell-share") == Verdict("passed")
    assert recorded(decider, "decisions") == (
        f"{decider}/core/src/lib.rs {decider}/app/src/main.rs",
    )
    for check in ("shell", "shell-share"):
        assert log(given, check) == (
            "measured the roots\nshell makes 1 of 2 decisions\n"
        )
    assert shell_files(given).read_text(encoding="utf-8") == (
        '["app/src/main.rs"]'
    )
    assert not Path(given.logs, "shell-files-pending.json").exists()


def test_shell_credits_the_packages_without_findings(
    decider: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DECISIONS", "3")
    given = context(decider)
    verdict = ran(given, "shell", ("core", "app"))
    assert (verdict.status, verdict.passed) == ("failed", ("core",))
    assert tuple(finding.path for finding in verdict.findings) == (
        "app/src/main.rs",
    )
    assert "app/src/main.rs:1: the shell function `main` makes 3" in log(
        given, "shell"
    )
    assert shell_files(given).is_file()
    assert ran(given, "shell-share") == Verdict("passed")


def test_a_failed_measurement_fails_both_units_and_credits_nothing(
    decider: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DECIDE_STATUS", "1")
    given = context(decider)
    assert ran(given, "shell", ("core", "app")) == Verdict("failed")
    assert ran(given, "shell-share") == Verdict("failed")
    assert len(recorded(decider, "decisions")) == 1
    assert '"decisions":1}' in log(given, "shell-share")
    assert not shell_files(given).exists()


def test_inputs_changed_while_measuring_fail_the_unit(
    decider: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = context(decider)
    monkeypatch.setenv("REWRITE", str(decider / "app/src/main.rs"))
    changed = Verdict(
        "failed",
        "measurement inputs changed since the check began",
        "rerun the check",
    )
    assert ran(given, "shell", ("core", "app")) == changed
    changed_line = f"error: {changed.reason}; {changed.fix}\n"
    assert log(given, "shell").endswith(changed_line)
    assert not shell_files(given).exists()
    monkeypatch.delenv("REWRITE")
    assert ran(given, "shell-share") == changed
    assert len(recorded(decider, "decisions")) == 1
    fresh = context(decider)
    assert ran(fresh, "shell-share") == Verdict("passed")
    assert len(recorded(decider, "decisions")) == 2


def test_standards_changed_while_measuring_fail_the_unit(
    decider: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    standards = decider.parent / "standards"
    _ = pygit2.init_repository(str(standards))
    write(standards, {"tools.env": "RUST_DECISIONS=0.2.1\n"})
    given = Context(
        str(decider),
        str(standards),
        PINS,
        worktree(str(decider)),
        str(decider.parent / "logs"),
    )
    monkeypatch.setenv("REWRITE", str(standards / "tools.env"))
    shell = ran(given, "shell", ("core", "app"))
    assert (shell.status, shell.reason, shell.passed) == (
        "failed",
        "measurement inputs changed since the check began",
        (),
    )
    assert not shell_files(given).exists()
    monkeypatch.delenv("REWRITE")
    assert ran(given, "shell-share") == Verdict("passed")
    assert len(recorded(decider, "decisions")) == 2


def test_shell_measures_each_time_outside_a_worktree(decider: Path) -> None:
    outside = Context(
        str(decider), str(STANDARDS), PINS, None, str(decider.parent / "logs")
    )
    assert ran(outside, "shell") == Verdict("passed")
    assert ran(outside, "shell-share") == Verdict("passed")
    assert len(recorded(decider, "decisions")) == 2


def test_shell_units_skip_without_rust_decisions_or_cargo_and_fail_bad_metadata(
    decider: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = context(decider)
    monkeypatch.setenv("METADATA", "not json")
    for check in ("shell", "shell-share"):
        verdict = ran(given, check)
        assert verdict.status == "failed"
        assert log(given, check).startswith(f"{check}: ")
    (decider.parent / "bin/cargo").unlink()
    assert ran(given, "shell") == NO_CARGO
    assert ran(given, "shell-share") == NO_CARGO
    assert not recorded(decider, "decisions")
    (decider.parent / "bin/rust-decisions").unlink()
    assert ran(given, "shell") == NO_CARGO
    reinstalled_cargo(decider)
    assert ran(given, "shell") == NO_DECIDER
    assert ran(given, "shell-share") == NO_DECIDER
    assert not recorded(decider, "decisions")


WOBBLY = "core tests::wobbly"


def checks_of(given: Context) -> FrozenList[str]:
    return FrozenList(found.check for found in declared(given))


def last_call(project: Path) -> str:
    *_, call = recorded(project, "calls")
    return call


def last_line(given: Context, check: str) -> str:
    *_, line = log(given, check).splitlines()
    return line


LISTED_WOBBLY = json.dumps({
    "rust-suites": {
        "core": {
            "status": "listed",
            "testcases": {
                "tests::wobbly": {"filter-match": {"status": "matches"}}
            },
        }
    }
})


def case(name: str, outcome: str = "", message: str = "") -> str:
    if not outcome:
        return f'<testcase name="{name}"/>'
    return (
        f'<testcase name="{name}"><{outcome} message="{message}">'
        f"trace</{outcome}><system-out>out</system-out></testcase>"
    )


def junit(**suites: Sequence[str]) -> str:
    return "".join((
        '<?xml version="1.0" encoding="UTF-8"?><testsuites>',
        *(
            "".join((
                f'<testsuite name="{name.replace("_", "::bin/")}">',
                *cases,
                "</testsuite>",
            ))
            for name, cases in suites.items()
        ),
        "</testsuites>",
    ))


@pytest.fixture
def nextest(tools: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    stub = tools.parent / "bin/cargo-nextest"
    _ = stub.write_text("#!/bin/sh\n", encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv("LISTED", LISTED_WOBBLY)
    for name in ("PROPTEST_CASES", "LIST_STATUS"):
        monkeypatch.delenv(name, raising=False)
    return tools


def run_call(given: Context, check: str, *extra: str) -> str:
    return " ".join((
        "+nightly nextest run --workspace",
        *extra,
        "--no-fail-fast --no-tests=warn --hide-progress-bar --status-level pass",
        f"--tool-config-file standards:{Path(given.logs, 'nextest.toml')}",
        "--final-status-level flaky",
        *(("--run-ignored all",) if check == "test-release" else ()),
    ))


def test_the_test_units_run_nextest_and_skip_without_it(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PROPTEST_CASES", raising=False)
    given = context(tools)
    stepped_unit, released = unit(given, "test"), unit(given, "test-release")
    assert (stepped_unit.tier, stepped_unit.last) == ("step", "step")
    assert (released.tier, released.last) == ("release", "release")
    for found in (stepped_unit, released):
        assert found.version is not None
        assert found.version(given) == f"nextest {required(PINS, 'NEXTEST')}"
    assert "doctest" in checks_of(given)
    assert ran(given, "test", ("core", "app")) == NO_NEXTEST
    assert ran(given, "test-release", ("core",)) == NO_NEXTEST
    assert not recorded(tools, "calls")
    step = stepped(given, "test")
    monkeypatch.setenv("PATH", str(tools / "nowhere"))
    assert step(given, FrozenList(("core",))) == NO_CARGO


def test_nextest_keys_its_version_and_doctest_needs_a_library(
    nextest: Path,
) -> None:
    given = context(nextest)
    version = unit(given, "test").version
    assert version is not None
    assert version(given) == f"nextest {required(PINS, 'NEXTEST')}"
    doctest = unit(given, "doctest")
    assert (doctest.tier, doctest.scope) == ("release", "project")
    assert checks_of(given)[13:17] == (
        "test",
        "test-release",
        "doctest",
        "mutation",
    )
    _ = (nextest / "core/src/lib.rs").rename(nextest / "core/lib.rs")
    write(nextest, {"target/debug/src/lib.rs": NO_STD})
    assert "doctest" not in checks_of(given)
    write(nextest, {"core/src/inner/lib.rs": NO_STD})
    assert "doctest" in checks_of(given)


def test_doctest_runs_the_documentation_tests_with_the_release_cases(
    nextest: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = context(nextest)
    assert ran(given, "doctest") == Verdict("passed")
    assert last_call(nextest) == "+nightly test --doc --quiet"
    assert recorded(nextest, "proptests") == ("1024",)
    monkeypatch.setenv("TEST_STATUS", "101")
    assert ran(given, "doctest") == Verdict("failed")
    step = stepped(given, "doctest")
    monkeypatch.setenv("PATH", str(nextest / "nowhere"))
    assert step(given, FrozenList()) == NO_CARGO


def test_nextest_runs_the_selected_packages_with_the_standard_config(
    nextest: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = context(nextest)
    monkeypatch.setenv("JUNIT", junit(core=(case("tests::good"),)))
    assert ran(given, "test", ("core", "app")) == Verdict("passed")
    expression = "-E package(=core) | package(=app)"
    assert last_call(nextest) == run_call(given, "test", expression)
    assert recorded(nextest, "proptests") == ("16",)
    report = Path(given.logs, "test.junit.xml").as_posix()
    assert recorded(nextest, "configs") == (
        "[profile.default.junit]",
        f'path = "{report}"',
    )
    assert ran(given, "test-release", ("core",)) == Verdict("passed")
    assert last_call(nextest) == run_call(
        given, "test-release", "-E package(=core)"
    )
    assert recorded(nextest, "proptests") == ("1024",)
    assert ran(given, "test-release") == Verdict("passed")
    assert last_call(nextest) == run_call(given, "test-release")
    step = stepped(given, "test")
    monkeypatch.setenv("PATH", str(nextest / "nowhere"))
    assert step(given, FrozenList(("core",))) == NO_CARGO


def test_nextest_findings_come_from_its_junit_report(
    nextest: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = context(nextest)
    monkeypatch.setenv("NEXTEST_STATUS", "100")
    monkeypatch.setenv(
        "JUNIT",
        junit(
            core=(case("tests::good"),),
            app_app=(
                case("tests::bad", "failure", "panicked at app/src/main.rs:3"),
                case("tests::hung", "error", "timed out"),
                (
                    '<testcase name="tests::slow"><failure type="test timeout"/>'
                    '<rerunFailure type="test timeout"/></testcase>'
                ),
            ),
        ),
    )
    assert ran(given, "test", ("core", "app")) == Verdict(
        "failed",
        findings=FrozenList((
            Finding(
                "nextest:failure",
                "app::bin/app tests::bad: panicked at app/src/main.rs:3",
            ),
            Finding("nextest:error", "app::bin/app tests::hung: timed out"),
            Finding(
                "nextest:failure", "app::bin/app tests::slow: test timeout"
            ),
        )),
        passed=FrozenList(("core",)),
    )
    monkeypatch.setenv(
        "JUNIT",
        junit(core=(case("tests::good"),), other=(case("t", "failure", "no"),)),
    )
    assert ran(given, "test", ("core", "app")).passed == ()
    monkeypatch.delenv("JUNIT")
    assert ran(given, "test", ("core",)) == Verdict("failed")
    monkeypatch.setenv("JUNIT", junit(core=(case("tests::good"),)))
    assert ran(given, "test", ("core", "app")) == Verdict("failed")
    monkeypatch.delenv("JUNIT")
    assert ran(given, "test", ("core",)) == Verdict("failed")
    monkeypatch.setenv("NEXTEST_STATUS", "0")
    monkeypatch.setenv("JUNIT", "<testsuites>")
    assert ran(given, "test", ("core",)).status == "failed"
    assert last_line(given, "test").startswith("test: ")


def test_a_test_listed_flaky_that_passes_on_retry_is_flaky(
    nextest: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(nextest, {"exceptions.toml": entry("*wobbly", "flaky")})
    given = context(nextest)
    monkeypatch.setenv(
        "JUNIT",
        junit(core=(case("tests::wobbly", "flakyFailure", "first try"),)),
    )
    monkeypatch.setenv("NEXTEST_LOG", f"   FLAKY 2/2 [   0.005s] {WOBBLY}\n")
    assert ran(given, "test", ("core",)) == Verdict(
        "flaky",
        findings=FrozenList((
            Finding("nextest:flaky", f"{WOBBLY}: first try"),
        )),
    )
    assert recorded(nextest, "configs") == (
        "[[profile.default.overrides]]",
        'filter = "test(#*wobbly)"',
        "retries = 1",
        "[profile.default.junit]",
        f'path = "{Path(given.logs, "test.junit.xml").as_posix()}"',
    )
    assert last_call(nextest) == (
        "+nightly nextest list --workspace --run-ignored all"
        " --ignore-default-filter --tool-config-file"
        f" standards:{Path(given.logs, 'nextest.toml')}"
        " --message-format json -E test(#*wobbly)"
    )
    assert Path(given.logs, "flaky-0.json").read_text(encoding="utf-8") == (
        LISTED_WOBBLY
    )
    monkeypatch.setenv(
        "JUNIT", junit(core=(case("tests::wobbly", "flakyError", "crashed"),))
    )
    monkeypatch.setenv("NEXTEST_LOG", "")
    Path(given.logs, "test.log").unlink()
    assert ran(given, "test", ("core",)).status == "flaky"
    monkeypatch.delenv("JUNIT")
    monkeypatch.setenv("NEXTEST_LOG", f"   FLAKY 2/2 [   0.005s] {WOBBLY}\n")
    assert ran(given, "test", ("core",)).status == "failed"


def test_a_flaky_exception_no_test_needed_fails_the_tests(
    nextest: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(nextest, {"exceptions.toml": entry("*wobbly", "flaky")})
    given = context(nextest)
    monkeypatch.setenv(
        "JUNIT",
        junit(
            core=(
                case("tests::wobbly"),
                case("tests::other", "flakyFailure", "first try"),
            )
        ),
    )
    monkeypatch.setenv("NEXTEST_LOG", f"        PASS [   0.005s] {WOBBLY}\n")
    stale = ran(given, "test", ("core",))
    assert stale.status == "failed"
    assert stale.findings[:1] == (
        Finding("nextest:flaky", "core tests::other: first try"),
    )
    monkeypatch.setenv("JUNIT", junit(core=(case("tests::wobbly"),)))
    assert stale.passed == ()
    assert "Found 1 issues" in log(given, "test")
    monkeypatch.setenv("LIST_STATUS", "101")
    assert ran(given, "test", ("core",)) == Verdict("failed")
    monkeypatch.setenv("NEXTEST_STATUS", "100")
    monkeypatch.setenv("LIST_STATUS", "0")
    _ = ran(given, "test", ("core",))
    assert "nextest list" not in last_call(nextest)
    _ = (nextest / "exceptions.toml").write_bytes(b"\xff")
    assert ran(given, "test", ("core",)).status == "failed"
    assert last_line(given, "test").startswith("test: ")


MISSED_FILE = "app/src/main.rs"
MISSED_NAME = "replace main with ()"


def missed() -> dict[str, str]:
    return {"file": MISSED_FILE, "name": MISSED_NAME}


def reinstalled(project: Path, name: str) -> None:
    stub = project.parent / "bin" / name
    _ = stub.write_text("#!/bin/sh\n", encoding="utf-8")
    stub.chmod(0o755)


@pytest.fixture
def release(tools: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("cargo-mutants", "cargo-machete", "cargo-nextest"):
        reinstalled(tools, name)
    for name in (
        "MUTANTS",
        "OUTCOMES",
        "MUTANTS_STATUS",
        "ELIGIBLE",
        "MACHETE_STATUS",
        "UNUSED",
        "PROPTEST_CASES",
    ):
        monkeypatch.delenv(name, raising=False)
    return tools


def mutants_call(project: Path) -> tuple[str, str]:
    call = next(
        found
        for found in recorded(project, "calls")
        if "mutants --workspace" not in found and "mutants" in found
    )
    options, output = call.split(" --output ")
    return options, output


def outcomes(summary: str) -> str:
    return json.dumps({
        "outcomes": [
            {"scenario": "Baseline", "summary": "Success"},
            {"scenario": {"Mutant": missed()}, "summary": summary},
        ]
    })


def test_mutation_runs_cargo_mutants_without_the_shell_files(
    release: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = context(release)
    _ = shell_files(given).write_text('["app/src/main.rs"]', encoding="utf-8")
    monkeypatch.setenv("MUTANTS", json.dumps([missed()]))
    monkeypatch.setenv("OUTCOMES", outcomes("CaughtMutant"))
    assert ran(given, "mutation") == Verdict("passed")
    options, output = mutants_call(release)
    assert options == (
        f"+nightly mutants --config {STANDARDS}/packages/rust/config/mutants.toml"
        " --profile test --test-tool nextest --exclude app/src/main.rs"
    )
    assert Path(output).parent == Path(given.logs)
    assert recorded(release, "proptests") == ("32",)
    assert (
        last_call(release)
        == "+nightly mutants --workspace --no-config --list --json"
    )
    monkeypatch.setenv("OUTCOMES", outcomes("MissedMutant"))
    monkeypatch.setenv("MUTANTS_STATUS", "2")
    survived = ran(given, "mutation")
    assert (survived.status, survived.findings) == (
        "failed",
        (Finding("cargo-mutants:missed", MISSED_NAME, MISSED_FILE),),
    )
    assert "app/src/main.rs: replace main with ()" in log(given, "mutation")
    monkeypatch.setenv("OUTCOMES", outcomes("Timeout"))
    monkeypatch.setenv("MUTANTS_STATUS", "3")
    assert ran(given, "mutation").findings == (
        Finding("cargo-mutants:timeout", MISSED_NAME, MISSED_FILE),
    )
    monkeypatch.setenv("MUTANTS_STATUS", "4")
    assert ran(given, "mutation") == Verdict("failed")
    assert "mutants --workspace" not in last_call(release)


@pytest.mark.usefixtures("nextest")
def test_mutation_keeps_the_project_s_own_config_and_profile(
    release: Path,
) -> None:
    given = context(release)
    write(release, {"Cargo.toml": "[profile.mutants]\ninherits = 'test'\n"})
    _ = ran(given, "mutation")
    options, _ = mutants_call(release)
    assert options == (
        f"+nightly mutants --config {STANDARDS}/packages/rust/config/mutants.toml --test-tool nextest"
    )
    write(release, {".cargo/mutants.toml": ""})
    _ = ran(given, "mutation")
    options, _ = mutants_call(release)
    assert options == "+nightly mutants --test-tool nextest"


def test_mutation_measures_the_shell_files_it_lacks(
    release: Path, decider: Path
) -> None:
    given = context(release)
    assert ran(given, "mutation") == Verdict("passed")
    assert len(recorded(decider, "decisions")) == 1
    options, _ = mutants_call(release)
    assert options.endswith(" --exclude app/src/main.rs")
    _ = shell_files(given).write_text("not json", encoding="utf-8")
    assert ran(given, "mutation") == Verdict(
        "failed", "could not read the shell files"
    )


def test_mutation_skips_without_cargo_or_its_tool_and_fails_when_cargo_cannot_start(
    release: Path,
) -> None:
    given = context(release)
    step = stepped(given, "mutation")
    write(release.parent / "bin", {"cargo": "#!/nonexistent/sh\n"})
    failed = step(given, FrozenList())
    assert failed.status == "failed"
    assert failed.reason is not None
    assert "No such file or directory" in failed.reason
    (release.parent / "bin/cargo").unlink()
    assert step(given, FrozenList()) == NO_CARGO
    (release.parent / "bin/cargo-mutants").unlink()
    assert step(given, FrozenList()) == NO_CARGO
    reinstalled_cargo(release)
    assert step(given, FrozenList()) == cargo_installed(
        "cargo-mutants", "CARGO_MUTANTS"
    )
    reinstalled(release, "cargo-mutants")
    (release.parent / "bin/cargo-nextest").unlink()
    assert step(given, FrozenList()) == NO_NEXTEST
    assert not recorded(release, "calls")


def test_unused_dependencies_runs_cargo_machete_and_skips_without_it(
    release: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = context(release)
    assert ran(given, "unused-dependencies") == Verdict("passed")
    assert last_call(release) == "+nightly machete"
    assert log(given, "unused-dependencies") == "unused: none\n"
    monkeypatch.setenv("MACHETE_STATUS", "1")
    assert ran(given, "unused-dependencies") == Verdict("failed")
    step = stepped(given, "unused-dependencies")
    write(release.parent / "bin", {"cargo": "#!/nonexistent/sh\n"})
    failed = step(given, FrozenList())
    assert failed.status == "failed"
    assert failed.reason is not None
    assert "No such file or directory" in failed.reason
    (release.parent / "bin/cargo").unlink()
    assert step(given, FrozenList()) == NO_CARGO
    (release.parent / "bin/cargo-machete").unlink()
    assert step(given, FrozenList()) == NO_CARGO
    reinstalled_cargo(release)
    assert step(given, FrozenList()) == cargo_installed(
        "cargo-machete", "CARGO_MACHETE"
    )
    assert not recorded(release, "calls")


def test_mutation_keeps_exceptions_for_mutants_it_did_not_run_live(
    release: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = context(release)
    _ = shell_files(given).write_text('["app/src/main.rs"]', encoding="utf-8")
    write(
        release,
        {
            "exceptions.toml": entry("app/src/main.rs", "mutation")
            + entry("app/src/skipped.rs", "mutation")
        },
    )
    monkeypatch.setenv(
        "ELIGIBLE",
        json.dumps([{"file": "app/src/skipped.rs", "name": "skipped"}]),
    )
    assert ran(given, "mutation") == Verdict("passed")
    monkeypatch.delenv("ELIGIBLE")
    assert ran(given, "mutation").status == "failed"
    assert "(app/src/skipped.rs, mutation)" in log(given, "mutation")


RUST_MANIFEST = """\
[package]
name = "fixture"
version = "0.1.0"
edition = "2024"
description = "Fixture crate"
license = "MIT OR Apache-2.0"
repository = "https://github.com/JimLundin/standards"
readme = false
keywords = ["testing"]
categories = ["development-tools"]
publish = false
"""
RUST_LIBRARY = """\
#[must_use]
pub const fn answer() -> i32 {
    7
}
"""
UNWRAPPING_INTEGRATION_TEST = """\
fn parsed(value: Option<i32>) -> i32 {
    value.unwrap()
}

#[test]
fn unwrapping_helper_runs() {
    assert_eq!(parsed(Some(fixture::answer())), 7);
}
"""


def crate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: Mapping[str, str]
) -> Context:
    project = repository(tmp_path, monkeypatch)
    monkeypatch.chdir(project)
    monkeypatch.setenv("STANDARDS_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARGO_TERM_COLOR", "never")
    write(project, files)
    return context(project)


@pytest.mark.skipif(
    not installed(), reason=f"nightly with {CORE_TARGET} isn't installed"
)
def test_core_reuses_the_build_of_an_unchanged_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = crate(
        tmp_path,
        monkeypatch,
        {
            "Cargo.toml": (
                '[package]\nname = "fingerprint_fixture"\nversion = "0.1.0"\n'
                'edition = "2024"\n'
            ),
            "src/lib.rs": "#![no_std]\npub const VALUE: u32 = 1;\n",
            ".gitignore": "target/\n",
        },
    )
    library = ("fingerprint_fixture",)
    checked = "Checking fingerprint_fixture "
    assert ran(given, "core", library) == Verdict("passed")
    assert log(given, "core").count(checked) == 1
    assert ran(given, "core", library) == Verdict("passed")
    assert log(given, "core").count(checked) == 1


@pytest.mark.skipif(
    not installed(), reason="the nightly toolchain isn't installed"
)
@pytest.mark.parametrize("guarded", [False, True])
def test_only_a_crate_wide_cfg_test_lets_a_test_helper_unwrap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, guarded: bool
) -> None:
    clippy = (
        f"{(STANDARDS / 'packages/rust/config/clippy.toml').read_text(encoding='utf-8')}\n"
        "allow-unwrap-in-tests = true\n"
    )
    wrapped = "\n".join(
        f"    {line}" if line else ""
        for line in UNWRAPPING_INTEGRATION_TEST.splitlines()
    )
    test = (
        f"#![cfg(test)]\n\n{UNWRAPPING_INTEGRATION_TEST}"
        if guarded
        else f"#[cfg(test)]\nmod integration {{\n{wrapped}\n}}\n"
    )
    given = crate(
        tmp_path,
        monkeypatch,
        {
            "Cargo.toml": RUST_MANIFEST,
            "clippy.toml": clippy,
            "src/lib.rs": RUST_LIBRARY,
            "tests/integration.rs": test,
            ".gitignore": "target/\n",
        },
    )
    exceptions = ran(given, "exceptions")
    assert exceptions.status == ("passed" if guarded else "failed")
    if guarded:
        assert ran(given, "lint", ("fixture",)) == Verdict("passed")


def test_mutation_mutates_the_selected_packages_and_credits_the_clean_ones(
    release: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = context(release)
    _ = shell_files(given).write_text("[]", encoding="utf-8")
    _ = described(given)
    monkeypatch.setenv("MUTANTS", json.dumps([missed()]))
    monkeypatch.setenv("OUTCOMES", outcomes("MissedMutant"))
    monkeypatch.setenv("MUTANTS_STATUS", "2")
    verdict = ran(given, "mutation", ("core", "app"))
    assert (verdict.status, verdict.passed) == ("failed", ("core",))
    options, _ = mutants_call(release)
    assert " --package core --package app " in f"{options} "
    assert unit(given, "mutation").scope == "packages"


def analyzer_installed() -> bool:
    listed = printed(
        (
            "rustup",
            "component",
            "list",
            "--toolchain",
            "nightly",
            "--installed",
        ),
        ".",
    )
    return any(line.startswith("rust-analyzer") for line in listed.splitlines())


UNUSED_LIBRARY = """\
pub fn only_tests() -> u8 { 1 }
pub struct Inner { pub shown: u8, pub hidden: u8 }
pub fn make() -> Inner { Inner { shown: 1, hidden: 2 } }
pub enum Mode { Loud, Quiet }
pub fn mode(quiet: bool) -> Mode { if quiet { Mode::Quiet } else { Mode::Loud } }
pub trait Speak { fn speak(&self) -> u8; }
pub trait Other { fn other(&self) -> u8; }
pub struct Dog;
impl Speak for Dog { fn speak(&self) -> u8 { 3 } }
pub struct Wrap(pub u8);
macro_rules! getter {
    ($t:ident) => { impl $t { pub fn get(&self) -> u8 { 0 } } };
}
pub struct First;
pub struct Second;
getter!(First);
getter!(Second);
macro_rules! helpers { () => { pub fn helper() -> u8 { 0 } }; }
pub mod one { helpers!(); }
pub mod two { helpers!(); }
"""
UNUSED_APP = """\
use lib_a::Speak as _;
struct Cat;
impl lib_a::Other for Cat { fn other(&self) -> u8 { 5 } }
fn bound<T: lib_a::Speak>(_: &T) {}
fn main() {
    bound(&lib_a::Dog);
    let inner: lib_a::Inner = lib_a::make();
    let loud = matches!(lib_a::mode(false), lib_a::Mode::Loud);
    let _ = lib_a::Wrap(4);
    let _ = (inner.shown, loud, lib_a::Dog.speak(), Cat);
    let _ = lib_a::First.get() + lib_a::Second.get();
    let _ = lib_a::one::helper() + lib_a::two::helper();
}
"""


@pytest.mark.skipif(
    not analyzer_installed(),
    reason="nightly with rust-analyzer isn't installed",
)
def test_unused_public_reports_the_planted_items_of_a_real_workspace(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STANDARDS_CACHE", str(root.parent / "cache"))
    edition = 'version = "0.1.0"\nedition = "2024"\n'
    write(
        root,
        {
            "Cargo.toml": (
                '[workspace]\nmembers = ["lib_a", "app", "published"]\n'
                'resolver = "3"\n'
            ),
            "lib_a/Cargo.toml": (
                f'[package]\nname = "lib_a"\n{edition}publish = false\n'
            ),
            "lib_a/src/lib.rs": UNUSED_LIBRARY,
            "lib_a/tests/only.rs": (
                "#[test]\nfn only() { assert_eq!(lib_a::only_tests(), 1); }\n"
            ),
            "app/Cargo.toml": (
                f'[package]\nname = "app"\n{edition}publish = false\n'
                '[dependencies]\nlib_a = { path = "../lib_a" }\n'
            ),
            "app/src/main.rs": UNUSED_APP,
            "published/Cargo.toml": f'[package]\nname = "published"\n{edition}',
            "published/src/lib.rs": "pub fn unused() {}\n",
            ".gitignore": "target\n",
        },
    )
    verdict = ran(context(root), "unused-public")
    assert verdict.status == "failed"
    assert [(found.rule, found.line) for found in verdict.findings] == [
        ("unused-public:only_tests", 1),
        ("unused-public:Inner::hidden", 2),
        ("unused-public:Mode::Quiet", 4),
        ("unused-public:helper", 19),
        ("unused-public:helper", 20),
    ]
    *_, last = verdict.findings
    assert "uses are unknown" in last.message
    assert unit(context(root), "unused-public").tier == "release"


UVX = """\
#!/bin/sh
printf '%s\\n' "$*" >>"$CALLS"
printf '%s' "$PROBED"
exit "${PROBE_STATUS:-0}"
"""


def probing(tools: Path, monkeypatch: pytest.MonkeyPatch, status: str) -> None:
    write(tools.parent / "bin", {"uvx": UVX})
    (tools.parent / "bin/uvx").chmod(0o755)
    monkeypatch.setenv("PROBE_STATUS", status)


def test_slop_reports_each_match_with_its_rules_note(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    probing(tools, monkeypatch, "1")
    match = {
        "file": "core/src/lib.rs",
        "range": {"start": {"line": 0, "column": 0}},
        "ruleId": "pub-field-private-struct",
        "message": "reaches no further",
        "note": "drop the `pub`",
    }
    monkeypatch.setenv("PROBED", f"{json.dumps(match)}\n")
    verdict = ran(context(tools), "slop")
    assert verdict.findings == (
        Finding(
            "slop:pub-field-private-struct",
            "reaches no further; fix: drop the `pub`",
            "core/src/lib.rs",
            1,
        ),
    )
    (call,) = recorded(tools, "calls")
    config = STANDARDS / "packages/rust/config/slop/sgconfig.yml"
    assert f"--config {config.as_posix()} " in call
    assert call.endswith("-- app/src/main.rs core/src/lib.rs")


def test_slop_fails_when_ast_grep_errs(
    tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    probing(tools, monkeypatch, "6")
    monkeypatch.setenv("PROBED", "")
    assert ran(context(tools), "slop") == Verdict("failed")
