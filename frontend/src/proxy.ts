import { randomBytes } from "node:crypto";

import { NextResponse, type NextRequest } from "next/server";

import { authorize, deny, protect } from "./server/security";

function csp(nonce: string, publicHttps: boolean): string {
  const dev = process.env.NODE_ENV === "development";
  return [
    "default-src 'self'",
    "script-src 'nonce-" + nonce + "' 'strict-dynamic'" + (dev ? " 'unsafe-eval'" : ""),
    // Radix and Recharts set inline styles for geometry and chart colors.
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self'",
    "connect-src 'self'" + (dev ? " ws: wss:" : ""),
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
    ...(publicHttps ? ["upgrade-insecure-requests"] : []),
  ].join("; ");
}

export function proxy(request: NextRequest) {
  const access = authorize(request);
  if (!access.allowed) return deny(access);

  const nonce = randomBytes(18).toString("base64");
  const policy = csp(nonce, access.publicHttps);
  const headers = new Headers(request.headers);
  headers.set("x-nonce", nonce);
  headers.set("Content-Security-Policy", policy);

  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", policy);
  protect(response, access.publicHttps);
  return response;
}
