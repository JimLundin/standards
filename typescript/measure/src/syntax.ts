import type { Checker, NodeHandle, Project, Type } from "typescript/unstable/sync";
import type { Kind, Syntax } from "@standards/measure-core";
import type { CallExpression, Node, SourceFile } from "typescript/unstable/ast";
import {
  isCallExpression,
  isIdentifier,
  isImportDeclaration,
  isStringLiteral,
  isParenthesizedExpression,
  isPropertyAccessExpression,
  isVariableDeclaration,
} from "typescript/unstable/ast/is";
import { SignatureKind } from "typescript/unstable/sync";
import { NodeFlags, SyntaxKind } from "typescript/unstable/ast";
import { syntaxNode } from "@standards/measure-core";

const LINE_BASE = 1;
const IMPORT_BINDINGS: ReadonlySet<SyntaxKind> = new Set([
  SyntaxKind.ImportClause,
  SyntaxKind.ImportSpecifier,
  SyntaxKind.NamespaceImport,
]);
const KINDS: ReadonlyMap<SyntaxKind, Exclude<Kind, "property">> = new Map([
  [SyntaxKind.AmpersandAmpersandToken, "and"],
  [SyntaxKind.ArrowFunction, "closure"],
  [SyntaxKind.BarBarToken, "or"],
  [SyntaxKind.BinaryExpression, "binary"],
  [SyntaxKind.CallExpression, "call"],
  [SyntaxKind.CaseBlock, "cases"],
  [SyntaxKind.CaseClause, "case"],
  [SyntaxKind.ClassDeclaration, "class"],
  [SyntaxKind.ClassExpression, "class"],
  [SyntaxKind.ConditionalExpression, "conditional"],
  [SyntaxKind.Constructor, "constructor"],
  [SyntaxKind.DefaultClause, "case"],
  [SyntaxKind.DoStatement, "loop"],
  [SyntaxKind.ExportAssignment, "export"],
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
  [SyntaxKind.JsxElement, "jsx"],
  [SyntaxKind.JsxOpeningElement, "jsx-opening"],
  [SyntaxKind.JsxSelfClosingElement, "jsx"],
  [SyntaxKind.MethodDeclaration, "member"],
  [SyntaxKind.NamespaceImport, "namespace"],
  [SyntaxKind.PrivateIdentifier, "identifier"],
  [SyntaxKind.PropertyDeclaration, "member"],
  [SyntaxKind.QuestionQuestionToken, "coalesce"],
  [SyntaxKind.SetAccessor, "member"],
  [SyntaxKind.StringLiteral, "string"],
  [SyntaxKind.SwitchStatement, "switch"],
  [SyntaxKind.VariableDeclaration, "variable"],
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
): Node | undefined => (declaration?.path === file.fileName ? declaration.resolve() : undefined);

const constantInitializer = (node: Node | undefined, file: SourceFile): number | undefined =>
  node !== undefined &&
  isVariableDeclaration(node) &&
  (node.parent.flags & NodeFlags.Const) === NodeFlags.Const
    ? node.initializer?.getStart(file)
    : undefined;

const localInitializerStart = (
  checker: Checker,
  file: SourceFile,
  receiver: Node,
): number | undefined => {
  if (!isIdentifier(receiver)) {
    return undefined;
  }
  const declaration = checker.getSymbolAtLocation(receiver)?.valueDeclaration;
  return constantInitializer(localDeclaration(declaration, file), file);
};

interface Conversion {
  readonly checker: Checker;
  readonly file: SourceFile;
  readonly hasRuntime: boolean;
}

const usesRuntime = ({ statements }: SourceFile): boolean =>
  statements
    .filter(isImportDeclaration)
    .map(({ moduleSpecifier }) => moduleSpecifier)
    .filter(isStringLiteral)
    .some(
      ({ text }) =>
        text === "@effect/platform-node" || text === "@effect/platform-node/NodeRuntime",
    );

const callable = (checker: Checker, result: Type | undefined): boolean =>
  result !== undefined && checker.getSignaturesOfType(result, SignatureKind.Call).length > 0;

const returnsFunction = ({ checker, hasRuntime }: Conversion, node: CallExpression): boolean =>
  hasRuntime && callable(checker, checker.getTypeAtLocation(node));

const childrenFor = (node: Node): ReadonlyArray<Node> =>
  isCallExpression(node) ? [node.expression, ...node.arguments] : childrenOf(node);

const locationOf = ({ checker, file }: Conversion, node: Node) => {
  const start = node.getStart(file);
  return {
    imported: imported(checker, node),
    line: file.getLineAndCharacterOfPosition(start).line + LINE_BASE,
    name: nameOf(node),
    start,
  };
};

const renderReceiver = ({ checker, file }: Conversion, node: Node): number | undefined =>
  isPropertyAccessExpression(node) && node.name.text === "render"
    ? localInitializerStart(checker, file, node.expression)
    : undefined;

const callReturnsFunction = (context: Conversion, node: Node): boolean =>
  isCallExpression(node) && returnsFunction(context, node);

const converted = (context: Conversion, node: Node): Syntax => {
  if (isParenthesizedExpression(node)) {
    return converted(context, node.expression);
  }
  const at = locationOf(context, node);
  if (isPropertyAccessExpression(node)) {
    return {
      ...at,
      children: [converted(context, node.expression), converted(context, node.name)],
      kind: "property",
      receiverStart: renderReceiver(context, node),
    };
  }
  return syntaxNode(
    KINDS.get(node.kind),
    childrenFor(node).map((child) => converted(context, child)),
    { ...at, returnsFunction: callReturnsFunction(context, node) },
  );
};

const syntaxOf = ({ checker }: Project, file: SourceFile): Syntax =>
  converted({ checker, file, hasRuntime: usesRuntime(file) }, file);

export { syntaxOf };
