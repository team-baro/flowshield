import { createHash, timingSafeEqual } from "node:crypto";

import type { NextRequest } from "next/server";

const LOOPBACK_HOST = /^(?:localhost|127\.0\.0\.1|\[::1\])(?::\d{1,5})?$/i;
const API_TOKEN = /^[A-Za-z0-9_-]{32,256}$/;
const BASIC_CHALLENGE = 'Basic realm="FlowShield", charset="UTF-8"';

export interface AllowedAccess {
  allowed: true;
  webOrigin: string;
  apiOrigin: string;
  apiToken?: string;
  publicHttps: boolean;
}

interface DeniedAccess {
  allowed: false;
  status: 401 | 403 | 503;
  detail: string;
}

type Access = AllowedAccess | DeniedAccess;

function parseOrigin(raw: string | undefined, allowLocalHttp: boolean): URL | null {
  if (!raw) return null;
  try {
    const url = new URL(raw);
    const localHttp = allowLocalHttp && url.protocol === "http:" && LOOPBACK_HOST.test(url.host);
    if ((!localHttp && url.protocol !== "https:") || url.pathname !== "/"
      || url.search || url.hash || url.username || url.password) return null;
    return url;
  } catch {
    return null;
  }
}

function validCredentials(header: string | null, username: string, password: string): boolean {
  if (!header || header.length > 8192) return false;
  const encoded = /^Basic ([A-Za-z0-9+/]+={0,2})$/i.exec(header)?.[1];
  if (!encoded) return false;
  const supplied = Buffer.from(encoded, "base64");
  if (supplied.toString("base64") !== encoded) return false;

  const digest = (value: Buffer | string) => createHash("sha256").update(value).digest();
  return timingSafeEqual(digest(supplied), digest(username + ":" + password));
}

function invalidConfiguration(): DeniedAccess {
  return { allowed: false, status: 503, detail: "FlowShield access is not configured." };
}

// A reverse proxy can present a loopback Host, so production local mode requires an explicit opt-in.
export function authorize(request: NextRequest): Access {
  const host = request.headers.get("host")?.toLowerCase() ?? "";
  const localHost = LOOPBACK_HOST.test(host) && LOOPBACK_HOST.test(request.nextUrl.host);
  const localMode = process.env.NODE_ENV === "development" || process.env.FLOWSHIELD_LOCAL_MODE === "1";
  const publicConfig = process.env.FLOWSHIELD_WEB_ORIGIN !== undefined
    || process.env.FLOWSHIELD_WEB_PASSWORD !== undefined || process.env.FLOWSHIELD_WEB_USER !== undefined;
  const hosted = process.env.VERCEL === "1" || Boolean(process.env.VERCEL_ENV);
  const publicGateway = hosted || publicConfig || !localHost || !localMode;
  const token = process.env.FLOWSHIELD_API_TOKEN;

  if ((publicGateway || token !== undefined) && !API_TOKEN.test(token ?? "")) {
    return invalidConfiguration();
  }

  const apiOrigin = parseOrigin(process.env.FLOWSHIELD_API_ORIGIN
    ?? (publicGateway ? undefined : "http://127.0.0.1:8000"), true);
  if (!apiOrigin) return invalidConfiguration();

  if (!publicGateway) {
    const url = parseOrigin(request.nextUrl.protocol + "//" + host, true);
    if (!url) return invalidConfiguration();
    return { allowed: true, webOrigin: url.origin, apiOrigin: apiOrigin.origin, apiToken: token, publicHttps: false };
  }

  const webOrigin = parseOrigin(process.env.FLOWSHIELD_WEB_ORIGIN, false);
  const username = process.env.FLOWSHIELD_WEB_USER ?? "flowshield";
  const password = process.env.FLOWSHIELD_WEB_PASSWORD;
  if (!webOrigin || LOOPBACK_HOST.test(webOrigin.host) || !/^[\w.-]{1,64}$/.test(username)
    || !password || password.length < 16 || Buffer.byteLength(password, "utf8") > 1024) {
    return invalidConfiguration();
  }

  if (host !== webOrigin.host || request.nextUrl.protocol !== "https:") {
    return { allowed: false, status: 403, detail: "Open the configured HTTPS origin." };
  }
  if (!validCredentials(request.headers.get("authorization"), username, password)) {
    return { allowed: false, status: 401, detail: "Sign in to FlowShield." };
  }
  return { allowed: true, webOrigin: webOrigin.origin, apiOrigin: apiOrigin.origin, apiToken: token, publicHttps: true };
}

export function protect(response: Response, publicHttps = false): void {
  response.headers.set("Cache-Control", "private, no-store");
  response.headers.set("X-Content-Type-Options", "nosniff");
  response.headers.set("X-Frame-Options", "DENY");
  response.headers.set("Referrer-Policy", "same-origin");
  response.headers.set("Cross-Origin-Resource-Policy", "same-origin");
  response.headers.set("X-Robots-Tag", "noindex, nofollow");
  response.headers.set("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()");
  if (publicHttps) response.headers.set("Strict-Transport-Security", "max-age=31536000");
}

export function deny(access: DeniedAccess): Response {
  const response = Response.json({ detail: access.detail }, { status: access.status });
  protect(response, access.status === 401);
  if (access.status === 401) response.headers.set("WWW-Authenticate", BASIC_CHALLENGE);
  return response;
}
