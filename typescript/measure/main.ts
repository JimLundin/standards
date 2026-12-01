#!/usr/bin/env node
import { Argument, Command } from "effect/cli";
import { Console, Effect } from "effect";
import { NodeRuntime, NodeServices } from "@effect/platform-node";
import { compilerSession, measure } from "./src/measure.ts";
import manifest from "./package.json" with { type: "json" };

interface Arguments {
  readonly directory: string;
  readonly layers: string;
  readonly tests: string;
}

const command = Command.make(
  "typescript-measure",
  {
    directory: Argument.Directory("project", { mustExist: true }),
    layers: Argument.File("layers", { mustExist: true }),
    tests: Argument.String("tests").pipe(Argument.withDefault("")),
  },
  ({ directory, layers, tests }: Arguments) =>
    Effect.flatMap(
      measure({ cwd: directory, mapFile: layers, testsFile: tests }, compilerSession(directory)),
      (lines) => Console.log(lines.join("\n")),
    ),
);

NodeRuntime.runMain(
  Command.run(command, { version: manifest.version }).pipe(Effect.provide(NodeServices.layer)),
);
