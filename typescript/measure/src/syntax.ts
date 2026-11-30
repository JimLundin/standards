import type { Checker, Project } from "typescript/unstable/sync";
import type { Kind, Syntax } from "@standards/measure-core";
import type { Node, SourceFile } from "typescript/unstable/ast";
import {
  isIdentifier,
  isPrivateIdentifier,
  isPropertyAccessExpression,
  isStringLiteral,
} from "typescript/unstable/ast/is";
import { SyntaxKind } from "typescript/unstable/ast";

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

const nameOf = (node: Node): string =>
  isIdentifier(node) || isPrivateIdentifier(node) || isStringLiteral(node) ? node.text : "";

const imported = (checker: Checker, node: Node): boolean =>
  [node]
    .filter((candidate) => isIdentifier(candidate))
    .some(
      (identifier) =>
        checker
          .getSymbolAtLocation(identifier)
          ?.declarations.some(({ kind }) => IMPORT_BINDINGS.has(kind)) === true,
    );

const converted = (checker: Checker, file: SourceFile, node: Node): Syntax => {
  const at = {
    imported: imported(checker, node),
    line: file.getLineAndCharacterOfPosition(node.getStart(file)).line + LINE_BASE,
    name: nameOf(node),
  };
  if (isPropertyAccessExpression(node)) {
    return {
      ...at,
      children: [converted(checker, file, node.expression), converted(checker, file, node.name)],
      kind: "property",
    };
  }
  return {
    ...at,
    children: childrenOf(node).map((child) => converted(checker, file, child)),
    kind: KINDS.get(node.kind) ?? "other",
  };
};

const syntaxOf = ({ checker }: Project, file: SourceFile): Syntax => converted(checker, file, file);

export { syntaxOf };
