from dataclasses import dataclass
from functools import reduce
from itertools import count, pairwise
from pathlib import PurePosixPath
from typing import TYPE_CHECKING
from unicodedata import category
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt, rules_inline
from ordered.types import FrozenList, FrozenOrderedDict, FrozenOrderedSet

from checks.core.git_index import listing
from checks.core.values import Inputs, Request, normalized, summarized, text

if TYPE_CHECKING:
    from collections.abc import Sequence

    from markdown_it.parser_inline import RuleFuncInlineType
    from markdown_it.rules_inline import StateInline
    from markdown_it.token import Token

    from checks.core.values import Outcome


@dataclass(frozen=True, slots=True)
class Link:
    destination: str
    target: str
    anchor: str


@dataclass(frozen=True, slots=True)
class Scope:
    index: str
    prefix: str
    files: FrozenOrderedSet[str]
    sources: FrozenList[str]

    def links(self, inputs: Inputs) -> FrozenList[tuple[str, Link]]:
        return FrozenList(
            (source, link)
            for source in self.sources
            for destination in destinations(parse(text(inputs.texts, source)))
            if (link := relative_link(source, destination)) is not None
        )


def scope_of(arguments: Sequence[str], inputs: Inputs) -> Scope:
    index, *prefixes = arguments
    prefix = next(iter(prefixes), "")
    files = FrozenOrderedSet(
        file.path for file in listing(text(inputs.texts, index))
    )
    sources = FrozenList(
        path for path in files if path.startswith(prefix) and is_markdown(path)
    )
    return Scope(index, prefix, files, sources)


def is_markdown(path: str) -> bool:
    return path.lower().endswith((".md", ".markdown"))


SOURCE_BREAK = "source_break"


def source_breaks(rule: RuleFuncInlineType) -> RuleFuncInlineType:
    def apply(state: StateInline, silent: bool) -> bool:
        start = state.pos
        previous = len(state.tokens)
        matched = rule(state, silent)
        if matched and not silent:
            represented = sum(
                1
                if token.type in {"softbreak", "hardbreak"}
                else len(token.content)
                if token.type == SOURCE_BREAK
                else 0
                for token in state.tokens[previous:]
            )
            skipped = state.src.count("\n", start, state.pos) - represented
            if skipped > 0:
                state.push(SOURCE_BREAK, "", 0).content = "\n" * skipped
        return matched

    return apply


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


def relative_link(source: str, destination: str) -> Link | None:
    if destination.startswith("/"):
        return None
    url = urlsplit(destination)
    if url.scheme:
        return None
    target = normalized(str(PurePosixPath(source).parent / unquote(url.path)))
    return Link(
        destination,
        (target or ".") if url.path else source,
        unquote(url.fragment),
    )


def request(arguments: Sequence[str], inputs: Inputs) -> Request:
    scope = scope_of(arguments, inputs)
    return Request(
        FrozenList(
            FrozenOrderedSet((
                scope.index,
                *scope.sources,
                *(
                    link.target
                    for _, link in scope.links(inputs)
                    if heading_target(link, scope.files)
                ),
            ))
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
        if character in " _-" or category(character).startswith(("L", "M", "N"))
    )


def add_anchor(used: FrozenOrderedSet[str], base: str) -> FrozenOrderedSet[str]:
    if base not in used:
        return used | FrozenOrderedSet((base,))
    unique = next(
        f"{base}-{suffix}"
        for suffix in count(1)
        if f"{base}-{suffix}" not in used
    )
    return used | FrozenOrderedSet((unique,))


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


def heading_target(link: Link, files: FrozenOrderedSet[str]) -> bool:
    return (
        bool(link.anchor) and link.target in files and is_markdown(link.target)
    )


def finding(
    source: str,
    link: Link,
    paths: FrozenOrderedSet[str],
    headings: FrozenOrderedDict[str, FrozenOrderedSet[str]],
) -> str:
    if link.target not in paths:
        return f"{source}: {link.destination}; fix: link to an existing project path"
    if (
        (found := headings.get(link.target)) is not None
        and link.anchor
        and link.anchor not in found
    ):
        return (
            f"{source}: {link.destination}; fix: use an existing heading anchor"
        )
    return ""


def run(arguments: Sequence[str], inputs: Inputs) -> Outcome:
    scope = scope_of(arguments, inputs)
    links = scope.links(inputs)
    paths = scope.files | FrozenOrderedSet(
        str(parent)
        for file in scope.files
        for parent in PurePosixPath(file).parents
    )
    targets = FrozenOrderedSet(
        link.target for _, link in links if heading_target(link, scope.files)
    )
    headings = FrozenOrderedDict(
        (target, anchors(text(inputs.texts, target))) for target in targets
    )
    return summarized(
        FrozenList(
            issue
            for source, link in links
            if (
                issue := finding(
                    source.removeprefix(scope.prefix), link, paths, headings
                )
            )
        )
    )
