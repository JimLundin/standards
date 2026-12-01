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
  readonly calls: number;
  readonly classSymbol: boolean;
  readonly constructs: number;
  readonly origins: ReadonlyArray<Origin>;
  readonly structured: boolean;
  readonly tuple: boolean;
}

type Reading = "none" | "arguments" | "all";

type Plan = "data" | "named" | "arguments" | "function" | "signatures" | "class" | "members";

type Part = "value" | "type";

const BINARY = 2;
const FLAG_WIDTH = 32;
const SET = 1;
const BITS: ReadonlyArray<number> = Array.from(
  { length: FLAG_WIDTH },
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
  "Error",
  "ErrorConstructor",
  "Generator",
  "Iterable",
  "IterableIterator",
  "Iterator",
  "IteratorObject",
  "MapIterator",
  "Promise",
  "PromiseLike",
  "SetIterator",
  "Uint8Array",
  "Uint8ArrayConstructor",
]);

const isSet = (flags: number, bit: number): boolean => Math.floor(flags / bit) % BINARY === SET;

const hasFlag = (flags: number, mask: number): boolean =>
  BITS.some((bit) => isSet(mask, bit) && isSet(flags, bit));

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
  return module.startsWith(LIBRARY) && LIB_NOT_DATA.has(name)
    ? `\`${name.replace(/Constructor$/u, "")}\``
    : "";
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
  if (!look.structured) {
    return "data";
  }
  if (look.classSymbol && look.constructs === NONE) {
    return "class";
  }
  const read = READS[reading(look.origins)];
  return read === "members" ? structured(look, top) : read;
};

const keepFields = <Field>(
  properties: ReadonlyArray<Field>,
  methods: ReadonlyArray<string>,
): ReadonlyArray<Field> => (methods.length === NONE ? properties : []);

interface ExportParts {
  readonly classSymbol: boolean;
  readonly type: boolean;
  readonly value: boolean;
}

const partsOf = ({ classSymbol, type, value }: ExportParts): ReadonlyArray<Part> => {
  if (classSymbol) {
    return ["type"];
  }
  const valueParts: ReadonlyArray<Part> = value ? ["value"] : [];
  const typeParts: ReadonlyArray<Part> = type ? ["type"] : [];
  return [...valueParts, ...typeParts];
};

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

export { declaredHere, hasFlag, keepFields, partsOf, plan, problems, readsMembers };
export type { Export, Look, Origin, Part, Plan, Shape };
