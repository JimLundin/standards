# Python rule engines

What runs the housestyle rules that #321 adopted. This is the evidence for #322. The owner approves the engine per rule.

## Answer

No adopted rule needs Pylint or astroid inference. Every one fits one of three engines the standards already run:

- **ruff configuration**, for 3 rules;
- **ast-grep rule files**, beside the `slop` rules, for 29 rules;
- **stdlib `ast` functions** in `standards_python.rules`, beside `immutability`, `purity` and `structure`, for 32 rules.

`handle-results` also leans on basedpyright's `reportUnusedCallResult`, which `typeCheckingMode = "all"` already turns on. No rule is dropped for want of an engine.

The "ast with types" bucket in #321 was a guess from housestyle being a Pylint plugin. Reading the code shows that housestyle's `accept-abstract`, `return-concrete`, `rewrap-the-domain-type` and `decorators-preserve-signatures` read annotations by name, and `handle-results` matches `_ = <call>`. Where housestyle does call astroid's `safe_infer`, it is to find a called function's declared return annotation or an imported base class. That is a symbol lookup, not type inference.

## Method

- **Versions.** housestyle at `a0ea23e` (Pylint 4 with its plugin, Python 3.15.2), standards at `a046d72`, ast-grep 0.42.1 and ruff 0.17.6 from `tools.env`.
- **Rules.** Three of each kind #322 named as hard:
  - declarative: `happy-path-is-flat`, `else-is-a-guard`, `readability-budget`;
  - scope or cross-statement facts: `comprehension-past-a-guard`, `fold-the-accumulator`, `consume-iterator-once`;
  - said to need types: `accept-abstract`, `return-concrete`, `rewrap-the-domain-type`.
- **Oracle.** housestyle's own Pylint plugin, run with only those nine messages enabled. A finding is compared on file, line and rule.
- **Cases.** 25 snippets taken from housestyle's test tables for these rules, plus 52 planted functions covering the shapes the tables lack (loop and `while` tails, `elif` chains, early returns, iterators created inside loops, unions, tuple widths, `NewType` arithmetic).
- **Real code.** 253 files and 37,323 lines: the standards' `checks/src` and the `src` of every package under `packages`, housestyle's five example projects, and housestyle's own `src`.
- **Machine.** 4 cores. Each time is the best of two or three runs.

## Results

| Rule | Engine | housestyle lines | prototype lines | Cases: oracle findings matched | Real code: both, oracle only, prototype only |
|---|---|---|---|---|---|
| `happy-path-is-flat` | ast-grep | 22, shared with the next rule | 28 | 7 of 7 | 12, 0, 0 |
| `else-is-a-guard` | ast-grep | (above) | 33 | 5 of 5 | 0, 0, 0 |
| `readability-budget` | ast-grep | 6 | 23 | 5 of 5 | 34, 0, 0 |
| `comprehension-past-a-guard` | `ast` | 224, shared with `yield-the-stream` | 92 | 2 of 2 | 0, 0, 0 |
| `fold-the-accumulator` | `ast` | 232, shared with `name-each-value` | 24 | 9 of 9 | 23, 2, 0 |
| `consume-iterator-once` | `ast` | 518, shared with `stateless-fields` | 109 | 5 of 5 | 0, 0, 0 |
| `accept-abstract` | ast-grep | 85, shared with the next rule | 33 | 6 of 6 | 0, 0, 0 |
| `return-concrete` | ast-grep | (above) | 15 | 3 of 3 | 6, 0, 0 |
| `rewrap-the-domain-type` | `ast` | 47 | 32 | 4 of 4 | 0, 0, 0 |

Lines are non-blank lines of rule code. The prototype's `ast` rules also share 19 lines of imports and tree walking. The prototype reported nothing on the cases that the oracle did not.

Every real-code finding is in the standards' own code. housestyle's examples and source have none from either engine, so neither engine has a false finding there.

**The two oracle-only findings are housestyle false findings.** Both are an inner loop's own target that shares a name with an earlier binding: `for name, value in rules.items()` in `packages/typescript/src/standards_typescript/rules/typescript_config.py`, and `for name, value in assignments(child, visible)` in `packages/python/src/standards_python/rules/data_index.py`. A loop target gets a fresh value on each pass, so nothing is carried. That shape is `name-each-value`'s to report, not `fold-the-accumulator`'s.

**Hand check.** Nine of the agreed findings, three each for `fold-the-accumulator`, `readability-budget` and `happy-path-is-flat`, all match the rule as written. Examples are `grouped |= {...}` in a loop in `packages/typescript/src/standards_typescript/rules/typescript_layers.py` and three `for` clauses in `checks/src/checks/rules/docs/glossary.py`.

The first prototype run missed findings in three places, fixed before the numbers above: a tuple target (`base, _, _ = base.rpartition(".")`), which binding of an accumulator to report, and an iterator created inside the loop that consumes it. Each fix is a few lines, and each is a case the port's tests must hold.

### Wall time over the 253 files

| Run | Time |
|---|---|
| Pylint with housestyle, the nine rules | 20.0 s |
| Pylint with housestyle, one cheap rule (`happy-path-is-flat`) | 6.5 s |
| Pylint with housestyle, all 77 rules | 24.7 s |
| ast-grep, the five rule files | 0.07 s (0.30 s on one thread) |
| stdlib `ast`, the four rules, one process | 1.1 s |

Pylint spends 6.5 s building astroid trees before any rule runs, and the inference-backed checkers add most of the rest. The prototype's `ast` rules each walk every function again. A port shares one parse per file with `immutability`, `purity` and `structure`, and the per-unit key from the gate keeps reruns to changed files.

## What each engine can and can't say

- **ast-grep** holds any rule about one statement and its children, including "the last statement of a body" (`nthChild` with `reverse`) and "the only statement of an `else`". It can't count. `readability-budget` lists each way of reaching three: a third `for`, a third `if`, `$A and $B and $C`, and a second `if` beside a boolean operator. A budget other than 2 would mean rewriting the rule. A relational rule needs a positive matcher, so "has a second statement" is written `nthChild: 2, pattern: $SECOND`.
- **stdlib `ast`** holds rules that compare statements: a name bound before a loop and read and rebound inside it, a buffer only ever appended to, and a single-use iterator traversed twice on paths that can both run. These need the branch arm of each traversal and whether that arm leaves. A port can reuse the walking helpers of `immutability` and `purity`.
- **Symbol lookup**, not inference, is what `consume-iterator-once`, `stateless-fields`, `guarded-vendor-calls` and `structural-inheritance` need. The prototype resolves a called function's return annotation within the module. Resolving an imported name to its definition across modules is the one piece no current rule in `standards_python.rules` provides. `structural-inheritance` is the rule that needs it most, because a base class is usually imported.
- **basedpyright** knows the type of every call. `reportUnusedCallResult` already reports a discarded non-`None` result, which is `handle-results`' main case. The ast-grep rule only adds the ban on `_ = <call>` in the core.
- **ruff** has partial neighbours, none of them a full rule: `PERF401` (an unguarded append loop), `B031` (reusing a `groupby` group) and `RET505`–`RET508` (`else` after an exit).

## Engine per adopted rule

Proposed for approval. The nine prototyped rules are in bold. Ids are as #321 gives them.

**ruff configuration (3).** `no-cast`, `lazy-import` and `no-typing-escape`, as `TID251` entries.

**ast-grep (29).** `closed-typeddict`, `strenum-auto`, **`happy-path-is-flat`**, **`else-is-a-guard`**, `type-tests-are-variants`, `match-ends-in-a-catchall`, `typeis-predicate`, `structured-tasks`, **`readability-budget`**, `flattening-unpacking`, `the-consumer-freezes`, `names-stay-bound`, `attributes-are-declared`, `namespaces-are-declared`, `classes-are-named`, `closures-return-values`, `assert-meaningful`, `core-no-raise`, `core-no-while`, `static-imports`, `declared-class-hooks`, `no-reflection`, `static-builtins`, `explicit-lifetime`, `closed-callables`, **`accept-abstract`**, **`return-concrete`**, `decorators-preserve-signatures`, and `handle-results` (the `_ = <call>` ban, with basedpyright's `reportUnusedCallResult` for the rest).

`accept-abstract` and `return-concrete` move here from "ast with types". `decorators-preserve-signatures` does too, because housestyle checks it by matching a `Callable` annotation with unspecified parameters. The rules limited to the core need the core's paths as the rule's `files`. That is how `slop` rules are scoped today.

**stdlib `ast` (32).** `dataclass-flags` (IMM001 widened), `immutable-annotations` (IMM002 widened), `the-core-touches-nothing` (PUR001 and PUR002 widened), `direct-attributes`, `keyword-only-exception`, `immutable-literals`, `immutable-constructors`, `declarations-are-final`, `states-are-variants`, `bind-the-match-subject`, `the-handler-concludes`, `pure-import-time`, `keyword-only-tail`, `keywords-are-declared`, `name-the-fields`, `parameters-are-not-mutated`, **`comprehension-past-a-guard`**, `yield-the-stream`, `stream-is-an-iterator`, `mapping-merge`, `name-each-value`, `replace-the-record`, `bind-in-the-test`, **`fold-the-accumulator`**, `import-the-name`, `bounded-iteration`, `cancellation-propagates`, **`consume-iterator-once`**, **`rewrap-the-domain-type`**, `stateless-fields`, `guarded-vendor-calls` and `structural-inheritance`.

The last four need symbol lookup. `structural-inheritance` needs it across modules. `the-handler-concludes`, `handle-results`, `core-no-raise` and `guarded-vendor-calls` still wait on #323. Pylint's `too-few-public-methods`, adopted as a non-rule requirement, is a class-body count and goes with these.

**Dropped: none.** `states-are-variants` stays approximate, as housestyle's rationale already says, and it ports as written.

## For #324

- Port the stdlib `ast` rules as functions on one shared parse. Take each rule's housestyle test table as its catalog cases (#316). The tables are already in the failing-and-passing shape the harness wants.
- Write each `fold-the-accumulator` case for a tuple target and for a loop target reused across loops, the two places the oracle and the first prototype disagreed.
- `name-each-value` and `fold-the-accumulator` share their binding analysis in housestyle. Port them together, so that a reused loop target goes to `name-each-value`.
- Add a module-level symbol table (name to definition, following `from x import y` within the project) before porting the four symbol-lookup rules.

## Prototype sources

These ran outside the gate. They aren't production code.

<details>
<summary>ast-grep rule files (5)</summary>


Rule file for happy-path-is-flat:

```yaml
id: happy-path-is-flat
language: python
severity: error
message: the last `if` wraps the work; invert it into a guard that leaves early
rule:
  kind: if_statement
  nthChild: { position: 1, reverse: true }
  not: { has: { field: alternative, pattern: $ALT } }
  inside:
    kind: block
    inside:
      field: body
      any:
        - kind: function_definition
        - kind: for_statement
        - kind: while_statement
  has:
    field: consequence
    all:
      - has: { nthChild: 2, pattern: $SECOND }
      - not:
          has:
            nthChild: { position: 1, reverse: true }
            any:
              - kind: return_statement
              - kind: raise_statement
              - kind: continue_statement
              - kind: break_statement
```

Rule file for else-is-a-guard:

```yaml
id: else-is-a-guard
language: python
severity: error
message: this `else` holds nothing but an exit; put it above the work as a guard
rule:
  kind: if_statement
  not: { has: { kind: elif_clause } }
  all:
    - has:
        field: alternative
        kind: else_clause
        has:
          field: body
          not: { has: { nthChild: 2, pattern: $SECOND } }
          has:
            nthChild: 1
            any:
              - kind: return_statement
              - kind: raise_statement
              - kind: continue_statement
              - kind: break_statement
    - has:
        field: consequence
        all:
          - has: { nthChild: 2, pattern: $SECOND }
          - not:
              has:
                nthChild: { position: 1, reverse: true }
                any:
                  - kind: return_statement
                  - kind: raise_statement
                  - kind: continue_statement
                  - kind: break_statement
```

Rule file for readability-budget:

```yaml
id: readability-budget
language: python
severity: error
message: more than two `for`s or two conditions in one comprehension; name the idea
utils:
  bool-chain:
    any:
      - pattern: $A and $B and $C
      - pattern: $A or $B or $C
rule:
  all:
    - any:
        - kind: list_comprehension
        - kind: set_comprehension
        - kind: dictionary_comprehension
        - kind: generator_expression
    - any:
        - has: { kind: for_in_clause, nthChild: { position: 3, ofRule: { kind: for_in_clause } } }
        - has: { kind: if_clause, nthChild: { position: 3, ofRule: { kind: if_clause } } }
        - has: { kind: if_clause, has: { matches: bool-chain } }
        - all:
            - has: { kind: if_clause, nthChild: { position: 2, ofRule: { kind: if_clause } } }
            - has: { kind: if_clause, has: { kind: boolean_operator } }
```

Rule file for accept-abstract:

```yaml
id: accept-abstract
language: python
severity: error
message: a parameter names a concrete collection; accept `Sequence` or `Mapping`
utils:
  concrete:
    any:
      - kind: identifier
        regex: ^(list|dict|set|frozenset|frozendict|MappingProxyType)$
      - kind: generic_type
        has:
          nthChild: 1
          regex: ^(list|dict|set|frozenset|frozendict|MappingProxyType)$
      - kind: generic_type
        all:
          - has: { nthChild: 1, regex: ^tuple$ }
          - has: { kind: type_parameter, has: { kind: type, has: { kind: ellipsis } } }
      - kind: identifier
        regex: ^tuple$
  atom:
    any:
      - matches: concrete
      - kind: union_type
        has: { matches: atom }
      - kind: type
        has: { nthChild: 1, matches: atom }
rule:
  any:
    - kind: typed_parameter
    - kind: typed_default_parameter
  has:
    field: type
    matches: atom
```

Rule file for return-concrete:

```yaml
id: return-concrete
language: python
severity: error
message: the return type promises a mutable collection; return a frozen one
rule:
  kind: function_definition
  has:
    field: return_type
    has:
      nthChild: 1
      any:
        - kind: identifier
          regex: ^(list|dict|set)$
        - kind: generic_type
          has: { nthChild: 1, regex: ^(list|dict|set)$ }
```

</details>

<details>
<summary>stdlib <code>ast</code> rules (4)</summary>

```python
"""Prototype: four housestyle rules on the stdlib `ast`, for #322. Not production code."""

import ast
import json
import sys
from pathlib import Path

DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)
LOOPS = (ast.For, ast.AsyncFor, ast.While)
EXITS = (ast.Return, ast.Raise, ast.Continue, ast.Break)


def own(node):
    """Yield what a definition contains, stopping at nested definitions."""
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        if isinstance(child, DEFS):
            continue
        yield child
        stack.extend(ast.iter_child_nodes(child))


def functions(tree):
    return (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))


# -- comprehension-past-a-guard -------------------------------------------------
GROWTH = ("append", "extend")
DECISIONS = (ast.If, ast.For, ast.While, ast.Try, ast.TryStar, ast.With, ast.Match,
             ast.Continue, ast.Break, ast.Pass, ast.Raise)


def grown(stmt, held):
    match stmt:
        case ast.Expr(value=ast.Call(func=ast.Attribute(value=ast.Name(id=name), attr=how))):
            return name == held and how in GROWTH
    return False


def mentions(node, held):
    return sum(isinstance(n, ast.Name) and n.id == held for n in ast.walk(node))


def growths(node, held):
    return sum(grown(n, held) for n in ast.walk(node))


def bound(node, skip):
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        if child is skip:
            continue
        if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
            yield child.id
        stack.extend(ast.iter_child_nodes(child))


def statements(loop):
    stack = list(ast.iter_child_nodes(loop))
    while stack:
        child = stack.pop()
        if isinstance(child, ast.stmt):
            yield child
            if isinstance(child, DEFS):
                continue
        if isinstance(child, (ast.stmt, ast.match_case, ast.excepthandler)):
            stack.extend(ast.iter_child_nodes(child))


def names_of(target):
    inner = list(ast.walk(target))
    if any(isinstance(n, (ast.Attribute, ast.Subscript)) for n in inner):
        return frozenset()
    return frozenset(n.id for n in inner if isinstance(n, ast.Name))


def fills(stmt, held, before):
    match stmt:
        case ast.Assign(targets=[target]) | ast.AugAssign(target=target) | ast.AnnAssign(target=target):
            names = names_of(target)
            return bool(names) and names.isdisjoint(before)
    return grown(stmt, held) or isinstance(stmt, DECISIONS)


def stock_covered(node, held):
    match node:
        case ast.If(body=[only], orelse=[]):
            return stock_covered(only, held)
        case ast.For(target=ast.Name(), body=[only], orelse=[]):
            return stock_covered(only, held)
    return grown(node, held)


def passes(stmt, before):
    match stmt:
        case ast.If(body=[ast.Continue()], orelse=[]):
            return True
        case ast.Assign(targets=[ast.Name(id=name)]) | ast.AnnAssign(target=ast.Name(id=name)):
            return name not in before
    return False


def reducible(stmts, held, before):
    if not stmts or not all(passes(s, before) for s in stmts[:-1]):
        return False
    match last := stmts[-1]:
        case ast.If(body=[yes], orelse=[no]):
            return grown(yes, held) and grown(no, held)
        case ast.If(orelse=[]) | ast.For(orelse=[]):
            return reducible(last.body, held, before)
    return grown(last, held)


def says_it(loop, func, held):
    match loop:
        case ast.For(body=body, orelse=[]):
            return reducible(body, held, frozenset(bound(func, loop)))
    return False


def past_a_guard(func):
    body = list(own(func))
    if any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in body):
        return
    seeded = sorted({t.id for n in body
                     for t in ([n.target] if isinstance(n, ast.AnnAssign) else getattr(n, "targets", []))
                     if isinstance(n, (ast.Assign, ast.AnnAssign)) and isinstance(n.value, ast.List)
                     and isinstance(t, ast.Name) and (isinstance(n, ast.AnnAssign) or len(n.targets) == 1)})
    for held in seeded:
        loops = [n for n in body if isinstance(n, LOOPS) and growths(n, held)]
        loops = [l for l in loops if not any(o is not l and any(f is l for f in ast.walk(o)) for o in loops)]
        if not loops:
            continue
        captured = any(mentions(n, held) for n in ast.walk(func)
                       if n is not func and isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)))
        before = lambda loop: frozenset(bound(func, loop))
        only = all(mentions(l, held) == growths(l, held)
                   and all(fills(s, held, before(l)) for s in statements(l)) for l in loops)
        if captured or not only or all(stock_covered(l, held) for l in loops):
            continue
        if all(says_it(l, func, held) for l in loops):
            yield func.lineno, "comprehension-past-a-guard"


# -- fold-the-accumulator -------------------------------------------------------
def fold(func):
    """A name bound before a loop and rebound inside it from its own value."""
    body = list(own(func))
    reported = set()
    for loop in sorted((n for n in body if isinstance(n, LOOPS)), key=lambda n: n.lineno):
        targets = names_of(loop.target) if isinstance(loop, (ast.For, ast.AsyncFor)) else frozenset()
        writes = sorted((n for n in own(loop) if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign))),
                        key=lambda n: (n.lineno, n.col_offset))
        for stmt in writes:
            if stmt in loop.orelse:
                continue
            for tgt in ([stmt.target] if not isinstance(stmt, ast.Assign) else stmt.targets):
              for name in sorted(names_of(tgt)):
                if name == "_" or name in targets or name in reported:
                    continue
                reads = isinstance(stmt, ast.AugAssign) or any(
                    isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load)
                    and n.lineno <= stmt.end_lineno for n in ast.walk(loop))
                earlier = any(isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Store)
                              and n.lineno < loop.lineno for n in body) or any(
                    a.arg == name for a in ast.walk(func.args) if isinstance(a, ast.arg))
                if reads and earlier:
                    reported.add(name)
                    yield stmt.lineno, "fold-the-accumulator"


# -- consume-iterator-once ------------------------------------------------------
LAZY = {"map", "filter", "zip", "enumerate", "reversed", "iter"}
ITERTOOLS = {"accumulate", "batched", "chain", "combinations", "combinations_with_replacement",
             "compress", "count", "cycle", "dropwhile", "filterfalse", "groupby", "islice",
             "pairwise", "permutations", "product", "repeat", "starmap", "takewhile", "zip_longest"}
STREAM_TYPES = {"Iterator", "Generator", "AsyncIterator", "AsyncGenerator"}
CONSUMERS = {"list", "tuple", "set", "frozenset", "dict", "sorted", "sum", "min", "max", "any",
             "all", "len", "sorted", "str.join"}


def head(node):
    match node:
        case ast.Subscript(value=value):
            return head(value)
        case ast.Name(id=name) | ast.Attribute(attr=name):
            return name
    return ""


def single_use(value, streams):
    match value:
        case ast.GeneratorExp():
            return True
        case ast.Call(func=func):
            name = head(func)
            if isinstance(func, ast.Attribute) and name == "from_iterable":
                return True
            return name in LAZY | ITERTOOLS or name in streams
    return False


def paths(func):
    """Map each node to the tuple of (branch id, arm) choices that lead to it."""
    where = {}

    def visit(node, path):
        where[id(node)] = path
        match node:
            case ast.If(test=test, body=body, orelse=orelse):
                visit(test, path)
                for arm, stmts in enumerate((body, orelse)):
                    leaves = bool(stmts) and isinstance(stmts[-1], EXITS)
                    for s in stmts:
                        visit(s, path + ((id(node), arm, leaves),))
                return
            case ast.IfExp(test=test, body=b, orelse=o):
                visit(test, path)
                visit(b, path + ((id(node), 0, False),))
                visit(o, path + ((id(node), 1, False),))
                return
            case ast.Match(subject=subject, cases=cases):
                visit(subject, path)
                for arm, case in enumerate(cases):
                    leaves = bool(case.body) and isinstance(case.body[-1], EXITS)
                    visit(case, path + ((id(node), arm, leaves),))
                return
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, DEFS):
                visit(child, path)

    for stmt in func.body:
        visit(stmt, ())
    return where


def compatible(a, b):
    """Whether an earlier traversal at path `a` can run before one at path `b`."""
    later = {branch: arm for branch, arm, _ in b}
    return all(later[branch] == arm if branch in later else not leaves
               for branch, arm, leaves in a)


def consumptions(func, name, binding=None):
    """Yield (node, repeated) for each traversal that exhausts `name`."""
    loops = [n for n in own(func) if isinstance(n, LOOPS)]
    for n in own(func):
        hit = None
        match n:
            case ast.For(iter=ast.Name(id=x)) | ast.AsyncFor(iter=ast.Name(id=x)) if x == name:
                hit = n
            case ast.comprehension(iter=ast.Name(id=x) as it) if x == name:
                hit = it
            case ast.Call(func=f, args=[ast.Name(id=x), *_]) if x == name and head(f) in CONSUMERS:
                hit = n
            case ast.Call(func=ast.Attribute(attr="join"), args=[ast.Name(id=x)]) if x == name:
                hit = n
            case ast.Compare(ops=[ast.In() | ast.NotIn()], comparators=[ast.Name(id=x)]) if x == name:
                hit = n
            case ast.Starred(value=ast.Name(id=x)) if x == name:
                hit = n
        if hit is None:
            continue
        repeated = any(l is not hit and any(c is hit for c in ast.walk(l))
                       and not any(c is binding for c in ast.walk(l)) for l in loops)
        yield hit, repeated


def iterator_once(tree):
    streams = {f.name for f in functions(tree) if head(f.returns) in STREAM_TYPES}
    for func in functions(tree):
        where = paths(func)
        for stmt in own(func):
            match stmt:
                case ast.Assign(targets=[ast.Name(id=name)], value=value) if single_use(value, streams):
                    pass
                case ast.AnnAssign(target=ast.Name(id=name), annotation=ann) if head(ann) in STREAM_TYPES:
                    pass
                case _:
                    continue
            seen = []
            for node, repeated in sorted(consumptions(func, name, stmt), key=lambda c: (c[0].lineno, c[0].col_offset)):
                here = where.get(id(node), ())
                if repeated or any(compatible(p, here) for p in seen):
                    yield node.lineno, "consume-iterator-once"
                seen.append(here)
        for arg in (a for a in ast.walk(func.args) if isinstance(a, ast.arg)):
            if head(arg.annotation) not in STREAM_TYPES:
                continue
            seen = []
            for node, repeated in sorted(consumptions(func, arg.arg), key=lambda c: (c[0].lineno, c[0].col_offset)):
                here = where.get(id(node), ())
                if repeated or any(compatible(p, here) for p in seen):
                    yield node.lineno, "consume-iterator-once"
                seen.append(here)


# -- rewrap-the-domain-type -----------------------------------------------------
def domains(tree):
    found = {}
    for stmt in tree.body:
        match stmt:
            case ast.Assign(targets=[ast.Name(id=name)], value=ast.Call(func=f, args=[_, base])) if head(f) == "NewType":
                found[name] = head(base)
            case ast.TypeAlias(name=ast.Name(id=name), value=value):
                pass
    return found


def rewrap(tree):
    table = domains(tree)
    for func in functions(tree):
        returned = head(func.returns)
        if not returned or returned in table:
            continue
        args = [a for a in ast.walk(func.args) if isinstance(a, ast.arg) and a.annotation is not None]
        carried = {a.arg for a in args if table.get(head(a.annotation)) == returned}
        if not carried:
            continue
        for node in own(func):
            if isinstance(node, ast.Return) and isinstance(node.value, ast.BinOp) and any(
                    isinstance(p, ast.Name) and p.id in carried for p in ast.walk(node.value)):
                yield node.lineno, "rewrap-the-domain-type"


def check(path):
    tree = ast.parse(path.read_bytes(), filename=str(path))
    found = []
    for func in functions(tree):
        found += past_a_guard(func)
        found += fold(func)
    found += iterator_once(tree)
    found += rewrap(tree)
    return found


if __name__ == "__main__":
    for root in sys.argv[1:]:
        for path in sorted(Path(root).rglob("*.py")) if Path(root).is_dir() else [Path(root)]:
            for line, rule in sorted(set(check(path))):
                print(json.dumps({"path": str(path), "line": line, "rule": rule}))
```

</details>
