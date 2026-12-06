type Source =
  | "global"
  | "json"
  | "fetch"
  | "require"
  | "body-class"
  | "body"
  | "body-promise"
  | `module:${string}`;

const csvMethods = ["parse", "parseFile", "parseStream", "parseString"] as const;
const v8Methods = ["DefaultDeserializer", "Deserializer", "deserialize"] as const;

type ParserMembers = ReadonlyArray<string | undefined>;

const parsers: ReadonlyMap<Source | undefined, ParserMembers> = new Map<Source, ParserMembers>([
  ["module:@fast-csv/parse", csvMethods],
  ["module:csv-parse", ["parse"]],
  ["module:csv-parse/sync", ["parse"]],
  ["module:fast-csv", csvMethods],
  ["module:js-yaml", ["load", "loadAll", "safeLoad", "safeLoadAll"]],
  ["module:json5", ["parse"]],
  ["module:node:v8", v8Methods],
  ["module:papaparse", ["parse"]],
  ["module:v8", v8Methods],
  ["module:yaml", ["parse"]],
]);

const globals: ReadonlyMap<string | undefined, Source> = new Map([
  ["globalThis", "global"],
  ["window", "global"],
  ["self", "global"],
  ["global", "global"],
  ["JSON", "json"],
  ["fetch", "fetch"],
  ["require", "require"],
  ["Response", "body-class"],
  ["Request", "body-class"],
]);

const moduleSource = (name: string | undefined): Source => `module:${name}`;

export { globals, moduleSource, parsers };
export type { Source };
