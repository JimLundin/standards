interface Origin {
  readonly name: string;
  readonly path: string;
}

type Shape =
  | { readonly kind: "data" }
  | { readonly kind: "named"; readonly origins: ReadonlyArray<Origin> }
  | { readonly kind: "function"; readonly text: string; readonly parts: ReadonlyArray<number> }
  | {
      readonly kind: "class";
      readonly bases: ReadonlyArray<Origin>;
      readonly methods: ReadonlyArray<string>;
      readonly members: ReadonlyArray<number>;
    }
  | {
      readonly kind: "type";
      readonly arguments: ReadonlyArray<number>;
      readonly members: ReadonlyArray<number>;
    };

interface Export {
  readonly name: string;
  readonly line: number;
  readonly roots: ReadonlyArray<number>;
  readonly top: Readonly<Record<number, Shape>>;
  readonly nested: Readonly<Record<number, Shape>>;
}

interface Look {
  readonly flags: number;
  readonly symbolFlags: number;
  readonly origins: ReadonlyArray<Origin>;
  readonly calls: number;
  readonly constructs: number;
  readonly tuple: boolean;
}

type Reading = "none" | "arguments" | "all";

type Plan = "data" | "named" | "arguments" | "function" | "signatures" | "class" | "members";

type Part = "value" | "type";

const OBJECT = 1_048_576;
const UNION = 134_217_728;
const INTERSECTION = 268_435_456;
const CLASS = 32;
const INTERFACE = 64;
const TYPE_ALIAS = 524_288;
const VALUE = 111_551;
const METHOD = 8192;
const ALIAS = 2_097_152;
const STRUCTURED: ReadonlyArray<number> = [OBJECT, UNION, INTERSECTION];
const FLAGS = 32;
const BINARY = 2;
const BITS: ReadonlyArray<number> = Array.from(
  { length: FLAGS },
  (_unused, index) => BINARY ** index,
);
const NONE = 0;
const NEXT = 1;

const PACKAGES = "/node_modules/";
const LIBRARY = "@typescript/";
const EFFECT = "effect/dist/";
const DECLARATION = ".d.ts";
const NOT_DATA: ReadonlySet<string> = new Set([
  "effect/Context",
  "effect/Effect",
  "effect/Layer",
  "effect/Stream",
]);
const DATA: ReadonlySet<string> = new Set([
  "effect/Data",
  "effect/Option",
  "effect/Result",
  "effect/Schema",
  "effect/http-api/HttpApi",
  "effect/http-api/HttpApiEndpoint",
  "effect/http-api/HttpApiError",
  "effect/http-api/HttpApiGroup",
  "effect/http-api/HttpApiMiddleware",
  "effect/http-api/HttpApiSchema",
  "effect/http-api/HttpApiSecurity",
  "effect/rpc/Rpc",
  "effect/rpc/RpcGroup",
  "effect/rpc/RpcMiddleware",
  "effect/rpc/RpcSchema",
]);
const LIB_DATA: ReadonlySet<string> = new Set([
  "Array",
  "Readonly",
  "ReadonlyArray",
  "ReadonlyMap",
  "ReadonlySet",
]);
const LIB_NOT_DATA: ReadonlySet<string> = new Set([
  "ArrayIterator",
  "AsyncGenerator",
  "AsyncIterable",
  "AsyncIterableIterator",
  "AsyncIterator",
  "AsyncIteratorObject",
  "Generator",
  "Iterable",
  "IterableIterator",
  "Iterator",
  "IteratorObject",
  "MapIterator",
  "Promise",
  "PromiseLike",
  "SetIterator",
]);

const isSet = (flags: number, bit: number): boolean => Math.floor(flags / bit) % BINARY === NEXT;

const flagged = (flags: number, masks: ReadonlyArray<number>): boolean =>
  masks.some((mask) => BITS.some((bit) => isSet(mask, bit) && isSet(flags, bit)));

const moduleOf = (path: string): string => {
  const within = path.slice(path.lastIndexOf(PACKAGES) + PACKAGES.length);
  return within.startsWith(EFFECT)
    ? `effect/${within.slice(EFFECT.length, -DECLARATION.length)}`
    : within;
};

const isData = ({ name, path }: Origin): boolean => {
  const module = moduleOf(path);
  return DATA.has(module) || (module.startsWith(LIBRARY) && LIB_DATA.has(name));
};

const notData = ({ name, path }: Origin): string => {
  const module = moduleOf(path);
  if (NOT_DATA.has(module)) {
    return `\`${module.slice(module.lastIndexOf("/") + NEXT)}.${name}\``;
  }
  return module.startsWith(LIBRARY) && LIB_NOT_DATA.has(name) ? `\`${name}\`` : "";
};

const reading = (origins: ReadonlyArray<Origin>): Reading => {
  if (origins.some((origin) => notData(origin) !== "")) {
    return "none";
  }
  return origins.some((origin) => isData(origin)) ? "arguments" : "all";
};

const READS: Readonly<Record<Reading, Plan>> = {
  all: "members",
  arguments: "arguments",
  none: "named",
};

const isInstance = ({ symbolFlags, constructs }: Look): boolean =>
  flagged(symbolFlags, [CLASS]) && constructs === NONE;

const structured = (look: Look, top: boolean): Plan => {
  if (look.tuple) {
    return "arguments";
  }
  if (look.calls === NONE && look.constructs === NONE) {
    return "members";
  }
  return top ? "signatures" : "function";
};

const plan = (look: Look, top: boolean): Plan => {
  if (!flagged(look.flags, STRUCTURED)) {
    return "data";
  }
  if (isInstance(look)) {
    return "class";
  }
  const read = READS[reading(look.origins)];
  return read === "members" ? structured(look, top) : read;
};

const keepFields = <Field>(
  properties: ReadonlyArray<Field>,
  methods: ReadonlyArray<string>,
): ReadonlyArray<Field> => (methods.length === NONE ? properties : []);

const partsOf = (flags: number): ReadonlyArray<Part> => {
  if (flagged(flags, [CLASS])) {
    return ["type"];
  }
  const value: ReadonlyArray<Part> = flagged(flags, [VALUE]) ? ["value"] : [];
  const type: ReadonlyArray<Part> = flagged(flags, [INTERFACE, TYPE_ALIAS]) ? ["type"] : [];
  return [...value, ...type];
};

const isAlias = (flags: number): boolean => flagged(flags, [ALIAS]);

const isMethod = (flags: number): boolean => flagged(flags, [METHOD]);

const readsMembers = (bases: ReadonlyArray<Origin>): boolean => reading(bases) === "all";

const declaredHere = (file: string, declared: string): boolean =>
  declared.toLowerCase() === file.toLowerCase() || declared.includes(PACKAGES);

const found = (origins: ReadonlyArray<Origin>): ReadonlyArray<string> =>
  origins.flatMap((origin) => {
    const named = notData(origin);
    return named === "" ? [] : [`reaches ${named}`];
  });

type Judge = (id: number) => ReadonlyArray<string>;

const classReached = (
  { bases, methods, members }: Extract<Shape, { readonly kind: "class" }>,
  top: boolean,
  inner: Judge,
): ReadonlyArray<string> => {
  if (!readsMembers(bases)) {
    return found(bases);
  }
  return methods.length > NONE
    ? [`${top ? "is" : "reaches"} a class with methods, \`${methods.join("`, `")}\``]
    : members.flatMap((member) => inner(member));
};

const reached = (shape: Shape | undefined, top: boolean, inner: Judge): ReadonlyArray<string> => {
  switch (shape?.kind) {
    case "function": {
      return top
        ? shape.parts.flatMap((part) => inner(part))
        : [`reaches a function type, \`${shape.text}\``];
    }
    case "class": {
      return classReached(shape, top, inner);
    }
    case "named": {
      return found(shape.origins);
    }
    case "type": {
      return [...shape.arguments, ...shape.members].flatMap((part) => inner(part));
    }
    default: {
      return [];
    }
  }
};

const problems = ({ roots, top, nested }: Export): ReadonlyArray<string> => [
  ...new Set(
    roots.flatMap((root) => {
      const seen = new Set<number>();
      const inner = (id: number): ReadonlyArray<string> => {
        if (seen.has(id)) {
          return [];
        }
        seen.add(id);
        return reached(nested[id], false, inner);
      };
      return reached(top[root], true, inner);
    }),
  ),
];

export { declaredHere, isAlias, isMethod, keepFields, partsOf, plan, problems, readsMembers };
export type { Export, Look, Origin, Part, Plan, Shape };
