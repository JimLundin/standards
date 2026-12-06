import { Option } from "effect";

const SINGLE = 1;
const EMPTY = 0;

const only = <Item>(items: ReadonlyArray<Item>): Option.Option<Item> =>
  Option.fromIterable(items).pipe(Option.filter(() => items.length === SINGLE));

const covers = (paths: ReadonlyArray<string>, targets: ReadonlyArray<string>): boolean => {
  const included = new Set(paths);
  return targets.every((target) => included.has(target));
};

interface Input {
  readonly path: string;
  readonly standard: boolean;
}

const outsideProgram = (
  inputs: ReadonlyArray<Input>,
  tests: ReadonlyArray<string>,
  listed: ReadonlyArray<string>,
): boolean => {
  const excluded = new Set(tests);
  const known = new Set(listed);
  return (
    tests.length > EMPTY &&
    inputs.every(({ path, standard }) => !excluded.has(path) && (standard || known.has(path)))
  );
};

export { covers, only, outsideProgram };
export type { Input };
