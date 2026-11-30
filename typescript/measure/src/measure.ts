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
import { api } from "./api.ts";
import { syntaxOf } from "./syntax.ts";

const ABSENT = "not in the project";

class CompilerError extends Data.TaggedError("CompilerError")<{ readonly cause: unknown }> {}

const compiled = <Value>(run: () => Value): Effect.Effect<Value, CompilerError> =>
  Effect.try({ catch: (cause) => new CompilerError({ cause }), try: run });

const opened = (
  project: string,
  files: ReadonlyArray<string>,
): Effect.Effect<Snapshot, CompilerError, Scope.Scope> =>
  Effect.acquireRelease(
    compiled(() => new API({ cwd: project })),
    (compiler: Compiler) =>
      Effect.sync(() => {
        compiler.close();
      }),
  ).pipe(
    Effect.flatMap((compiler) =>
      compiled(() => compiler.updateSnapshot({ openFiles: [...files] })),
    ),
  );

const measured = (
  snapshot: Snapshot,
  file: string,
  placement: Placement,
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
    const snapshot = yield* opened(
      project,
      targets.map(({ file }) => file),
    );
    return targets.flatMap(({ file, placement }) => measured(snapshot, file, placement));
  }).pipe(Effect.scoped);

export { measure };
