# `checks` is layered as cli, gates, runtime, plan, rules and base, and the language rules import nothing from each other

`checks/src/checks/core/` holds 53 modules under one contract, "core is the bottom layer", so a Rust rule may import a TypeScript one and the planning may be imported by a rule. The package splits into six parts. `cli` is the entry. `gates` holds one module per language gate. `runtime` runs processes and git. `plan` derives units, keys and verification. `rules` holds the rules, one package per language or subject. `base` holds what every part reads: decoding, plain values, `exceptions.toml`, the two sides and source parsing. The first three are the shell, and the last three are the pure core.

The layout proposed in #298 cannot be adopted as written, because the imports that exist today break its contracts in five places. Every rule imports `values`, which the proposal puts in `plan`, above the rules. `decoding` imports `jsonc`, which the proposal puts in `rules/typescript`, above `decoding`. `rust_test_evidence` imports `attribution`, another module the proposal puts in `plan`. `rust_shell` holds the shell-decision rule for both Rust and TypeScript and imports `typescript_layers` and `typescript_measure`. Finally, every language rule imports `exceptions` and `stale`, while `drift`, `policy` and `tool_config` import the language rules, so a `repository` package that holds all five cannot be independent of the language packages in either direction.

The layout below changes the proposal only as far as those imports force. A package `base` takes the place of the single `decoding.py`. It holds the ten modules that import nothing above themselves and that the rules, the plan and the shell all read. `rules/repository` becomes the layer above the language rules. It holds the rules that read more than one language, and `rust_shell` is one of them. `attribution` goes to `rules/rust`, because `cargo` is the only rule module it imports and `rust_test_evidence` reads its `ANSI` pattern. `unused` goes to `runtime` and not to `rules/python`, because it is a shell module: it patches Vulture and has it scan files.

The move was simulated before this was written. Every module was copied to its destination with only its import lines rewritten, and import-linter 2.16 kept the three contracts below over the copy. The `purity` rule, run over the copy with the paths in `exceptions.toml` rewritten, passed and treated the same 53 modules as core. No logic change is needed.

```
checks/src/checks/
  __main__.py
  cli.py           was shell.py: the entry bash calls today, argparse later
  commands.py      was core/tools.py: the command table, deleted by #300
  gates/           python.py, rust.py, typescript.py, shared.py (not yet written)
  runtime/         process, git, notes, unused; pins, logs and stream (the result writer) when written
  plan/            units, suites, verification; declaration (the records of ADR 0005) and
                   results (the records of ADR 0006) when written
  rules/
    repository/    policy, drift, tool_config, comment_rule, suppressions, record_formats,
                   untyped_adapters, script_mode, workflows, rust_shell
    python/        immutability, purity, structure, slop, python_source, pyproject, data_index
    rust/          cargo, clippy, rust_api, rust_core, rust_layers, rust_syntax,
                   rust_test_evidence, rustdoc, rust_config, attribution
    typescript/    knip, tsgolint, typescript_api, typescript_config, typescript_entry,
                   typescript_format, typescript_layers, typescript_measure,
                   typescript_stale, config_data
    docs/          doc_links, glossary
  base/            decoding, jsonc, values, git_index, shell_data, exceptions, stale, sides,
                   comments, package_json
```

The contracts to adopt with the move:

```toml
[tool.importlinter]
root_package = "checks"

[[tool.importlinter.contracts]]
name = "the shell is above the core"
type = "layers"
containers = ["checks"]
layers = ["(__main__)", "cli", "(gates)", "runtime", "commands : plan : rules : base"]
exhaustive = true

[[tool.importlinter.contracts]]
name = "the core is layered"
type = "layers"
containers = ["checks"]
layers = ["commands", "plan", "rules", "base"]

[[tool.importlinter.contracts]]
name = "language rules are independent"
type = "layers"
containers = ["checks.rules"]
layers = ["repository", "python | rust | typescript | docs"]
exhaustive = true
```

The contracts to add in the change that creates `checks/gates/`, which also drops the parentheses around `gates`:

```toml
[[tool.importlinter.contracts]]
name = "language gates are independent"
type = "independence"
modules = ["checks.gates.python", "checks.gates.rust", "checks.gates.typescript"]

[[tool.importlinter.contracts]]
name = "the shared gate imports no language gate"
type = "forbidden"
source_modules = ["checks.gates.shared"]
forbidden_modules = ["checks.gates.python", "checks.gates.rust", "checks.gates.typescript"]
```

Every module, its destination and the modules of `checks` it imports today:

| Module today | Destination | Imports inside `checks` |
| --- | --- | --- |
| `__main__` | `__main__` | shell |
| `shell` | `cli` | notes, process, unused, tools, decoding, exceptions, shell_data, tool_config, tsgolint, values |
| `core/tools` | `commands` | units, verification, values and 25 modules of `rules` and `base` |
| `process` | `runtime/process` | none |
| `git` | `runtime/git` | process |
| `notes` | `runtime/notes` | git, values |
| `unused` | `runtime/unused` | sides, values |
| `core/units` | `plan/units` | suites, cargo, typescript_format, decoding, exceptions, git_index, package_json, shell_data, sides, values |
| `core/suites` | `plan/suites` | decoding |
| `core/verification` | `plan/verification` | suites, units, decoding, values |
| `core/policy` | `rules/repository/policy` | drift, comment_rule, record_formats, suppressions, untyped_adapters, clippy, rust_syntax, comments, exceptions, stale, values |
| `core/drift` | `rules/repository/drift` | tool_config, clippy, rust_config, knip, typescript_config, pyproject, decoding, exceptions, values |
| `core/tool_config` | `rules/repository/tool_config` | pyproject, python_source, typescript_entry, typescript_layers, typescript_measure, decoding, exceptions, package_json, sides, stale, values |
| `core/comment_rule` | `rules/repository/comment_rule` | suppressions, comments, exceptions, values |
| `core/suppressions` | `rules/repository/suppressions` | comments, exceptions |
| `core/record_formats` | `rules/repository/record_formats` | rust_syntax, comments, exceptions |
| `core/untyped_adapters` | `rules/repository/untyped_adapters` | comments, exceptions |
| `core/script_mode` | `rules/repository/script_mode` | exceptions, git_index, stale, values |
| `core/workflows` | `rules/repository/workflows` | decoding, exceptions, stale, values |
| `core/rust_shell` | `rules/repository/rust_shell` | cargo, typescript_layers, typescript_measure, decoding, exceptions, stale, values |
| `core/immutability` | `rules/python/immutability` | data_index, python_source, exceptions, values |
| `core/purity` | `rules/python/purity` | pyproject, python_source, exceptions, values |
| `core/structure` | `rules/python/structure` | python_source, exceptions, values |
| `core/slop` | `rules/python/slop` | python_source, decoding, exceptions, stale, values |
| `core/python_source` | `rules/python/python_source` | exceptions, stale, values |
| `core/pyproject` | `rules/python/pyproject` | decoding |
| `core/data_index` | `rules/python/data_index` | none |
| `core/cargo` | `rules/rust/cargo` | decoding, values |
| `core/clippy` | `rules/rust/clippy` | decoding, values |
| `core/rust_api` | `rules/rust/rust_api` | cargo, rustdoc, exceptions, stale, values |
| `core/rust_core` | `rules/rust/rust_core` | cargo, clippy, rust_api, exceptions, stale, values |
| `core/rust_layers` | `rules/rust/rust_layers` | cargo, values |
| `core/rust_syntax` | `rules/rust/rust_syntax` | clippy, comments, exceptions |
| `core/rust_test_evidence` | `rules/rust/rust_test_evidence` | attribution, decoding, exceptions, stale, values |
| `core/rustdoc` | `rules/rust/rustdoc` | decoding |
| `core/rust_config` | `rules/rust/rust_config` | decoding |
| `core/attribution` | `rules/rust/attribution` | cargo, values |
| `core/knip` | `rules/typescript/knip` | config_data, decoding, exceptions, package_json, sides, values |
| `core/tsgolint` | `rules/typescript/tsgolint` | decoding, values |
| `core/typescript_api` | `rules/typescript/typescript_api` | typescript_layers, typescript_measure, exceptions, stale, values |
| `core/typescript_config` | `rules/typescript/typescript_config` | decoding |
| `core/typescript_entry` | `rules/typescript/typescript_entry` | typescript_layers, typescript_measure, values |
| `core/typescript_format` | `rules/typescript/typescript_format` | decoding, git_index, package_json, values |
| `core/typescript_layers` | `rules/typescript/typescript_layers` | comments, decoding, exceptions, package_json, sides, values |
| `core/typescript_measure` | `rules/typescript/typescript_measure` | typescript_layers, decoding |
| `core/typescript_stale` | `rules/typescript/typescript_stale` | typescript_layers, decoding, exceptions, stale, values |
| `core/config_data` | `rules/typescript/config_data` | decoding |
| `core/doc_links` | `rules/docs/doc_links` | git_index, values |
| `core/glossary` | `rules/docs/glossary` | doc_links, values |
| `core/decoding` | `base/decoding` | jsonc |
| `core/jsonc` | `base/jsonc` | none |
| `core/values` | `base/values` | none |
| `core/git_index` | `base/git_index` | none |
| `core/shell_data` | `base/shell_data` | decoding |
| `core/exceptions` | `base/exceptions` | package_json, sides, decoding, values |
| `core/stale` | `base/stale` | exceptions, values |
| `core/sides` | `base/sides` | git_index, shell_data, values |
| `core/comments` | `base/comments` | none |
| `core/package_json` | `base/package_json` | decoding |

## Consequences

- The purity rule reads the core from `pyproject.toml`: `core_modules` in `purity.py` takes the last layer of every `layers` contract. So the first contract ends in `commands : plan : rules : base`, which keeps all 53 modules under the purity rule, and the second contract orders those four. One contract with six layers would be shorter, but it would leave only `base` pure and stop the purity check of every rule without any finding saying so.
- For the same reason no contract over `checks.gates` or `checks.runtime` may have the type `layers`. Its last layer would be read as core, and `gates/shared.py` reads files and runs tools. The gates get an `independence` contract and a `forbidden` contract instead.
- `|` in a layer makes its packages independent, so the third contract is also the independence contract of the language rules. `docs` stays a package of two modules, because that one line keeps the document rules from importing a language rule.
- `rules/repository` means "rules that read more than one language", and it may import the four packages below it. `rust_shell` keeps its name in the move. The half that reads Rust and the half that reads TypeScript share `Function`, `Failure` and the findings, so separating them is a logic change and not part of the move.
- `plan` may import `rules`. `units` reads `cargo` for the Rust packages and `typescript_format` for the format scopes. No rule imports `plan`.
- `base` is not a rule package. `exceptions`, `stale`, `sides`, `comments` and `package_json` are there because `units` in the plan, `unused` in the runtime and the rules of every language import them. `package_json` is there and not in `rules/typescript` because `exceptions` imports its `MANIFEST`. `shell_data` holds the records bash reads through `shell-project` and `shell-fields`, and `sides` imports its `SideRecord`. It goes when the bash gate goes (#274).
- `commands.py` and the first entry of the "core is layered" contract exist only for the bash CLI. #300 deletes the module, shortens the second contract to `plan`, `rules`, `base` and the last layer of the first to `plan : rules : base`. Nothing else in the contracts waits for #300. `cli.py` keeps today's `main`, so `python -I -m checks <command>` in `lib.sh` works unchanged through the move, and the argparse entry replaces its body when the Python gate lands.
- `tool_config` moves whole to `rules/repository`, because it imports `pyproject` and `python_source` from the Python rules and three TypeScript modules. It then splits per language, as a separate task after #300 and not in the move. About half of it configures and filters Python tools (Ruff, basedpyright, mutmut, Vulture), about a third TypeScript tools (oxlint, Stryker), and one function configures nextest. The rest is the request helpers and the command table that #300 deletes, so splitting earlier would need a temporary home for them. After the split, `drift` imports the Stryker config from `rules/typescript`, which the third contract already allows, and `rules/repository` holds only rules that span languages.
- Rules take typed arguments once no CLI calls them, as #262 and #300 say. `Request`, `Inputs`, `option`, `options` and `operands` stay in `base/values` until #300 and are deleted there with `collect` and `gather`. Where the files a rule needs depend on the content of another file, the rule keeps a pure function that names them, and the gate calls that function and reads the files. What a rule returns in place of `Outcome` follows the `Finding` record of ADR 0006 and is #300's to write.
- The records of the later decisions follow the same rule as the modules: data in the core, effects in the shell. The unit declaration of ADR 0005 (`Unit`, `Command`, `Verdict`, `Tool`, `Context` and the `Gate` protocol) is `plan/declaration`, and the steps it names are functions in `gates`. The result records of ADR 0006 are `plan/results` and their writer is `runtime/stream`, where #262 listed "results" under the runtime. `Entry` and `Snapshot` of ADR 0008 are in `base/git_index`, and `runtime/git` builds them.
- `runtime/git` and `runtime/notes` are today's modules at the time of the move. ADR 0008 then gives `runtime/git` the pygit2 reading beside the `git()` wrapper, which only `runtime/notes` calls from then on.
- The tests stay flat in `checks/tests/`, because module names stay unique. A new module takes a name no other package uses, which is why the writer is `stream` and not a second `results`. Only their import lines change, and `test_shell.py` becomes `test_cli.py`.
- The move rewrites the paths of 14 modules in `checks/exceptions.toml` and two lines of the README that name `checks.core.cargo` and `checks.core.sides`.
- `checks.core.cargo` becomes `checks.rules.rust.cargo`, with no alias left behind, since an alias would be dead code in this repository. sm-decomp changes its imports when it takes a revision of the standards that has the move, in its own tracker.
- The contract names change, and the drift check asks a project only for a `layers` contract with `exhaustive = true`, which the first contract is.

## Open for sign-off

- A `base` package of ten modules in place of the proposal's single `decoding.py`. The alternative keeps `decoding`, `jsonc`, `values`, `git_index` and `shell_data` as top-level modules and puts the other five in a `rules/common` package below the language rules. The imports allow it as well, though it was not simulated, and the first contract would list more names.
- `rules/repository` as the layer above the language rules, with `rust_shell`, `comment_rule` and `suppressions` in it, instead of five independent packages. Five independent packages would need `drift`, `policy`, `tool_config`, `record_formats` and `rust_shell` taken apart first.
- `attribution` in `rules/rust` and not in `plan`. It would fit `plan` only if its `ANSI` pattern moved to another module.
- `tool_config` splits per language after #300. Leaving it whole is less work, and no contract fails either way.
- The tests stay flat instead of mirroring the packages.

## Amendment, #274

The bash gate went in #274, ahead of #300. `base/shell_data`, the `shell-project` and `shell-fields` commands and `commands.py` went with it, since nothing but the bash gate called the rule commands. The two contracts are shortened as the decision above says #300 would: the last layer of the first is `plan : rules : base`, and the second is `plan`, `rules`, `base`. `cli.py` keeps `gate`, `verify-plan github` and `typescript-tools`. What #300 still removes is the argv shape the rules keep: `Request`, `Inputs.texts` and the option and operand helpers in `values`.

## Amendment, #300

#300 removes the argv shape. `Request`, `Inputs`, `option`, `options` and `operands` are gone from `base/values`, and with them `exceptions_in` and the `gathered` loop that fed a rule the files it asked for. Each rule takes typed arguments: the texts it judges, the decoded `Exceptions` and, where a call needs more than a few values, a small frozen dataclass such as `Policy`, `OxlintSetup` or `MutationRun`. The gates read the files. Where the files depend on content, the rule keeps the pure function that names them (`doc_links.targets`, `glossary.documents`, `policy.paths`, `rust_core.sources_of`, `tool_config.vulture_paths`, `tool_config.oxlint_paths`), as the decision above says.

`cli.py` parses its arguments with argparse and keeps `gate` and `verify-plan github` only. `typescript-tools` is removed, because only the gate installs the tools. A project that called it pins a Standards commit from before #300. No module parses `--name=value` by hand, and `runtime/process` is still the one module that imports `subprocess`.

The README section "Helpers for project tools" is removed (#285). `runtime/process` and `runtime/git` stay, because the runtime uses them, as ADR 0008 says, but they are not published helpers. A project that imports them pins a Standards commit from before #285.

Two rule modules passed ten dataclasses with the typed arguments, so the mutmut filter moves from `tool_config` to `rules/python/mutmut` and the Stryker staleness check from `typescript_stale` to `rules/typescript/typescript_mutation`. The rest of `tool_config` still splits per language later. `Outcome` stays the return value of the rules. The `Finding` record of ADR 0006 does not replace it yet.

