import type { API as Compiler, Snapshot } from "typescript/unstable/sync";
import { Data, Effect, FileSystem, Path, Schema } from "effect";
import {
  LayerMap,
  entries,
  entry,
  failure,
  functionRecord,
  functions,
} from "@standards/measure-core";
import { API } from "typescript/unstable/sync";
import type { Placement } from "@standards/measure-core";
import type { PlatformError } from "effect/PlatformError";
import type { Scope } from "effect";
import { apiReader } from "./api.ts";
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

const measured = (
  api: ReturnType<typeof apiReader>,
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
  ];
};

const measure = (
  project: string,
  layers: string,
  session: Effect.Effect<Compiler, CompilerError, Scope.Scope>,
): Effect.Effect<
  ReadonlyArray<string>,
  CompilerError | PlatformError | Schema.SchemaError,
  FileSystem.FileSystem | Path.Path
> =>
  Effect.gen(function* measureProject() {
    const fileSystem = yield* FileSystem.FileSystem;
    const path = yield* Path.Path;
    const text = yield* fileSystem.readFileString(layers);
    const placements = yield* Schema.decodeEffect(LayerMap)(text);
    const targets = placements.map(({ folder, layer, path: relative }) => ({
      file: path.resolve(project, relative),
      placement: { layer, path: relative, root: folder },
    }));
    const compiler = yield* session;
    const files = targets.map(({ file }) => file);
    return yield* compiled(() => {
      using snapshot = compiler.updateSnapshot({ openFiles: files });
      const api = apiReader();
      return targets.flatMap((target) => measured(api, snapshot, target));
    });
  }).pipe(Effect.scoped);

export { compilerSession, measure };
