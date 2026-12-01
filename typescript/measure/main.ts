#!/usr/bin/env node
import { Argument, Command } from "effect/cli";
import { Console, Effect } from "effect";
import { NodeRuntime, NodeServices } from "@effect/platform-node";
import { compilerSession, measure } from "./src/measure.ts";
import manifest from "./package.json" with { type: "json" };

const command = Command.make(
  "typescript-measure",
  {
    directory: Argument.Directory("project", { mustExist: true }),
    layers: Argument.File("layers", { mustExist: true }),
  },
  ({ directory, layers }) =>
    Effect.flatMap(measure(directory, layers, compilerSession(directory)), (lines) =>
      Console.log(lines.join("\n")),
    ),
);

NodeRuntime.runMain(
  Command.run(command, { version: manifest.version }).pipe(Effect.provide(NodeServices.layer)),
);
