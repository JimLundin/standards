import { describe, expect, it } from "@effect/vitest";
import { Effect } from "effect";
import { sharedProject } from "#test/project";

const project = sharedProject();

interface Written {
  readonly layer: string;
  readonly path: string;
  readonly root: string;
  readonly source: string;
}

type Listed = readonly [line: number, character: number, kind: string, member: string];

const core = "packages/core";
const planted = `${core}/src/planted.ts`;
const user = `${core}/src/user.ts`;
const tested = `${core}/src/planted.test.ts`;

const inCore = (path: string, source: string): Written => ({
  layer: "core",
  path,
  root: core,
  source,
});

const memberLine = ([line, character, kind, member]: Listed): string =>
  JSON.stringify({ character, kind, layer: "core", line, member, path: planted, root: core });

const referenceLines = (member: string, references: ReadonlyArray<string>): ReadonlyArray<string> =>
  references.map((reference) => JSON.stringify({ member, path: planted, reference }));

const expected = (
  listed: ReadonlyArray<readonly [Listed, ReadonlyArray<string>]>,
): ReadonlyArray<string> =>
  listed.flatMap(([found, references]) => [
    memberLine(found),
    ...referenceLines(found[3], references),
  ]);

const listedIn = (lines: ReadonlyArray<string>): ReadonlyArray<string> =>
  lines.filter(
    (line) =>
      (line.startsWith('{"character"') || line.startsWith('{"member"')) &&
      line.includes(`"path":"${planted}"`),
  );

const lists = (
  written: ReadonlyArray<Written>,
  listed: ReadonlyArray<readonly [Listed, ReadonlyArray<string>]>,
): Effect.Effect<void, unknown> =>
  Effect.map(project(written), (lines) => {
    expect(listedIn(lines)).toStrictEqual(expected(listed));
  });

const plantedSource = `export interface Shape {
  readonly size: number;
  readonly tested: number;
  readonly unused: number;
}

export class Runner {
  run(): number {
    return 1;
  }
  check(): number {
    return 2;
  }
  stop(): number {
    return 3;
  }
  constructor() {}
  private hidden(): number {
    return 4;
  }
  protected guarded(): number {
    return 5;
  }
}

export const table = { used: 1, tested: 2, unused: 3 } as const;

const kept = { local: 1 };

export const made = () => ({ returned: 1 });

export const sized = (shape: Shape): number => shape.size + kept.local;
`;

const userSource = `import { Runner, table } from "./planted.ts";
export const used = (): number => new Runner().run() + table.used;
`;

const testSource = `import type { Shape } from "./planted.ts";
import { Runner, table } from "./planted.ts";
export const probe = (shape: Shape): number => shape.tested + new Runner().check() + table.tested;
`;

const implementing = `export interface Named {
  readonly name: string;
}
export class Person implements Named {
  readonly name: string = "Ada";
  override toString(): string {
    return "a person";
  }
}
`;

const namedUser = `import type { Named } from "./planted.ts";
export const shown = (named: Named): string => named.name;
`;

const satisfying = `const settings = { quiet: true, "loud-name": false } satisfies Record<string, boolean>;
export { settings };
`;

const skipped = `export class Box<T> {
  #secret = 1;
  "b#" = 2;
  value?: T;
}
export interface Holder<U> {
  held: U;
}
const base = { inherited: 1 };
const shorthand = 2;
export const table: Readonly<Record<string, unknown>> = {
  ...base,
  shorthand,
  method(): number {
    return 1;
  },
};
export const { picked } = { picked: 1 };
const { hidden } = { hidden: 1 };
export const kept = hidden;
export const Made = class {
  built(): number {
    return 1;
  }
};
`;

describe("the members of a file", () => {
  it.effect("lists each kind with the files that use it, its own declarations left out", () =>
    lists(
      [inCore(planted, plantedSource), inCore(user, userSource), inCore(tested, testSource)],
      [
        [[2, 11, "interface", "Shape.size"], [planted]],
        [[3, 11, "interface", "Shape.tested"], [tested]],
        [[4, 11, "interface", "Shape.unused"], []],
        [[8, 2, "class", "Runner.run"], [user]],
        [[11, 2, "class", "Runner.check"], [tested]],
        [[14, 2, "class", "Runner.stop"], []],
        [[26, 23, "object", "table.used"], [user]],
        [[26, 32, "object", "table.tested"], [tested]],
        [[26, 43, "object", "table.unused"], []],
      ],
    ),
  );

  it.effect("finds a class member's uses through the interface it implements", () =>
    lists(
      [inCore(planted, implementing), inCore(user, namedUser)],
      [
        [[2, 11, "interface", "Named.name"], [user]],
        [[5, 11, "class", "Person.name"], [user]],
      ],
    ),
  );

  it.effect("lists the properties of an object exported by name under satisfies", () =>
    lists(
      [inCore(planted, satisfying)],
      [
        [[1, 19, "object", "settings.quiet"], []],
        [[1, 32, "object", "settings.loud-name"], []],
      ],
    ),
  );
});

describe("what is not a public member", () => {
  it.effect(
    "leaves out private names, type parameters, spreads and what is not a const object",
    () =>
      lists(
        [inCore(planted, skipped)],
        [
          [[3, 2, "class", "Box.b#"], []],
          [[4, 2, "class", "Box.value"], []],
          [[7, 2, "interface", "Holder.held"], []],
          [[13, 2, "object", "table.shorthand"], []],
          [[14, 2, "object", "table.method"], []],
        ],
      ),
  );
});
