# Principles

Every rule of the standards, in every language, serves one of these ten principles. A new rule names the principle it serves, and a rule that serves none is dropped. They are drawn from subset's issue 24, housestyle's `PATTERNS.md` and `docs/rationale.md`, and the standards' own **core** and **shell** design (`README.md`, "Policy"). `GLOSSARY.md` defines the terms.

A measure, such as a count of **decisions**, the shell's share of a project's decisions or a weighted score, is evidence that code keeps a principle. It is not a principle itself, and a limit on it is a rule like any other.

## The principles

1. **The reader comes first.** A function is understood from its own text and the types it names, by someone who didn't write it. Readability beats brevity when they disagree. Code says what it means through names, types and shape, not through comments.
2. **It fits in your head.** Each rule is stated in one sentence, and each function is small enough to hold at once: few decisions, shallow nesting, few lines.
3. **One form per job.** Each kind of task has one idiom, so equal problems read alike. Where two forms overlap, the rules say which one to use and when.
4. **Nothing is decoded.** Meaning lives in names and types, not in flags, sentinel values, magic numbers or positions.
5. **A name means one thing, and data doesn't change.** A name is never shadowed, reused or overwritten. Values are built, never changed in place, and a collection has a defined order.
6. **One purpose per item.** A function or type does one thing that a short name can state.
7. **Effects only in the shell.** The core takes and returns data and performs no effects: no I/O, ambient time, randomness or shared state. The shell performs them, makes few decisions, and passes their results in.
8. **Failure is a value in the core.** An expected failure is part of a core function's return type, and the caller handles it like any other case. Nothing in the core throws, raises or panics for it.
9. **Stored and exchanged data has a declared type.** Data the project stores or exchanges is encoded from a declared type and decoded with a schema that rejects malformed data before the application sees it.
10. **Rules are mechanical, and nothing is suppressed in place.** A rule is a check that runs in the gate. A rule that needs a reviewer to apply is listed in `COMPROMISES.md`. A relaxed rule is an entry in `exceptions.toml` with a reason, never a comment or a weakened config, and an entry that no longer covers a finding fails as stale.

Principles 5 and 10 each join two of the approved list's twelve, to keep the list at ten: subset's "a name means one thing" with "data is immutable and ordered", and subset's "rules are mechanical" with "nothing is suppressed in place".

## One rule per principle and language

Each cell names one rule the principle justifies, by the name its exception would use.

| Principle | Python | Rust | TypeScript |
|---|---|---|---|
| 1. The reader comes first | `comment` | `comment` | `comment` |
| 2. It fits in your head | `STR002`, cognitive complexity | `clippy::too_many_lines` | `max-lines-per-function` |
| 3. One form per job | `slop:manual-sum-loop` | `clippy::manual_let_else` | `unicorn/prefer-ternary` |
| 4. Nothing is decoded | `boolean-type-hint-positional-argument` | `clippy::fn_params_excessive_bools` | `no-magic-numbers` |
| 5. A name means one thing, and data doesn't change | `IMM001`, a frozen dataclass | `clippy::shadow_reuse` | `standards/readonly-members` |
| 6. One purpose per item | `too-many-arguments` | `clippy::too_many_arguments` | `max-params` |
| 7. Effects only in the shell | `banned-api`, such as `datetime.datetime.now` | `api`, a core public API of data only | `no-restricted-globals`, such as `Date` |
| 8. Failure is a value in the core | none | `clippy::unwrap_used` | `standards/no-throw` |
| 9. Stored and exchanged data has a declared type | `banned-api`, such as `json.loads` | `disallowed_types`, such as `serde_json::Value` | `standards/no-untyped-json` |
| 10. Rules are mechanical, and nothing is suppressed in place | the `exceptions` step, which fails a `# noqa` | `clippy::allow_attributes` | the `exceptions` step, which fails an `oxlint-disable` |

## Parity

Where a language holds a principle only in part, or not at all. Each gap names the issue that closes it.

| Principle | Python | Rust | TypeScript |
|---|---|---|---|
| 1. The reader comes first | held | held | held |
| 2. It fits in your head | held | held | held |
| 3. One form per job | held in part: the slop rules and ruff's rewrites; housestyle's idioms are #321 | held in part: subset's one form per job, such as `match` for two or more cases, is #326 | held in part, by Oxlint's style rules; #330 |
| 4. Nothing is decoded | held in part: `IMM007` for positions, boolean flags; housestyle's `states-are-variants` is #321 | held in part: excess `bool`s; subset's named states and boolean literals are #326 | held in part: magic numbers only; flags and sentinels are #330 |
| 5. A name means one thing, and data doesn't change | held | held | held in part: readonly data and no module state; shadowing is #330 |
| 6. One purpose per item | held | held | held |
| 7. Effects only in the shell | held | held | held |
| 8. Failure is a value in the core | gap: nothing stops a core function raising; housestyle's `guarded-vendor-calls` is #321 | held | held |
| 9. Stored and exchanged data has a declared type | held | held | held |
| 10. Rules are mechanical, and nothing is suppressed in place | held | held | held |

A Rust or TypeScript collection's order is held by the type: a core uses `BTreeMap` and `BTreeSet`, since the hash-ordered types are disallowed, and JavaScript's `Map` and `Set` keep insertion order.
