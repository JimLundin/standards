# ast-grep rule suite

The groundwork for a suite of ast-grep rules across Python, Rust and TypeScript. Each rule bans a shape we have seen go wrong and names the shape to write instead. This is the evidence for #441.

On 2026-12-08 the owner set the goal: "establish a suite of ast-grep rules for our projects, so that we ban behaviour we encounter that is bad and promote the right alternative." That answers #441's question with ast-grep. This doc gives the rule shape, prototypes in it, a verdict per existing check, and an order of migrations. The verdicts and the order are proposals for the owner to approve.

## Answer

- **Speed is no concern.** Two Rust rules scan sm-decomp's 1,233 files and 203,646 lines in 0.21 s. A generated default-deny rule over 40 node kinds takes 0.22 s. One file takes 0.03 s. No cache or incremental run is needed.
- **The shape exists.** The Python `slop` rules and the gate's `slop` unit already run ast-grep files with `ast-grep test` cases. The suite reuses them. It adds a `note` that names the alternative, a `fix` where the rewrite is mechanical, and one severity.
- **Eight prototype rules match today's analyzers.** On real code and on the analyzers' own test cases, the prototypes found what the analyzers found: 5 of 5 Rust findings in sm-decomp, 6 of 6 Python findings, and 23 of 23 TypeScript findings on the Oxlint plugin's test cases. The first TypeScript run had one mismatch, fixed below.
- **What stays outside ast-grep:** decision counts and other limits, rules that read types, and rules that resolve names across modules or follow values through bindings. A name bound once in the same file is within reach, because a metavariable captured in one part of a rule constrains the others.

## The rule shape

Every rule follows the `slop` layout: one rule per file in `rules/`, and one test file per rule in `tests/`, named `<id>-test.yml`. Each language package holds its own `sgconfig.yml`. Python's is in `packages/python/src/standards_python/config/slop/` today. The Rust and TypeScript packages would each get one.

| Field | Holds | Example from `assert-comparison` |
|---|---|---|
| `id` | the banned shape, in kebab case, unique in its package | `assert-comparison` |
| `message` | what is wrong, as one clause | ``"`assert!(a != b)` reports only that it failed"`` |
| `note` | the shape to write instead | ``"use `assert_ne!(a, b)`, which shows both values"`` |
| `fix` | the rewrite, only when it is mechanical and keeps behaviour | `$NE!$PAIR`, from two `transform` replaces |
| `severity` | `error` for a rule that gates | `error` |
| `metadata.category` | the group, such as `slop` | (none yet) |

- **Cases.** Each test file has at least one `invalid` case, the banned shape, and one `valid` case. The valid case is the alternative in the `note`, or the nearest shape the rule must leave alone. `ast-grep test --skip-snapshot-tests` runs them, as `python-slop-rules` in `packages/python/checks.toml` does today.
- **Severity.** The gate fails every finding whatever its severity, so the 118 `slop` rules are all `warning` and still gate. Setting the suite to `error` makes ast-grep's own exit status agree with the gate. A rule that reports without failing (#319) could then be `warning`, if the gate learns to read the field.
- **Exceptions.** Findings key on the unit and the rule id. `slop` findings do so now, with `ruleId` as the scope. An `exceptions.toml` entry names the id.
- **The record.** `AstGrepRecord` in `packages/python/src/standards_python/rules/slop.py` reads `file`, `range`, `ruleId`, `message` and `metadata`. ast-grep's JSON also carries `note`, `severity` and `replacement`. The suite's gate units should share that one parser, moved to `checks.base`, and print the `note` as the fix.
- **Core-only rules.** ast-grep's `files` globs are static, and each project names its own core. Core-only rules go in a second config that the gate runs over the core's files only.
- **TSX files.** A `language: typescript` rule never runs on a .tsx file, which ast-grep parses as `Tsx`. Conductor has 63 of them. Each TypeScript rule needs a `language: tsx` twin, which the gate or a script can generate from the same file.

## Prototypes

Eight rules in that shape, written for this doc and run outside the gate. Their sources are at the end.

| Rule | Language | Replaces | Lines today | Rule lines | `fix` | Real code: both, today only, ast-grep only | Cases matched |
|---|---|---|---|---|---|---|---|
| `assert-comparison` | Rust | `assertion_issues` in `rust_syntax.py` (#389) | 36 | 37 | yes | 5, 0, 0 (sm-decomp); 0, 0, 0 (Conductor) | 6 of 6 |
| `pub-field-private-struct` | Rust | nothing; subset's visibility rule (#326) | none | 16 | yes | 0 in sm-decomp and Conductor | 4 of 4 |
| `unfrozen-dataclass` | Python | IMM001 in `immutability.py` | about 29 | 37 | yes | 0, 0, 0 | 5 of 5 |
| `mutable-module-value` | Python | IMM003 in `immutability.py` | 18 | 18 | no | 6, 0, 0 | 5 of 5 |
| `throw` | TypeScript | `no-throw` Oxlint plugin rule | 16 | 7 | no | 0, 0, 0 | 2 of 2 in the plugin's tests |
| `try-catch` | TypeScript | `no-try` | 15 | 7 | no | 0, 0, 0 | 2 of 2 in the plugin's tests |
| `module-binding` | TypeScript | `no-module-state`, its `let` and `var` half | 71, both halves | 26 | no | 0, 0, 0 | 23 of 23 for both halves |
| `module-collection` | TypeScript | `no-module-state`, its collection half | (above) | 56 | no | 0, 0, 0 | (above) |

How these were measured:

- **Versions.** ast-grep 0.42.1 from `tools.env` through `uvx`, standards at `a88e346`, Oxlint 1.95.0 with the standards' JS plugin loaded from `packages/typescript/config/oxlint-plugins/index.ts`.
- **Oracle.** Today's analyzer on the same files. For Rust, `assertion_issues` over `checks.base.comments.parse`. For Python, `mutable_globals` and `is_unfrozen_dataclass` over `ast.parse`. For TypeScript, `oxlint -f json` with only the three plugin rules on. Findings compare on file and line.
- **Real code.** sm-decomp: 1,233 Rust files and 133 Python files. Conductor, without its dot folders such as .audit: 235 Rust files, 73 TypeScript files and 10 Python files. The standards themselves: 297 Python files and 65 TypeScript files. `target`, `node_modules` and dot folders are skipped. The Python corpus is 440 files and the TypeScript corpus 138.
- **Cases.** Each rule's own `ast-grep test` file. For TypeScript, also the 12 multi-line snippets in the plugin's `no-module-state`, `no-throw` and `no-try` tests, run through both engines.
- **Lines.** Non-blank lines of the rule: the YAML file, or the functions and constants today's rule uses, without imports.

Findings and fixes:

- **The 5 sm-decomp findings** are `assert!(x != y)` in sm-decomp's verify crate, such as crates/verify/src/replay/ridley_warning_art.rs, line 19. Each `fix` gives `assert_ne!(x, y)`, keeping a trailing message.
- **The 6 Python findings** are module-level lists, list comprehensions and a dict in Conductor's `fixtures` scripts, such as `received = []` in fixtures/fake-cli.py.
- **The one TypeScript mismatch** was `class Map {}` followed by `const local = new Map()`. Oxlint's `isGlobalReference` knows that `Map` is local. The first rule didn't. The fix captures the constructor as `$CTOR` and rejects a file that declares or imports that name. The capture has to sit in an `all` before the `not`. In the same object, ast-grep checked the `not` first with `$CTOR` unbound and dropped 6 of the 23 case findings.
- **A token tree is matchable.** Rust macro arguments are an unparsed token tree. `regex: "^!=$"` finds a token, and `follows: { regex: "^,$", stopBy: end }` tells the condition from the message arguments. `pattern: "!="` matched but then failed under any further constraint, so use `regex` for tokens.
- **`fix` is per rule, not per case.** `unfrozen-dataclass` uses two `rewriters` to rewrite `@dataclass` and `@dataclass(slots=True)` differently, and leaves `@dataclass(frozen=False)` unchanged. `@dataclass()` becomes `@dataclass(frozen=True, )`, which the formatter fixes.
- **#389 asks for `==` too.** Today's analyzer, and so this prototype, only reports `!=`. `assert!(a == b)` to `assert_eq!(a, b)` is one more `regex` and `replace`. The TypeScript half of #389, `expect(a === b).toBe(true)`, is a two-line pattern.

### Wall time

Best of three runs on the devbox: 16 vCPU, warm `uvx` cache. Each scan writes JSON Lines to `/dev/null`.

| Run | Time |
|---|---|
| `uvx` start-up, `ast-grep --version` | 0.02 s (0.83 s with an empty uv cache) |
| The two Rust rules, sm-decomp, 16 threads | 0.21 s |
| The two Rust rules, sm-decomp, 1 thread | 1.32 s |
| The two Rust rules, one file | 0.03 s |
| A generated default-deny rule, 40 node kinds, sm-decomp | 0.22 s (1.61 s on 1 thread; 144,058 findings) |
| `slop`'s 118 rules, sm-decomp's Python, 16 threads | 0.11 s |
| `slop`'s 118 rules, one file | 0.06 s |
| The two Python rules, 440 files | 0.11 s |
| The four TypeScript rules, 138 files | 0.04 s |

ast-grep has no cache. A rerun after a one-file edit costs the same as a cold run, and the gate's per-unit key already skips unchanged projects.

The default-deny rule lists the 40 named node kinds of tree-sitter-rust left off an allow list. The allow list was arbitrary, the first two thirds of the kinds by name, so the finding count means nothing. The run shows that subset's default deny (#326) is fast as a generated rule. subset's 193 construct ids aren't node kinds one to one. Finer ids, such as `let mut` against `let`, become pattern rules.

### Against code over tree-sitter

The head-to-head was stopped when the owner chose ast-grep. On `assert-comparison`, today's Python over tree-sitter takes 4.35 s on sm-decomp in one process: 2.04 s to parse and 2.31 s for the rule. ast-grep takes 0.18 s with the same 5 findings. On IMM001 and IMM003, stdlib `ast` takes 0.65 s over the 440 Python files and ast-grep 0.11 s. Rule lengths are close; the table above has them.

## Verdict per check

Tentative, for the owner. "ast-grep" means the check becomes suite rules and its analyzer code goes. "Community" means a ruff, clippy, Oxlint or basedpyright rule holds it, or should be checked first. "Stays" gives the reason.

### #441's inventory

| Check | Verdict | Reason |
|---|---|---|
| Python IMM001 unfrozen dataclass | ast-grep | prototyped, with a `fix` |
| Python IMM002 mutable type in a parameter or field | ast-grep | a name inside an annotation in a known position |
| Python IMM003 mutable module-level value | ast-grep | prototyped |
| Python IMM004 set in hash order | ast-grep | a set literal, comprehension or `set()` call not inside an `in` test |
| Python IMM005 and IMM006 unordered and unnamed annotations | stays | also reads quoted annotations, whose text ast-grep doesn't parse |
| Python IMM007 raw element access | stays | resolves names through `data_index`'s scoped bindings |
| Python PUR001 core imports | stays | the pure-module allow list comes from each project's `pyproject.toml` |
| Python PUR002 effect builtins in the core | ast-grep | a name ban, in the core-only config |
| Python PUR003 core API inputs | stays | which classes are ports depends on the module's other classes and their bases |
| Python STR001 trivial wrapper | stays | needs the symbol table across modules |
| Python STR002 cognitive complexity | stays | a count |
| Python decisions and shell share | stays | counts |
| Python `slop` | ast-grep already | add a `note` where the message lacks the alternative |
| Comments | ast-grep, later | comment nodes with a `regex`; the kept licence and `SAFETY` blocks are positional (`nthChild`, `precedes`) |
| Suppressions | community, then ast-grep | clippy `allow_attributes_without_reason`, ruff and Oxlint's own directive rules first; markers left over become comment `regex` rules |
| Record formats, Python half | ast-grep | a `write_text` or `split` call with a delimiter literal is one expression |
| Record formats, Rust and TypeScript halves | ast-grep, last | a probe shows a `use` alias can bind the callee, but each import form (`use std::fs`, `use std::fs::write`, `as`, `self as`, nested lists) is one more branch |
| Untyped adapters | ast-grep, later | `TypeAdapter(dict)` and `msgspec` decoders without a type, with the same import binding as above |
| Debug tags | stays | a line `regex` over any file, not syntax |
| Inline test modules | ast-grep | `#[cfg(test)] mod` with a body is one item |
| Rust `assert-comparison` | ast-grep | prototyped, with a `fix`; the first migration |
| Rust record-format types (`type_issues`) | community first | check whether clippy's `disallowed_types` already reports each `use` and path; ast-grep path patterns if not |
| Rust test evidence | stays | reads nextest and cargo-mutants reports, not code |
| `rust-decisions` | stays | counts, and it parses macro bodies as code where tree-sitter sees tokens |
| Oxlint `no-throw`, `no-try` | ast-grep | prototyped |
| Oxlint `no-module-state` | ast-grep | prototyped as two rules |
| Oxlint `readonly-types`, `readonly-members` | ast-grep | a missing `readonly` in a known position, with a `fix` |
| Oxlint `no-plain-class`, `no-react-effect-hook` | ast-grep, later | they resolve one imported name, which the shared metavariable holds |
| Oxlint `no-untyped-json` | stays | follows values through destructuring, reassignment, `await` and aliases across scopes |
| TypeScript `measure` | stays | reads types through the compiler |
| The 32 housestyle rules #322 gave to stdlib `ast` | mostly stays | most compare statements or need symbol lookup; `dataclass-flags`, `immutable-literals` and `immutable-constructors` extend IMM001 and IMM003 and fit ast-grep; the rest are checked one by one in #324 |

If `no-untyped-json` stays, the Oxlint plugin package stays with its Vitest and Stryker set-up for one rule. The other choice is to write its common forms in ast-grep, such as `JSON.parse`, `.json()` on a `fetch` result and parser imports, and drop the rest.

### Adopted rules not yet built

| Rules | Verdict | Reason |
|---|---|---|
| housestyle's 3 ruff rules (#322) | community | `TID251` entries |
| housestyle's 29 ast-grep rules (#322) | ast-grep | written into the Python suite in this shape |
| subset rules clippy covers (#326) | community | the clippy profile |
| subset default deny | ast-grep, generated | the measured rule above; finer construct ids become pattern rules |
| subset `bool` positions, confined mutation (`let mut`, `&mut self`, assignment), closure placement | ast-grep | positional bans |
| subset closed lists of trait impls, derives, macros and serde attributes | ast-grep | a `regex` allow list on the name |
| subset visibility (`pub(crate)` only, no `pub` field on a private struct) | ast-grep | `pub-field-private-struct` is prototyped |
| subset tuple and table rules | ast-grep | single-item shapes |
| subset paired `cfg` | ast-grep, unproven | needs a sibling item with the negated predicate, through a shared metavariable |
| subset shape limits: depth 3, 40 lines, 4 parameters | community | clippy's `excessive_nesting`, `too_many_lines` and `too_many_arguments` |
| subset 3-word names | ast-grep | a `regex` on the identifier counts the words |
| shell functions with at most 2 decisions | stays | `rust-decisions` counts |

## Order of migrations

Each step lands on its own and deletes the analyzer code it replaces, with that code's tests.

1. **Suite plumbing.** Move `AstGrepRecord` and its parser from `slop.py` to `checks.base`. Add `note` to the record and print it as the fix. Add an `ast-grep test` suite and a scan unit to the Rust and TypeScript packages, as Python has. Set `severity: error`. No analyzer code goes yet.
2. **Rust `assert-comparison`, with `==` added for #389.** Deletes `assertion_issues` and its helpers from `rust_syntax.py`.
3. **TypeScript `throw`, `try-catch`, `module-binding`, `module-collection`, `readonly-types`, `readonly-members`,** each with its `tsx` twin. Deletes six of the plugin's eight rules and their tests.
4. **Python IMM001 to IMM004.** Deletes those functions from `immutability.py`.
5. **Python PUR002**, in the core-only config.
6. **New rules go straight into the suite:** housestyle's 29 (#324) and subset's positional rules (#328, #330), so no rule is written twice.
7. **Later, each after a probe:** record formats, untyped adapters, comments and suppressions, `no-plain-class`, `no-react-effect-hook`, and the call on `no-untyped-json`.

What stays after step 7: the decision counters, STR001 and STR002, IMM005 to IMM007, PUR001 and PUR003, `no-untyped-json` unless dropped, and the type-aware tools.

## Prototype sources

These ran outside the gate. They aren't production code.

<details>
<summary>Rust: <code>assert-comparison</code></summary>

```yaml
id: assert-comparison
language: rust
severity: error
message: "`assert!(a != b)` reports only that it failed"
note: "use `assert_ne!(a, b)`, which shows both values"
utils:
  in-condition:
    not: { follows: { regex: "^,$", stopBy: end } }
rule:
  kind: macro_invocation
  has:
    field: macro
    regex: "^((std|core)::)?(debug_)?assert$"
    pattern: $MACRO
  all:
    - has:
        kind: token_tree
        pattern: $ARGS
        has:
          regex: "^!=$"
          matches: in-condition
    - not:
        has:
          kind: token_tree
          has:
            matches: in-condition
            any:
              - regex: "^(&&|[|][|]|[|]|[.][.]|[.][.]=|=)$"
              - all:
                  - regex: "^!=$"
                  - follows: { regex: "^!=$", stopBy: end }
transform:
  NE:
    replace: { source: $MACRO, replace: "assert$", by: "assert_ne" }
  PAIR:
    replace: { source: $ARGS, replace: "\\s*!=\\s*", by: ", " }
fix: $NE!$PAIR
```

```yaml
id: assert-comparison
valid:
  - "fn t() { assert_ne!(a, b); }"
  - "fn t() { assert!(a != b && c); }"
  - "fn t() { assert!(a == b, \"{}\", x != y); }"
invalid:
  - "fn t() { assert!(a != b); }"
  - "fn t() { debug_assert!(x.len() != 0, \"empty\"); }"
  - "fn t() { std::assert!(f(a, b) != g(b)); }"
```

`PAIR` replaces every `!=` in the arguments, including one in a message argument. The rule already skips a second `!=` in the condition.

</details>

<details>
<summary>Rust: <code>pub-field-private-struct</code></summary>

```yaml
id: pub-field-private-struct
language: rust
severity: error
message: a `pub` field on a private struct reaches no further than the struct
note: drop the field's `pub`, or make the struct `pub` if callers need it
rule:
  kind: visibility_modifier
  inside:
    kind: field_declaration
    inside:
      kind: field_declaration_list
      inside:
        kind: struct_item
        not:
          has: { kind: visibility_modifier }
fix: ""
```

</details>

<details>
<summary>Python: <code>unfrozen-dataclass</code> and <code>mutable-module-value</code></summary>

```yaml
id: unfrozen-dataclass
language: python
severity: error
message: dataclass is not frozen
note: "pass `frozen=True`; build a changed copy with `dataclasses.replace`"
utils:
  dataclass-name:
    regex: "^(dataclasses[.])?dataclass$"
rule:
  kind: decorator
  pattern: $DECORATOR
  inside: { kind: decorated_definition, has: { field: definition, kind: class_definition } }
  any:
    - has: { kind: identifier, matches: dataclass-name }
    - has: { kind: attribute, matches: dataclass-name }
    - has:
        kind: call
        has: { field: function, matches: dataclass-name }
        not:
          has:
            field: arguments
            has:
              kind: keyword_argument
              all:
                - has: { field: name, regex: "^frozen$" }
                - has: { field: value, kind: "true" }
rewriters:
  - id: bare
    rule: { any: [{ kind: identifier }, { kind: attribute }], pattern: $NAME, inside: { kind: decorator } }
    fix: $NAME(frozen=True)
  - id: called
    rule: { pattern: "$NAME($$$ARGS)", inside: { kind: decorator }, not: { has: { stopBy: end, regex: "^frozen$" } } }
    fix: $NAME(frozen=True, $$$ARGS)
transform:
  FROZEN:
    rewrite: { rewriters: [bare, called], source: $DECORATOR }
fix: $FROZEN
```

```yaml
id: mutable-module-value
language: python
severity: error
message: a module-level value is mutable, so any importer can change it
note: use a tuple, `FrozenList` or `FrozenOrderedDict`, or build it inside a function
rule:
  kind: assignment
  inside: { kind: expression_statement, inside: { kind: module } }
  has:
    field: right
    any:
      - kind: list
      - kind: dictionary
      - kind: list_comprehension
      - kind: dictionary_comprehension
      - pattern: list($$$)
      - pattern: dict($$$)
      - pattern: bytearray($$$)
```

</details>

<details>
<summary>TypeScript: <code>throw</code>, <code>try-catch</code>, <code>module-binding</code> and <code>module-collection</code></summary>

```yaml
id: throw
language: typescript
severity: error
message: "`throw` hides the failure from the function's type"
note: fail with a `Data.TaggedError` through `Effect.fail`, so the error is in the Effect's type
rule:
  kind: throw_statement
```

```yaml
id: try-catch
language: typescript
severity: error
message: "`try`/`catch` handles errors the types don't show"
note: handle typed errors with `Effect.catchTag`, `Effect.ensuring` or `Effect.acquireRelease`, and wrap code that throws in `Effect.try`
rule:
  kind: try_statement
```

```yaml
id: module-binding
language: typescript
severity: error
message: a module-level `let` or `var` is state every importer shares
note: use `const`, or keep the binding inside a function
utils:
  in-function:
    inside:
      stopBy: end
      any:
        - kind: function_declaration
        - kind: generator_function_declaration
        - kind: function_expression
        - kind: generator_function
        - kind: arrow_function
        - kind: method_definition
        - kind: class_static_block
rule:
  any:
    - kind: variable_declaration
    - kind: lexical_declaration
      has: { field: kind, regex: "^let$" }
  not:
    any:
      - matches: in-function
      - inside: { kind: ambient_declaration }
```

```yaml
id: module-collection
language: typescript
severity: error
message: a module-level collection is mutable, so every importer can change it
note: "add `as const` or a readonly type such as `ReadonlyMap`, or build it inside a function"
utils:
  in-function:
    inside:
      stopBy: end
      any:
        - kind: function_declaration
        - kind: generator_function_declaration
        - kind: function_expression
        - kind: generator_function
        - kind: arrow_function
        - kind: method_definition
        - kind: class_static_block
  mutable:
    any:
      - kind: array
      - kind: object
      - kind: new_expression
        all:
          - has: { field: constructor, kind: identifier, regex: "^(Array|Map|Set|WeakMap|WeakSet)$", pattern: $CTOR }
          - not:
              inside:
                kind: program
                stopBy: end
                has:
                  stopBy: end
                  any: [{ kind: class_declaration }, { kind: function_declaration }, { kind: import_specifier }, { kind: variable_declarator }]
                  has: { field: name, pattern: $CTOR }
      - kind: as_expression
        not: { has: { regex: "^const$" } }
        has: { nthChild: 1, matches: mutable }
      - kind: satisfies_expression
        has: { nthChild: 1, matches: mutable }
  readonly-type:
    has:
      field: type
      has:
        any:
          - kind: readonly_type
          - kind: generic_type
            has: { field: name, regex: "^(Readonly|ReadonlyArray|ReadonlyMap|ReadonlySet)$" }
          - kind: type_identifier
            regex: "^(Readonly|ReadonlyArray|ReadonlyMap|ReadonlySet)$"
rule:
  kind: variable_declarator
  inside: { kind: lexical_declaration, has: { field: kind, regex: "^const$" } }
  has: { field: value, matches: mutable }
  not:
    any:
      - matches: readonly-type
      - matches: in-function
      - inside: { kind: ambient_declaration, stopBy: end }
```

```yaml
id: module-collection
valid:
  - "const names = ['Ada'] as const;"
  - "const seen: ReadonlySet<string> = new Set();"
  - "class Map {}\nexport const local = new Map();"
invalid:
  - "const cache = new Map<string, number>();"
  - "export const names = ['Ada'] satisfies string[];"
  - "const counts = { ada: 1 } as Record<string, number>;"
```

</details>
