# Compromises

Principle 10 of `PRINCIPLES.md` says a rule is a check a tool runs. The rules on this page are applied in part by a reviewer instead, because no check can yet decide them. Each entry says what the reviewer decides and what keeps the rule from spreading. This page is the first list to revisit when a rule here starts to be applied unevenly.

| Rule | What the reviewer decides | What confines it |
|---|---|---|
| The allowances of `exceptions.toml` (README, "Exceptions") | Whether an entry's case meets the allowance its reason names. | A check requires the allowance's name and fails a stale entry, so only the judgement of fit is left to review. |
| `equivalent-mutant` | Whether each surviving mutant the reason names is equivalent to the original code. | The reason names each mutant, and the entry goes stale when the mutant is killed or gone. |
| `pure-package` | Whether a package does no I/O when the core uses it. | The reason says what the package computes, and the entry names one package. |

Housestyle's `states-are-variants` and subset's `docs/compromises.md` add entries here as #321 and #326 adopt them.
