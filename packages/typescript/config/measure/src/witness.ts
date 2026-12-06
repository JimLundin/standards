import { Effect, FileSystem, Path } from "effect";
import type { Input } from "@standards/measure-core";
import type { PlatformError } from "effect/PlatformError";
import { outsideProgram } from "@standards/measure-core";

type FileRead<Value> = Effect.Effect<Value, PlatformError, FileSystem.FileSystem | Path.Path>;

const pathsOf = (file: string, cwd: string): FileRead<ReadonlyArray<string>> =>
  Effect.gen(function* readPaths() {
    const files = yield* FileSystem.FileSystem;
    const path = yield* Path.Path;
    const listed = yield* files.readFileString(file);
    return yield* Effect.forEach(listed.split("\0").filter(Boolean), (listedPath) =>
      files.realPath(path.resolve(cwd, listedPath)),
    );
  });

const canonical = (inputs: ReadonlyArray<Input>): FileRead<ReadonlyArray<Input>> =>
  Effect.gen(function* readInputs() {
    const files = yield* FileSystem.FileSystem;
    return yield* Effect.forEach(inputs, ({ path, standard }) =>
      files.realPath(path).pipe(Effect.map((name) => ({ path: name, standard }))),
    );
  });

const saveWitness = (
  observed: ReadonlyArray<Input>,
  cwd: string,
  testsFile: string,
): FileRead<void> =>
  Effect.gen(function* witness() {
    const files = yield* FileSystem.FileSystem;
    const path = yield* Path.Path;
    const tests = yield* pathsOf(testsFile, cwd);
    const listed = yield* pathsOf(path.join(path.dirname(testsFile), "listed"), cwd);
    const inputs = yield* canonical(observed);
    if (outsideProgram(inputs, tests, listed)) {
      yield* files.writeFileString(`${testsFile}.outside-program`, "");
    }
  });

export { saveWitness };
