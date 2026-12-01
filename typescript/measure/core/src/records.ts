import type { Entry } from "./entries.ts";
import type { Export } from "./api.ts";
import type { Measured } from "./decisions.ts";
import { Schema } from "effect";
import { problems } from "./api.ts";

const LayerAssignment = Schema.Struct({
  folder: Schema.String,
  layer: Schema.Literals(["core", "shell", "ui"]),
  path: Schema.String,
});
const LayerMap = Schema.fromJsonString(Schema.Array(LayerAssignment));

interface Placement {
  readonly layer: typeof LayerAssignment.Type.layer;
  readonly path: string;
  readonly root: string;
}

interface FunctionRecord extends Placement {
  readonly decisions: number;
  readonly function: string;
  readonly line: number;
}

interface ApiRecord extends Placement {
  readonly api: string;
  readonly export: string;
  readonly line: number;
}

interface EntryRecord extends Placement {
  readonly entry: Entry["call"];
  readonly line: number;
  readonly provider?: boolean | undefined;
  readonly start?: number | undefined;
}

interface FailureRecord extends Placement {
  readonly error: string;
}

const functionRecord = (
  { layer, path, root }: Placement,
  { decisions, line, name }: Measured,
): string =>
  JSON.stringify({ decisions, function: name, layer, line, path, root } satisfies FunctionRecord);

const apiRecords = ({ layer, path, root }: Placement, found: Export): ReadonlyArray<string> =>
  problems(found).map((api) =>
    JSON.stringify({
      api,
      export: found.name,
      layer,
      line: found.line,
      path,
      root,
    } satisfies ApiRecord),
  );

const entry = ({ layer, path, root }: Placement, found: Entry): string =>
  JSON.stringify({
    entry: found.call,
    layer,
    line: found.line,
    path,
    provider: found.call === "createRoot" ? found.provider : undefined,
    root,
    start: found.start,
  } satisfies EntryRecord);

const failure = ({ layer, path, root }: Placement, error: string): string =>
  JSON.stringify({ error, layer, path, root } satisfies FailureRecord);

export { LayerMap, apiRecords, entry, failure, functionRecord };
export type { Placement };
