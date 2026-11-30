import { NextRequest, NextResponse } from "next/server";
import { SESSION_COOKIE, sessionFromToken } from "@/lib/auth/session";
import {
  forwardToBackend,
  hasUnsafeSegment,
  isAllowedPath,
  sanitizeHeaderValue,
} from "@/lib/backendProxy";

// V3.22 (ADR-124) — the signed-in user's own data, for admins and members alike.
//
// Separate from /api/admin/proxy on purpose. Most backend routes rely on the admin proxy
// ALONE to keep non-admins out, so a member must never travel through it, and this route
// must never send X-IB-Admin-Email: several backend routes take that header as the mark
// of an admin. It forwards to /api/v1/me only.
//
//   no valid session              → 401
//   on neither allowlist          → 403
//   cross-site write              → 403
//   any path outside /api/v1/me   → 404 (backend never contacted)

export const dynamic = "force-dynamic";

const ALLOWED_PREFIXES = ["/api/v1/me"];

async function handle(
  request: NextRequest,
  params: Promise<{ path: string[] }>,
): Promise<NextResponse> {
  const session = await sessionFromToken(
    request.cookies.get(SESSION_COOKIE)?.value,
  );
  if (!session) {
    return NextResponse.json(
      { error: "Authentication required" },
      { status: 401 },
    );
  }
  if (!session.role) {
    return NextResponse.json(
      { error: "This account is not authorized" },
      { status: 403 },
    );
  }
  if (
    !["GET", "HEAD"].includes(request.method) &&
    request.headers.get("sec-fetch-site") === "cross-site"
  ) {
    return NextResponse.json({ error: "Cross-site request" }, { status: 403 });
  }

  const { path } = await params;
  const backendPath = "/" + path.join("/");
  if (hasUnsafeSegment(path) || !isAllowedPath(backendPath, ALLOWED_PREFIXES)) {
    return NextResponse.json({ error: "Not found" }, { status: 404 });
  }

  return forwardToBackend(request, backendPath, ALLOWED_PREFIXES, {
    "X-IB-User-Email": sanitizeHeaderValue(session.email),
    "X-IB-User-Role": session.role,
  });
}

type Ctx = { params: Promise<{ path: string[] }> };

export const GET = (req: NextRequest, ctx: Ctx) => handle(req, ctx.params);
export const POST = (req: NextRequest, ctx: Ctx) => handle(req, ctx.params);
export const DELETE = (req: NextRequest, ctx: Ctx) => handle(req, ctx.params);
