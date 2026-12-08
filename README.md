# Standards

Shared tool configuration and checks that hold Python, Rust and TypeScript projects to one design: a pure **core** of data and pure functions, and a thin **shell** that performs the effects and calls it. [PRINCIPLES.md](PRINCIPLES.md) says why; [GLOSSARY.md](GLOSSARY.md) defines the terms. A project pins a commit of this repository.

Install [uv](https://docs.astral.sh/uv/), then gate a project:

```bash
uv run --frozen -q --all-packages --project /path/to/standards/checks python -I -m checks gate <language> [commit|step|release] [project]
```

`--help` lists the options. In this repository, branch from the merge queue's tip and run `checks gate-all queue`, which proves the branch and pushes its passes, before `gh pr merge <n>`; the queue runs `checks gate-all queue --verify`:

```bash
checks gate-all commit
checks gate-all queue
checks gate python commit checks
checks summary [FILE]
cd packages/python && uv run --frozen -q python -m tests.record
```
