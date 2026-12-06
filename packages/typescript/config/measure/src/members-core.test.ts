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
  it("lists nothing for a variable or an export specifier with no children", () => {
    expect.assertions(1);
    const list = node("other", [node("variable", [])]);
    const statement = node("other", [node("export-keyword", []), list]);
    const exports = node("other", [node("export-specifier", [])]);
    expect(members(node("other", [statement, exports]))).toStrictEqual([]);
  });
});
