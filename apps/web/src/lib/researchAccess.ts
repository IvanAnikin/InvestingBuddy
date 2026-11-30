// Server-only. What a member may read of the research (V3.22, ADR-124).
//
// The research pages fetch with a SERVER credential, so hiding a link is not access
// control: the filter has to be where the data is read. Admins read everything, exactly
// as before; a member reads reports a human approved and nothing else. No session, or one
// without a role, reads nothing (the Proxy never lets it get this far).

import { fetchReport, fetchReports } from "@/lib/api";
import type { AdminSession } from "@/lib/auth/session";
import type { Report, ReportList } from "@/types/api";

export const APPROVED = "approved_internal";

type Viewer = Pick<AdminSession, "role"> | null;

export async function listReadableReports(
  viewer: Viewer,
  limit: number,
  options?: { companyId?: string | null },
): Promise<ReportList> {
  if (viewer?.role === "admin") return fetchReports(limit, 0, options);
  if (viewer?.role !== "member") return { items: [], total: 0 };
  const data = await fetchReports(limit, 0, { ...options, reviewStatus: APPROVED });
  // Re-checked here: a backend that ignored the parameter must not widen access.
  const items = data.items.filter((r) => r.review_status === APPROVED);
  return { items, total: items.length === data.items.length ? data.total : items.length };
}

/** The report, or null when it does not exist OR this viewer may not read it. */
export async function readableReport(viewer: Viewer, id: string): Promise<Report | null> {
  if (!viewer?.role) return null;
  try {
    const report = await fetchReport(encodeURIComponent(id));
    if (viewer.role === "member" && report.review_status !== APPROVED) return null;
    return report;
  } catch {
    return null;
  }
}
