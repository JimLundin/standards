type Kind =
  | "and"
  | "binary"
  | "call"
  | "case"
  | "cases"
  | "class"
  | "clause"
  | "closure"
  | "coalesce"
  | "conditional"
  | "constructor"
  | "export"
  | "function"
  | "identifier"
  | "if"
  | "import"
  | "loop"
  | "member"
  | "namespace"
  | "or"
  | "other"
  | "property"
  | "jsx"
  | "jsx-opening"
  | "specifier"
  | "string"
  | "switch"
  | "variable";

interface Location {
  readonly name: string;
  readonly line: number;
  readonly imported: boolean;
  readonly start?: number;
  readonly returnsFunction?: boolean | undefined;
}

interface Property extends Location {
  readonly kind: "property";
  readonly receiverStart?: number | undefined;
  readonly children: readonly [receiver: Syntax, member: Syntax];
}

interface Other extends Location {
  readonly kind: Exclude<Kind, "property">;
  readonly children: ReadonlyArray<Syntax>;
}

type Syntax = Property | Other;

const syntaxNode = (
  kind: Other["kind"] | undefined,
  children: ReadonlyArray<Syntax>,
  location: Readonly<Location>,
): Syntax => ({ ...location, children, kind: kind ?? "other" });

export { syntaxNode };
export type { Kind, Location, Syntax };
