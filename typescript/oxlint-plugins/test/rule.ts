import { Effect } from "effect";
import { RuleTester } from "oxlint/plugins-dev";
import standards from "@standards/oxlint-plugins";

type Expected = ReadonlyArray<number | readonly [line: number, message: string]>;
type Mismatch = (source: string, expected: Expected) => string;

const inline = (...[, body]: readonly [string, () => void]): void => {
  body();
};

const anyMessage = /\S/u;

const ruleCases = (name: string): Mismatch => {
  const tester = new RuleTester({
    languageOptions: { env: { builtin: true }, parserOptions: { lang: "ts" } },
  });
  return (code, expected) => {
    const rule = standards.rules[name];
    if (rule === undefined) {
      return `the plugin has no rule ${name}`;
    }
    const errors = expected.map((finding) =>
      typeof finding === "number"
        ? { line: finding, message: anyMessage }
        : { line: finding[0], message: finding[1] },
    );
    return Effect.runSync(
      Effect.try({
        catch: String,
        try: () => {
          RuleTester.describe = inline;
          RuleTester.it = inline;
          tester.run(
            name,
            rule,
            errors.length === 0
              ? { invalid: [], valid: [{ code }] }
              : { invalid: [{ code, errors }], valid: [] },
          );
          return "";
        },
      }).pipe(Effect.catch(Effect.succeed)),
    );
  };
};

export { ruleCases };
