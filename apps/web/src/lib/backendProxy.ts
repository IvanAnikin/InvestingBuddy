// Server-only. Shared by the two same-origin API proxies (/api/admin/proxy and
// /api/me/proxy): everything after authentication, authorization and the path allow-list.

import { NextRequest, NextResponse } from "next/server";

/** Statuses that must not carry a body; building one with a body throws. */
const NULL_BODY_STATUSES = new Set([204, 205, 304]);

/** Segment-exact: "/api/v1/discovery" never allows "/api/v1/discovery-runs". */
export function isAllowedPath(backendPath: string, prefixes: string[]): boolean {
  return prefixes.some(
    (prefix) =>
      backendPath === prefix ||
      backendPath.startsWith(prefix + "/") ||
      backendPath.startsWith(prefix + "?"),
  );
}

/**
 * The user proxy's paths are ids and plain words. Anything else is refused before it is
 * joined: `fetch` drops tab, CR and LF and then resolves dot segments, so a segment such
 * as ".%09." would walk out of the prefix it was matched on.
 */
export function hasUnsafeSegment(path: string[]): boolean {
  return path.some((segment) => !/^[A-Za-z0-9_-]+$/.test(segment));
}

// Only ASCII printable, non-control header-safe characters are forwarded as
// identity headers to the backend (defends against header injection / CRLF).
export function sanitizeHeaderValue(value: string): string {
  return value.replace(/[^\x20-\x7E]/g, "").slice(0, 320);
}

export async function forwardToBackend(
  request: NextRequest,
  backendPath: string,
  prefixes: string[],
  identityHeaders: Record<string, string>,
): Promise<NextResponse> {
  const base = process.env.BACKEND_API_BASE_URL ?? "http://localhost:8000";
  const basicAuth = process.env.BACKEND_BASIC_AUTH ?? "";
  // The allow-list is applied to the path the request will really have: what was matched
  // and what `fetch` resolves must be the same thing.
  let target: URL;
  try {
    target = new URL(`${base}${backendPath}${request.nextUrl.search}`);
  } catch {
    return NextResponse.json({ error: "Not found" }, { status: 404 });
  }
  if (
    target.origin !== new URL(base).origin ||
    /%2e|%2f|%5c|\\/i.test(target.pathname) ||
    !isAllowedPath(target.pathname, prefixes)
  ) {
    return NextResponse.json({ error: "Not found" }, { status: 404 });
  }

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...identityHeaders,
  };
  if (basicAuth) headers["Authorization"] = `Basic ${btoa(basicAuth)}`;

  let body: string | null = null;
  if (["POST", "PUT", "PATCH"].includes(request.method)) {
    try {
      body = await request.text();
    } catch {
      body = null;
    }
  }

  let backendRes: Response;
  try {
    backendRes = await fetch(target, {
      method: request.method,
      headers,
      body: body ?? undefined,
    });
  } catch {
    return NextResponse.json({ error: "Backend unavailable" }, { status: 502 });
  }

  // `NextResponse.json` throws on these: every successful delete used to reach the
  // browser as an error although the backend had done it.
  if (NULL_BODY_STATUSES.has(backendRes.status)) {
    return new NextResponse(null, { status: backendRes.status });
  }

  let responseData: unknown;
  try {
    responseData = await backendRes.json();
  } catch {
    responseData = { error: "Backend returned a non-JSON response" };
  }
  // Never forward backend Authorization or auth-challenge headers to the client.
  return NextResponse.json(responseData, { status: backendRes.status });
}
