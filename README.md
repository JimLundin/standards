# Standards

Shared tool configuration and checks that hold Python, Rust and TypeScript projects to one design: a pure **core** of data and pure functions, and a thin imperative **shell** that performs the effects and calls it. `GLOSSARY.md` defines the terms.

`PRINCIPLES.md` lists the principles every rule serves, with a table of each language's rules for each, and `COMPROMISES.md` the rules a reviewer applies in part. A project pins the commit of this repository it uses.

## Install

The gates live in `checks`, a uv project, so every language needs [uv](https://docs.astral.sh/uv/). `tools.env` pins every tool the gates run. An installed tool at another version than its pin stops the gate before any unit runs, naming the command that installs the pin. A unit whose tool is missing is skipped with a reason that names the tool and its fix, and every other unit still runs. In CI (`CI` set, as GitHub Actions sets it), and at `step` and `release` wherever they run, such a skip fails, so no tree passes a landing with a unit that didn't run.

Two tools are built from this repository. Install `rust-decisions` with `cargo install --locked --path packages/rust/measure`, and `typescript-measure` with `npm ci --prefix packages/typescript/config/measure && npm install -g ./packages/typescript/config/measure`. The TypeScript gate installs its npm tools itself, from `packages/typescript/config/tools/package-lock.json`, into a cache folder (`STANDARDS_CACHE` overrides its place).

## Running the gate

```bash
uv run --frozen -q --project /path/to/standards/checks python -I -m checks gate <language> [tier] [options] [project]
```

This README writes that as `checks gate <language> <tier> <project>`; `checks gate --help` lists the options. The tiers are cumulative:

- `commit`, the default: exceptions, workflows, doc links, glossary, script modes, declared parts, format, lint, types and the structural checks of the language.
- `step` adds the tests.
- `release` adds mutation testing, the full test run with coverage, duplication and volume.

`step` and `release` run only in CI. On a machine the owner allows them on, set `STANDARDS_LOCAL_TIERS=1`.

`step` and `release` print their plan before their first unit: a `plan:` line for each unit, recorded or to run with its last passing duration and its budget, and then the number of units to run and the sum of their durations. `--plan` prints the plan of any tier and runs nothing. A passing unit's duration is kept in the standards' cache by the project's origin. A unit may run 4 times its last duration, no less than 10 minutes and no more than an hour, which is also the budget of a unit with no recorded duration; `STANDARDS_UNIT_BUDGET` sets that ceiling in seconds. A unit past its budget is ended with the processes it started and fails `over budget`.

Each unit is a check over a scope: the project, one package, or for Python mutation testing one module. Python mutation testing runs mutmut once over every module and passes each module with no surviving or unchecked mutant and no stale exception, so its pass is recorded even when another module fails; a failed module lists only its own findings. The gate writes one JSON line to stdout per unit scope as it finishes and a closing line for the run. It exits 0 when the run passed, 1 when a unit failed and 2 when it could not plan the run.

`--checks` runs only the named checks of the tier, and every suite; `--checks=` with no names runs the suites alone. `--suite` and `--suites` run only those suites. `--duplication-base=REV` runs duplication at any tier and fails only on clones absent from that commit, which must be fetched first.

### Reading tool output

A unit's findings come from what its tool writes for programs: JSON (ruff, basedpyright, oxlint, knip, cargo's `--message-format=json`, rustdoc, cargo-mutants, Stryker), JUnit (pytest, nextest), mutmut's `mutants/*.meta` files, and lists of paths one a line (`oxfmt --list-different`, `oxlint --debug=files`, `tsgo --listFilesOnly`). Knip prints its configuration hints only as text, so `packages/typescript/config/knip-hints.mjs` is a knip reporter that writes them as JSON. The standards' own rules return their findings as records and write their log lines from the same values.

Four parsers of human text stay, because their tools give the fact nowhere else:

- `standards_typescript/rules/tool_output.py`, `COMPILED`: tsgo's `error TS…` lines, since tsgo has no machine-readable diagnostics.
- `standards_typescript/rules/typescript_stale.py`, `RULE` and `IMPORT`: oxlint's JSON `code` joins the plugin and rule as `plugin(rule)`, and a restricted import names its module only in the `message`.
- `standards_rust/rules/rust_core.py`, `QUOTED`: clippy's `disallowed_types` names the type only in the message of its JSON diagnostic.
- `rules/python/mutmut.py`: mutmut reports a file it can't parse only as an `Unsupported syntax in <path>` warning in its log, so that file's exceptions are left undecided.

## Recorded passes

A unit's key hashes the check, the standards, the toolchain, its tool pins and the files it reads. A pass is recorded as a git note on `refs/notes/checks`, and a unit whose key has a pass reports `recorded` without running. `--no-cache` runs every unit and still records its passes.

The gate fetches `origin`'s notes, merges them by union and, after a run that recorded a pass, pushes them, retrying when another run pushed first. These three steps use the git CLI, so they use the credentials and configuration your git uses; a project without `origin` keeps its passes local. A failed fetch prints Git's diagnostic as a warning, and stops `--verify-plan`.

A key holds the pin of each check tool, not the version installed, so verifying needs only uv, Python and the language's toolchain (Rust's pinned toolchain, or Node), and no check tool.

- `--verify` runs nothing: it fails each unit of the tier without a recorded pass (`unproven`). A merge queue runs it on the commit it is about to land.
- `--verify-plan` prints only one JSON object for another program: its `status` is `proven` (exit 0), `missing` (exit 1) or `error` (exit 2), and its `checks` and `suites` are the names to pass to `--checks` and `--suites`.
- `--affected` runs nothing: it prints, one a line, the packages and then the suites the tier would run, those without a recorded pass.

`step` and `release` are meant to run in CI on what `--verify-plan` reports missing. Before verifying, install uv, Python and the language's toolchain.

### The `verify-tier` action

`.github/actions/verify-tier` runs `checks verify-tier`, which runs `--verify-plan` on a clean checkout of an exact commit and writes the plan to `$GITHUB_OUTPUT`; its `action.yml` declares its inputs and outputs. Run the `checks` and `suites` it reports, then call it again with `require-passes: "true"`.

## Adopting the standards

Each config file can be copied to its usual place in a project, and the gate uses a project's own copy when it has one. The drift check holds a project's copy to be no weaker than the standard's.

- **Python**: the Python package ships them in `packages/python/config/`: `pyproject.toml` holds the tool settings and an import-linter template whose last layer is the core, `conftest.py` the Hypothesis profiles, and `slop/` the ast-grep slop rules with their tests. `python/ordered` is a package of collections whose iteration order is part of their type; projects copy it or depend on it. Its code is in `ordered.types` and `ordered` itself exports nothing, so every import names the module: `from ordered.types import FrozenList`. `python/examples/tally` is a small complete project written to the standard, with a pure core, a thin shell and their tests; it is a declared part, so every Python rule runs over it and any finding is a false positive.
- **Rust**: the Rust package ships them in `packages/rust/config/`: `Cargo.fragment.toml` (lints), `clippy.toml`, `rustfmt.toml`, `mutants.toml`, `rust-toolchain.toml` and `cargo-config.toml` (as `.cargo/config.toml`). A package is core unless its `Cargo.toml` declares `layer = "shell"` under `[package.metadata.standards]`.
- **TypeScript**: the TypeScript package ships them in `packages/typescript/config/`. Merge its `package.fragment.json` into `package.json`. A project's `oxlint.config.ts` imports the standard's as `#standards/oxlint` and extends it; `.oxfmtrc.json`, `tsconfig.base.json` and `vitest.config.ts` are the other defaults. A workspace package declares its layer in `package.json` as `"standards": { "layer": "core" }`, `"shell"` or `"ui"`, and is core when it declares none; a shell library adds `"library": true`. A project's knip config declares only entry files.
- **Every language**: `exceptions.toml`, a `GLOSSARY.md` for the terms of the project's docs, and `checks.toml` for the project's own suites.

### Suites

A project declares its own checks in `checks.toml` as `[[suite]]` entries: a `name`, a `command` as a list of the program and its arguments (no shell reads it), and `[[suite.when]]` entries of a `tier` with `paths` globs or, in Rust, `packages`. Its key reads the files those name, or the whole project when an entry names neither, and the pins its `tools` list from `tools.env`, which it also receives as environment variables and as `$NAME` in its arguments. `owns = ["web/**"]` gives the suite files no Rust unit keys on.

A suite that generates files for an inner TypeScript gate sets `STANDARDS_TYPESCRIPT_GENERATED` to their project-relative folder before calling `checks gate typescript`, and the gate adds the folder's contents to every key.

### Exceptions

`exceptions.toml` is the only place to relax a check: suppression comments and weakened configs fail. The root `exceptions.toml` shows an entry and lists the rules. An exception that no longer covers a finding fails as stale.

An exception is legitimate only under one of these allowances, and its reason starts with the allowance's name and a colon, then says how the case meets the condition. A reviewer, not a check, holds each entry to it.

- `shell-effect`: `banned-api`, ruff's subprocess rules and Oxlint's `lint/import/no-nodejs-modules`, in a shell file whose job is the effect itself and that holds no logic that could move to the core; or the shell's decoder, the one file that parses the text the shell read into the schemas the core declares and holds no other logic; or a test of the shell that can only run the real program.
- `pure-package`: `PUR001:<package>` or `purity:<module>`, for a package that does no I/O when the core uses it. The reason says what it computes.
- `external-caller`: `unused`, for a name that code outside the project, or a framework by name, reaches. The reason names the caller.
- `interpreter-only`: `mode`, for a script that runs only through its interpreter and must keep its shebang.
- `third-party-shape`: a lint or immutability rule, `api`, `record-format` or `slop:dataclass-count-explosion`, where an API or format the project doesn't own, the standard library and its type stubs included, fixes the shape the rule rejects.
- `loading-convention`: a lint rule or `shell-script`, where a framework or tool loads the file in a way the rule forbids.
- `inherited-signature`: an immutability or lint rule, on a method that overrides one from the standard library or a third-party base and must keep its signature.
- `ordered-implementation`: the immutability rules, in `python/ordered` or a copy of it; and `PUR003` there, for a constructor that takes an `Iterable` as the builtin type's does.
- `equivalent-mutant`: `mutation`, for a file whose only surviving mutants are equivalent; the reason names each.

Anything that only avoids a fix is not an allowance. A new allowance is added here first, and only for a class of case that code the project doesn't own forces.

### Glossary

Under a `**Term**:` entry, `_Avoid_:` lists synonyms separated by commas. The `glossary` unit reports each synonym in the prose of the Markdown and SVG files that share the nearest `GLOSSARY.md`.

## Policy

These are the decisions the checks hold a project to. The gate's findings say how each one is enforced.

- **Core and shell.** The core performs no effects and its public API takes and returns only data: no callbacks, trait objects, iterators or services, so the shell can't hand it an effect. A Rust core library is `#![no_std]` and holds no `Box`, `Rc` or `Arc`.
- **Thin shell.** In Rust, TypeScript and Python, the shell and the UI make few **decisions**, in each function and as a share of the project's. Logic beyond that moves to the core, for the UI to core **view models**. A Python project's core is the bottom layer of its import-linter layers contract; without one it has no shell.
- **Serialized data.** Data a project stores or exchanges has a declared type, encoded by a serializer and decoded with a schema that rejects malformed data before the application sees it. No raw JSON decoding, and no fields joined by literal delimiters.
- **Python, not shell.** A project's scripts are Python. A tracked file with a shell suffix or a shell shebang fails the `mode` unit (`shell-script`). In a workflow or an action, a `run` step is one command a line with plain arguments, under `bash`: no pipes, lists, control flow, substitutions, assignments, `${{ }}` expressions or inline code such as `python -c`, and no `shell: python` (`workflows/run`). Logic moves into a Python script or command the step runs, and a value reaches it through `env`.
- **No comments.** A comment in a Python, Rust or TypeScript source file is prose the next reader must trust unchecked, so the fix is to name, type or restructure the code. A Rust `// SAFETY:` comment and a licence header stay; any other takes a `comment` exception.
- **Tests.** A file under `test/`, `tests/` or `__tests__/`, `test_*.py`, `conftest.py`, `tests.rs`, `*_tests.rs`, `*.test.*` and `*.spec.*` is a test file; every other file is a source file. In Python and TypeScript, dead code is checked in the sources and the tests apart, so a use in a test never keeps a source item alive. Rust tests of private items live in their own file, never in an inline `#[cfg(test)] mod`.
- **Python** uses the `ordered` collections, never hash-ordered sets, and no raw subscripts such as `items[0]`.
- **TypeScript** is held to Effect's terms in every layer: no Node imports, `async`, Promises, `throw`, `try`, ambient time, randomness or logging, and no class but Effect's. The core uses only Effect's pure data modules. The shell and the UI import the core and never each other; they meet through **contracts** in the core. Every effect of a UI package runs in an atom of `effect/reactivity`, and its components only read atoms. Oxlint lints and oxfmt formats.

## This repository

The repository is no one language's project. Its parts are declared once, as `[[part]]` entries of a `language`, a `path` and the `checks` it runs, if not all, in the root `checks.toml`. Its gate is each part checked on its own, from the root, which `checks gate-all commit` runs in turn. The `parts` unit fails on a tracked Python, Rust or TypeScript file that no part of its language holds, counting only parts that run every check:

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

Run `npm ci` in `packages/typescript/config/oxlint-plugins` and `packages/typescript/config/measure` first. The trees under `packages/typescript/config/fixtures/` are the inputs of the `typescript-fixtures` suite.

`checks parts` prints the parts as JSON, and a test of `checks` fails when these commands differ from them. CI (`.github/workflows/standards.yml`) builds its matrix from `checks parts` and runs each part at `commit` and `step` on pull requests, adding `release` on pushes to `main`, whose recorded passes it pushes (`checks push-passes`), and caches `packages/rust/measure`'s `target/` with `.github/actions/rust-target-cache`, which keys the cache by the toolchain and `Cargo.lock` (`checks target-key`) and dates the files unchanged since the cached build back (`checks mtimes restore`) so cargo rebuilds only what changed; the root part covers the root files and runs the root `checks.toml` suites at `step`.

To land a change, push it to a branch named `queue/<name>`. The queue (`.github/workflows/queue.yml`) takes one landing at a time. It merges the branch onto the current `main` with a merge commit, runs every part at `step` on that commit, and pushes the recorded passes. Only when every part passes does it fast-forward `main` to the commit and delete the branch. It then starts the `main` run, which finds the `commit` and `step` passes already recorded and adds `release`. A failed landing leaves `main` unchanged and lists the failed jobs in the run's summary. If `main` moved outside the queue while a landing ran, re-run it, and it merges again. GitHub keeps only one waiting run in a concurrency group, so a third push while one landing runs and another waits replaces the waiting one, which must be pushed again.
