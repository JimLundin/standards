# Principles

Every rule serves one of these principles; a proposed rule names the one it serves, and a rule that serves none is not adopted. They extend the seven of `JimLundin/subset` with what `JimLundin/housestyle` adds.

1. **Reader first.** Code is written for the next reader. A comment is prose the reader must trust unchecked, so the code is renamed, typed or restructured instead.
2. **Fits in your head.** A function is understood from its own text and the types it names; its size, nesting and arguments are limited.
3. **One form per job.** Each task has one idiom, so a difference in form means a difference in meaning.
4. **Nothing decoded.** Every state has a name and all stored or exchanged data a declared type: no `bool` flags, sentinels, untyped JSON or delimited fields. Outside data is decoded once, by a schema.
5. **A name means one thing.** A binding is not reused for another value, and a term has one word.
6. **One purpose per item.** A package, module and function each do one job; a package belongs to one layer.
7. **Effects only in the shell.** The core takes and returns data. Time, randomness, the environment, files, the network and output are reached only from the shell.
8. **Data is immutable and ordered.** A value is never changed, and a collection iterates in an order its type states.
9. **Failure is a value.** In the core, a failure is in the return type; nothing is thrown past a caller.
10. **Rules are mechanical, and none is silenced in place.** A rule is a check a tool runs. It is relaxed only by an `exceptions.toml` entry with an allowance and a reason, which fails once it covers nothing.

A measure, such as a project's volume or the shell's share of decisions, is evidence for a rule, not a principle.

## Parity

| Principle | Python | Rust | TypeScript |
|---|---|---|---|
| 1 | `comment` | `comment` (keeps `// SAFETY:` and licence headers) | `comment` |
| 2 | `STR002`, `C901`, `PLR0913`, `PLR0915` | clippy defaults; subset's limits open (#326) | `max-params`, `max-depth`, `max-lines-per-function` |
| 3 | ruff `ALL`, `IMM006` | rustfmt, clippy `style`, `pedantic` (#326, #327) | oxfmt, `standards/no-plain-class` |
| 4 | `banned-api`, `FBT`, `record-format` (more wait for #324) | `disallowed_types`, `disallowed_methods`, `fn_params_excessive_bools` (#326) | `standards/no-untyped-json` |
| 5 | `PLW2901`, ruff `A`, `glossary` | `shadow_reuse`, `shadow_same`, `glossary` (#326) | `glossary` (#330) |
| 6 | import-linter layers, `STR001` | `layer`, `shell` | `layer`, `shell` |
| 7 | `PUR001`–`PUR003`, `banned-api`, `shell` | `#![no_std]`, `api`, `box`, `print_stdout`, `shell` | `no-restricted-globals`, `purity:<module>`, `api`, `shell` |
| 8 | `IMM001`–`IMM007` | `disallowed_types` (#326) | `standards/readonly-members`, `readonly-types`, `no-module-state` |
| 9 | none yet (#323, #324) | `unwrap_used`, `expect_used`, `panic` | `standards/no-throw`, `no-try` |
| 10 | `exceptions` | `exceptions`, `allow_attributes` | `exceptions` |

## Policy

- **Core and shell.** The core's public API takes and returns only data: no callbacks, trait objects, iterators or services. A Rust core is `#![no_std]` with no `Box`, `Rc` or `Arc`. A Python project's core is the bottom layer of its import-linter contract.
- **Thin shell.** The shell and the UI make few **decisions**, per function and as a share of the project's; the rest moves to the core, for the UI as **view models**.
- **Python, not shell.** Scripts are Python; a shell suffix or shebang fails `mode`. A workflow `run` step is one plain command a line under `bash`, with values passed through `env`.
- **Tests.** Files under `test/`, `tests/` or `__tests__/`, and `test_*.py`, `conftest.py`, `tests.rs`, `*_tests.rs`, `*.test.*`, `*.spec.*` are tests. A use in a test never keeps a source item alive. Rust tests of private items live in their own file.
- **Python** uses the `ordered` collections and no raw subscripts.
- **TypeScript** follows Effect: no Node imports, `async`, Promises, `throw`, `try`, ambient time, randomness, logging or non-Effect classes. The core uses only Effect's pure data modules. The shell and the UI meet only through **contracts** in the core; a UI runs every effect in an `effect/reactivity` atom.

## Compromises

These rules are applied in part by a reviewer, because no check can yet decide them. Revisit them first when one is applied unevenly.

| Rule | The reviewer decides | What confines it |
|---|---|---|
| `exceptions.toml` allowances | Whether an entry's case fits its allowance. | A check requires the allowance's name and fails stale entries. |
| `equivalent-mutant` | Whether each named mutant is equivalent. | The entry goes stale when the mutant is killed or gone. |
| `pure-package` | Whether a package does no I/O. | The entry names one package and what it computes. |
| `python/states-are-variants` (#324) | Whether a nullable attribute has a real default or is a variant. | An entry names one attribute. |
