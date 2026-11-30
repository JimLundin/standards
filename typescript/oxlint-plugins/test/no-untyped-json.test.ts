import { describe, expect, it } from "@effect/vitest";
import { Effect } from "effect";
import { findings } from "./oxlint.ts";

const rule = "standards/no-untyped-json";
const rules = { [rule]: "error" } as const;
const finding = "standards(no-untyped-json)";

describe("no-untyped-json", () => {
  it.effect("reports reading the untyped parser through members and destructuring", () =>
    Effect.map(
      findings(
        rules,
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
      ),
      (found) => {
        expect(found).toStrictEqual([1, 3, 4, 6, 7].map((line) => `${line} ${finding}`));
      },
    ),
  );
});

describe("request and response bodies", () => {
  it.effect("reports decoding a known request or response as untyped JSON", () =>
    Effect.map(
      findings(
        rules,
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
      ),
      (found) => {
        expect(found).toStrictEqual([1, 6, 9, 10].map((line) => `${line} ${finding}`));
      },
    ),
  );

  it.effect("allows schema decoding and unrelated methods", () =>
    Effect.map(
      findings(
        rules,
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
      ),
      (found) => {
        expect(found).toStrictEqual([]);
      },
    ),
  );
});
