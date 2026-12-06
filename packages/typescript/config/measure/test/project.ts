import { Effect, Exit, FileSystem, Path, Scope } from "effect";
import { compilerSession, measure } from "#measure";
import { NodeServices } from "@effect/platform-node";
import type { PlatformError } from "effect/PlatformError";
import { afterAll } from "@effect/vitest";

interface Written {
  readonly layer: string;
  readonly path: string;
  readonly root: string;
  readonly source?: string | undefined;
}

const write = (
  written: ReadonlyArray<Written>,
  project: string,
): Effect.Effect<string, PlatformError, FileSystem.FileSystem | Path.Path> =>
  Effect.gen(function* writeFiles() {
    const files = yield* FileSystem.FileSystem;
    const path = yield* Path.Path;
    yield* Effect.forEach(written, ({ path: relative, source }) => {
      const file = path.join(project, relative);
      return source === undefined
        ? Effect.void
        : files
            .makeDirectory(path.dirname(file), { recursive: true })
            .pipe(Effect.andThen(files.writeFileString(file, source)));
    });
    const map = path.join(project, "layers.json");
    yield* files.writeFileString(
      map,
      JSON.stringify(
        written.map(({ layer, path: relative, root }) => ({ folder: root, layer, path: relative })),
      ),
    );
    return map;
  });

const projectCompiler = Effect.gen(function* open() {
  const files = yield* FileSystem.FileSystem;
  const path = yield* Path.Path;
  const scratch = yield* path.fromFileUrl(new URL("../.scratch/", import.meta.url));
  yield* files.makeDirectory(scratch, { recursive: true });
  const directory = yield* files.makeTempDirectoryScoped({ directory: scratch });
  const compiler = yield* compilerSession(directory);
  return (written: ReadonlyArray<Written>): ReturnType<typeof measure> =>
    Effect.gen(function* measureCase() {
      const project = yield* files.makeTempDirectory({ directory });
      yield* files.writeFileString(
        path.join(project, "tsconfig.json"),
        '{ "compilerOptions": { "module": "nodenext", "noEmit": true } }\n',
      );
      const map = yield* write(written, project);
      return yield* measure(
        { cwd: project, mapFile: map, testsFile: "" },
        Effect.succeed(compiler),
      );
    });
});

type MeasureCase = (
  written: ReadonlyArray<Written>,
) => Effect.Effect<ReadonlyArray<string>, unknown>;

const sharedProject = (): MeasureCase => {
  const scope = Scope.makeUnsafe();
  const acquire = projectCompiler.pipe(Scope.provide(scope), Effect.provide(NodeServices.layer));
  const cached = Effect.runSync(Effect.cached(acquire));

  afterAll(() => Effect.runPromise(Scope.close(scope, Exit.void)));
  return (written) =>
    cached.pipe(
      Effect.flatMap((measureCase) => measureCase(written)),
      Effect.provide(NodeServices.layer),
    );
};

export { sharedProject };
