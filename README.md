# Standards

Shared tool configuration and checks that hold Python, Rust and TypeScript projects to one design: a pure **core** of data and pure functions, and a thin **shell** that performs the effects and calls it. [PRINCIPLES.md](PRINCIPLES.md) says why; [GLOSSARY.md](GLOSSARY.md) defines the terms. A project pins a commit of this repository.

## Running

Install [uv](https://docs.astral.sh/uv/). `tools.env` pins every tool; the gate names the install command for any that is missing or at the wrong version.

```bash
uv run --frozen -q --all-packages --project /path/to/standards/checks python -I -m checks gate <language> [tier] [project]
```

Tiers are cumulative: `commit` (static checks), `step` (adds tests) and `release` (adds mutation testing, coverage, duplication and volume). `step` and `release` run only in CI unless `STANDARDS_LOCAL_TIERS=1`. `--help` lists the options.

## Recorded passes

A pass is recorded as a git note keyed by everything the check reads, so an unchanged unit is not run again. `--verify-plan` reports what still needs to run, and `--verify` fails a commit without a pass for every unit.

In CI, a gate run with `STANDARDS_PASSES_BUNDLES` set writes the passes it records to a bundle in that folder instead of pushing them. The gate workflow runs one job per set of toolchains that parts declare, and each job runs `checks gate-all queue` or `checks gate-all main` on its parts with `--toolchains`. Each job uploads its bundles, and the `passes` job merges them and pushes them to origin with `checks push-passes FOLDER`. That job is the only one whose token can write, and it runs no check or test; `gate / verdict` waits for it, so the merge queue's passes are on origin before its tree reaches `main`.

`checks summary [FILE]` reads a gate's JSON Lines from a file or stdin and prints the units counted by status, each failing unit with its reason and fix, the findings per rule and per scope, and the ten slowest units.

A unit's key hashes its language, check and scope, the toolchain and the check's tool versions, the project files the unit reads, and the parts of this repository its code reaches: the files of the core (`checks`) and of the package that owns the unit (`packages/<language>`, with its `config`) that aren't Python modules or tests, and only the modules of their `src` folders that the unit's code reaches through static imports. That code starts at the runner, the package's gate, the modules that define the unit's functions, and the project's own Python files, since a unit such as `test` runs them; a suite's code starts at all of them but the unit's functions. A project test that imports `importlib`, `subprocess` or `runpy`, calls `__import__`, names `-m`, or doesn't parse, counts as reaching every module. An edit to a module that none of these reach, to a test of the core or the package, or anywhere else in the standards, such as another language's package, leaves the key unchanged. A suite that reads files outside its project names them in `reads`, as globs from the repository root, and its key holds those files too: `python-rule-cases` reads `python/examples/tally` and `packages/testkit`.

A Python module's `mutation` key holds the module, the project files that aren't tests, and only the test files whose static imports reach it, followed through the project's own modules and the sources of its path and workspace dependencies. Every `conftest.py` counts as imported by every test. A test that imports `importlib`, `subprocess` or `runpy`, calls `__import__`, names `-m`, or doesn't parse, counts as reaching every module, so its edit reruns them all. An edit to one test file reruns only the modules it reaches.

A Rust package's `mutation` key holds the package, the workspace packages it depends on, and the files no package owns. `cargo mutants` runs once, with a `--package` for each package without a recorded pass, and a package passes when it owns no surviving mutant. A TypeScript workspace package's `mutation` key holds its own scripts, the scripts of the workspace packages it depends on through the `dependencies`, `devDependencies` or `peerDependencies` of a package.json, and every file that isn't a script or a package's incremental results. Stryker runs once and mutates only the packages without a recorded pass, a package passes when it owns no surviving mutant, and each package keeps its incremental results in reports/stryker-incremental-&lt;folder&gt;.json, with each `/` in its folder written as `-`. Without workspaces, or with a kept oxfmt config, TypeScript `mutation` is one unit for the project and keeps reports/stryker-incremental.json.

## Adopting

Copy configs from `packages/python/src/standards_python/config/`, `packages/rust/config/` or `packages/typescript/config/`; a project's copy overrides the standard's but may not be weaker. Add `exceptions.toml`, `GLOSSARY.md`, and a `checks.toml` for the project's own suites. Markdown may live only in a docs folder, a fixed set of root files such as `README.md` and `GLOSSARY.md`, and each part's own README; a `[docs]` table with `folder` and `files` in `checks.toml` changes the first two. Configuration is TOML: YAML may live only in GitHub's workflows and composite actions and in the folder of an ast-grep `sgconfig.yml`, and a `yaml-config` exception covers any other file whose tool reads only YAML. `python/examples/tally` is a small project written to the standard.

Packages are core unless declared otherwise: in Rust `layer = "shell"` under `[package.metadata.standards]`, in TypeScript `"standards": { "layer": "shell" }` or `"ui"`, in Python by the import-linter layers contract.

## This repository

Each part is a `[[part]]` in `checks.toml`, gated on its own (`checks gate-all commit` runs them all):

```bash
checks gate python commit checks
checks gate python commit python/ordered
checks gate python commit python/examples/tally
checks gate python commit packages/python
checks gate python commit packages/testkit
checks gate python commit packages/rust
checks gate python commit packages/typescript
checks gate rust commit packages/rust/measure
checks gate typescript commit packages/typescript/config
checks gate typescript commit packages/typescript/config/measure
checks gate python commit --checks=workflows,doc-links,glossary,mode,parts .
```

Changes land on `main` only through GitHub's merge queue: open a pull request and add it to the queue. The queue gates each pull request merged onto `main` and the pull requests ahead of it, and merges it only when `gate / verdict` passes; a pull request whose merge fails is taken off the queue. A pull request runs no gate of its own: its author proved it locally, and the merge queue proves the merged result once. The merge queue runs `commit`, `step` and the `release` tier's `mutation` units, so only the modules and packages a change touches are mutated, and a surviving mutant fails before `main`, then verifies a pass for each of them. `main` has the merge group's tree, so it verifies those passes with `--verify`, fails on any unit without one, and runs only the rest of the `release` tier.

Every rule in a package's catalog has a failing and a passing case, and the package's tests fail when one is missing. The Python cases are in `packages/python/tests/cases.py`. The `python-rule-cases` suite puts each case's files over those of `python/examples/tally`, calls the rule's function on them in process, and compares the findings. The Python cases also cover the rules every package shares (`comment`, `record-format`, `mode`, `shell-script`, `yaml-config`, `parts`, the workflow rules and drift), so those units report each finding with its rule, path and line. `mutation` has no case yet. The TypeScript cases are in `packages/typescript/tests/cases.py`, and the `typescript-rule-cases` suite puts them over `packages/typescript/config/fixtures/compliant`. A rule that judges an external tool's output (ruff, ast-grep, actionlint, oxlint, knip, `typescript-measure`) reads it from the case: the output that tool gave on the case's files, kept in `packages/python/tests/recorded` and `packages/typescript/tests/recorded`.

Each case keeps its recording in one JSON file: every tool output the gate wrote for the case's unit, with its exit status, and the version of each tool that made it. A package's tests fail when a recorded version differs from `tools.env`. To re-record, run the recorder in the package, `cd packages/typescript && uv run --frozen -q python -m tests.record` or the same in `packages/python`. It runs the gate on each case's files and writes the outputs back; name cases' records to re-record only those. Recording the TypeScript cases needs Node and `typescript-measure`, and the standards' files must not change while it runs.

`packages/typescript/tests/behaviours.py` holds more TypeScript cases, one per behaviour of a rule or an exception beyond the catalog's pair, and the `typescript-rule-cases` suite judges them in process the same way, in `packages/typescript/tests/test_rule_behaviour.py`. The `typescript-fixtures` suite runs the whole gate only for a compliant and a failing tree of each tier, the shared tool install, and recorded passes.

Each language's `slop` unit runs ast-grep rules, one rule per file in a `rules` folder beside its `sgconfig.yml`, with its cases in `tests/<id>-test.yml`: Python's in `packages/python/src/standards_python/config/slop/`, Rust's in `packages/rust/config/slop/` and TypeScript's in `packages/typescript/config/slop/`. A rule has `severity: error`, a `message` that names what is wrong and a `note` that names the shape to write instead, which the finding prints as its fix. A finding's rule is `slop:<id>`. Python's `packages/python/src/standards_python/config/slop-core/` holds the rules for the core alone, and the unit runs them over the core's files. The TypeScript unit runs a `tsx` twin of each rule over the .tsx files, generated from the rule when it runs. Each package's `checks.toml` runs `ast-grep test` over its rules' cases.
