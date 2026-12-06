import {
  DIAMOND_DEPTH,
  dataSource,
  diamondSource,
  lookalikeSource,
  restrictedSource,
} from "#test/api-sources";
import { describe, expect, it } from "@effect/vitest";
import { Effect } from "effect";
import { sharedProject } from "#test/project";

const project = sharedProject();

interface Written {
  readonly layer: string;
  readonly root: string;
  readonly path: string;
  readonly source: string;
}

type Reported = readonly [string, number, string];

const core = "packages/core";

const inCore = (name: string, source: string): Written => ({
  layer: "core",
  path: `${core}/src/${name}.ts`,
  root: core,
  source,
});

const judged = (written: ReadonlyArray<Written>): Effect.Effect<ReadonlyArray<string>, unknown> =>
  Effect.map(project(written), (lines) => lines.filter((line) => line.startsWith('{"api":')));

const reports = (
  written: Written,
  reported: ReadonlyArray<Reported>,
): Effect.Effect<void, unknown> =>
  Effect.map(judged([written]), (lines) => {
    const { layer, path, root } = written;
    expect(lines).toStrictEqual(
      reported.map(([name, line, api]) =>
        JSON.stringify({ api, export: name, layer, line, path, root }),
      ),
    );
  });

const effectful = inCore(
  "effectful",
  `import { Effect } from "effect";
export const callback = (f: (n: number) => number): number => f(1);
export const promised = (): Promise<number> => Promise.resolve(1);
export const effect: Effect.Effect<number> = Effect.succeed(1);
export const iterated = (xs: Iterable<number>): number => [...xs].length;
export class Runner {
  run(): number {
    return 1;
  }
  stop(): void {}
}
export class Task {
  constructor(run: () => number) {}
}
export const made = Task;
export class Deferred {
  readonly work: () => void = () => {};
}
`,
);

const hidden = inCore(
  "hidden",
  `import { Effect } from "effect";
type Later = () => number;
interface Job {
  readonly work: Effect.Effect<number>;
}
interface Box<A> {
  readonly value: A;
}
export const aliased = (later: Later): number => later();
export const nested = (job: Job): Job => job;
export const generic = (box: Box<() => void>): number => 1;
export type Wrapped = Box<Promise<number>>;
export const listed: ReadonlyArray<Effect.Effect<number>> = [];
export { nested as again };
class Runner {
  run(): number {
    return 1;
  }
}
type Ran = Runner;
export const ran = (runner: Ran): number => runner.run();
`,
);

const services = inCore(
  "services",
  `import { Context, Layer, Stream } from "effect";
export const stream: Stream.Stream<number> = Stream.empty;
export const layer: Layer.Layer<never> = Layer.empty;
export class Clock extends Context.Service<Clock, { readonly now: number }>()("Clock") {}
export const pulled = (xs: AsyncIterable<number>): number => 1;
`,
);

const data = inCore("data", dataSource);

const readonlyData = inCore(
  "readonly-data",
  `type Indexed = Readonly<ReadonlyMap<string, number>>;
export const direct: Readonly<ReadonlyMap<string, number>> = new Map();
export const aliased: Indexed = new Map();
export interface Host {
  readonly sessions: Readonly<ReadonlyMap<string, Readonly<{ count: number }>>>;
}
export const hosts: Readonly<ReadonlyMap<string, Host>> = new Map();
`,
);

const readonlyHidden = inCore(
  "readonly-hidden",
  `import { Effect } from "effect";
type Jobs = Readonly<ReadonlyMap<string, Effect.Effect<number>>>;
export const callback: Readonly<ReadonlyMap<string, () => number>> = new Map();
export const effect: Jobs = new Map();
export const promised: Readonly<{ work: Promise<number> }> = { work: Promise.resolve(1) };
export type Handler = Readonly<{ run: () => number }>;
`,
);

const LIB_NOT_DATA = [
  "ArrayIterator",
  "AsyncGenerator",
  "AsyncIterableIterator",
  "AsyncIterator",
  "AsyncIteratorObject",
  "Generator",
  "IterableIterator",
  "Iterator",
  "IteratorObject",
  "MapIterator",
  "PromiseLike",
  "SetIterator",
] as const;

const iterators = inCore(
  "iterators",
  LIB_NOT_DATA.map(
    (name) => `export const of${name} = (value: ${name}<number>): number => 1;\n`,
  ).join(""),
);

const restricted = inCore("restricted", restrictedSource);
const lookalikes = inCore("lookalikes", lookalikeSource);

const reexported = inCore("reexported", `export { callback } from "./effectful.ts";\n`);

const callableBounds = inCore(
  "callable-bounds",
  `export interface Callback { (): Callback; }
export interface Constrained { <T extends (() => number)>(arg: T): T; }
export interface Control { (): () => number; }
export interface Constructed { new <T extends (() => string)>(): { readonly value: string }; }
export interface RecursiveData { readonly next: RecursiveData | undefined; }
export interface DataBound { <T extends RecursiveData>(arg: T): T; }
`,
);

const diamond = inCore("diamond", diamondSource);

describe("what a core export reaches that isn't data", () => {
  it.effect(
    "reports an export that takes a callback, returns a Promise or an Effect, takes an Iterable or is a class with methods",
    () =>
      reports(effectful, [
        ["callback", 2, "reaches a function type, `(n: number) => number`"],
        ["promised", 3, "reaches `Promise`"],
        ["effect", 4, "reaches `Effect.Effect`"],
        ["iterated", 5, "reaches `Iterable`"],
        ["Runner", 6, "is a class with methods, `run`, `stop`"],
        ["made", 15, "reaches a function type, `() => number`"],
        ["Deferred", 16, "reaches a function type, `() => void`"],
      ]),
  );
});

describe("what a core export reaches through TypeScript's types", () => {
  it.effect("reports recursive callbacks and callable bounds while accepting recursive data", () =>
    reports(callableBounds, [
      ["Callback", 1, "reaches a function type, `Callback`"],
      ["Constrained", 2, "reaches a function type, `() => number`"],
      ["Control", 3, "reaches a function type, `() => number`"],
      ["Constructed", 4, "reaches a function type, `() => string`"],
    ]),
  );

  it.effect("reports each of TypeScript's iterators and promise-likes", () =>
    reports(
      iterators,
      LIB_NOT_DATA.map((name, index) => [`of${name}`, index + 1, `reaches \`${name}\``]),
    ),
  );

  it.effect("judges a project's own type by its members, though it's named like TypeScript's", () =>
    reports(lookalikes, [["got", 8, "reaches a function type, `() => number`"]]),
  );

  it.effect("judges an export re-exported from another of the project's files in that file", () =>
    Effect.map(judged([effectful, reexported]), (lines) => {
      expect(lines.filter((line) => line.includes(reexported.path))).toStrictEqual([]);
    }),
  );

  it.effect(
    "reports at the export a function or an Effect reached through an alias, an interface or a generic argument",
    () =>
      reports(hidden, [
        ["aliased", 9, "reaches a function type, `Later`"],
        ["nested", 10, "reaches `Effect.Effect`"],
        ["generic", 11, "reaches a function type, `() => void`"],
        ["Wrapped", 12, "reaches `Promise`"],
        ["listed", 13, "reaches `Effect.Effect`"],
        ["again", 14, "reaches `Effect.Effect`"],
        ["ran", 21, "reaches a class with methods, `run`"],
      ]),
  );

  it.effect("reports a Stream, a Layer, a Context service and an async iterable", () =>
    reports(services, [
      ["stream", 2, "reaches `Stream.Stream`"],
      ["layer", 3, "reaches `Layer.Layer`"],
      ["Clock", 4, "reaches `Context.ServiceClass`"],
      ["pulled", 5, "reaches `AsyncIterable`"],
    ]),
  );
});

describe("restricted library types", () => {
  it.effect("names restricted library types at core boundaries", () =>
    reports(restricted, [
      ["Packet", 2, "reaches `Uint8Array`"],
      ["handle", 3, "reaches `Error`"],
      ["Fault", 4, "reaches `Error`"],
      ["Buffered", 5, "reaches `Uint8Array`"],
    ]),
  );
});

describe("readonly data containers", () => {
  it.effect("accepts direct and aliased readonly maps nested in host data", () =>
    reports(readonlyData, []),
  );

  it.effect("still reports callbacks and effects inside readonly wrappers", () =>
    reports(readonlyHidden, [
      ["callback", 3, "reaches a function type, `() => number`"],
      ["effect", 4, "reaches `Effect.Effect`"],
      ["promised", 5, "reaches `Promise`"],
      ["Handler", 6, "reaches a function type, `() => number`"],
    ]),
  );
});

describe("what a core export may reach", () => {
  it.effect(
    "passes Schema and Data classes, Option, ReadonlyMap, Schemas, tuples, records, generics and recursive data",
    () => reports(data, []),
  );

  it.effect("judges only the core's files", () =>
    reports({ ...effectful, layer: "shell", path: "packages/shell/src/effectful.ts" }, []),
  );

  it.effect(
    "visits shared types in a diamond once without skipping siblings of method classes",
    () =>
      reports(diamond, [
        ["Root", DIAMOND_DEPTH + 2, "reaches a function type, `() => number`"],
        ["MethodAndShared", DIAMOND_DEPTH + 5, "reaches a class with methods, `act`"],
        ["MethodAndShared", DIAMOND_DEPTH + 5, "reaches a function type, `() => string`"],
      ]),
  );
});
