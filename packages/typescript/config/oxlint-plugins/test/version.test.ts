import { ChildProcess, ChildProcessSpawner } from "effect/process";
import { Effect, FileSystem, Path } from "effect";
import { expect, it } from "@effect/vitest";
import { NodeServices } from "@effect/platform-node";
import { oxlint } from "./oxlint.ts";

it.effect("uses the Oxlint binary pinned by Standards", () =>
  Effect.gen(function* checkVersion() {
    const files = yield* FileSystem.FileSystem;
    const path = yield* Path.Path;
    const spawner = yield* ChildProcessSpawner.ChildProcessSpawner;
    const pinFile = yield* path.fromFileUrl(new URL("../../../../../tools.env", import.meta.url));
    const pins = yield* files.readFileString(pinFile);
    const { pin } = /^OXLINT=(?<pin>.+)$/mu.exec(pins)?.groups ?? {};
    expect(pin, "tools.env must define OXLINT").toBeDefined();
    const binary = yield* path.fromFileUrl(oxlint);
    const output = yield* spawner.string(ChildProcess.make("node", [binary, "--version"]));
    expect(output.trim()).toBe(`Version: ${pin}`);
  }).pipe(Effect.provide(NodeServices.layer)),
);
