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
  | "specifier"
  | "string"
  | "switch"
  | "variable";

interface Location {
  readonly name: string;
  readonly line: number;
  readonly imported: boolean;
}

interface Property extends Location {
  readonly kind: "property";
  readonly children: readonly [receiver: Syntax, member: Syntax];
}

interface Other extends Location {
  readonly kind: Exclude<Kind, "property">;
  readonly children: ReadonlyArray<Syntax>;
}

type Syntax = Property | Other;

export type { Kind, Syntax };
