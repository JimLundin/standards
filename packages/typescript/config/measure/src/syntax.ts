import type {
  CallExpression,
  Node,
  PropertyAccessExpression,
  SourceFile,
} from "typescript/unstable/ast";
import type { Checker, NodeHandle, Project } from "typescript/unstable/sync";
import type { Kind, Location, Syntax } from "@standards/measure-core";
import { NodeFlags, SyntaxKind } from "typescript/unstable/ast";
import { Option, pipe } from "effect";
import {
  RENDER,
  RUNTIME_MODULES,
  constantStart,
  hasFlag,
  syntaxNode,
} from "@standards/measure-core";
import {
  isCallExpression,
  isIdentifier,
  isImportDeclaration,
  isParenthesizedExpression,
  isPropertyAccessExpression,
  isStringLiteral,
  isVariableDeclaration,
} from "typescript/unstable/ast/is";
import { SignatureKind } from "typescript/unstable/sync";

const EMPTY = 0;
const LINE_BASE = 1;
const IMPORT_BINDINGS: ReadonlySet<SyntaxKind> = new Set([
  SyntaxKind.ImportClause,
  SyntaxKind.ImportSpecifier,
  SyntaxKind.NamespaceImport,
]);
const KINDS: ReadonlyMap<SyntaxKind, Exclude<Kind, "property" | "call">> = new Map([
  [SyntaxKind.AmpersandAmpersandToken, "and"],
  [SyntaxKind.ArrayLiteralExpression, "array"],
  [SyntaxKind.ArrowFunction, "closure"],
  [SyntaxKind.AsExpression, "cast"],
  [SyntaxKind.BarBarToken, "or"],
  [SyntaxKind.BinaryExpression, "binary"],
  [SyntaxKind.CaseBlock, "cases"],
  [SyntaxKind.CaseClause, "case"],
  [SyntaxKind.ClassDeclaration, "class"],
  [SyntaxKind.ClassExpression, "class"],
  [SyntaxKind.ConditionalExpression, "conditional"],
  [SyntaxKind.Constructor, "constructor"],
  [SyntaxKind.DefaultClause, "case"],
  [SyntaxKind.DoStatement, "loop"],
  [SyntaxKind.ExportAssignment, "export"],
  [SyntaxKind.ExportDeclaration, "exports"],
  [SyntaxKind.ExportKeyword, "export-keyword"],
  [SyntaxKind.ExportSpecifier, "export-specifier"],
  [SyntaxKind.FalseKeyword, "empty-child"],
  [SyntaxKind.ForInStatement, "loop"],
  [SyntaxKind.ForOfStatement, "loop"],
  [SyntaxKind.ForStatement, "loop"],
  [SyntaxKind.FunctionDeclaration, "function"],
  [SyntaxKind.FunctionExpression, "closure"],
  [SyntaxKind.GetAccessor, "member"],
  [SyntaxKind.Identifier, "identifier"],
  [SyntaxKind.IfStatement, "if"],
  [SyntaxKind.ImportClause, "clause"],
  [SyntaxKind.ImportDeclaration, "import"],
  [SyntaxKind.ImportSpecifier, "specifier"],
  [SyntaxKind.InterfaceDeclaration, "interface"],
  [SyntaxKind.JsxAttribute, "jsx-attribute"],
  [SyntaxKind.JsxAttributes, "jsx-attributes"],
  [SyntaxKind.JsxElement, "jsx"],
  [SyntaxKind.JsxExpression, "jsx-expression"],
  [SyntaxKind.JsxFragment, "jsx-fragment"],
  [SyntaxKind.JsxOpeningElement, "jsx-opening"],
  [SyntaxKind.JsxSelfClosingElement, "jsx"],
  [SyntaxKind.JsxText, "jsx-text"],
  [SyntaxKind.MethodDeclaration, "member"],
  [SyntaxKind.MethodSignature, "signature"],
  [SyntaxKind.NamespaceImport, "namespace"],
  [SyntaxKind.NullKeyword, "empty-child"],
  [SyntaxKind.OverrideKeyword, "override"],
  [SyntaxKind.ObjectLiteralExpression, "object"],
  [SyntaxKind.PrivateIdentifier, "identifier"],
  [SyntaxKind.PrivateKeyword, "private"],
  [SyntaxKind.PropertyAssignment, "property-assignment"],
  [SyntaxKind.PropertyDeclaration, "member"],
  [SyntaxKind.PropertySignature, "signature"],
  [SyntaxKind.ProtectedKeyword, "protected"],
  [SyntaxKind.QuestionQuestionToken, "coalesce"],
  [SyntaxKind.SatisfiesExpression, "cast"],
  [SyntaxKind.SetAccessor, "member"],
  [SyntaxKind.ShorthandPropertyAssignment, "shorthand"],
  [SyntaxKind.StringLiteral, "string"],
  [SyntaxKind.SwitchStatement, "switch"],
  [SyntaxKind.TrueKeyword, "empty-child"],
  [SyntaxKind.VariableDeclaration, "variable"],
  [SyntaxKind.VoidExpression, "empty-child"],
  [SyntaxKind.WhileStatement, "loop"],
]);

const childrenOf = (node: Node): ReadonlyArray<Node> => {
  const children: Array<Node> = [];
  node.forEachChild((child) => {
    children.push(child);
  });
  return children;
};

const nameOf = (node: Node): string => ("text" in node ? String(node.text) : "");

const imported = (checker: Checker, node: Node): boolean =>
  [node]
    .filter((candidate) => isIdentifier(candidate))
    .some(
      (identifier) =>
        checker
          .getSymbolAtLocation(identifier)
          ?.declarations.some(({ kind }) => IMPORT_BINDINGS.has(kind)) === true,
    );

const localDeclaration = (
  declaration: NodeHandle | undefined,
  file: SourceFile,
): Node | undefined =>
  pipe(
    Option.fromUndefinedOr(declaration),
    Option.filter(({ path }) => path === file.fileName),
    Option.map((local) => local.resolve()),
    Option.getOrUndefined,
  );

const constantInitializer = (node: Node | undefined, file: SourceFile): number | undefined => {
  if (node === undefined || !isVariableDeclaration(node)) {
    return undefined;
  }
  return constantStart(
    hasFlag(node.parent.flags, NodeFlags.Const),
    node.initializer?.getStart(file),
  );
};

interface Conversion {
  readonly checker: Checker;
  readonly file: SourceFile;
  readonly hasRuntime: boolean;
}

const usesRuntime = ({ statements }: SourceFile): boolean =>
  statements
    .filter((statement) => isImportDeclaration(statement))
    .map(({ moduleSpecifier }) => moduleSpecifier)
    .filter((specifier) => isStringLiteral(specifier))
    .some(({ text }) => RUNTIME_MODULES.has(text));

const returnsFunction = ({ checker, hasRuntime }: Conversion, node: CallExpression): boolean =>
  hasRuntime &&
  Option.exists(
    Option.fromUndefinedOr(checker.getTypeAtLocation(node)),
    (type) => checker.getSignaturesOfType(type, SignatureKind.Call).length > EMPTY,
  );

const locationOf = ({ checker, file }: Conversion, node: Node): Location => {
  const start = node.getStart(file);
  return {
    imported: imported(checker, node),
    line: file.getLineAndCharacterOfPosition(start).line + LINE_BASE,
    name: nameOf(node),
    start,
  };
};

const renderReceiver = (
  { checker, file }: Conversion,
  { expression, name }: PropertyAccessExpression,
): number | undefined => {
  if (!isIdentifier(expression) || name.text !== RENDER) {
    return undefined;
  }
  const declaration = checker.getSymbolAtLocation(expression)?.valueDeclaration;
  return constantInitializer(localDeclaration(declaration, file), file);
};

const withoutParentheses = (node: Node): Node =>
  isParenthesizedExpression(node) ? withoutParentheses(node.expression) : node;

const converted = (context: Conversion, source: Node): Syntax => {
  const node = withoutParentheses(source);
  const at = locationOf(context, node);
  if (isPropertyAccessExpression(node)) {
    return {
      ...at,
      children: [converted(context, node.expression), converted(context, node.name)],
      kind: "property",
      receiverStart: renderReceiver(context, node),
    };
  }
  if (isCallExpression(node)) {
    return {
      ...at,
      children: [
        converted(context, node.expression),
        ...node.arguments.map((child) => converted(context, child)),
      ],
      kind: "call",
      returnsFunction: returnsFunction(context, node),
    };
  }
  return syntaxNode(
    KINDS.get(node.kind),
    childrenOf(node).map((child) => converted(context, child)),
    at,
  );
};

const syntaxOf = ({ checker }: Project, file: SourceFile): Syntax =>
  converted({ checker, file, hasRuntime: usesRuntime(file) }, file);

export { syntaxOf };
