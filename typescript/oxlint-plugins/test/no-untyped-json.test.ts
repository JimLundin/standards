import { describe, expect, it } from "@effect/vitest";
import { ruleCases } from "./rule.ts";

const mismatch = ruleCases("no-untyped-json");

describe("no-untyped-json", () => {
  it("reports reading the untyped parser through members and destructuring", () => {
    expect.hasAssertions();
    expect(
      mismatch(
        [
          'JSON.parse("{}");',
          "const { JSON: codec } = globalThis;",
          'const parse = codec["parse"];',
          "const { parse: decode } = JSON;",
          "let other;",
          "({ parse: other } = JSON);",
          'globalThis["JSON"]?.parse("{}");',
          "export { parse, decode, other };",
        ].join("\n"),
        [1, 3, 4, 6, 7],
      ),
    ).toBe("");
  });
});

describe("request and response bodies", () => {
  it("reports decoding a known request or response as untyped JSON", () => {
    expect.hasAssertions();
    expect(
      mismatch(
        [
          "export const direct = (response: Response) => response.json();",
          "export const read = async () => {",
          "  const load = globalThis.fetch;",
          '  const reply = await load("/payload");',
          "  const clone = reply.clone();",
          "  const { json: decode } = clone;",
          "  return decode();",
          "};",
          'export const request = () => new Request("/payload")["json"]();',
          "export const generated = () => Response.json({}).json();",
        ].join("\n"),
        [1, 6, 9, 10],
      ),
    ).toBe("");
  });

  it("allows schema decoding and unrelated methods", () => {
    expect.hasAssertions();
    expect(
      mismatch(
        [
          'import { Schema } from "effect";',
          "const Payload = Schema.fromJsonString(Schema.Struct({ name: Schema.String }));",
          "export const decode = async (response: Response) =>",
          "  Schema.decodeUnknownSync(Payload)(await response.text());",
          "export const customJson = (value: { json(): string }) => value.json();",
          "export const customParser = (JSON: { parse(): string }) => JSON.parse();",
          "export const emit = () => Response.json({});",
          "export const customResponse = (Response: { json(): string }) => Response.json();",
        ].join("\n"),
        [],
      ),
    ).toBe("");
  });
});

describe("untyped parser libraries", () => {
  it("reports parser imports, namespace access, default access and require aliases", () => {
    expect.hasAssertions();
    expect(
      mismatch(
        [
          'import { load as decode } from "js-yaml";',
          'import * as yaml from "yaml";',
          'import JSON5 from "json5";',
          'import * as v8 from "node:v8";',
          'import { parse as readCsv } from "csv-parse/sync";',
          'import Papa from "papaparse";',
          "export const { parse: yamlParse } = yaml;",
          "export const json5Parse = JSON5.parse;",
          'export const deserialize = v8["deserialize"];',
          "export const papaParse = Papa.parse;",
          "const load = require;",
          'const csv = load("fast-csv");',
          "export const parseStream = csv.parseStream;",
          'export const decodeDynamic = async () => (await import("json5")).default.parse("{}");',
          "export { decode, readCsv };",
        ].join("\n"),
        [1, 5, 7, 8, 9, 10, 13, 14],
      ),
    ).toBe("");
  });
});

describe("other library exports", () => {
  it("allows other exports and unrelated parser methods", () => {
    expect.hasAssertions();
    expect(
      mismatch(
        [
          'import * as yaml from "yaml";',
          'import * as jsYaml from "js-yaml";',
          'import * as v8 from "node:v8";',
          'import { stringify } from "json5";',
          'import { parse } from "effect/Schema";',
          "export const render = yaml.stringify;",
          "export const dump = jsYaml.dump;",
          "export const parseDocument = yaml.parseDocument;",
          "export const serialize = v8.serialize;",
          "export const local = (yaml: { parse(): string }) => yaml.parse();",
          "export { parse, stringify };",
        ].join("\n"),
        [],
      ),
    ).toBe("");
  });
});
