# Glossary

**Core**:
The pure layer of a project: packages that take and return only data and perform no effects.
_Avoid_: domain, model, lib

**Shell**:
The imperative layer of a project: binaries and packages that perform effects and call the core. In TypeScript, the code that runs Effect.
_Avoid_: boundary, adapter, infrastructure

**Decision**:
A branch the code writes: an `if`, a ternary or a multi-arm `match`/`switch`, a loop, a run of `&&`/`||`/`??`/`and`/`or`, in Python a `try` with several handlers, and, in TypeScript, a branching Effect combinator. The thin-shell rules count them. A comprehension's `for` and `if`, like Rust's iterator adapters and TypeScript's `.filter`/`.map`, is not a decision; what is written inside it counts as it would elsewhere.

**NPath**:
The number of acyclic paths through a function, after Nejmeh: the paths of a branch add and the paths of a sequence multiply. An `if` has its two branches' paths and one more for each `&&`/`||`/`??`/`and`/`or` in its test; a loop runs its body once or not at all; a `match`/`switch` has the sum of its arms, and one more when no arm catches every value. The function records that carry decisions carry it, as a measure with no limit, up to 2^53 − 1.
_Avoid_: path complexity, path count

**UI**:
The browser layer of a TypeScript project: React packages that render views and run their effects in atoms. Like the shell, it calls the core and the core never calls it.
_Avoid_: frontend, client, view layer

**Contract**:
A core definition both the shell and the UI build on: the Schemas and `HttpApi` or `Rpc` group definitions of what crosses between them.
_Avoid_: interface, DTO, API types

**View model**:
The data a core function computes for a component to render, so that the component holds no logic of its own.
_Avoid_: presenter, props mapper
