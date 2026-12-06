import type { API as Compiler, Snapshot } from "typescript/unstable/sync";
import { Data, Effect, FileSystem, Option, Path, Schema } from "effect";
import type { Input, Placement } from "@standards/measure-core";
import {
  LayerMap,
  covers,
  entries,
  entry,
  failure,
  functionRecord,
  functions,
  memberRecords,
  only,
} from "@standards/measure-core";
import { API } from "typescript/unstable/sync";
import type { PlatformError } from "effect/PlatformError";
import type { Scope } from "effect";
import { apiReader } from "./api.ts";
import { members } from "./members.ts";
import { saveWitness } from "./witness.ts";
import { syntaxOf } from "./syntax.ts";

const ABSENT = "not in the project";

class CompilerError extends Data.TaggedError("CompilerError")<{ readonly cause: unknown }> {}

const compiled = <Value>(run: () => Value): Effect.Effect<Value, CompilerError> =>
  Effect.try({ catch: (cause) => new CompilerError({ cause }), try: run });

const compilerSession = (project: string): Effect.Effect<Compiler, CompilerError, Scope.Scope> =>
  Effect.acquireRelease(
    compiled(() => new API({ cwd: project })),
    (compiler: Compiler) =>
      Effect.sync(() => {
        compiler.close();
      }),
  );

interface Target {
  readonly file: string;
  readonly placement: Placement;
}

interface Readers {
  readonly api: ReturnType<typeof apiReader>;
  readonly relative: (path: string) => string;
}

const measured = (
  { api, relative }: Readers,
  snapshot: Snapshot,
  { file, placement }: Target,
): ReadonlyArray<string> => {
  const project = snapshot.getDefaultProjectForFile(file);
  const source = project?.program.getSourceFile(file);
  if (project === undefined || source === undefined) {
    return [failure(placement, ABSENT)];
  }
  const syntax = syntaxOf(project, source);
  return [
    ...functions(syntax).map((found) => functionRecord(placement, found)),
    ...entries(syntax).map((found) => entry(placement, found)),
    ...api(project, source, placement),
    ...members({ checker: project.checker, file: source, relative }, syntax).flatMap((found) =>
      memberRecords(placement, found),
    ),
  ];
};

interface Measurement {
  readonly cwd: string;
  readonly mapFile: string;
  readonly testsFile: string;
}

const observe = (
  snapshot: Snapshot,
  config: string,
  files: ReadonlyArray<string>,
): Option.Option<ReadonlyArray<Input>> =>
  only(snapshot.getProjects()).pipe(
    Option.filter((project) => project.configFileName === config),
    Option.map((project) => project.program),
    Option.filter((program) => covers(program.getSourceFileNames(), files)),
    Option.map((program) =>
      program.getSourceFileNames().map((path) => ({
        path,
        standard: program.getSourceFileMetadata(path)?.isDefaultLibrary === true,
      })),
    ),
  );

interface WitnessRequest {
  readonly config: string;
  readonly cwd: string;
  readonly files: ReadonlyArray<string>;
  readonly proof: string;
}

const recordWitness = (
  snapshot: Snapshot,
  { config, cwd, files, proof }: WitnessRequest,
): Effect.Effect<void, never, FileSystem.FileSystem | Path.Path> =>
  compiled(() => observe(snapshot, config, files)).pipe(
    Effect.flatMap((inputs) => Effect.fromOption(inputs)),
    Effect.flatMap((inputs) => saveWitness(inputs, cwd, proof)),
    Effect.ignoreCause,
  );

const measureTargets = (
  compiler: Compiler,
  { cwd, testsFile }: Measurement,
  targets: ReadonlyArray<Target>,
): Effect.Effect<ReadonlyArray<string>, CompilerError, FileSystem.FileSystem | Path.Path> =>
  Effect.gen(function* measureSnapshot() {
    const paths = yield* Path.Path;
    const files = targets.map(({ file }) => file);
    using snapshot = yield* compiled(() => compiler.updateSnapshot({ openFiles: files }));
    const readers: Readers = {
      api: apiReader(),
      relative: (file) => paths.relative(cwd, file),
    };
    const lines = yield* compiled(() =>
      targets.flatMap((target) => measured(readers, snapshot, target)),
    );
    const config = paths.resolve(cwd, "tsconfig.json");
    const witness = Option.some(testsFile).pipe(Option.filter(Boolean));
    yield* Effect.fromOption(witness).pipe(
      Effect.flatMap((proof) => recordWitness(snapshot, { config, cwd, files, proof })),
      Effect.ignoreCause,
    );
    return lines;
  });

const measure = (
  { cwd, mapFile, testsFile }: Measurement,
  session: Effect.Effect<Compiler, CompilerError, Scope.Scope>,
): Effect.Effect<
  ReadonlyArray<string>,
  CompilerError | PlatformError | Schema.SchemaError,
  FileSystem.FileSystem | Path.Path
> =>
  Effect.gen(function* measureProject() {
    const fileSystem = yield* FileSystem.FileSystem;
    const path = yield* Path.Path;
    const text = yield* fileSystem.readFileString(mapFile);
    const placements = yield* Schema.decodeEffect(LayerMap)(text);
    const targets = placements.map(({ folder, layer, path: relative }) => ({
      file: path.resolve(cwd, relative),
      placement: { layer, path: relative, root: folder },
    }));
    const compiler = yield* session;
    return yield* measureTargets(compiler, { cwd, mapFile, testsFile }, targets);
  }).pipe(Effect.scoped);

export { compilerSession, measure };
