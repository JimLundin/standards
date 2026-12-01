import type { BadArgument, PlatformError } from "effect/PlatformError";
import { ChildProcess, ChildProcessSpawner } from "effect/process";
import { Effect, FileSystem, Path, Schema } from "effect";
import { NodeServices } from "@effect/platform-node";
import { beforeAll } from "@effect/vitest";

const Label = Schema.Struct({ span: Schema.Struct({ line: Schema.Finite }) });
const Diagnostic = Schema.Struct({
  code: Schema.String,
  filename: Schema.String,
  labels: Schema.Array(Label),
  message: Schema.String,
});
const Report = Schema.fromJsonString(Schema.Struct({ diagnostics: Schema.Array(Diagnostic) }));

const plugin = new URL("../index.ts", import.meta.url);
const oxlint = new URL("../node_modules/oxlint/bin/oxlint", import.meta.url);

type Rules = Readonly<Record<string, string | ReadonlyArray<unknown>>>;

interface Example {
  readonly name: string;
  readonly source: string;
}

type Finding = typeof Diagnostic.Type;
type Check = (
  source: string,
  assert: (findings: ReadonlyArray<string>) => void,
) => () => Effect.Effect<void>;

const settings = (rules: Rules): string =>
  JSON.stringify({
    categories: { correctness: "off" },
    jsPlugins: [plugin.href],
    plugins: [],
    rules,
  });

const written = (
  folder: string,
  sources: ReadonlyArray<Example>,
): Effect.Effect<void, PlatformError, FileSystem.FileSystem | Path.Path> =>
  Effect.gen(function* writeExamples() {
    const files = yield* FileSystem.FileSystem;
    const path = yield* Path.Path;
    yield* Effect.forEach(
      sources,
      ({ name, source }) => files.writeFileString(path.join(folder, name), source),
      { discard: true },
    );
  });

const lint = (
  rules: Rules,
  sources: ReadonlyArray<Example>,
): Effect.Effect<ReadonlyArray<Finding>, BadArgument | PlatformError | Schema.SchemaError> =>
  Effect.gen(function* lintBatch() {
    const files = yield* FileSystem.FileSystem;
    const path = yield* Path.Path;
    const spawner = yield* ChildProcessSpawner.ChildProcessSpawner;
    const folder = yield* files.makeTempDirectoryScoped();
    const config = "oxlintrc.json";
    yield* files.writeFileString(path.join(folder, config), settings(rules));
    yield* written(folder, sources);
    const flags = [
      yield* path.fromFileUrl(oxlint),
      "--config",
      config,
      "--format",
      "json",
      ...sources.map(({ name }) => name),
    ];
    const output = yield* spawner.string(ChildProcess.make("node", flags, { cwd: folder }));
    return (yield* Schema.decodeEffect(Report)(output)).diagnostics;
  }).pipe(Effect.scoped, Effect.provide(NodeServices.layer));

interface CheckOptions {
  readonly messages?: boolean;
}

const lintCases = (rules: Rules, { messages = false }: CheckOptions = {}): Check => {
  let sources: ReadonlyArray<Example> = [];
  let diagnostics: ReadonlyArray<Finding> = [];
  beforeAll(() =>
    Effect.runPromise(
      Effect.map(lint(rules, sources), (found) => {
        diagnostics = found;
      }),
    ),
  );
  return (source, assert) => {
    const name = `example-${sources.length}.ts`;
    sources = [...sources, { name, source }];
    return () =>
      Effect.sync(() => {
        const findings = diagnostics
          .filter(({ filename }) => filename === name)
          .flatMap(({ code, labels, message }) =>
            labels.map(({ span }) => [span.line, code, message] as const),
          )
          .toSorted(([left], [right]) => left - right)
          .map(([line, code, message]) =>
            messages ? `${line} ${code} ${message}` : `${line} ${code}`,
          );
        assert(findings);
      });
  };
};

export { lintCases, oxlint };
