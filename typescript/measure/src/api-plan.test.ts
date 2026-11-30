import { describe, expect, it } from "@effect/vitest";
import { Effect } from "effect";
import type { Plan } from "@standards/measure-core";
import { TypeFlags } from "typescript/unstable/sync";
import { plan } from "@standards/measure-core";

const pureEffectDeclarations = [
  "Data",
  "Option",
  "Result",
  "Schema",
  "http-api/HttpApi",
  "http-api/HttpApiEndpoint",
  "http-api/HttpApiError",
  "http-api/HttpApiGroup",
  "http-api/HttpApiMiddleware",
  "http-api/HttpApiSchema",
  "http-api/HttpApiSecurity",
  "rpc/Rpc",
  "rpc/RpcGroup",
  "rpc/RpcMiddleware",
  "rpc/RpcSchema",
] as const;

const readDeclaration = (declaration: string): Plan =>
  plan(
    {
      calls: 0,
      constructs: 0,
      flags: TypeFlags.Object,
      id: 1,
      origins: [
        { name: "Declaration", path: `/project/node_modules/effect/dist/${declaration}.d.ts` },
      ],
      symbolFlags: 0,
      tuple: false,
    },
    [],
    false,
  );

describe("how the API reads Effect data and contracts", () => {
  it.effect("reads only the type arguments of data and definition-only modules", () =>
    Effect.sync(() => {
      expect(
        pureEffectDeclarations.map((declaration) => [declaration, readDeclaration(declaration)]),
      ).toStrictEqual(pureEffectDeclarations.map((declaration) => [declaration, "arguments"]));
    }),
  );

  it.effect("still reads members of client types", () =>
    Effect.sync(() => {
      expect(readDeclaration("http-api/HttpApiClient")).toBe("members");
      expect(readDeclaration("rpc/RpcClient")).toBe("members");
    }),
  );
});
