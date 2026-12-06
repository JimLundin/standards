# Standards

Shared tool configuration and checks that hold Python, Rust and TypeScript projects to one design: a pure **core** of data and pure functions, and a thin imperative **shell** that performs the effects and calls it. [PRINCIPLES.md](PRINCIPLES.md) says what every rule serves and decides; [GLOSSARY.md](GLOSSARY.md) defines the terms. A project pins the commit of this repository it uses.

## Install

Every language needs [uv](https://docs.astral.sh/uv/); the gates live in the `checks` uv project. `tools.env` pins every tool the gates run: a tool at another version stops the gate and names the install command, and a missing tool skips its unit with the fix. In CI, and at `step` and `release`, a skip fails.

Two tools are built from here: `cargo install --locked --path packages/rust/measure` (`rust-decisions`), and `npm ci --prefix packages/typescript/config/measure && npm install -g ./packages/typescript/config/measure` (`typescript-measure`). The TypeScript gate installs its npm tools itself into a cache folder (`STANDARDS_CACHE`).

## Running the gate

```bash
uv run --frozen -q --project /path/to/standards/checks python -I -m checks gate <language> [tier] [options] [project]
```

Below, `checks gate <language> <tier> <project>`; `--help` lists the options. Tiers are cumulative:

- `commit` (default): exceptions, workflows, doc links, glossary, script modes, declared parts, format, lint, types and structure.
- `step` adds the tests.
- `release` adds mutation testing, coverage, duplication and volume.

`step` and `release` run only in CI unless `STANDARDS_LOCAL_TIERS=1`. They print a plan first (`--plan` prints it and runs nothing). A unit may run 4× its last passing duration, between 10 minutes and an hour (`STANDARDS_UNIT_BUDGET`), and is killed past it. The gate writes one JSON line per unit and one for the run, and exits 0 on pass, 1 on a failed unit, 2 when it could not plan.

`--checks=a,b` runs only those checks (empty: suites only); `--suites` only those suites; `--duplication-base=REV` fails only on clones absent from that commit.

## Recorded passes

A unit's key hashes the check, the standards, the toolchain, its tool pins and the files it reads. A pass is a git note on `refs/notes/checks`, fetched from and pushed to `origin`; a unit with a recorded pass reports `recorded` without running (`--no-cache` runs it anyway). Since keys hold pins, not installs, verifying needs only uv, Python and the language toolchain.

- `--verify` fails each unit without a recorded pass. A merge queue runs it on the commit it lands.
- `--verify-plan` prints one JSON object: `status` `proven`/`missing`/`error` (exit 0/1/2), and the `checks` and `suites` to run.
- `--affected` prints the packages and suites that lack a pass.

`.github/actions/verify-tier` wraps `--verify-plan` for CI: run what it reports, then call it again with `require-passes: "true"`.

## Adopting

Copy a config file to its usual place to override it; the drift check holds the copy to be no weaker than the standard's.

- **Python**: `python/pyproject.toml` (tool settings and an import-linter template whose last layer is the core) and `python/ordered`, collections whose order is part of their type (`from ordered.types import FrozenList`).
- **Rust**: `packages/rust/config/`. A package is core unless its `Cargo.toml` sets `layer = "shell"` under `[package.metadata.standards]`.
- **TypeScript**: `packages/typescript/config/`. Merge `package.fragment.json` into `package.json`, extend `#standards/oxlint` from `oxlint.config.ts`. A package declares `"standards": { "layer": "core" | "shell" | "ui" }` (default core); a shell library adds `"library": true`.
- **Every language**: `exceptions.toml`, a `GLOSSARY.md`, and `checks.toml` for the project's own suites.

**Suites** are `[[suite]]` entries in `checks.toml`: a `name`, a `command` list (no shell), `[[suite.when]]` entries of a `tier` with `paths` globs or Rust `packages`, and `tools` from `tools.env`, passed as environment variables. `owns = ["web/**"]` takes files from the Rust units. A suite that generates files for an inner TypeScript gate sets `STANDARDS_TYPESCRIPT_GENERATED` to their folder.

**Glossary**: under a `**Term**:` entry, `_Avoid_:` lists synonyms; the `glossary` unit reports them in the Markdown and SVG files that share the nearest `GLOSSARY.md`.

### Exceptions

`exceptions.toml` is the only place to relax a check: suppression comments and weakened configs fail, and an entry that covers nothing fails as stale. Its reason starts with one of these allowances and a colon, then says how the case meets it. A reviewer holds the fit.

- `shell-effect`: `banned-api`, ruff's subprocess rules or `lint/import/no-nodejs-modules`, in a shell file whose job is the effect, the shell's one decoder, or a test that must run the real program.
- `pure-package`: `PUR001:<package>` or `purity:<module>`, for a package that does no I/O; say what it computes.
- `external-caller`: `unused`, for a name reached from outside the project; name the caller.
- `interpreter-only`: `mode`, for a script that keeps its shebang.
- `shipped-file`: `parts`, for a file the standards ship into projects.
- `third-party-shape`: a lint or immutability rule, `api`, `record-format` or `slop:dataclass-count-explosion`, where code or a format the project doesn't own fixes the shape.
- `loading-convention`: a lint rule or `shell-script`, where a framework loads the file in a way the rule forbids.
- `inherited-signature`: an immutability or lint rule on an override that must keep its signature.
- `ordered-implementation`: the immutability rules and `PUR003`, in `python/ordered` or a copy.
- `equivalent-mutant`: `mutation`, for a file whose surviving mutants are all equivalent; name each.

Avoiding a fix is not an allowance. A new one is added here first, only for a class of case that code the project doesn't own forces.

## This repository

Each part is declared once as a `[[part]]` in the root `checks.toml` and gated on its own; `checks gate-all commit` runs them all, and `parts` fails on a source file no part holds:

```bash
checks gate python commit checks
checks gate python commit python/ordered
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

Run `npm ci` in `packages/typescript/config/oxlint-plugins` and `packages/typescript/config/measure` first. A test fails when these commands differ from `checks parts`.

CI (`.github/workflows/standards.yml`) runs each part at `step` on pull requests and adds `release` on `main`. To land a change, push it to `queue/<name>`: the queue (`.github/workflows/queue.yml`) merges it onto `main`, runs every part at `step`, and fast-forwards `main` only if all pass. One landing waits at a time; a later push replaces the waiting one.
