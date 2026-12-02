import { locale, t } from "@/i18n";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import type { ElementContent } from "hast";
import { sanitize, defaultSchema } from "hast-util-sanitize";
import { toJsxRuntime } from "hast-util-to-jsx-runtime";
import Link from "next/link";
import { Fragment, jsx, jsxs } from "react/jsx-runtime";
import remarkGfm from "remark-gfm";
import remarkParse from "remark-parse";
import remarkRehype from "remark-rehype";
import { unified } from "unified";
import { visit } from "unist-util-visit";

import { Table, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { withSessionQuery } from "@/types";
import { findGuide } from "./guides";
import { diagramPath } from "./diagram-id";
import manifest from "./media.json";

export interface DocHeading {
  id: string;
  label: string;
  depth: 2 | 3;
}

const processor = unified().use(remarkParse).use(remarkGfm).use(remarkRehype, { allowDangerousHtml: false });
const media: Record<string, { width: number; height: number }> = manifest;

function isLocalMedia(src: unknown): src is string {
  return typeof src === "string" && Object.hasOwn(media, src);
}

function textOf(node: ElementContent): string {
  if (node.type === "text") return node.value;
  if (node.type === "element") return node.children.map(textOf).join("");
  return "";
}

function safeHref(value: unknown): value is string {
  if (typeof value !== "string" || /[\u0000-\u0020\u007f\\]/.test(value)) return false;
  if (value.startsWith("#")) return /^#[A-Za-z0-9_-]+$/.test(value);
  if (value.startsWith("/") && !value.startsWith("//")) return true;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && !url.username && !url.password;
  } catch {
    return false;
  }
}

export function renderMarkdown(source: string, overview = false, session?: string, run?: string) {
  const tree = sanitize(processor.runSync(processor.parse(source)), defaultSchema);
  const headings: DocHeading[] = [];
  const ids = new Set<string>();
  visit(tree, "element", (node) => {
    if (node.tagName === "pre") {
      const code = node.children[0];
      if (code?.type === "element" && code.tagName === "code" &&
          Array.isArray(code.properties.className) && code.properties.className.includes("language-mermaid")) {
        const source = textOf(code);
        const src = diagramPath(source);
        if (isLocalMedia(src)) {
          const title = source.match(/^[ \t]*accTitle:\s*([^\n]+)/m)?.[1] ?? headings.at(-1)?.label ?? t("docs.diagram");
          const description = source.match(/^[ \t]*accDescr:\s*([^\n]+)/m)?.[1];
          node.tagName = "p";
          node.children = [{ type: "element", tagName: "img", properties: { src, alt: [title, description].filter(Boolean).join(". ") }, children: [] }];
        }
      }
    }
    if (node.tagName === "p" && node.children.length === 1) {
      const child = node.children[0];
      if (child.type === "element" && child.tagName === "img" && isLocalMedia(child.properties.src)) {
        const href = child.properties.src;
        if (href.startsWith("/docs-media/diagram-")) {
          node.tagName = "div";
          node.properties = {
            role: "region",
            ariaLabel: t("docs.diagramRegion"),
            tabIndex: 0,
            className: ["overflow-x-auto", "rounded-lg", "border", "bg-white", "focus-visible:outline-2"],
          };
        }
        node.children = [{ type: "element", tagName: "a", properties: { href }, children: [child] }];
      }
    }
    if (node.tagName === "img") {
      const { src, alt } = node.properties;
      if (isLocalMedia(src)) {
        node.properties = { src, alt, ...media[src] };
      } else {
        node.tagName = "span";
        node.properties = {};
        node.children = typeof alt === "string" ? [{ type: "text", value: alt }] : [];
      }
    }
    if (node.tagName === "a") {
      const href = node.properties.href;
      if (!safeHref(href)) {
        node.tagName = "span";
        node.properties = {};
      } else if (run && href === "/") {
        node.properties.href = "/runs/" + encodeURIComponent(run);
      } else if (session && href === "/") {
        node.properties.href = "/sessions/" + encodeURIComponent(session);
      } else if (href === "/dashboard" || /^\/docs(?:[/?#]|$)/.test(href)) {
        node.properties.href = withSessionQuery(href, session, run);
      }
    }
    if (node.tagName !== "h2" && node.tagName !== "h3") return;
    const label = node.children.map(textOf).join("").trim();
    if (!label) return;
    const name = label.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    const base = overview && name === "hackathon-track" ? "hackathon-track" : "doc-" + (name || "section");
    let id = base;
    for (let index = 2; ids.has(id); index += 1) id = base + "-" + index;
    ids.add(id);
    node.properties.id = id;
    headings.push({ id, label, depth: node.tagName === "h2" ? 2 : 3 });
  });

  const content = toJsxRuntime(tree, {
    Fragment,
    jsx,
    jsxs,
    components: {
      img: ({ src, alt, width, height }) => (
        <img src={src} alt={alt} width={width} height={height} loading="lazy" decoding="async"
          className={typeof src === "string" && src.startsWith("/docs-media/diagram-")
            ? "block h-auto max-w-none" : "mx-auto block h-auto max-w-full rounded-lg border bg-white"} />
      ),
      a: ({ href, children }) => isLocalMedia(href)
        ? <a href={href} className={href.startsWith("/docs-media/diagram-")
          ? "mx-auto block w-max cursor-zoom-in focus-visible:outline-2"
          : "mx-auto block w-fit max-w-full cursor-zoom-in rounded-lg focus-visible:outline-2"}>{children}</a>
        : href?.startsWith("/")
        ? <Link href={href} className="font-medium text-foreground underline decoration-muted-foreground/55 underline-offset-[3px] hover:decoration-foreground">{children}</Link>
        : <a href={href} className="font-medium text-foreground underline decoration-muted-foreground/55 underline-offset-[3px] hover:decoration-foreground">{children}</a>,
      table: ({ children }) => (
        <div className="not-prose overflow-hidden rounded-lg border bg-card">
          <Table scrollLabel={t("docs.table")} className="min-w-[27rem]">{children}</Table>
        </div>
      ),
      thead: ({ children }) => <TableHeader className="bg-muted/65">{children}</TableHeader>,
      th: ({ children }) => <TableHead scope="col" className="px-3.5">{children}</TableHead>,
      tr: ({ children }) => <TableRow>{children}</TableRow>,
      td: ({ children }) => <TableCell className="whitespace-normal px-3.5 py-2.5 align-top text-muted-foreground">{children}</TableCell>,
      pre: ({ children }) => (
        <pre tabIndex={0} className="overflow-x-auto rounded-lg border bg-muted/55 p-4 font-mono text-xs leading-relaxed text-foreground sm:text-sm">{children}</pre>
      ),
    },
  });
  return { content, headings };
}

export async function getDocument(slug: string, session?: string, run?: string) {
  const guide = findGuide(slug);
  if (!guide) return null;
  const source = await readFile(join(process.cwd(), "content", "docs", locale, guide.slug + ".md"), "utf8");
  return { guide, ...renderMarkdown(source, guide.slug === "overview", session, run) };
}
