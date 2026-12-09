# Standards

Shared tool configuration and checks that hold Python, Rust and TypeScript projects to one design: a pure **core** of data and pure functions, and a thin **shell** that performs the effects and calls it. [PRINCIPLES.md](PRINCIPLES.md) says why; [GLOSSARY.md](GLOSSARY.md) defines the terms. A project pins a commit of this repository.

Install [uv](https://docs.astral.sh/uv/), declare the project's parts in its `checks.toml`, and run their checks from its root:

```bash
uv run --frozen -q --all-packages --project /path/to/standards/checks python -I -m checks run [PART...]
uv run --frozen -q --all-packages --project /path/to/standards/checks python -I -m checks verify
```

`checks run` runs each check that has no pass for its inputs and pushes the passes it records. `checks verify` runs nothing and fails naming each check without a pass. In this repository, run `checks run` on the branch before `gh pr merge <n>`; the merge queue runs `checks verify`. Record the tool outputs a package's tests replay with:

```bash
cd packages/python && uv run --frozen -q python -m tests.record
```
