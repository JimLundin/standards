import { describe, expect, it } from "@effect/vitest";
import { ruleCases } from "./rule.ts";

const mismatch = ruleCases("no-plain-class");
const finding =
  "Plain class: extend Schema.Class, Schema.TaggedClass, Schema.TaggedError, a Data class or a Context service from effect, or use a plain value.";

const plain = `export class Counter {}
export const Anonymous = class {};
class Base {}
export class Derived extends Base {}
`;
const lookalike = `const Schema = { Class: () => () => Object };
const Data = { TaggedError: () => Object };
export class Person extends Schema.Class<Person>("Person")({}) {}
export class Missing extends Data.TaggedError("Missing")<{}> {}
`;
const allowed = `import { Context, Data, Schema } from "effect";

export class Person extends Schema.Class<Person>("Person")({ name: Schema.String }) {}
export class Circle extends Schema.TaggedClass<Circle>()("Circle", { radius: Schema.Number }) {}
export class Invalid extends Schema.TaggedError<Invalid>()("Invalid", { reason: Schema.String }) {}
export class Point extends Data.Class<{ readonly x: number }> {}
export class Square extends Data.TaggedClass("Square")<{ readonly side: number }> {}
export class Missing extends Data.TaggedError("Missing")<{ readonly path: string }> {}
export class Failed extends Data.Error<{ readonly reason: string }> {}
export class Clock extends Context.Service<Clock, { readonly now: number }>()("Clock") {}
`;
const renamed = `import { Data as Values } from "effect";
import * as Schema from "effect/Schema";

export class Person extends Schema.Class<Person>("Person")({}) {}
export class Point extends Values.Class<{ readonly x: number }> {}
`;
const unlisted = `import { Effect, Schema } from "effect";

export class Failed extends Schema.Error<Failed>()({}) {}
export class Logger extends Effect.Service<Logger>()("Logger", {}) {}
`;

describe("no-plain-class", () => {
  it("reports a plain class and a class extending a local class", () => {
    expect.hasAssertions();
    expect(
      mismatch(plain, [
        [1, finding],
        [2, finding],
        [3, finding],
        [4, finding],
      ]),
    ).toBe("");
  });

  it("reports a class extending a lookalike not imported from effect", () => {
    expect.hasAssertions();
    expect(
      mismatch(lookalike, [
        [3, finding],
        [4, finding],
      ]),
    ).toBe("");
  });

  it("doesn't report a class extending each allowed Effect base", () => {
    expect.hasAssertions();
    expect(mismatch(allowed, [])).toBe("");
  });

  it("resolves an aliased or namespace import from effect", () => {
    expect.hasAssertions();
    expect(mismatch(renamed, [])).toBe("");
  });

  it("reports a class extending an Effect constructor not allowed", () => {
    expect.hasAssertions();
    expect(
      mismatch(unlisted, [
        [3, finding],
        [4, finding],
      ]),
    ).toBe("");
  });
});

describe("no-plain-class import and member resolution", () => {
  it("resolves quoted Effect imports through a nested scope", () => {
    expect.hasAssertions();
    expect(
      mismatch(
        `import { "Schema" as Shape } from "effect";
export const person = () => class extends Shape.Class("Person")({}) {};
`,
        [],
      ),
    ).toBe("");
  });
});

describe("no-plain-class unsupported bases", () => {
  it("reports unsupported import forms and shadowed Effect imports", () => {
    expect.hasAssertions();
    expect(
      mismatch(
        `import { Schema as Other } from "other";
import * as OtherSchema from "vendor/Schema";
import SchemaDefault from "effect";
import * as Effect from "effect";
import { Schema } from "effect";
class WrongNamed extends Other.Class("One")({}) {}
class WrongNamespace extends OtherSchema.Class("Two")({}) {}
class WrongDefault extends SchemaDefault.Class("Three")({}) {}
class RootNamespace extends Effect.Class("Four")({}) {}
function shadowed(Schema: { Class: typeof Schema.Class }) {
  return class extends Schema.Class("Five")({}) {};
}
class Unbound extends Unknown.Class("Six")({}) {}
import SchemaSubpathDefault from "effect/Schema";
class DefaultSubpath extends SchemaSubpathDefault.Class("Seven")({}) {}
import { Schema as SchemaSubpathNamed } from "effect/Schema";
class NamedSubpath extends SchemaSubpathNamed.Class("Eight")({}) {}
`,
        [6, 7, 8, 9, 11, 13, 15, 17].map((line) => [line, finding] as const),
      ),
    ).toBe("");
  });

  it("reports computed and indirect Effect bases", () => {
    expect.hasAssertions();
    expect(
      mismatch(
        `import { Schema } from "effect";
const Class = "Class";
class Computed extends Schema[Class]("One")({}) {}
class Literal extends Schema["Class"]("Two")({}) {}
class Indirect extends ({ Schema }).Schema.Class("Three")({}) {}
class Outer extends Schema.Class("Outer")({}) {
  #Class = Object;
  nested = class extends Schema.#Class {};
}
`,
        [3, 4, 5, 8].map((line) => [line, finding] as const),
      ),
    ).toBe("");
  });
});
