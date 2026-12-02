import { existsSync, mkdirSync, readFileSync, readdirSync, unlinkSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { renderMermaidSVG } from "beautiful-mermaid";
import remarkParse from "remark-parse";
import { unified } from "unified";
import { visit } from "unist-util-visit";
import { diagramPath } from "../src/docs/diagram-id";

const directory = "public/docs-media";
mkdirSync(directory, { recursive: true });
const media: Record<string, { width: number; height: number }> = {};
const parser = unified().use(remarkParse);

function writeIfChanged(path: string, content: string) {
  if (!existsSync(path) || readFileSync(path, "utf8") !== content) writeFileSync(path, content);
}

function dimensions(bytes: Buffer, path: string) {
  if (path.endsWith(".png") && bytes.subarray(0, 8).equals(Buffer.from("89504e470d0a1a0a", "hex"))) {
    return { width: bytes.readUInt32BE(16), height: bytes.readUInt32BE(20) };
  }
  if (path.endsWith(".svg")) {
    const viewBox = /<svg\b[^>]*\bviewBox="0 0 ([\d.]+) ([\d.]+)"/.exec(bytes.toString());
    if (viewBox) return { width: Math.ceil(Number(viewBox[1])), height: Math.ceil(Number(viewBox[2])) };
  }
  throw new Error("Cannot read image dimensions from " + path);
}

for (const name of readdirSync("content/docs", { recursive: true, encoding: "utf8" }).sort()) {
  if (!name.endsWith(".md")) continue;
  const tree = parser.parse(readFileSync(join("content/docs", name), "utf8"));
  visit(tree, "code", (node) => {
    if (node.lang !== "mermaid") return;
    const source = node.value;
    const body = source.replace(/^[ \t]*acc(?:Title|Descr):.*$/gm, "");
    // System fonts keep the self-hosted diagrams independent of external font requests.
    const svg = renderMermaidSVG(body, {
      font: "Arial", padding: 18, nodeSpacing: 20, layerSpacing: 28,
      bg: "#ffffff", fg: "#18181b", surface: "#f7f7f8", border: "#a1a1aa", line: "#71717a",
    }).replace(/\s*@import url\([^\n]+\);/g, "");
    const path = diagramPath(source);
    writeIfChanged("public" + path, svg + "\n");
    media[path] = dimensions(Buffer.from(svg), path);
  });
  visit(tree, "image", (node) => {
    if (!/^\/docs-media\/[a-z0-9][a-z0-9-]*\.(?:png|svg)$/.test(node.url) || !node.alt?.trim()) {
      throw new Error(name + " requires a local docs image with descriptive alt text.");
    }
    media[node.url] = dimensions(readFileSync("public" + node.url), node.url);
  });
}

// Remove retired diagrams from the generated set without touching authored illustrations.
for (const file of readdirSync(directory)) {
  if (/^diagram-[a-f0-9]{16}\.svg$/.test(file) && !media["/docs-media/" + file]) {
    unlinkSync(join(directory, file));
  }
}
writeIfChanged("src/docs/media.json", JSON.stringify(media, null, 2) + "\n");
