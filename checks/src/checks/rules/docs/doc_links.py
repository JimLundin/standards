from functools import reduce
from itertools import pairwise
from pathlib import PurePosixPath
from re import compile as regex
from typing import Final, final
from unicodedata import category
from urllib.parse import unquote, urlsplit
lazy from collections.abc import Iterator, Mapping, Sequence

from markdown_it import MarkdownIt, rules_inline
from markdown_it.token import Token
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
    OrderedSet,
)
from standards_runtime.records import record
lazy from markdown_it.parser_inline import RuleFuncInlineType
lazy from markdown_it.rules_inline import StateInline

from checks.base.git_index import listing
from checks.base.values import normalized, summarized, text
lazy from checks.base.values import Outcome


@final
@record
class Link:
    destination: str
    target: str
    anchor: str


@final
@record
class Span:
    line: int
    content: str
    path: str


@final
@record
class Scope:
    prefix: str
    files: FrozenOrderedSet[str]
    parts: FrozenList[str]

    def owns(self, path: str) -> bool:
        holders = FrozenList(
            part for part in self.parts if path.startswith(part)
        )
        return not holders or max(holders, key=len) == self.prefix

    @property
    def sources(self) -> FrozenList[str]:
        return FrozenList(
            path
            for path in filter(is_markdown, self.files)
            if path.startswith(self.prefix) and self.owns(path)
        )

    def links(self, texts: Mapping[str, str]) -> FrozenList[tuple[str, Link]]:
        return FrozenList(
            (source, link)
            for source in self.sources
            for destination in destinations(parse(text(texts, path=source)))
            if (link := relative_link(source, destination=destination))
            is not None
        )


def scope_of(index: str, *, prefix: str, parts: Sequence[str] = ()) -> Scope:
    files = FrozenOrderedSet(file.path for file in listing(index))
    return Scope(prefix=prefix, files=files, parts=FrozenList(parts))


def is_markdown(path: str) -> bool:
    return path.lower().endswith((".md", ".markdown"))


SOURCE_BREAK: Final = "source_break"
SLUG_PUNCTUATION: Final = FrozenOrderedSet(" _-")


def source_breaks(rule: RuleFuncInlineType) -> RuleFuncInlineType:
    def apply(state: StateInline, *, silent: object) -> bool:
        start = state.pos
        previous = len(state.tokens)
        matched = rule(state, silent is True)
        if matched and silent is not True:
            represented = sum(map(line_breaks, state.tokens[previous:]))
            skipped = state.src.count("\n", start, state.pos) - represented
            breaks = FrozenList(
                Token(SOURCE_BREAK, "", 0, level=state.level)
                for _ in range(skipped)
            )
            state.tokens.extend(breaks)
            state.tokens_meta.extend(None for _ in breaks)
        return matched

    return lambda state, silent: apply(state, silent=silent)


def parse(source: str) -> FrozenList[Token]:
    parser = MarkdownIt()
    for name, rule in (
        ("backticks", rules_inline.backtick),
        ("link", rules_inline.link),
        ("image", rules_inline.image),
        ("html_inline", rules_inline.html_inline),
    ):
        parser.inline.ruler.at(name, source_breaks(rule))
    return FrozenList(parser.parse(source))


def destinations(tokens: Sequence[Token]) -> FrozenList[str]:
    return FrozenList(
        target
        for token in tokens
        for target in (
            token.attrGet("href"),
            token.attrGet("src"),
            *destinations(token.children or ()),
        )
        if isinstance(target, str)
    )


def relative_link(source: str, *, destination: str) -> Link | None:
    if destination.startswith("/"):
        return None
    url = urlsplit(destination)
    if url.scheme:
        return None
    target = normalized(str(PurePosixPath(source).parent / unquote(url.path)))
    return Link(
        destination=destination,
        target=(target or ".") if url.path else source,
        anchor=unquote(url.fragment),
    )


def targets(scope: Scope, *, sources: Mapping[str, str]) -> FrozenList[str]:
    return FrozenList(
        FrozenOrderedSet(
            link.target
            for _, link in scope.links(sources)
            if heading_target(link, files=scope.files)
        )
    )


def heading_text(tokens: Sequence[Token]) -> str:
    return "".join(
        token.content
        if token.type in {"text", "code_inline"}
        else heading_text(token.children or ())
        for token in tokens
    )


def slug(title: str) -> str:
    return "".join(
        character.replace(" ", "-")
        for character in title.lower()
        if character in SLUG_PUNCTUATION
        or category(character).startswith(("L", "M", "N"))
    )


def free_anchor(used: OrderedSet[str], *, base: str, suffix: int = 0) -> str:
    anchor = f"{base}-{suffix}" if suffix else base
    if anchor not in used:
        return anchor
    return free_anchor(used, base=base, suffix=suffix + 1)


def add_anchor(used: OrderedSet[str], base: str) -> FrozenOrderedSet[str]:
    return used | FrozenOrderedSet((free_anchor(used, base=base),))


def anchors(source: str) -> FrozenOrderedSet[str]:
    return reduce(
        add_anchor,
        (
            slug(heading_text(inline.children or ()))
            for before, inline in pairwise(parse(source))
            if before.type == "heading_open"
        ),
        FrozenOrderedSet[str](),
    )


PATH_EXTENSIONS: Final = (
    ".py",
    ".rs",
    ".ts",
    ".tsx",
    ".toml",
    ".json",
    ".yml",
    ".yaml",
    ".md",
    ".sh",
    ".env",
    ".lock",
)
NOT_A_PATH: Final = regex(r"\s|[*?\[\]{}<>]|://|^[-/~]")
SPAN_FIX: Final = "fix: name a path that exists, or drop the code span"
LINE_SUFFIX: Final = regex(r":\d+(?:-\d+)?$")


def span_path(content: str) -> str | None:
    if not content or NOT_A_PATH.search(content):
        return None
    path = LINE_SUFFIX.sub("", content).rstrip("/")
    if "/" in path or path.endswith(PATH_EXTENSIONS):
        return path
    return None


def line_breaks(token: Token) -> int:
    return 1 if token.type in {"softbreak", "hardbreak", SOURCE_BREAK} else 0


def inline_spans(inline: Token) -> Iterator[Span]:
    first = next(iter(inline.map or (0,))) + 1
    children = inline.children or ()
    return (
        Span(
            line=first + sum(map(line_breaks, children[:index])),
            content=token.content,
            path=path,
        )
        for index, token in enumerate(children)
        if token.type == "code_inline" and (path := span_path(token.content))
    )


def path_spans(tokens: Sequence[Token]) -> FrozenList[Span]:
    return FrozenList(
        span
        for token in tokens
        if token.type == "inline"
        for span in inline_spans(token)
    )


def span_resolves(
    source: str, *, path: str, paths: OrderedSet[str], names: OrderedSet[str]
) -> bool:
    if "/" not in path:
        return path in names
    document = PurePosixPath(source)
    return any(
        normalized(str(base / path)) in paths
        for base in (document.parent, *document.parent.parents)
    )


def heading_target(link: Link, *, files: OrderedSet[str]) -> bool:
    return (
        bool(link.anchor) and link.target in files and is_markdown(link.target)
    )


def finding(
    source: str,
    *,
    link: Link,
    paths: OrderedSet[str],
    headings: Mapping[str, FrozenOrderedSet[str]],
) -> str:
    if link.target not in paths:
        return f"{source}: {link.destination}; fix: link to an existing project path"
    match headings.get(link.target):
        case None:
            return ""
        case anchors if link.anchor and link.anchor not in anchors:
            return f"{source}: {link.destination}; fix: use an existing heading anchor"
        case _:
            return ""


def span_findings(
    scope: Scope, *, texts: Mapping[str, str], paths: OrderedSet[str]
) -> FrozenList[str]:
    names = FrozenOrderedSet(PurePosixPath(file).name for file in scope.files)
    return FrozenList(
        f"{source.removeprefix(scope.prefix)}:{span.line}: `{span.content}`; {SPAN_FIX}"
        for source in scope.sources
        for span in path_spans(parse(text(texts, path=source)))
        if not span_resolves(source, path=span.path, paths=paths, names=names)
    )


def run(scope: Scope, *, texts: Mapping[str, str]) -> Outcome:
    return summarized(findings(scope, texts=texts))


def findings(scope: Scope, *, texts: Mapping[str, str]) -> FrozenList[str]:
    links = scope.links(texts)
    paths = scope.files | FrozenOrderedSet(
        str(parent)
        for file in scope.files
        for parent in PurePosixPath(file).parents
    )
    headings = FrozenOrderedDict(
        (target, anchors(text(texts, path=target)))
        for target in targets(scope, sources=texts)
    )
    return FrozenList(
        issue
        for source, link in links
        if (
            issue := finding(
                source.removeprefix(scope.prefix),
                link=link,
                paths=paths,
                headings=headings,
            )
        )
    ) + span_findings(scope, texts=texts, paths=paths)
