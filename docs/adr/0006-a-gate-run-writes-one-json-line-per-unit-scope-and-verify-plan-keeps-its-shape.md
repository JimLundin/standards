# A gate run writes one JSON line per unit scope to stdout, and `--verify-plan` keeps its shape

The Python gate reports a run as typed records and prints no summary text. Each scope of each unit that the run reaches gives one `UnitResult`, written to stdout as one JSON line when the unit finishes. One `RunResult` line closes the stream. The bash gate already works at this grain underneath its one line per check: `lib.sh` keys, records and verifies a pass per scope (`keys["$check $scope"]`, the note `"$language $check $scope"`), and a failed package check still records the packages `checks passed` clears. A record per scope says that directly, so a reader needs no `unproven a b; 3 passed (recorded)` suffix to learn which packages ran.

Results go to stdout because the bash gate's stdout carried the summary lines, which are gone, and a caller that runs the gate, an agent or a CI step, reads stdout first. A stream also shows progress during a five-minute run and keeps the finished units if the run is killed. A `results.jsonl` in the log folder would be a second contract with the same content; a caller that wants a file redirects stdout. Tool output still goes to one log per unit, and stderr carries only diagnostics of the runtime itself, such as "passes not pushed to origin" and Git's own message when a fetch of recorded passes fails (ADR 0008).

`--verify-plan` keeps its JSON object, its exit codes and its rule that the two must agree. The `verify-tier` action and other repositories' workflows decode that object today, and its `checks` and `suites` arrays are already the selection a CI job passes back to `--checks` and `--suites`. A `RunResult` stream would make every consumer rebuild that selection. So the plan becomes a pure projection of the run's results, with one source of truth inside the runtime and no change outside it.

```python
type Language = Literal["python", "rust", "typescript"]
type Tier = Literal["commit", "step", "release"]
type Kind = Literal["check", "suite"]
type Status = Literal[
    "passed", "failed", "flaky", "skipped", "recorded", "unproven"
]
type RunStatus = Literal["passed", "failed", "error"]


@closed_record
@dataclass(frozen=True, slots=True)
class Finding:
    rule: str
    message: str
    path: str | None = None
    line: int | None = None


@closed_record
@dataclass(frozen=True, slots=True)
class UnitResult:
    language: Language
    kind: Kind
    unit: str
    scope: str
    key: str | None
    status: Status
    reason: str | None
    fix: str | None
    log: str | None
    seconds: float | None
    findings: Sequence[Finding]
    record: Literal["unit"] = "unit"


@closed_record
@dataclass(frozen=True, slots=True)
class RunResult:
    tier: Tier
    status: RunStatus
    errors: Sequence[str]
    logs: str
    record: Literal["run"] = "run"
```

```json
{"language":"rust","kind":"check","unit":"unused-dependencies","scope":".","key":"3f9c…","status":"skipped","reason":"cargo-machete not installed","fix":"install cargo-machete","log":null,"seconds":null,"findings":[],"record":"unit"}
{"tier":"commit","status":"passed","errors":[],"logs":"/tmp/tmp.Xk2","record":"run"}
```

## Consequences

- The statuses are the six outcomes `lib.sh` has today, under full words. `passed` is `ok`. `failed` is `FAIL`. `flaky` is `flaky`: the unit passed and a test listed as flaky passed on its retry. `skipped` is `skip`, and it has the two meanings bash has. With a `fix`, the unit could not run on this machine: `reason` names what is missing and `fix` what to install. Without a `fix`, the project has nothing for the unit to check, such as "no uv.lock", which is bash's `reported line … skip`. `recorded` is `ok passed (recorded)`: the key has a recorded pass and nothing ran. `unproven` is the `FAIL no recorded pass of …` line of `--verify`: the key has no recorded pass and nothing ran. In CI a unit that cannot run is `failed` with the same `reason` and `fix`, as `skipped()` does it today; a `skipped` result without a `fix` stays `skipped` there.
- `passed`, `flaky`, `recorded` and `skipped` leave the run `passed`. `failed` and `unproven` make it `failed`. The run is `error` when the runtime could not plan it or key it: an unknown check, a suite the tier lacks, unreadable passes, inputs that cannot be fingerprinted. Each such problem is a string in `errors`; bash reported them as failures of pseudo-units named `units` and `suites`, which no record now imitates. The exit code is 0, 1 or 2 in that order, in every mode. Bash exits 1 for some of these errors outside `--verify-plan`; they now exit 2.
- A usage error is argparse's: a message on stderr, exit 2 and no record.
- `unit` replaces the proposal's `check`, and `kind` is new. A suite is not a check, the plan already calls the field `unit`, and `--checks` and `--suites` take the name by kind. A check's `scope` is `.` or a package; a suite's `scope` is its own name, as in the plan's `missing` records today.
- `key` is the unit key of the scope. It is `null` out of git, where nothing is keyed, and for a unit whose result the gate declares as a verdict (ADR 0005), which is never keyed. The second key a pass may be recorded under, the `@sources` proof, is a detail of recording and appears in no record.
- `reason` is set when a unit did not run and that needs explaining: every `skipped`, `failed` in CI for a missing tool, and a result the gate declared as a verdict, such as `passed` for "no libraries". `fix` is set only beside a `reason`, when the cause is the machine. The step or the declaration gives both in its `Verdict` of ADR 0005, and the runtime copies them. `log` and `seconds` are set exactly when the unit ran. `log` is an absolute path in the folder `logs` names.
- A check of packages runs once, so its scopes share one `log` and one `seconds`, the time of the shared run. A reader that totals time counts each `log` once.
- Only units the run reaches give records. A check outside `--checks`, a unit the gate leaves out of its list because the project has nothing for it, and every unit under `--affected` give none. `--affected` stays a listing on stdout, one package or suite a line, and writes no records, because it reports what a run would check, not what one found.
- `--verify` writes the same stream with only `recorded` and `unproven` units, and the units declared as a verdict, which report as they do in a run. A run status of `passed` there is the plan's `proven`.
- With `--verify-plan`, stdout carries only the plan object and no record is written. `VerificationPlan` and `MissingPass` keep their fields, `-` still stands for an absent key, the arrays are still empty for `proven` and `error`, and `verify-plan validate` and `verify-plan github` are untouched. `verify-plan emit`, which reads NUL-separated fields from bash, is replaced by a function from the `unproven` results to the plan. The README's "sends the human summary to stderr" goes, since there is no summary.
- `findings` is always a list. Every rule that `checks` runs in process fills it, with `rule` the name an `exceptions.toml` entry would use, `path` relative to the project in POSIX form and `line` counted from 1. A unit that runs an external tool fills it only when it is declared as a step that decodes the tool's machine-readable report; a unit declared as a plain command has none (ADR 0005). Otherwise the list is empty and `log` is the evidence, so a `failed` result with no findings means "read the log". No output is matched with a regex to fill a record. Adding a decoder later changes no schema.
- This milestone carries over the decoders the gate already has for JSON reports. `flaky` and the crediting of failures to packages must come from such a report, since they decide a status. Counts, slowest tests and mutation scores are #264's to ask for, with the decoders they need.
- The records are core data in `plan/results` of ADR 0007, with the `Tier`, `Language` and `Finding` that ADR 0005 uses. `Finding` is defined in `base/values` beside `Outcome`, as `Language` is in `base/sides`, because the rules fill `Outcome.findings` with it and a rule cannot import `plan`; `plan/results` imports it from there (amended with #286). A function in `runtime/stream` writes them, and the projection to the plan is a pure function in `plan/verification`. Sequence fields are typed `Sequence` and built as tuples, as `VerificationPlan` is, because `decode_json` cannot build a schema for `ordered.FrozenList`. The `record` field lets a consumer decode a line as `UnitResult | RunResult`, and `closed_record` makes an unknown field an error, so a field added later is a visible contract change.
- `summary.txt` and the closing `tier: …, logs: …` line go. The run line carries both values.

## Open for sign-off

- Stdout only, with no `results.jsonl` in the log folder. A CI job that uploads the log folder as an artifact would get the results for free with the file.
- `--verify-plan` keeps its own shape instead of becoming the result stream. Converging later costs every consumer a change; keeping it costs one projection function.
- One record per scope rather than one per unit with a list of scopes. A workspace of 30 packages gives 30 lines per package check.
- `unit` and `kind` in place of the proposed `check`, and `fix` as its own field where bash joins it to the reason.
- External tools owe findings only where a step decodes a report, and this milestone adds none beyond what the gate already decodes. Requiring findings from all nine tools the issue names would grow the milestone by nine decoders.
- Planning errors exit 2 in every mode, where bash exits 1 for some of them outside `--verify-plan`.
