"use client";

/**
 * V3.23 (ADR-133): rebuilds the investor-brief block of a stored report — company
 * profile, verified competitors, relative valuation and the brief's paragraphs — without
 * rerunning the research. The backend builds it in the background (202).
 */

import { useState } from "react";
import { ApiError, rebuildInvestorBrief } from "@/lib/api";

export default function RebuildBriefButton({ reportId }: { reportId: string }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function run() {
    setBusy(true);
    setMessage(null);
    setError(null);
    try {
      await rebuildInvestorBrief(reportId);
      setMessage("Rebuild started — refresh in a few minutes.");
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        setError("A rebuild is already running for this report.");
      } else {
        setError(e instanceof Error ? e.message : "The rebuild could not be started.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="space-y-3 rounded-2xl border border-white/10 bg-white/[0.045] p-5 shadow-[0_8px_30px_rgba(2,6,23,0.45)] backdrop-blur-xl"
      data-testid="rebuild-brief"
    >
      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Investor brief</p>
      <p className="text-xs text-slate-400">
        Rebuilds the company profile, the verified competitors, the relative valuation and the
        brief&apos;s paragraphs from the stored findings and SEC filings. The research itself is not rerun.
      </p>
      <button
        type="button"
        onClick={run}
        disabled={busy}
        data-testid="rebuild-brief-button"
        className="rounded-lg bg-gradient-to-r from-sky-500 to-blue-600 px-3 py-1.5 text-sm font-medium text-white shadow-lg shadow-sky-500/20 transition-all hover:-translate-y-0.5 disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:translate-y-0"
      >
        {busy ? "Starting…" : "Rebuild brief"}
      </button>
      {message && (
        <p role="status" className="text-sm text-emerald-300" data-testid="rebuild-brief-status">
          {message}
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-rose-300" data-testid="rebuild-brief-error">
          {error}
        </p>
      )}
    </div>
  );
}
