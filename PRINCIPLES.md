# Principles

Every rule of the standards, in every language, serves one of these ten principles. A proposed rule names the one it serves. A rule that serves none is not adopted.

They start from the seven of `JimLundin/subset` and add what the standards and `JimLundin/housestyle` hold that those seven don't cover. Each principle gives one rule per language that it justifies. The parity table at the end shows where a language has no rule yet.

## 1. Reader first

Code is written for the next person to read it, not for the one writing it. When the two disagree, the reader wins.

- Python: `comment`. A comment is prose the reader must trust unchecked, so the code is renamed, typed or restructured instead.
- Rust: `comment`, the same rule. A `// SAFETY:` comment and a licence header stay.
- TypeScript: `comment`, the same rule.
- A failed assertion shows the values it compared, so whoever reads the failure sees both sides. Python: ruff's `PT009` rejects `self.assertTrue(a == b)`, and pytest rewrites `assert a == b` to show both sides. Rust: clippy's `manual_assert_eq` rejects `assert!(a == b)`, and `assert-comparison` rejects `assert!(a != b)` in favour of `assert_ne!`. TypeScript: `vitest/prefer-equality-matcher` rejects `expect(a === b).toBe(true)`.

## 2. Fits in your head

A function can be understood from its own text and the types it names. Its size, its nesting and the number of its arguments are limited so that it stays that way.

- Python: `STR002`, cognitive complexity, beside ruff's `C901` and `PLR0913`.
- Rust: clippy's `too_many_arguments`, `too_many_lines` and `cognitive_complexity`, at clippy's defaults. #326 adopted subset's limits of depth 3, 40 lines and 4 parameters, which #328 sets.
- TypeScript: oxlint's `max-params`, `max-depth` and `max-lines-per-function`.

## 3. One form per job

Each kind of task has one idiom, so equal problems read alike and a difference in form means a difference in meaning.

- Python: `IMM006`. A collection whose order is part of its type uses its name in `ordered.types`.
- Rust: rustfmt, and clippy's `style` and `pedantic` groups, which rewrite each idiom to one form.
- TypeScript: `standards/no-plain-class`. Effect's classes are the only classes.

## 4. Nothing decoded

Every state has a name and all stored or exchanged data has a declared type. A reader never decodes a `bool`, a sentinel value, a combination of flags, untyped JSON or fields joined by a delimiter. Data from outside is decoded once, by a schema, before the application sees it.

- Python: `banned-api` on `json.loads` and its kin, and ruff's `FBT` rules against boolean parameters.
- Rust: `disallowed_types` on `serde_json::Value` and its kin.
- TypeScript: `standards/no-untyped-json`.

## 5. A name means one thing

A name keeps one meaning: within a scope, a binding is not reused for another value, and in prose a term has one word.

- Python: ruff's `PLW2901`, a loop variable overwritten in its body.
- Rust: clippy's `shadow_reuse` and `shadow_same`.
- TypeScript: the `glossary` unit, which holds the prose of every language to the words of its `GLOSSARY.md`.

## 6. One purpose per item

A package, a module and a function each do one job. A package belongs to one layer.

- Python: the import-linter layers contract. A module belongs to one layer.
- Rust: `layer = "shell"` in a package's `Cargo.toml`. A package is either core or shell.
- TypeScript: `"standards": { "layer": … }` in a package's `package.json`. A package is core, shell or UI.

## 7. Effects only in the shell

The core takes and returns data and performs no effect. Time, randomness, the environment, files, the network and output are reached only from the shell, which hands their values to the core.

- Python: `PUR001` to `PUR003`, and `banned-api` on `os.environ`, `subprocess`, `time.time` and their kin.
- Rust: the core is `#![no_std]`, and `api` holds its public API to data.
- TypeScript: `no-restricted-globals` on `process`, `fetch`, `Date` and their kin.

## 8. Data is immutable and ordered

A value is built and never changed. A collection iterates in an order its type states, never in hash order.

- Python: `IMM001` to `IMM007`.
- Rust: `disallowed_types` on `Cell`, `RefCell`, `Mutex`, `HashMap` and their kin.
- TypeScript: `standards/readonly-members`, `standards/readonly-types` and `standards/no-module-state`.

## 9. Failure is a value

In the core, a failure is a value in the return type, which every caller must handle. Nothing is thrown past a caller that did not ask for it.

- Python: no rule yet. #321 adopted housestyle's `core-no-raise`, `handle-results`, `the-handler-concludes`, `guarded-vendor-calls`, `cancellation-propagates` and `structured-tasks`, which #324 ports once #323 has settled the runtime companion.
- Rust: clippy's `unwrap_used`, `expect_used` and `panic`.
- TypeScript: `standards/no-throw` and `standards/no-try`.

## 10. Rules are mechanical, and none is silenced in place

A rule is a check a tool runs, so two readers can't apply it differently. A rule that needs judgement to apply is listed in `COMPROMISES.md`. A rule is relaxed only by an entry in `exceptions.toml`, with an allowance and a reason. Such an entry fails once it covers nothing.

- Python: the `exceptions` unit, which fails a `# noqa` or a `# type: ignore`.
- Rust: clippy's `allow_attributes`, beside the `exceptions` unit.
- TypeScript: the `exceptions` unit, with oxlint's disable directives ignored.

## Measures are evidence

A measure, such as subset's score, a project's volume or the shell's share of decisions, is not a principle. It is evidence for or against a rule: a proposal reports it, and a limit may be set on it, but the limit serves one of the principles above.

## Parity

Each cell is the language's rules for the principle. A rule of the other modules with no counterpart yet is named with the issue that decides it.

| Principle | Python | Rust | TypeScript |
|---|---|---|---|
| 1. Reader first | `comment`, `PT009` | `comment`, `manual_assert_eq`, `assert-comparison` | `comment`, `vitest/prefer-equality-matcher` |
| 2. Fits in your head | `STR002`, `C901`, `PLR0913`, `PLR0915` | clippy at its defaults; `excessive_nesting` at 3, `too_many_arguments` at 4 and `rust/fn-lines` are adopted and wait for #328 | `max-params`, `max-depth`, `max-lines-per-function` |
| 3. One form per job | ruff `ALL`, `IMM006` | rustfmt, clippy `style` and `pedantic`; `rust/construct`, the default deny over subset's syntax, and subset's rules on guards, patterns and closures are adopted and wait for #327 and #328 | oxfmt, `standards/no-plain-class` |
| 4. Nothing decoded | `banned-api`, `FBT`, `record-format`; `python/states-are-variants` and the rest of housestyle's rules against dynamism are adopted and wait for #324 | `disallowed_types`, `disallowed_methods`, `fn_params_excessive_bools`; `rust/bool-position`, `rust/tuple-ours`, `wildcard_enum_match_arm` and subset's serde rules are adopted and wait for #328 | `standards/no-untyped-json` |
| 5. A name means one thing | `PLW2901`, ruff's `A` rules, `glossary` | `shadow_reuse`, `shadow_same`, `glossary`; `shadow_unrelated` and `rust/predicate-name` are adopted and wait for #328 | `glossary`; no binding rule yet (#330) |
| 6. One purpose per item | import-linter layers, `STR001` | `layer`, `shell`; `rust/vis-crate`, `unreachable_pub` and `rust/name-words` are adopted and wait for #328 | `layer`, `shell` |
| 7. Effects only in the shell | `PUR001`–`PUR003`, `banned-api`, `shell` | `#![no_std]`, `api`, `box`, `print_stdout`, `shell`; `rust/env`, `rust/stream-effects` and subset's actor-loop rules are adopted and wait for #328 | `no-restricted-globals`, `purity:<module>`, `api`, `shell` |
| 8. Data is immutable and ordered | `IMM001`–`IMM007` | `disallowed_types`; `rust/let-mut`, `rust/assign-field`, `rust/state-clone` and the tokio and parking_lot locks are adopted and wait for #328 | `standards/readonly-members`, `standards/readonly-types`, `standards/no-module-state` |
| 9. Failure is a value | none yet; `python/core-no-raise` and `python/handle-results` are adopted and wait for #323 and #324 | `unwrap_used`, `expect_used`, `panic`; `unused_result_ok`, `rust/drop-discard` and the `split_at` methods are adopted and wait for #328 | `standards/no-throw`, `standards/no-try` |
| 10. Rules are mechanical | `exceptions` | `exceptions`, `allow_attributes` | `exceptions` |

#321 and #326 settled Python's and Rust's rules: their outcome tables name the principle that each adopted housestyle or subset rule serves, and #324 and #328 add each one to these cells as they port the rule. #330 closes TypeScript's gaps.
