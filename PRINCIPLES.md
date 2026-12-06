# Principles

Every rule serves one of these. A rule that serves none is not adopted.

1. **Reader first.** No comments: rename, type or restructure the code instead. A failed assertion shows both values it compared.
2. **Fits in your head.** A function is understood from its own text; its size, nesting and arguments are limited.
3. **One form per job.** Each task has one idiom.
4. **Nothing decoded.** States have names and data has declared types. Outside data is decoded once, by a schema; no flags, sentinels, untyped JSON or delimited fields.
5. **A name means one thing.** No reused bindings; one word per term.
6. **One purpose per item.** A package, module or function does one job, and a package belongs to one layer.
7. **Effects only in the shell.** The core takes and returns data, never callbacks or services. The shell and the UI make few **decisions**; logic moves to the core.
8. **Data is immutable and ordered.** No mutation, and no hash-ordered iteration.
9. **Failure is a value.** The core returns failures; it never throws.
10. **Rules are mechanical.** A rule is a check a tool runs. Scripts are Python, not shell. A rule is relaxed only in `exceptions.toml`, never in place.

## Exceptions

An entry's reason starts with an allowance and says how the case meets it. Avoiding a fix is never an allowance, and an entry that covers nothing fails.

- `shell-effect`: a shell file whose job is the effect itself, the shell's decoder, or a test that must run the real program.
- `pure-package`: a package that does no I/O; say what it computes.
- `external-caller`: a name reached from outside the project; name the caller.
- `interpreter-only`: a script that runs only through its interpreter.
- `shipped-file`: a file the standards ship into projects.
- `third-party-shape`: code or a format the project doesn't own fixes the shape.
- `loading-convention`: a framework loads the file in a way the rule forbids.
- `inherited-signature`: an override that must keep its signature.
- `ordered-implementation`: the `ordered` collections themselves.
- `equivalent-mutant`: every surviving mutant is equivalent; name each.

Whether an entry fits its allowance is a reviewer's call, the one place the rules need judgement.
