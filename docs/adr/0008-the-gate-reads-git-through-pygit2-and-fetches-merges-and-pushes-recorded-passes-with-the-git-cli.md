# The gate reads git through pygit2, and fetches, merges and pushes recorded passes with the git CLI

The Python runtime reads the index, the worktree and `refs/notes/checks` in process through pygit2 (libgit2). Both candidates of #275 were tried on this repository and both can do the work, so the choice rests on how much of git's behaviour `checks` would have to own. With pygit2 the snapshot is `repo.index` followed by `index.add_all()` on the in-memory copy, which is what `staged` does with `git add -A` into a copied index, and it gave git's tree id and listing bytes on every case at the first attempt. With dulwich there is no such call that leaves the real index alone. The staging has to be composed from `get_unstaged_changes`, `get_untracked_paths`, the blob normalizer and `index_entry_from_stat`, and the first composition gave a wrong tree: `get_unstaged_changes` compares content only, so a `chmod +x` on a tracked file was missed until a stat pass over every entry was added by hand. That is about 25 lines of staging rules whose agreement with `git add -A` decides every unit key, and they would be ours to keep right. pygit2 was also faster on every measurement.

The three steps that talk to `origin` or follow from it stay on the git CLI: `git fetch`, `git notes merge -s cat_sort_uniq` and `git push`. Neither library could be shown to use the credential the devbox and CI use, because this repository is public and pushing was out of bounds for the trial. What was observed argues against moving them. This devbox hands git its transport settings through `GIT_CONFIG_COUNT` (`url.<base>.insteadOf` and `credential.interactive`), and neither library's repository config showed a key set that way. libgit2 runs no credential helper and reads no `http.extraHeader`; a caller has to supply a token through a callback or `custom_headers`, so `checks` would have to find the token itself. dulwich reads `http.extraHeader` and `sslCAInfo`, but its `porcelain.fetch` takes no refspec, so a notes-only fetch goes through its low-level `client.fetch`. The union merge runs only after a fetch that has already started git, neither library has a notes merge, and `git notes merge` is one line that is known to be right. Keeping all three on the CLI also keeps Git's own diagnostic on a failed fetch, which #230 and #284 ask for.

## What was tried

The trial ran on a scratch clone of this repository at `49596bad` (499 tracked files) with pygit2 1.21.0 (libgit2 1.9.7) and dulwich 1.2.22 on CPython 3.15.2, Linux x86-64, git 2.43.0. Conductor's checkout was not available, so the timings are for this repository and for a synthetic repository of 20,000 small files with 10 modified and 10 untracked. The reference values came from `lib.sh` itself, sourced, with `STANDARDS_CACHE` pointed at a scratch folder.

The clone was dirtied with a modified file, a deleted file, a mode-only change, a file staged and then changed again, an untracked folder holding a CRLF file (`.gitattributes` says `* text=auto eol=lf`), an executable script, a symlink and a binary file, an ignored file, a tracked file under the ignored `.scratch/`, and an empty folder.

| Trial | `lib.sh` | pygit2 | dulwich |
| --- | --- | --- | --- |
| Tree id of the root, `checks` and `docs` against `tree_of` | `608ddeeb…`, `c96a6f5f…`, `88fd681e…` | equal | equal after the hand-written mode pass; root was `d512439a…` before it |
| Listing bytes against `listing` (`git ls-files -s -z -- .`) | sha256 `50aee1ea…` | equal | equal after the mode pass |
| Same two from the subfolder `checks/src`, in a linked worktree, with an unmerged path, and with an intent-to-add entry | reference | equal in all four | equal in all four |
| Real index left untouched (bytes of `.git/index` before and after) | by design | yes | yes |
| Files starting with `#!/` against `mode_scan` (5 files) | reference | equal | equal |
| Tracked and ignored files against `git ls-files -ci --exclude-standard` | `.scratch/kept.txt` | equal, by `path_is_ignored` | equal, by `IgnoreFilterManager` |
| Listing of the real index with an unmerged path | stages 1, 2, 3 | equal once the stages are taken from `index.conflicts`; iteration alone drops them | not tried |
| List the 8,606 notes of `refs/notes/checks` | 0.011 s (`git notes list`) | 0.003 s | 0.17 s |
| Write a note and overwrite one, then `git notes --ref=checks list` and `show` | reference | readable; blob and notes tree ids equal git's (`32a32f03…`) | readable; same tree id |
| First note in a repository with no notes ref | works | works | works |
| Union merge of a diverged fetched ref (one note on each side only, one equal on both, one differing) | `git notes merge -s cat_sort_uniq`, tree `e7206d76…` | hand-written, about 35 lines: same notes list and same tree id | hand-written, about 25 lines: same notes list and same tree id |
| Anonymous fetch of `+refs/notes/checks:refs/notes/origin/checks` from GitHub | works | works (`Remote.fetch`) | works through `client.fetch` only |
| Fetch or push with the devbox or CI credential | works today | not verified | not verified |
| Listing and tree id, 499 files, best of five in process | 0.066 s | 0.006 s | 0.018 s |
| Listing and tree id, 20,000 files | 0.16 s | 0.11 s | 0.44 s (1.4 s on the first call) |
| Import time | none | 0.07 s | 0.08 s |
| Shebang scan, 499 files, then 20,000 | 0.04 s, not timed | 0.04 s, 0.17 s | 0.03 s, 0.33 s |
| CPython 3.15 wheel | none needed | `cp315` for Linux glibc and musl, macOS and Windows; needs `cffi` | `cp315` for Linux glibc, macOS and Windows, and a pure `py3-none-any` wheel; needs `urllib3` |

The `lib.sh` times cover about eleven `git` processes per listing and tree id, with a warm index cache. Both libraries ship `py.typed`. Neither prototype was run under basedpyright, and nothing was tried on Windows or macOS.

## The records

```python
@dataclass(frozen=True, slots=True)
class Entry:
    path: str
    mode: str
    blob: str
    stage: int = 0


@dataclass(frozen=True, slots=True)
class Snapshot:
    root: str
    prefix: str
    tree: str
    index: FrozenList[Entry]
    worktree: FrozenList[Entry]
    ignored: FrozenList[str]
```

Both records are plain data in `base/git_index` of ADR 0007, so the plan and the rules can read them, and the `Context` of ADR 0005 carries the project's `Snapshot`. `root` is the top of the worktree and `prefix` is the project folder inside it, empty or ending in `/`, as `git rev-parse --show-prefix` gives it. `Entry.path` is relative to `root`. `index` is the real index, and `worktree` is the index after `add_all()`. `tree` is the id of the tree at `prefix` in `worktree`. `ignored` holds the tracked files that an ignore rule matches. `mode` is six octal digits as text, as in the listing.

## Consequences

- `checks` depends on `pygit2`, added with `uv add` in `checks/`. It brings `cffi` and `pycparser`, and it is GPLv2 with a linking exception.
- `runtime/git` is the one module that imports pygit2. It gives `snapshot(directory) -> Snapshot | None`, and `None` stands for "no Git worktree" (`pygit2.discover_repository` returns `None` there). It opens the repository, reads `repo.index`, copies the entries, calls `add_all()` and `write_tree()`, and never calls `index.write()`. The standards tree of a key is `snapshot(home).tree`.
- One snapshot serves every listing the bash gate takes. The project listing is the `worktree` entries under `prefix` with the prefix cut off, which is `listing`. The whole `worktree` is `doc_links_listing`. `index` and `worktree` are the two listings of `mode_snapshot`, and `ignored` is the `git ls-files -ci` of `policy`. A pure function in `base/git_index` formats entries as `b"%s %s %d\t%s\0"`, so the keys are taken from the same bytes as today.
- `Entry` takes the place of `File` in `base/git_index`, and `parse_record` and the text `listing` go when the bash gate goes (#274). Until then both exist in that module, because `checks units` and `checks mode` still read listing files that bash wrote.
- An unmerged path has no stage-0 entry in the real index. pygit2 gives its three sides only through `index.conflicts`, so `index` takes stages 1 to 3 from there. In `worktree` every entry is stage 0, because `add_all()` resolves the path to the file in the worktree, as `git add -A` does.
- The shebang is not a field. `runtime/git` gives a second function that reads the first three bytes of the blobs of given entries, and the `mode` step calls it for the `100644` entries only, which are the only ones the rule reports. The other units don't pay for the scan.
- `mode_snapshot` leaves the worktree listing empty when `core.fileMode` is false, and takes `git hash-object --no-filters exceptions.toml`. Both stay as rules of the key: `repo.config.get_bool("core.filemode")` and `pygit2.hashfile`, which gave the same id as git. `--duplication-base` resolves through `repo.revparse_single`, which gave the same commit as `git rev-parse --verify`.
- `add_all()` writes the blobs of changed files into the project's object database, and `write_tree()` writes the trees. `staged` does the same today, so nothing new is left behind.
- The index cache under `cache_root` goes, and with it `cache_root` and `STANDARDS_CACHE`, which nothing else in `lib.sh` reads. The README sentence about the standards keeping their own index goes with them.
- Lookup and record are functions of `runtime/notes` over a repository that `runtime/git` opens. Lookup walks the tree of `refs/notes/checks` and joins the fan-out folders into ids, keeping the paths that are 40 hex digits, which are the annotated ids `git notes list` gives. An absent ref is an empty list, and a ref that cannot be read as a tree is `None`, so `lookup --strict` can fail on it. Lookup does not call `repo.notes("refs/notes/checks")`, as this ADR first said: with pygit2 1.21.0 that call ends the interpreter with a segmentation fault (exit status 139) when the ref points at something that is no commit, where a `GitError` was expected, and the method is typed without its ref argument. The trial listed only a healthy ref, so it did not show this (#284). Record is `repo.create_note(message + "\n", who, who, key, ref, True)` with the signature `standards <checks@standards.invalid>`, which is `IDENTITY` of `checks.git`. The keys are not objects in the repository, and libgit2 accepts them as git does. The notes commit reads "Notes added by 'git_note_create' from libgit2" where git writes "Notes added by 'git notes add'". Nothing reads that subject.
- `runtime/notes` keeps `fetch`, the merge and `push` as they are in `checks/src/checks/notes.py`, with the three push attempts, `--if-present` through `git ls-remote --exit-code`, and git's stderr passed through to the gate's stderr, the diagnostics channel of ADR 0006. `has_origin` reads `repo.remotes`. The `git()` wrapper survives in `runtime/git` for those three commands and the `ls-remote` only, called by `runtime/notes` alone and not published as a helper. `runtime/process` stays as well, since the runtime runs every unit through it. #258 asks for `checks.git` and `checks.process` to be removed, and what is removed is their place as published helpers and the use of git for reading.
- No `git` process runs for a listing, a tree id, a mode, a shebang, or the lookup and record of notes, which is the list in #258. In a project with no `origin` the runtime starts no `git` process at all.
- pygit2 does not read `GIT_CONFIG_COUNT`. The gate reads only `core.fileMode` from config, so this matters only to someone who sets that key through the environment. An override of `remote.origin.pushurl` given that way still reaches the push, because the push is git's.
- libgit2 does its own owner check on a repository and reads `safe.directory` for it. A CI container that mounts a checkout owned by another user was not tried.
- libgit2 applies `core.autocrlf` and the `text` and `eol` attributes when it hashes worktree files, which is why the CRLF file agreed. A `filter=` driver that runs a command, such as Git LFS, was not tried. No file in the standards uses one.

## Open for sign-off

- The union merge stays on the git CLI. The pygit2 version was written and gave the same notes tree as `git notes merge -s cat_sort_uniq`, so it can move into the library if the owner wants no `git` process after a fetch. It would cost about 35 lines that have to follow git's fan-out and `cat_sort_uniq`.
- Fetch and push stay on the git CLI without a trial of pygit2 against a private remote. A trial on the devbox and in CI with their real credentials could reopen this.
- The timing is not from conductor. If conductor's checkout is much larger than 20,000 files, the number to check is the 0.11 s for a listing and tree id.
- The `mode` step reads blobs only for `100644` entries. `mode_scan` greps every tracked file today, and the result is the same because the rule reports only `100644` files.
- pygit2 is a compiled wheel with no pure-Python fallback. A platform without a `cp315` wheel would need libgit2 and a compiler, where dulwich would install anywhere.

## Amendment, #274

The bash gate went in #274 with `lib.sh`, so `checks units` and `checks mode` are gone and nothing reads a listing file that bash wrote. `parse_record` and the text `listing` stay in `base/git_index`, because the `doc-links` rule reads the listing the gate writes for it.

