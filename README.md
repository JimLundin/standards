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

In CI, a gate run with `STANDARDS_PASSES_BUNDLES` set writes the passes it records to a bundle in that folder instead of pushing them. Each part's job uploads its bundles, and the gate workflow's `passes` job merges them and pushes them to origin with `checks push-passes FOLDER`. That job is the only one whose token can write, and it runs no check or test. Pull requests from this repository push their passes too: a pass holds for any tree with the same key, so `main` and the queue skip a unit a pull request proved only when the unit reads the same files.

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
checks gate typescript commit packages/typescript/config/oxlint-plugins
checks gate typescript commit packages/typescript/config/measure
checks gate python commit --checks=workflows,doc-links,glossary,mode,parts .
```

Changes land on `main` only through the queue: push the branch to `queue/<name>`. The branch's own Queued workflow merges `main` into it when it doesn't contain `main` yet, pushes that merge back to `queue/<name>`, and gates the result with the branch's own `gate.yml`, so a change to how the gate runs gates itself. Branches gate in parallel. When a gate passes, the Queue workflow on `main` fast-forwards `main` to the branch if it still contains `main`, and otherwise runs Queued on the branch again to merge the newer `main` and gate it. A merge that conflicts, or that GitHub refuses because `main` changed a workflow file, fails the gate: merge `main` into the branch and push it again. A branch that fails is deleted, with the failure in the run's summary and on the pull request whose head is `<name>`. Pull requests and the queue run `commit`, `step` and the `release` tier's `mutation` units, so only the modules and packages a change touches are mutated, and a surviving mutant fails before `main`. `main` runs the whole `release` tier.

Every rule in a package's catalog has a failing and a passing case, and the package's tests fail when one is missing. The Python cases are in `packages/python/tests/cases.py`. The `python-rule-cases` suite lays each case over `python/examples/tally`, runs the unit that enforces the rule, and compares the findings. The Python cases also cover the rules every package shares (`comment`, `record-format`, `mode`, `shell-script`, `yaml-config`, `parts`, the workflow rules and drift), so those units report each finding with its rule, path and line. `mutation` has no case yet. The TypeScript cases are in `packages/typescript/tests/cases.py`, and the `typescript-rule-cases` suite lays them over `packages/typescript/config/fixtures/compliant`. A case names the tier its unit runs at, which is `commit` unless it says otherwise.

Each language's `slop` unit runs ast-grep rules, one rule per file in a `rules` folder beside its `sgconfig.yml`, with its cases in `tests/<id>-test.yml`: Python's in `packages/python/src/standards_python/config/slop/`, Rust's in `packages/rust/config/slop/` and TypeScript's in `packages/typescript/config/slop/`. A rule has `severity: error`, a `message` that names what is wrong and a `note` that names the shape to write instead, which the finding prints as its fix. A finding's rule is `slop:<id>`. Python's `packages/python/src/standards_python/config/slop-core/` holds the rules for the core alone, and the unit runs them over the core's files. The TypeScript unit runs a `tsx` twin of each rule over the .tsx files, generated from the rule when it runs. Each package's `checks.toml` runs `ast-grep test` over its rules' cases.
