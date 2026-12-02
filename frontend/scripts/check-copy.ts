import { readFileSync, readdirSync } from "node:fs";
import { relative } from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const root = fileURLToPath(new URL("../", import.meta.url));
const attributes = new Set([
  "alt", "aria-description", "aria-label", "aria-placeholder", "aria-roledescription",
  "aria-valuetext", "caption", "description", "label", "placeholder", "scrollLabel", "title",
]);
const errors: string[] = [];

function checkFile(path: string) {
  const source = ts.createSourceFile(path, readFileSync(path, "utf8"), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);

  function report(node: ts.Node, text: string) {
    const normalized = text.replace(/\s+/g, " ").trim();
    // Whitespace and standalone separators can remain in the markup.
    if (!/\p{L}/u.test(normalized)) return;
    const { line, character } = source.getLineAndCharacterOfPosition(node.getStart(source));
    errors.push(relative(root, path) + ":" + (line + 1) + ":" + (character + 1) + " " + normalized);
  }

  function checkValue(value: ts.Expression) {
    if (ts.isStringLiteralLike(value)) {
      report(value, value.text);
    } else if (ts.isParenthesizedExpression(value)) {
      checkValue(value.expression);
    } else if (ts.isConditionalExpression(value)) {
      checkValue(value.whenTrue);
      checkValue(value.whenFalse);
    } else if (ts.isTemplateExpression(value)) {
      report(value.head, value.head.text);
      for (const span of value.templateSpans) report(span.literal, span.literal.text);
    } else if (ts.isBinaryExpression(value)) {
      // Compare protocol codes freely in conditions. Only the displayed operands carry copy.
      const op = value.operatorToken.kind;
      if (op === ts.SyntaxKind.PlusToken || op === ts.SyntaxKind.BarBarToken || op === ts.SyntaxKind.QuestionQuestionToken) {
        checkValue(value.left);
        checkValue(value.right);
      } else if (op === ts.SyntaxKind.AmpersandAmpersandToken) {
        checkValue(value.right);
      }
    }
  }

  function visit(node: ts.Node) {
    if (ts.isJsxText(node)) {
      report(node, node.text);
    } else if (ts.isJsxAttribute(node) && attributes.has(node.name.getText(source))) {
      const value = node.initializer;
      if (value && ts.isStringLiteral(value)) report(value, value.text);
      if (value && ts.isJsxExpression(value) && value.expression) checkValue(value.expression);
    } else if (ts.isJsxExpression(node) && !ts.isJsxAttribute(node.parent) && node.expression) {
      checkValue(node.expression);
    }
    ts.forEachChild(node, visit);
  }
  visit(source);
}

const src = root + "src/";
const files = readdirSync(src, { encoding: "utf8", recursive: true }).filter((path) => path.endsWith(".tsx")).sort();
for (const name of files) checkFile(src + name);

if (errors.length) {
  console.error("Move these user-facing strings to the locale catalog:\n" + errors.join("\n"));
  process.exitCode = 1;
} else {
  console.log("Checked JSX text and accessible labels in " + files.length + " TSX files.");
}
