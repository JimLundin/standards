# Compromises

Principle 10 in `PRINCIPLES.md` says a rule is a check that runs in the gate. These are the places where a check alone can't apply a rule and a reviewer completes it. Each entry says what the check holds and what is left to review. A new rule that needs review is added here when it is adopted, with the principle it serves. This list is the first to revisit when one of them starts to spread.

| Rule | What the check holds | What a reviewer holds | Principle |
|---|---|---|---|
| The allowances of `exceptions.toml` (`README.md`, "Exceptions") | An entry has a path, a rule and a reason that starts with an allowance's name, and it fails as stale once it covers no finding. | That the case meets the allowance's condition, and that the entry doesn't only avoid a fix. | 10 |
| `PUR001:<package>`, `purity:<module>` (`pure-package`) | The **core** imports nothing outside its allowed modules unless an entry names it. | That the named package does no I/O when the core uses it. | 7 |
| A package's layer: `layer = "shell"` in Rust, `"standards": { "layer": ... }` in TypeScript, the import-linter layers in Python | Each layer imports only what its layer may, and the **shell**'s share of **decisions** stays under its limit. | That code declared shell performs effects, and isn't logic that belongs in the core. | 7 |
| `comment` | A comment fails unless an entry covers its file. | That the code can't be named, typed or restructured to say what the comment says. | 1 |

The checks that count decisions, lines and complexity measure how well code keeps principles 1, 2 and 7. Their limits are rules; the counts themselves are evidence, not principles.
