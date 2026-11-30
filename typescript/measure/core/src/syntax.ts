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

interface Syntax {
  readonly kind: Kind;
  readonly name: string;
  readonly line: number;
  readonly children: ReadonlyArray<Syntax>;
  readonly imported: boolean;
}

export type { Kind, Syntax };
