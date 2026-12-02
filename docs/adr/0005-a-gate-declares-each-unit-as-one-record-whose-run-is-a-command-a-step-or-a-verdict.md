# A gate declares each unit as one `Unit` record, whose `run` is a command, a step or a verdict

A language gate is a module that answers five questions for the runtime: its toolchain, its packages, its generated inputs, its pinned tools and its units. A unit is one frozen record. Everything the runtime plans with is data on that record: the tiers that run it, its scope, and what its key holds. Only `run` differs between units, and planning never reads it, so `run` is one field holding one of three things and there is one kind of unit. Two unit kinds would repeat every other field and make each planning function match on a kind it has no use for.

The record was checked against every unit the three bash gates run. The proposal in #265 could not express several things that `lib.sh` and the `check.sh` scripts do today, and each one below is a field or a gate member because of a unit that needs it. The keys must stay byte-equal to the bash gate's, so that the passes recorded on main still prove the tree. That rules out tidying the key's layout here, and it is why two fields are functions that return a string for a fixed place in the key.

```python
type Scope = Literal["project", "packages"]
type Side = Literal["sources", "tests"]
type Fingerprint = Callable[[Context], str | None]


@dataclass(frozen=True, slots=True)
class Command:
    argv: FrozenList[str]
    env: FrozenOrderedDict[str, str] = field(default_factory=FrozenOrderedDict)
    cwd: str = "."


@dataclass(frozen=True, slots=True)
class Verdict:
    status: Literal["passed", "failed", "flaky", "skipped"]
    reason: str | None = None
    fix: str | None = None
    findings: FrozenList[Finding] = field(default_factory=FrozenList)
    passed: FrozenList[str] = field(default_factory=FrozenList)


type Step = Callable[[Context, FrozenList[str]], Verdict]


@dataclass(frozen=True, slots=True)
class Sources:
    host: str
    available: Callable[[Context], bool]
    proven: Callable[[Context], bool]


@dataclass(frozen=True, slots=True)
class Unit:
    check: str
    tier: Tier
    scope: Scope
    run: Command | Step | Verdict
    last: Tier = "release"
    tools: FrozenList[str] = field(default_factory=FrozenList)
    version: Fingerprint | None = None
    side: Side | None = None
    paths: FrozenList[str] = field(default_factory=FrozenList)
    inputs: Fingerprint | None = None
    packages: FrozenList[str] = field(default_factory=FrozenList)
    sources: Sources | None = None


@dataclass(frozen=True, slots=True)
class Tool:
    pin: str
    version: Command
    install: str


class Gate(Protocol):
    language: Language

    def toolchain(self, context: Context) -> str: ...
    def packages(self, context: Context) -> FrozenOrderedDict[str, str]: ...
    def generated(self, context: Context) -> str | None: ...
    def tools(self, context: Context) -> FrozenList[Tool]: ...
    def units(self, context: Context) -> FrozenList[Unit]: ...
```

`Tier`, `Language` and `Finding` are those of ADR 0006, each defined once: `Tier` in `plan/results`, `Language` in `base/sides` and `Finding` in `base/values`. `Context` is a frozen record that holds the project root, the standards root, the pins of `tools.env`, the `Snapshot` of ADR 0008 for the project, the log folder and the `--duplication-base` commit. It holds no tier and no flag, so a gate cannot branch on either.

## Consequences

- The records above, `Context` and the `Gate` protocol are plain data and live in the core, in `plan/declaration` of ADR 0007, where the planning functions read them. The gate modules in `gates` build them, and the steps and fingerprint functions they name are shell functions in `gates`. `plan` does not import `gates`: a record only holds the functions it was given.
- `tier` is the lowest tier that runs the unit and `last` the highest. `last` exists because all three gates run `test` at step only and `test-release` at release; "the lowest tier" alone would run `test` twice at release. The runtime selects by tier, and the gate declares the units of every tier in one list.
- `scope` is `project` for a unit keyed and recorded under `.`, and `packages` for a unit that runs once over the workspace and is keyed and recorded per package. `packages` on the unit names the packages it covers, and empty means all of them: Rust's `core` and `api` cover only the libraries. A step receives the selected packages, those without a recorded pass, and an empty list for a project unit.
- `Gate.packages` gives each package scope the fingerprint of the files its checks read. Rust builds it from cargo metadata with the planning function that exists (`package_inputs`), TypeScript from its format scopes (`format_inputs`), and Python returns none. TypeScript declares `format` as a `packages` unit when it has format scopes and as a `project` unit otherwise, which is the branch `typescript/check.sh` takes between `batch format` and `unit format`.
- `run` as a `Command` is an argv with extra environment and a folder relative to the project. The runtime runs it with one log; exit 0 is `passed`, anything else `failed`, with no findings. It fits ruff format, pytest, basedpyright, `cargo fmt`, `cargo test --doc`, cargo-machete, jscpd and scc.
- `run` as a `Step` is a function in the shell layer, and it replaces bash's named functions. A step is used wherever the gate branches, prepares a config, redirects a report or decodes one: ruff's stale-exception probe, clippy over the workspace, the Stryker and knip configs. A unit that owes findings from a tool's report (ADR 0006's "decoder") is a step, and `Command` gets no decoder field.
- A `Verdict` is the part of ADR 0006's `UnitResult` that only the unit knows. The runtime adds the language, the kind `check`, the name (`Unit.check` becomes `UnitResult.unit`), the scope, the key, the log and the time, and writes one result per scope. `status`, `reason`, `fix` and `findings` pass through unchanged.
- `Verdict.passed` lists the selected packages that passed although the step failed. The runtime records those, as `batch` does today with `checks passed`. The step fills it from the tool's report, since which packages cargo reached is the tool's knowledge.
- A `skipped` verdict with a `fix` means the unit cannot run on this machine, and the runtime fails it in CI, as `skipped()` does. Without a `fix` it means the project has nothing for the unit to check, and CI passes it, as `reported line … skip` does.
- `run` as a `Verdict` declares a result the gate knows before anything runs: `types` skipped for "no uv.lock", `workflows` skipped for "no workflows in .github/workflows", `doc-links` skipped for "no Git worktree", Rust's `core` passed for "no libraries" or failed when cargo metadata fails. Such a unit is never keyed, looked up or recorded, and reports the same under `--verify`, as `reported` does.
- A fact about the project is declared as a verdict; a fact about the machine is reported by the step when it runs. vitest missing from `node_modules`, mutmut without `os.fork` and a missing `rust-decisions` are therefore step results. A dry run calls no step, so `--verify` still answers from the recorded passes on a machine without the tools, which the bash gate guarantees with `dry ||`. For a `Command` the runtime does the same check on `argv[0]`. No `needs` field replaces `tools_of`.
- A unit with nothing to check that bash prints no line for is left out of the list: `unused` without sources, `imports` without contracts, TypeScript's `types` without a `tsconfig.json`, Rust's `doctest` without a library.
- Check names are unique in a gate's list. `--checks` accepts the names the list declares at any tier.
- The key keeps the layout of `checks.core.units.key` (`plan/units` after the move of ADR 0007): language, check, scope, standards tree, toolchain, the tool field, the inputs, then the gate's generated inputs. `Gate.toolchain` is taken once per run. The runtime calls `Gate.packages`, `Gate.generated` and the units' fingerprints at each keying and again before it records a pass, so a pass is recorded only under a key that still holds. A fingerprint that returns `None` could not be taken, and the run ends as an error of ADR 0006.
- `tools` names the `tools.env` pins the unit runs. The tool field of the key is their versions joined with commas in the declared order, which reproduces `--tool=lint=$OXLINT,$OXLINT_TSGOLINT,…`. An empty result leaves the field out.
- `version`, when set, gives the tool field instead. Four units need it: Rust's `test` (`nextest 0.9.152` or `test 0.9.152`, by the runner installed), `duplication` (the jscpd pin and the base commit), `doc-links` and `glossary` (the worktree listing of a project in a subfolder) and `mode` (the index, worktree and `exceptions.toml` fingerprint).
- `side` leaves the other side's files out of the key, as `--side=` does. Python's `unused` is `sources` and `unused-tests` is `tests`. The rule that pairs the two when `exceptions.toml` mixes them stays in planning.
- `paths` stays on the record, and it narrows: the key reads only the tracked files that match, and an empty list means the whole project. The issue calls them "extra key inputs", but `read_by_globs` replaces the listing with them. `workflows` reads `.github/**` and `exceptions.toml`; `mode` reads `exceptions.toml`. They cannot move into the step, because a key must be computed where no step runs.
- `inputs`, when set, gives the inputs field instead of the listing's fingerprint, for inputs that globs and a side cannot say. Rust's `format` and `shell-share` leave out the files a suite owns, and TypeScript's `format` adds the project's own oxfmt config. The gate builds the string with the planning functions `fingerprint` and `digest`.
- `sources` gives a unit a second key under the scope `@sources`, which TypeScript's `api`, `shell`, `shell-share` and `entry` have today. `host` is the platform and case sensitivity in that key. The unit is proven by a pass under it when `available` holds, and its pass is also recorded under it when `proven` holds. The two functions are bash's `unit_source_available` and `unit_source_proof`.
- `Gate.generated` is bash's `unit_input_key`: a fingerprint added to every key of the gate, suites included. Only TypeScript sets it, from `STANDARDS_TYPESCRIPT_GENERATED`; the others return an empty string, which adds nothing.
- `Gate.tools` replaces the `pinned` calls. `version` prints the installed version and `install` is the fix, with `{}` for the pin. A probe that cannot start or fails means "not installed", which is left to the unit. The runtime checks a tool when a unit of the run's tier names its pin, or when no unit names it, such as Node and sccache. It checks uv and Python itself.
- The shared units (`exceptions`, `workflows`, `doc-links`, `glossary`, `mode`, `duplication`, `volume`) are functions in `gates/shared.py` that return `Unit` records. Each gate places them in its own list, because TypeScript's `exceptions` runs its own step and the scan units take the gate's languages and extensions. `duplication` declares `tier="commit"` when the context has a base commit and `"release"` otherwise.
- Units run one at a time in the declared order. Steps share work through files in the log folder and make what they need when it is absent: the TypeScript measure units share one measurement, and Rust's `mutation` reads the shell files that `shell` wrote. The record declares no dependency between units.
- A suite is not a `Unit`. A project declares it in `checks.toml`, its key is built from its command and triggers, and `checks.core.suites.Suite` (`plan/suites` after the move) stays its record. Its result is a `UnitResult` of kind `suite`. The runtime runs both through the same lookup, verify and record path.
- These records are never written out, so they use the `ordered` types like their neighbours, where ADR 0006's records use `Sequence` for the decoder's sake.

## Open for sign-off

- `Verdict` as a third form of `run`. The alternative is a step that returns it, but then `--verify` reports "no uv.lock" as an unproven unit.
- Two meanings of `skipped`, told apart by `fix`, which ADR 0006 carries as a field of `UnitResult`. "no uv.lock" and "no workflows" stay visible as `skipped` results that CI passes, where a unit the gate leaves out of its list gives no record.
- A unit left out of the list is unknown to `--checks`. Bash accepts `--checks=imports` on a project without contracts and runs nothing; this makes it an unknown check.
- A pinned tool is checked only when a unit of the run's tier names it. Bash checks cargo-nextest's version at commit although no commit unit runs it.
- Byte-equal keys, kept by the `version` and `inputs` functions. Taking one run without recorded passes would let both become plain data with a simpler key layout.
- `last` on the unit rather than a tier in the context. The context would be one field shorter to declare, but a gate could then hold tier logic.
