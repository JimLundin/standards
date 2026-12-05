const DIAMOND_DEPTH = 22;

const diamondSource = [
  "type D0 = { readonly run: () => number } | { readonly ok: true };",
  ...Array.from(
    { length: DIAMOND_DEPTH },
    (_unused, index) =>
      `interface D${index + 1} { readonly left: D${index}; readonly right: D${index}; }`,
  ),
  `export type Root = D${DIAMOND_DEPTH};`,
  "interface SharedBox { readonly bad: () => string; }",
  "class WithMethod { readonly box: SharedBox = { bad: () => '' }; act(): number { return 1; } }",
  "export interface MethodAndShared { readonly actor: WithMethod; readonly shared: SharedBox; }",
].join("\n");

const dataSource = `import { Data, Option, Schema } from "effect";
export class Person extends Schema.Class<Person>("Person")({ name: Schema.String }) {
  greet(): string {
    return this.name;
  }
}
export class Missing extends Data.TaggedError("Missing")<{ readonly id: string }> {}
export const maybe = (name: string): Option.Option<string> => Option.some(name);
export const indexed: ReadonlyMap<string, ReadonlyArray<number>> = new Map();
export const Greeting = Schema.Struct({ name: Schema.String });
export type Greeting = typeof Greeting.Type;
export const pair: readonly [number, string] = [1, "a"];
export const named: Readonly<Record<string, number>> = {};
export const counts: Array<number> = [];
export const tags: ReadonlySet<string> = new Set();
export const identity = <A>(a: A): A => a;
export const greeted = (person: Person, missing: Missing): string => person.greet() + missing.id;
export type Shade = "light" | "dark";
export enum Colour {
  Red,
}
export interface Tree {
  readonly children: ReadonlyArray<Tree>;
  readonly parent: Tree | undefined;
}
export class Chain {
  readonly next: Chain | undefined = undefined;
}
`;

const restrictedSource = `type Bytes = Uint8Array;
export interface Packet { readonly body: Bytes; }
export const handle = (failure: Error): string => failure.message;
export class Fault extends Error {}
export class Buffered extends Uint8Array {}
`;

const lookalikeSource = `interface Promise {
  readonly value: number;
}
interface ReadonlyMap<A> {
  readonly get: () => A;
}
export const kept = (promise: Promise): number => promise.value;
export const got = (map: ReadonlyMap<number>): number => 1;
interface Error {
  readonly code: number;
}
interface Uint8Array {
  readonly bytes: ReadonlyArray<number>;
}
export const local = (failure: Error, bytes: Uint8Array): number =>
  failure.code + bytes.bytes.length;
`;

export { DIAMOND_DEPTH, dataSource, diamondSource, lookalikeSource, restrictedSource };
