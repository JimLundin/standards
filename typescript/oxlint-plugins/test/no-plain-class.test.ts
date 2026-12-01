import { describe, expect, it } from "@effect/vitest";
import { lintCases } from "./oxlint.ts";

const rules = { "standards/no-plain-class": "error" } as const;
const check = lintCases(rules, { messages: true });
const finding =
  "standards(no-plain-class) Plain class: extend Schema.Class, Schema.TaggedClass, Schema.TaggedError, a Data class or a Context service from effect, or use a plain value.";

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
  it.effect(
    "reports a plain class and a class extending a local class",
    check(plain, (found) => {
      expect(found).toStrictEqual([`1 ${finding}`, `2 ${finding}`, `3 ${finding}`, `4 ${finding}`]);
    }),
  );

  it.effect(
    "reports a class extending a lookalike not imported from effect",
    check(lookalike, (found) => {
      expect(found).toStrictEqual([`3 ${finding}`, `4 ${finding}`]);
    }),
  );

  it.effect(
    "doesn't report a class extending each allowed Effect base",
    check(allowed, (found) => {
      expect(found).toStrictEqual([]);
    }),
  );

  it.effect(
    "resolves an aliased or namespace import from effect",
    check(renamed, (found) => {
      expect(found).toStrictEqual([]);
    }),
  );

  it.effect(
    "reports a class extending an Effect constructor not allowed",
    check(unlisted, (found) => {
      expect(found).toStrictEqual([`3 ${finding}`, `4 ${finding}`]);
    }),
  );
});

describe("no-plain-class import and member resolution", () => {
  it.effect(
    "resolves quoted Effect imports through a nested scope",
    check(
      `import { "Schema" as Shape } from "effect";
export const person = () => class extends Shape.Class("Person")({}) {};
`,
      (found) => {
        expect(found).toStrictEqual([]);
      },
    ),
  );
});

describe("no-plain-class unsupported bases", () => {
  it.effect(
    "reports unsupported import forms and shadowed Effect imports",
    check(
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
      (found) => {
        expect(found).toStrictEqual(
          [6, 7, 8, 9, 11, 13, 15, 17].map((line) => `${line} ${finding}`),
        );
      },
    ),
  );

  it.effect(
    "reports computed and indirect Effect bases",
    check(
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
      (found) => {
        expect(found).toStrictEqual([3, 4, 5, 8].map((line) => `${line} ${finding}`));
      },
    ),
  );
});
