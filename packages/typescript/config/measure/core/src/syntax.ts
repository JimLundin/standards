type Kind =
  | "and"
  | "array"
  | "binary"
  | "call"
  | "case"
  | "cases"
  | "cast"
  | "class"
  | "clause"
  | "closure"
  | "coalesce"
  | "conditional"
  | "constructor"
  | "empty-child"
  | "export"
  | "export-keyword"
  | "export-specifier"
  | "exports"
  | "function"
  | "identifier"
  | "if"
  | "import"
  | "interface"
  | "loop"
  | "member"
  | "namespace"
  | "object"
  | "or"
  | "other"
  | "override"
  | "private"
  | "property"
  | "property-assignment"
  | "protected"
  | "shorthand"
  | "signature"
  | "jsx"
  | "jsx-attribute"
  | "jsx-attributes"
  | "jsx-expression"
  | "jsx-fragment"
  | "jsx-opening"
  | "jsx-text"
  | "specifier"
  | "string"
  | "switch"
  | "variable";

interface Location {
  readonly name: string;
  readonly line: number;
  readonly imported: boolean;
  readonly start: number;
  readonly returnsFunction?: boolean | undefined;
}

interface Property extends Location {
  readonly kind: "property";
  readonly receiverStart?: number | undefined;
  readonly children: readonly [receiver: Syntax, member: Syntax];
}

interface Call extends Location {
  readonly kind: "call";
  readonly children: readonly [callee: Syntax, ...arguments: ReadonlyArray<Syntax>];
}

interface Other extends Location {
  readonly kind: Exclude<Kind, "property" | "call">;
  readonly children: ReadonlyArray<Syntax>;
}

type Syntax = Property | Call | Other;

const syntaxNode = (
  kind: Other["kind"] | undefined,
  children: ReadonlyArray<Syntax>,
  location: Readonly<Location>,
): Syntax => ({ ...location, children, kind: kind ?? "other" });

export { syntaxNode };
export type { Call, Kind, Location, Syntax };
