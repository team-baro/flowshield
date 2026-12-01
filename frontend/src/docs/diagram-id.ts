import { createHash } from "node:crypto";

// remark-rehype adds a trailing newline to fenced code.
export function diagramPath(source: string) {
  const hash = createHash("sha256").update(source.trim()).digest("hex").slice(0, 16);
  return "/docs-media/diagram-" + hash + ".svg";
}
