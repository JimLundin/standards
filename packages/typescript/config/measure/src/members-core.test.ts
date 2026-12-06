import { describe, expect, it } from "@effect/vitest";
import { members, syntaxNode } from "@standards/measure-core";
import type { Syntax } from "@standards/measure-core";

const node = (kind: Syntax["kind"], children: ReadonlyArray<Syntax>): Syntax =>
  syntaxNode(kind === "property" || kind === "call" ? undefined : kind, children, {
    imported: false,
    line: 1,
    name: "",
    start: 0,
  });

describe(members, () => {
  it("lists nothing for unnamed members, variables, export specifiers or other statements", () => {
    expect.assertions(1);
    const list = node("other", [node("variable", [])]);
    const statement = node("other", [node("export-keyword", []), list]);
    const exports = node("other", [node("export-specifier", [])]);
    const named = node("class", [node("identifier", []), node("member", [])]);
    const file = node("other", [statement, exports, named, node("function", [])]);
    expect(members(file)).toStrictEqual([]);
  });
});
