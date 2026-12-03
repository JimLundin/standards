# Standards

Shared tool configuration and checks that hold Python, Rust and TypeScript projects to one design: a pure **core** of data and pure functions, and a thin imperative **shell** that performs the effects and calls it. `GLOSSARY.md` defines the terms.

Shared rules and their fixture tests land here. Each project tracks its own adoption, including changes to its code, configuration and exceptions, in its own tracker, and pins the commit of this repository it uses.

## Install

The gates live in `checks`, a uv project, so every language needs [uv](https://docs.astral.sh/uv/). `tools.env` pins every tool the gates run, one `NAME=version` per line, which CI can read too. An installed tool at another version than its pin stops the gate before any unit runs, naming the command that installs the pin. A unit whose tool is missing is skipped with a reason that names the tool and its fix, and every other unit still runs. In CI (`CI` set, as GitHub Actions sets it) such a skip fails, so CI passes no tree with a unit it didn't run.

Two tools are built from this repository. Install `rust-decisions` with `cargo install --locked --path rust/measure`, and `typescript-measure` with `npm ci --prefix typescript/measure && npm install -g ./typescript/measure`. Bump their version and `RUST_DECISIONS` or `TS_MEASURE` in `tools.env` with every change to them. The TypeScript gate installs Oxlint, oxfmt, knip, TypeScript and Effect TSGo itself, from `typescript/tools/package-lock.json`, into a cache folder (`STANDARDS_CACHE` overrides its place).

## Running the gate

```bash
uv run --frozen -q --project /path/to/standards/checks python -I -m checks gate <language> [tier] [options] [project]
```

This README writes that as `checks gate <language> <tier> <project>`; `checks gate --help` lists the options. The tiers are cumulative:

- `commit`, the default: exceptions, workflows, doc links, glossary, script modes, format, lint, types and the structural checks of the language.
- `step` adds the tests.
- `release` adds mutation testing, the full test run with coverage, duplication and volume.

`step` and `release` run only in CI. On a machine the owner allows them on, set `STANDARDS_LOCAL_TIERS=1`.

Each unit is a check over a scope, the project or one package. The gate writes one JSON line per unit scope to stdout as it finishes (`"record":"unit"`, with its `status`, `reason`, `fix`, `log` and `findings`), and one closing line for the run (`"record":"run"`). Each unit's tool output is in its log. The exit code is 0 when the run passed, 1 when a unit failed and 2 when the gate could not plan the run.

`--checks=NAME,...` runs only the named checks of the tier, and every suite; a name outside the tier runs nothing, so one selection serves every tier. `--checks=` with no names runs the suites alone, and `--suite=NAME` or `--suites=NAME,...` only those suites. CI and a local run must pass the same selection, or the local run proves less than CI asks for. `--duplication-base=REV` runs duplication at any tier and fails only on clones absent from that commit, which must be fetched first.

## Recorded passes

A unit's key hashes the check, the git tree of the standards, the toolchain, the pins of its tools and the git blobs of the files it reads. A pass is recorded as a git note on `refs/notes/checks` named by its key, and a unit whose key has a pass reports `recorded` without running. Failures are never recorded. `--no-cache` runs every unit and still records its passes.

The gate fetches `origin`'s notes, merges them by union and, after a run that recorded a pass, pushes them, retrying when another run pushed first. These three steps use the git CLI, so they use the credentials and configuration your git uses; a project without `origin` keeps its passes local.

- `--verify` runs nothing: it fails each unit of the tier without a recorded pass (`unproven`). A merge queue runs it on the commit it is about to land.
- `--verify-plan` prints one JSON object for another program, and only that: `status` is `proven` (exit 0), `missing` (exit 1) or `error` (exit 2). `missing` lists records of `scope`, `unit` and `key` (`-` for an absent key), and `checks` and `suites` the names to pass to `--checks` and `--suites`. All three arrays are empty for `proven` and `error`. Treat malformed JSON, a missing field or a status that disagrees with the exit code as an error.
- `--affected` runs nothing: it prints, one a line, the packages the tier would check, those changed since their last pass and the packages that depend on them, then the suites without a recorded pass.

`step` and `release` are meant to run in CI on what `--verify-plan` reports missing. Before verifying, install what the keys read: uv and Python, and for Rust the project's toolchain and the pinned nextest.

### The `verify-tier` action

`.github/actions/verify-tier` verifies a clean checkout. Its inputs are `directory` (the checkout), `commit` (the exact commit, which must be checked out with no changes), `language`, `tier`, `project` (`.` by default) and `require-passes` (`"false"` by default; `"true"` fails on any missing pass). Its outputs are `missing` and the comma-separated `checks` and `suites` to run. Run the selected units, then call the action again with `require-passes: "true"`.

## Adopting the standards

Each config file can be copied to its usual place in a project, and the gate uses a project's own copy when it has one. The drift check holds a project's copy to be no weaker than the standard's.

- **Python**: `python/pyproject.toml` holds the tool settings and an import-linter template whose last layer is the core. `python/ordered` is a package of collections whose iteration order is part of their type; projects copy it or depend on it.
- **Rust**: `rust/Cargo.fragment.toml` (lints), `rust/clippy.toml`, `rust/rustfmt.toml`, `rust/mutants.toml`, `rust/rust-toolchain.toml` and `rust/cargo-config.toml` (as `.cargo/config.toml`). A package is core unless its `Cargo.toml` declares `layer = "shell"` under `[package.metadata.standards]`.
- **TypeScript**: merge `typescript/package.fragment.json` into `package.json`. A project's `oxlint.config.ts` imports the standard's as `#standards/oxlint` and extends it; `typescript/.oxfmtrc.json`, `tsconfig.base.json` and `vitest.config.ts` are the other defaults. A workspace package declares its layer in `package.json` as `"standards": { "layer": "core" }`, `"shell"` or `"ui"`, and is core when it declares none; a shell library adds `"library": true`. A project's knip config declares only entry files.
- **Every language**: `exceptions.toml`, a `GLOSSARY.md` for the terms of the project's docs, and `checks.toml` for the project's own suites.

### Suites

A project declares its own checks in `checks.toml` as `[[suite]]` entries: a `name`, a `command` as a list of the program and its arguments (no shell reads it), and `[[suite.when]]` entries of a `tier` with `paths` globs or, in Rust, `packages`. Its key reads the files those name, or the whole project when an entry names neither, and the pins its `tools` list from `tools.env`, which it also receives as environment variables and as `$NAME` in its arguments. `owns = ["web/**"]` gives the suite files no Rust unit keys on.

A suite that generates files for an inner TypeScript gate sets `STANDARDS_TYPESCRIPT_GENERATED` to their project-relative folder before calling `checks gate typescript`, and the gate adds the folder's contents to every key.

### Exceptions

`exceptions.toml` is the only place to relax a check: suppression comments and weakened configs fail. Each entry has a `path` glob, a `rule` and a `reason`; the root `exceptions.toml` lists the rules. An exception that no longer covers a finding fails as stale.

### Glossary

Under a `**Term**:` entry, `_Avoid_:` lists synonyms separated by commas. The `glossary` unit reports each synonym in the prose of the Markdown and SVG files that share the nearest `GLOSSARY.md`.

## Policy

These are the decisions the checks hold a project to. The gate's findings say how each one is enforced.

- **Core and shell.** The core performs no effects and its public API takes and returns only data: no callbacks, trait objects, iterators or services, so the shell can't hand it an effect. A Rust core library is `#![no_std]` and holds no `Box`, `Rc` or `Arc`.
- **Thin shell.** No function of the shell or the UI makes more than 2 **decisions**, and once a project makes 20, the shell and the UI together make at most 25% of them. Logic beyond that moves to the core, for the UI to core **view models**.
- **Serialized data.** Data a project stores or exchanges has a declared type, encoded by a serializer and decoded with a schema that rejects malformed data before the application sees it. No raw JSON decoding, and no fields joined by literal delimiters.
- **No comments.** A comment in a Python, Rust or TypeScript source file is prose the next reader must trust unchecked, so the fix is to name, type or restructure the code. A Rust `// SAFETY:` comment and a licence header stay; any other takes a `comment` exception.
- **Tests.** A file under `test/`, `tests/` or `__tests__/`, `test_*.py`, `conftest.py`, `tests.rs`, `*_tests.rs`, `*.test.*` and `*.spec.*` is a test file; every other file is a source file. In Python and TypeScript, dead code is checked in the sources and the tests apart, so a use in a test never keeps a source item alive. Rust tests of private items live in their own file, never in an inline `#[cfg(test)] mod`.
- **Python** uses the `ordered` collections, never hash-ordered sets, and no raw subscripts such as `items[0]`.
- **TypeScript** is held to Effect's terms in every layer: no Node imports, `async`, Promises, `throw`, `try`, ambient time, randomness or logging, and no class but Effect's. The core uses only Effect's pure data modules. The shell and the UI import the core and never each other; they meet through **contracts** in the core. Every effect of a UI package runs in an atom of `effect/reactivity`, and its components only read atoms. Oxlint lints and oxfmt formats.

## This repository

The repository is no one language's project. Its gate is each part checked on its own, from the root:

```bash
checks gate python commit checks
checks gate python commit python/ordered
checks gate rust commit rust/measure
checks gate typescript commit typescript
checks gate typescript commit typescript/oxlint-plugins
checks gate typescript commit typescript/measure
```

Run `npm ci` in `typescript/oxlint-plugins` and `typescript/measure` first. The trees under `typescript/fixtures/` are the inputs of the `typescript-fixtures` suite.
