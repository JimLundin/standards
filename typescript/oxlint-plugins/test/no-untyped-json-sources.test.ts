import { describe, expect, it } from "@effect/vitest";
import { lintCases } from "./oxlint.ts";

const check = lintCases({ "standards/no-untyped-json": "error" }, { messages: true });
const finding = "standards(no-untyped-json)";
const json = "Decode JSON text with Effect Schema.fromJsonString and a declared payload schema.";
const body = `Read the body with .text(). ${json}`;
const parser = "Decode this payload with a declared schema at the boundary.";

const checked = (
  source: ReadonlyArray<string>,
  expected: ReadonlyArray<readonly [number, string]>,
): ReturnType<typeof check> =>
  check(source.join("\n"), (found) => {
    expect(found).toStrictEqual(expected.map(([line, message]) => `${line} ${finding} ${message}`));
  });

describe("native decoder bindings", () => {
  it.effect(
    "follows global aliases, literal keys and nested destructuring",
    checked(
      [
        'window.JSON.parse("{}");',
        'self.JSON.parse("{}");',
        'global.JSON.parse("{}");',
        "const { JSON: { parse: decode }, ...rest } = globalThis;",
        "const { something, JSON: codec } = globalThis;",
        'codec.parse("{}");',
        "const { ...own } = globalThis;",
        "export { decode, own, rest, something };",
        "const { 'parse': parse } = JSON;",
        '(globalThis?.JSON).parse("{}");',
      ],
      [
        [1, json],
        [2, json],
        [3, json],
        [4, json],
        [6, json],
        [9, json],
        [10, json],
      ],
    ),
  );
});

describe("other decoder bindings", () => {
  it.effect(
    "ignores unresolved keys, rebinding, local shadowing and alias cycles",
    checked(
      [
        'const parse = "stringify";',
        "JSON[parse]({});",
        "JSON[0];",
        "const { bogus } = JSON;",
        "let alias = JSON;",
        'alias = { parse: () => "local" };',
        "alias.parse();",
        'const outer = () => { const JSON = { parse: () => "local" }; return () => JSON.parse(); };',
        "const left = right;",
        "const right = left;",
        "left.parse();",
        "unknown.default.parse();",
        "JSON.default.parse();",
        'const [decode] = [{ parse: () => "local" }];',
        "decode.parse();",
        'const { JSON: wide = ({ parse: () => "local" }) } = globalThis;',
        "wide.parse();",
        "export { bogus, outer };",
      ],
      [],
    ),
  );
});

describe("typescript expression wrappers", () => {
  it.effect(
    "follows transparent TypeScript expressions without treating other assertions as bodies",
    checked(
      [
        '((JSON!) satisfies typeof JSON).parse("{}");',
        '((JSON as unknown) as typeof JSON).parse("{}");',
        '(<typeof JSON>JSON).parse("{}");',
        "export const cast = (value: unknown) => (value as Response).json();",
        "export const alternate = (value: unknown) => (<Request>value).json();",
        "export const unknownJson = (value: unknown) => (value as { json(): string }).json();",
      ],
      [
        [1, json],
        [2, json],
        [3, json],
        [4, body],
        [5, body],
      ],
    ),
  );
});

describe("request and response sources", () => {
  it.effect(
    "follows response factories and qualified built-in types",
    checked(
      [
        "Response.error().json();",
        'Response.redirect("/").json();',
        "export const copy = (response: globalThis.Response) => response.clone().json();",
        "export const read = (request: Request) => request.json();",
        "export const unwrap = (response: Response) => response.text().json();",
        "export const staticMethod = (factory: { error(): string }) => factory.error().json();",
        "declare function makeResponse(): Response;",
        "const disguised = makeResponse() satisfies Response;",
        "disguised.json();",
        'export const pending = () => fetch("/").json();',
        "Response.custom().json();",
        "export const clone = (value: { clone(): unknown }) => value.clone().json();",
        "export const make = (Response: new () => { json(): string }) => new Response().json();",
        "export const call = (make: () => { json(): string }) => make().json();",
      ],
      [
        [1, body],
        [2, body],
        [3, body],
        [4, body],
      ],
    ),
  );

  it.effect(
    "ignores shadowed response types and other qualified names",
    checked(
      [
        "type Response = { json(): string };",
        "namespace Local { export type Response = { json(): string }; }",
        "export const local = (value: Response) => value.json();",
        "export const qualified = (value: Local.Response) => value.json();",
        "export const nested = (value: Local.Deep.Response) => value.json();",
        "export const missing = (value: External) => value.json();",
        "export const different = (value: globalThis.Date) => value.json();",
      ],
      [],
    ),
  );
});

describe("raw parser library bindings", () => {
  it.effect(
    "names the schema boundary for each supported library and parser method",
    checked(
      [
        'import { parse, parseFile, parseStream, parseString } from "@fast-csv/parse";',
        'import { parse as read } from "csv-parse";',
        'import { loadAll, safeLoad, safeLoadAll } from "js-yaml";',
        'import { DefaultDeserializer, Deserializer, deserialize } from "v8";',
        'import { default as codec } from "json5";',
        'codec.parse("{}");',
        "export { parse, parseFile, parseStream, parseString, read, loadAll, safeLoad, safeLoadAll, DefaultDeserializer, Deserializer, deserialize };",
      ],
      [
        [1, parser],
        [1, parser],
        [1, parser],
        [1, parser],
        [2, parser],
        [3, parser],
        [3, parser],
        [3, parser],
        [4, parser],
        [4, parser],
        [4, parser],
        [6, parser],
      ],
    ),
  );
});

describe("type-only and unrelated libraries", () => {
  it.effect(
    "ignores type-only and other library imports and unresolved module names",
    checked(
      [
        'import type { parse } from "json5";',
        'import { type load } from "js-yaml";',
        'import type * as yaml from "yaml";',
        'import { stringify } from "json5";',
        'yaml.parse("{}");',
        'stringify.parse("{}");',
        'require().parse("{}");',
        'require(1).parse("{}");',
        'const name = "json5";',
        'require(name).parse("{}");',
        'const json5 = "unrelated";',
        'require(json5).parse("{}");',
        'require("not-json").default.parse("{}");',
        'require("json5").nonDecoder.parse("{}");',
        "export type { parse, load };",
      ],
      [],
    ),
  );
});
