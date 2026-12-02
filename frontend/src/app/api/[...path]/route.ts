import { t } from "@/i18n";
import { randomBytes } from "node:crypto";
import type { NextRequest } from "next/server";

import { authorize, deny, protect } from "@/server/security";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const MAX_BODY_BYTES = 16 * 1024;
const SESSION = "[A-Za-z0-9][A-Za-z0-9_-]{0,79}";
const ROW = "[1-9][0-9]{0,15}";
const CONVERSATION = "[a-f0-9]{32}";
const scope = "sessions/" + SESSION;
const run = "v3/sessions/" + SESSION;

type Method = "GET" | "POST";
type Query = "events" | "before";

interface Rule {
  path: RegExp;
  query?: Query;
  download?: boolean;
}

const routes: Record<Method, Rule[]> = {
  GET: [
    { path: /^v3\/testnet\/status$/ },
    { path: /^v3\/funded\/results$/ },
    { path: /^v3\/sessions$/ },
    { path: /^v3\/market\/(?:ETH|BTC)$/ },
    { path: new RegExp("^" + run + "/plans/[a-f0-9]{32}$") },
    { path: new RegExp("^" + run + "/results$") },
    { path: new RegExp("^" + run + "(?:/chat)?$") },
    { path: /^sessions$/ },
    { path: new RegExp("^" + scope + "$") },
    { path: new RegExp("^" + scope + "/events$"), query: "events" },
    { path: new RegExp("^" + scope + "/(?:events|observations)/" + ROW + "$") },
    { path: new RegExp("^" + scope + "/export$"), download: true },
    { path: new RegExp("^" + scope + "/conversations$") },
    { path: new RegExp("^" + scope + "/conversations/" + CONVERSATION + "$"), query: "before" },
  ],
  POST: [
    { path: new RegExp("^" + run + "/notifications/(?:claim|ack)$") },
    { path: new RegExp("^" + run + "/(?:chat|confirm|replay)$") },
    { path: new RegExp("^" + scope + "/(?:chat|config/confirm|conversations)$") },
    { path: new RegExp("^" + scope + "/conversations/" + CONVERSATION + "/messages$") },
  ],
};

type RouteContext = { params: Promise<{ path: string[] }> };

function search(query: URLSearchParams, allowed?: Query): string | null {
  const keys = new Set<string>();
  for (const [key, value] of query) {
    const validKey = allowed === "events" ? key === "after" || key === "limit" : allowed === "before" && key === "before";
    if (!validKey || keys.has(key) || !/^\d{1,16}$/.test(value)) return null;
    const numeric = Number(value);
    if (!Number.isSafeInteger(numeric) || (key !== "after" && numeric < 1) || (key === "limit" && numeric > 100)) {
      return null;
    }
    keys.add(key);
  }
  return query.size ? "?" + query.toString() : "";
}

function isJson(content: string | null): boolean {
  return /^application\/json(?:\s*;\s*charset\s*=\s*"?utf-8"?)?$/i.test(content?.trim() ?? "");
}

type BodyResult = { body: string } | { status: 400 | 413 | 415; detail: string };

async function readJson(request: NextRequest): Promise<BodyResult> {
  const encoding = request.headers.get("content-encoding");
  if (!isJson(request.headers.get("content-type")) || (encoding && encoding.toLowerCase() !== "identity")) {
    return { status: 415, detail: t("api.contentType") };
  }

  const tooBig = { status: 413, detail: t("api.bodyTooBig") } as const;
  const invalid = { status: 400, detail: t("api.invalidJson") } as const;
  const length = request.headers.get("content-length");
  if (length !== null && !/^\d+$/.test(length)) return invalid;
  if (length !== null && Number(length) > MAX_BODY_BYTES) return tooBig;

  const reader = request.body?.getReader();
  if (!reader) return invalid;
  const bytes = new Uint8Array(MAX_BODY_BYTES);
  let size = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (size + value.length > MAX_BODY_BYTES) {
        void reader.cancel().catch(() => {});
        return tooBig;
      }
      bytes.set(value, size);
      size += value.length;
    }
    const body = new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(0, size));
    const payload: unknown = JSON.parse(body);
    return payload && typeof payload === "object" && !Array.isArray(payload) ? { body } : invalid;
  } catch {
    return invalid;
  } finally {
    reader.releaseLock();
  }
}

async function relay(method: Method, request: NextRequest, context: RouteContext): Promise<Response> {
  const access = authorize(request);
  if (!access.allowed) return deny(access);
  const { publicHttps } = access;

  function reject(status: number, detail: string): Response {
    const response = Response.json({ detail }, { status });
    protect(response, publicHttps);
    return response;
  }

  const { path } = await context.params;
  if (path.some((segment) => !/^[A-Za-z0-9_-]{1,80}$/.test(segment))) {
    return reject(404, t("api.notAllowed"));
  }
  const endpoint = path.join("/");
  const route = routes[method].find(({ path }) => path.test(endpoint));
  if (!route) return reject(404, t("api.notAllowed"));
  const query = search(request.nextUrl.searchParams, route.query);
  if (query === null) return reject(400, t("api.invalidQuery"));

  const headers = new Headers({ Accept: "application/json" });
  let visitorCookie: string | undefined;
  if (path[0] === "v3" && (path[3] === "chat" || path[3] === "confirm" || path[3] === "notifications")) {
    const secure = request.nextUrl.protocol === "https:";
    const name = secure ? "__Host-flowshield-visitor" : "flowshield-visitor";
    const previous = request.cookies.get(name)?.value;
    let visitor = previous;
    if (!visitor || !/^[a-f0-9]{32}$/.test(visitor)) {
      visitor = randomBytes(16).toString("hex");
      visitorCookie = name + "=" + visitor + "; HttpOnly; SameSite=Lax; Path=/; Max-Age=31536000" + (secure ? "; Secure" : "");
    }
    headers.set("X-FlowShield-Visitor", visitor);
  }
  if (access.apiToken) headers.set("Authorization", "Bearer " + access.apiToken);

  let body: string | undefined;
  if (method === "POST") {
    if (request.headers.get("origin") !== access.webOrigin) {
      return reject(403, t("api.originRequired"));
    }
    const input = await readJson(request);
    if ("status" in input) return reject(input.status, input.detail);
    body = input.body;
    headers.set("Content-Type", "application/json");
  }

  // Only the fixed configured server gets the token. Redirects cannot carry it elsewhere.
  let upstream: Response;
  const timeout = AbortSignal.timeout(15_000);
  try {
    upstream = await fetch(access.apiOrigin + "/api/" + endpoint + query, {
      method,
      body,
      headers,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.any([request.signal, timeout]),
    });
  } catch {
    return reject(timeout.aborted ? 504 : 502, t("api.noResponse"));
  }

  if (!isJson(upstream.headers.get("content-type"))) {
    void upstream.body?.cancel().catch(() => {});
    return reject(502, t("api.unexpectedResponse"));
  }

  const response = new Response(upstream.body, {
    status: upstream.status,
    headers: { "Content-Type": "application/json; charset=utf-8" },
  });
  protect(response, publicHttps);
  if (visitorCookie) response.headers.set("Set-Cookie", visitorCookie);
  if (route.download) {
    const attachment = 'attachment; filename="flowshield-' + path[1] + '.json"';
    if (upstream.headers.get("content-disposition") === attachment) {
      response.headers.set("Content-Disposition", attachment);
    }
  }
  return response;
}

export async function GET(request: NextRequest, context: RouteContext) {
  return relay("GET", request, context);
}

export async function POST(request: NextRequest, context: RouteContext) {
  return relay("POST", request, context);
}
