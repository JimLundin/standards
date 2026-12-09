import type { Checker, Symbol as Named, Project, Type } from "typescript/unstable/sync";
import type { Export, Look, Origin, Part, Placement, Plan, Shape } from "@standards/measure-core";
import type { Node, SourceFile } from "typescript/unstable/ast";
import { SignatureKind, SymbolFlags, TypeFlags } from "typescript/unstable/sync";
import {
  apiRecords,
  declaredHere,
  hasFlag,
  keepFields,
  partsOf,
  plan,
  readsMembers,
} from "@standards/measure-core";
import { SyntaxKind } from "typescript/unstable/ast";
import { isClassDeclaration } from "typescript/unstable/ast/is";

const LINE_BASE = 1;
const FIRST = 0;
const NO_FLAGS = 0;
const DATA: Readonly<Shape> = { kind: "data" };

interface Looked {
  readonly type: Type;
  readonly look: Look;
}

type Recurse = (type: Type) => number;

type ReadOf = (project: Project, looked: Looked, recurse: Recurse) => Shape;

const defined = <Value>(values: ReadonlyArray<Value | undefined>): ReadonlyArray<Value> =>
  values.filter((value) => value !== undefined);

const originOf = (symbol: Named): Origin => ({
  name: symbol.name,
  path: symbol.declarations
    .slice(FIRST, FIRST + LINE_BASE)
    .map((declaration) => declaration.path)
    .join(""),
});

const originsOf = (type: Type): ReadonlyArray<Origin> =>
  defined([type.getAliasSymbol(), type.getSymbol()]).map((symbol) => originOf(symbol));

const isMethod = (flags: number): boolean => hasFlag(flags, SymbolFlags.Method);

const lookOf = (checker: Checker, type: Type): Look => ({
  calls: checker.getSignaturesOfType(type, SignatureKind.Call).length,
  classSymbol: hasFlag(type.getSymbol()?.flags ?? NO_FLAGS, SymbolFlags.Class),
  constructs: checker.getSignaturesOfType(type, SignatureKind.Construct).length,
  origins: originsOf(type),
  structured: [TypeFlags.Object, TypeFlags.UnionOrIntersection].some((mask) =>
    hasFlag(type.flags, mask),
  ),
  tuple: checker.isTupleType(type),
});

const argumentsOf = (checker: Checker, type: Type): ReadonlyArray<Type> => [
  ...type.getAliasTypeArguments(),
  ...(type.isTypeReference() ? checker.getTypeArguments(type) : []),
];

const membersOf = (checker: Checker, type: Type): ReadonlyArray<Type> =>
  type.isUnionType() || type.isIntersectionType()
    ? type.getTypes()
    : [
        ...defined(checker.getTypeOfSymbol(checker.getPropertiesOfType(type))),
        ...checker.getIndexInfosOfType(type).map((info) => info.valueType),
      ];

const signaturePartsOf = (checker: Checker, type: Type): ReadonlyArray<Type> =>
  [SignatureKind.Call, SignatureKind.Construct]
    .flatMap((kind) => checker.getSignaturesOfType(type, kind))
    .flatMap((signature) =>
      defined([
        ...checker.getTypeOfSymbol(signature.getParameters()),
        checker.getReturnTypeOfSignature(signature),
        ...signature
          .getTypeParameters()
          .map((parameter) => checker.getConstraintOfTypeParameter(parameter)),
      ]),
    );

const heritageOf = (project: Project, symbol: Named): ReadonlyArray<Node> =>
  defined([symbol.valueDeclaration?.resolve(project)])
    .filter((node) => isClassDeclaration(node))
    .flatMap((declaration) => declaration.heritageClauses ?? [])
    .flatMap((clause) =>
      clause.token === SyntaxKind.ExtendsKeyword ? clause.types.map((type) => type.expression) : [],
    );

const classOf = (project: Project, symbol: Named, recurse: Recurse): Shape => {
  const { checker } = project;
  const bases = defined(
    heritageOf(project, symbol).map((node) => checker.getTypeAtLocation(node)),
  ).flatMap((type) => originsOf(type));
  const instance = checker.getDeclaredTypeOfSymbol(symbol);
  const properties = readsMembers(bases) ? checker.getPropertiesOfType(instance) : [];
  const fields = properties.filter((property) => !isMethod(property.flags));
  const methods = properties
    .filter((property) => isMethod(property.flags))
    .map((property) => property.name);
  return {
    bases,
    kind: "class",
    members: defined(checker.getTypeOfSymbol(keepFields(fields, methods))).map((type) =>
      recurse(type),
    ),
    methods,
  };
};

const READERS: Readonly<Record<Plan, ReadOf>> = {
  arguments: (project, { type }, recurse) => ({
    arguments: argumentsOf(project.checker, type).map((part) => recurse(part)),
    kind: "type",
    members: [],
  }),
  class: (project, { type }, recurse) =>
    defined([type.getSymbol()])
      .map((symbol) => classOf(project, symbol, recurse))
      .at(FIRST) ?? DATA,
  data: () => DATA,
  function: (project, { type }) => ({
    kind: "function",
    parts: [],
    text: project.checker.typeToString(type),
  }),
  members: (project, { type }, recurse) => ({
    arguments: argumentsOf(project.checker, type).map((part) => recurse(part)),
    kind: "type",
    members: membersOf(project.checker, type).map((member) => recurse(member)),
  }),
  named: (_project, { look }) => ({ kind: "named", origins: look.origins }),
  signatures: (project, { type }, recurse) => ({
    kind: "function",
    parts: signaturePartsOf(project.checker, type).map((part) => recurse(part)),
    text: project.checker.typeToString(type),
  }),
};

const PARTS: Readonly<Record<Part, (checker: Checker, symbol: Named) => ReadonlyArray<Type>>> = {
  type: (checker, symbol) => [checker.getDeclaredTypeOfSymbol(symbol)],
  value: (checker, symbol) => defined([checker.getTypeOfSymbol(symbol)]),
};

const lineOf = (project: Project, file: SourceFile, symbol: Named): number =>
  defined([symbol.declarations.at(FIRST)?.resolve(project)])
    .map((node) => file.getLineAndCharacterOfPosition(node.getStart(file)).line + LINE_BASE)
    .at(FIRST) ?? LINE_BASE;

const targetOf = (checker: Checker, symbol: Named): Named =>
  hasFlag(symbol.flags, SymbolFlags.Alias) ? checker.getAliasedSymbol(symbol) : symbol;

const exportsOf = (project: Project) => {
  const { checker } = project;
  const nested: Record<number, Shape> = {};
  const top: Record<number, Shape> = {};
  const graph = { nested, top };
  const inspect = (type: Type, level: keyof typeof graph): number => {
    const shapes = graph[level];
    if (shapes[type.id] === undefined) {
      shapes[type.id] = DATA;
      const look = lookOf(checker, type);
      const read = READERS[plan(look, level === "top")];
      shapes[type.id] = read(project, { look, type }, (child) => inspect(child, "nested"));
    }
    return type.id;
  };
  return (file: SourceFile): ReadonlyArray<Export> =>
    defined([checker.getSymbolAtLocation(file)])
      .flatMap((module) => checker.getExportsOfModule(module))
      .map((symbol) => ({ symbol, target: targetOf(checker, symbol) }) as const)
      .filter(({ target }) => declaredHere(file.fileName, originOf(target).path))
      .map(({ symbol, target }) => ({
        line: lineOf(project, file, symbol),
        name: symbol.name,
        nested,
        roots: partsOf({
          classSymbol: hasFlag(target.flags, SymbolFlags.Class),
          type: [SymbolFlags.Interface, SymbolFlags.TypeAlias].some((mask) =>
            hasFlag(target.flags, mask),
          ),
          value: hasFlag(target.flags, SymbolFlags.Value),
        })
          .flatMap((part) => PARTS[part](checker, target))
          .map((type) => inspect(type, "top")),
        top,
      }));
};

const apiReader = () => {
  const readers = new WeakMap<Project, ReturnType<typeof exportsOf>>();
  return (project: Project, file: SourceFile, placement: Placement): ReadonlyArray<string> => {
    if (placement.layer !== "core") {
      return [];
    }
    const read = readers.getOrInsertComputed(project, exportsOf);
    return read(file).flatMap((found) => apiRecords(placement, found));
  };
};

export { apiReader };
