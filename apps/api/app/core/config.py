from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

#: The ``--timeout`` of the DEPLOYED gunicorn startup command, mirrored here so
#: Python-side budgets can be checked against it.
#:
#: This is NOT a setting the app reads at runtime — gunicorn owns it. It is a
#: declared fact about the deployment, and it exists because the two silently
#: drifted apart: ``--timeout 120`` against a 180s document-ingestion budget.
#: For an async ``UvicornWorker`` this is a HEARTBEAT timeout, so any single
#: stretch of work that keeps the event loop from being scheduled for longer
#: than this gets the worker SIGKILLed — killing every in-flight research run
#: and 502-ing every concurrent request (six such outages on ib-stg-api between
#: 2026-08-24 and 2026-09-02).
#:
#: Change this ONLY together with:
#:   * the ``appCommandLine`` in ``infra/azure/modules/appservice.bicep``
#:   * the live App Service startup command (``az webapp config set``)
#:   * ``docs/DEPLOYMENT.md``
#: ``tests/test_worker_timeout_invariant.py`` enforces the budget relationship.
DEPLOYED_GUNICORN_WORKER_TIMEOUT_SECONDS = 300

#: The ``--workers`` of the DEPLOYED gunicorn startup command.
#:
#: Like the timeout above, a declared fact about the deployment rather than a
#: runtime setting. It is 1 on the B1 plan and ``docs/DEPLOYMENT.md`` forbids
#: raising it before scaling to B2/S1+ (the agent stack is import-heavy and B1
#: has ~1.75 GB, already observed at 93-95% with one worker).
#:
#: ``research_job`` reads this to decide whether a job that started BEFORE this
#: process booted can safely be called abandoned: with exactly one worker a
#: restart kills every in-flight job, so the answer is knowable immediately
#: instead of after a 45-minute worst-case timer. With 2+ workers it is NOT
#: knowable that way — a peer worker may still be running that job — so the
#: shortcut disables itself automatically when this is raised.
DEPLOYED_GUNICORN_WORKERS = 1


#: Every setting that carries a credential, named explicitly rather than matched by a
#: suffix. A `repr()` of a settings object renders each of these unless it is marked
#: `repr=False`, and pytest renders that object into any failing assertion that mentions
#: it — which is how a live key reached terminal output twice in this campaign. The
#: guard test in `tests/test_v3_deepseek_not_release_critical.py` asserts this list and
#: the actual field metadata agree, so adding a credential without `repr=False` fails
#: the suite rather than a production log.
CREDENTIAL_SETTING_FIELDS: frozenset[str] = frozenset(
    {
        "database_url",
        "staging_basic_auth",
        "eodhd_api_key",
        "azure_openai_api_key",
        "openai_api_key",
        "deepseek_api_key",
        "azure_document_intelligence_api_key",
        "tavily_api_key",
        "alpha_vantage_api_key",
        "edinet_api_key",
        "opendart_api_key",
        "eia_api_key",
    }
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "InvestingBuddy API"
    app_env: str = "development"
    debug: bool = False

    # ── Observability / Logging (Phase 27.1D) ──────────────────────────────
    # Root log level for the app's stdout handler. INFO surfaces the structured
    # telemetry events (http_request, discovery_run_*, report_validation) in the
    # staging container log stream. Set to "WARNING" to reduce verbosity later.
    log_level: str = "INFO"
    # Emit one structured line per HTTP request (method/path/status/duration).
    # Never logs headers, bodies, query strings, or secrets. Toggle off to
    # silence per-request logging without touching code.
    request_logging_enabled: bool = True

    # `repr=False`: this carries the database PASSWORD in every deployed environment.
    # V3.11.1.2 marked the five `*_api_key` fields non-printing and asserted "every
    # credential"; review caught that this one and `staging_basic_auth` were still
    # printed by any `repr(Settings())`. A credential is a credential whatever the
    # field is called — which is why the guard test matches on the FIELD LIST below,
    # not on a name suffix.
    database_url: str = Field(
        default=(
            "postgresql+psycopg://investingbuddy:investingbuddy@localhost:5432/investingbuddy"
        ),
        repr=False,
    )

    # ── Financial Data Provider (Phase 4) ──────────────────────────────────
    # Which provider to use: "mock" | "eodhd" | "sec_edgar" | "stooq" | "openbb" | "gleif"
    # Default is "mock" so CI tests run with no external calls or credentials.
    financial_data_provider: str = "mock"

    # EODHD credentials — required only when financial_data_provider="eodhd".
    # Never hardcode. Load from Azure Key Vault in production.
    eodhd_api_key: str = Field(default="", repr=False)
    eodhd_base_url: str = "https://eodhd.com/api"

    # ── Integration Tests (Phase 5) ─────────────────────────────────────────
    # Set to True to enable live network calls in tests (local only).
    # NEVER set to True in CI — CI must always run offline with mock provider.
    enable_integration_tests: bool = False

    # ── Staging Access Control (Phase 12) ─────────────────────────────────
    # When APP_ENV=staging, set this to "username:password" to enable HTTP
    # Basic Auth on all routes (except /health). Leave empty to disable.
    # Store value in Key Vault as 'staging-basic-auth' — never hardcode.
    # `repr=False`: literally "username:password", and load-bearing for API access
    # control on `ib-stg-api`.
    staging_basic_auth: str = Field(default="", repr=False)

    # ── LLM Provider (Phase 7) ──────────────────────────────────────────────
    # Which LLM client to use: "mock" | "azure_openai"
    # Default is "mock" so CI tests require no Azure credentials or network.
    llm_provider: str = "mock"

    # Azure OpenAI credentials — required only when llm_provider="azure_openai".
    # Never hardcode. Load from Azure Key Vault in staging/production.
    azure_openai_endpoint: str = ""
    azure_openai_api_key: str = Field(default="", repr=False)
    azure_openai_api_version: str = "2024-08-01-preview"
    azure_openai_deployment_name: str = ""

    # ── LLM Analysis Council (Phase 28A) ────────────────────────────────────
    # A real, controlled LLM council for SINGLE-company report synthesis. It is
    # internal-only, citation-bound and safety-gated. OFF by default so CI and a
    # plain deploy stay fully deterministic (report says "LLM: not used").
    #
    # When enabled AND a usable provider is configured, the Final Report
    # Generator builds a bounded evidence pack and runs the council; council
    # output is safety-validated before it is saved or displayed. If the flag is
    # off, or no provider resolves, the deterministic path is preserved unchanged
    # and no fake council output is ever produced.
    llm_council_enabled: bool = False
    # Which client backend to use for the council: "fake" | "azure_openai" | "openai".
    # "fake" is deterministic + offline and is the ONLY provider used in tests.
    llm_provider_council: str = "fake"
    # Model / deployment identifier. For azure_openai this is informational (the
    # deployment name below is what routes the call); for openai it is the model.
    llm_model: str = ""
    # Sampling + output controls. Low temperature keeps council output stable.
    llm_temperature: float = 0.1
    # Output-token budget for ONE company-council agent call.
    #
    # Raised from 1200 with the investment-analysis contract. Each agent now
    # returns an `implications` array — statement + mechanism + direction +
    # citations per entry — on top of key_points and risks_or_gaps, and a reply
    # that does not fit is CUT OFF mid-object and surfaces as a PERMANENT
    # LLMJsonError (unparseable JSON is never retried, and the one-shot repair
    # reuses the same budget). Verified against a real 18-item Pandora pack on
    # the live deployment: at 1200 the financial analyst and the source critic
    # both failed that way; the six that fitted returned 3-5 implications each.
    #
    # This is also the token pacer's admission estimate, so it is sized to the
    # contract rather than padded.
    llm_max_output_tokens: int = 2200
    llm_request_timeout_seconds: int = 40
    # Hard cap on evidence items passed to the council (bounds prompt size + cost).
    llm_council_max_evidence_items: int = 40
    # Council contract version. Bump when the agent set or output schema changes.
    llm_council_version: str = "v1"
    # OpenAI-compatible fallback key — required only when llm_provider_council="openai".
    # Never hardcode. Never logged. Never exposed in /health.
    openai_api_key: str = Field(default="", repr=False)

    # ── LLM Discovery Council (Phase 28B) ───────────────────────────────────
    # A real, controlled, run-LEVEL LLM council that reviews the whole candidate
    # set produced by ONE discovery run and decides which candidates deserve
    # deeper internal research, which need more evidence, and which to reject or
    # monitor. Internal-only, citation-bound, safety-gated. Manual admin-triggered
    # only — it never runs automatically after a discovery run.
    #
    # Gated by BOTH flags: the discovery council runs only when
    # ``llm_council_enabled`` (the shared client gate) AND
    # ``llm_discovery_council_enabled`` are true and a usable provider resolves.
    # If either is off, the council is disabled and no fake output is produced in
    # production; the deterministic discovery result is unchanged.
    llm_discovery_council_enabled: bool = False
    # Hard cap on the number of candidates included in the council evidence pack
    # (bounds prompt size + cost). Candidates beyond the cap are summarized-out.
    llm_discovery_council_max_candidates: int = 25
    # Discovery-council contract version. Bump when the agent set or output schema
    # changes. Independent of the single-company council version.
    llm_discovery_council_version: str = "v1"
    # Output-token budget for ONE discovery-council agent call. Unlike the single
    # company council — whose per-agent JSON is a fixed-size qualitative shape —
    # the discovery council's JSON contract carries a ``candidate_notes`` array
    # with ONE entry per candidate, so its output size grows with the candidate
    # count. Sharing the company council's flat ``llm_max_output_tokens`` (1200)
    # truncated the reply mid-object on realistic multi-candidate runs, which
    # surfaced as a PERMANENT ``LLMJsonError`` (unparseable JSON is never
    # retried, and the one-shot repair reuses the same budget, so it failed
    # identically). The effective budget is therefore SCALED:
    #     min(cap, base + per_candidate * candidate_count)
    # ``base`` covers the fixed shell (summary <=600 chars, run_notes, gaps,
    # safety notes); ``per_candidate`` covers one candidate_note (whose
    # ``rationale`` is capped at <=150 chars in the prompt contract, i.e. roughly
    # 75 output tokens) with ~2x headroom; ``cap`` bounds worst-case cost and
    # latency. The default cap comfortably covers the default
    # ``llm_discovery_council_max_candidates`` (25) and exists to stop a raised
    # candidate cap from making a single call unbounded. Does NOT affect the
    # company council (``llm_max_output_tokens`` is unchanged).
    # Raised with the business-facing candidate_notes contract (upside/downside
    # drivers, resilience, key financial signal). Each note carries roughly 100
    # more tokens than the rationale-only shape these numbers were set for, and
    # a budget that cannot hold the reply truncates it mid-object into a
    # PERMANENT LLMJsonError. The per-candidate rate absorbs that; the cap moves
    # with it so a 25-candidate run is not silently clipped back to the old
    # ceiling. The budget is also the pacer's admission estimate, so it is sized
    # to the contract rather than padded.
    llm_discovery_max_output_tokens_base: int = 1200
    llm_discovery_max_output_tokens_per_candidate: int = 300
    llm_discovery_max_output_tokens_cap: int = 7000

    # ── LLM discovery council reliability / retry (Phase 32A Slice 6A) ─────
    # Master gate for the discovery-council reliability bundle: transient-error
    # retries, critical-agent reserved budget, and the deterministic
    # discovery-chair fallback. OFF by default so the discovery-council path is
    # byte-for-byte identical to today — a single attempt per agent, no
    # fallback. When ON, ``run_discovery_council`` runs an initial pass plus a
    # bounded, priority-ordered retry pass for TRANSIENTLY-failed agents (429 /
    # 5xx / timeout only — never a schema/safety failure, and never
    # ``LLMJsonError``, which is permanent by design), honoring a provider
    # ``retry-after`` (capped) with exponential backoff + jitter, under a total
    # wall-time budget that reserves capacity for run_red_team +
    # discovery_chair; when the LLM chair still does not complete it attaches a
    # deterministic, non-consensus discovery-chair summary. Mirrors the company
    # council's Slice-4 bundle (``llm_council_retry_*`` above) but with its OWN,
    # more generous budget: unlike the company council (which runs INLINE in
    # the HTTP request, bound by the ~230s Azure gateway timeout), the discovery
    # council runs as an ASYNC background job with no request-timeout
    # constraint, so it can afford a materially larger total budget + critical
    # reserve. This changes ONLY execution reliability: it never fabricates
    # evidence, never produces a recommendation/rating/price-target, and
    # candidates_* / run_quality stay honest.
    llm_discovery_council_retry_enabled: bool = False
    # Extra attempts (beyond the initial pass) for an OPTIONAL agent that failed
    # transiently. Total attempts for an optional agent = 1 + this.
    llm_discovery_council_retry_max_retries: int = 2
    # Extra attempts (beyond the initial pass) for a CRITICAL agent
    # (run_coordinator, risk_gatekeeper, run_red_team, discovery_chair).
    llm_discovery_council_retry_critical_max_retries: int = 3
    # Exponential-backoff base (seconds) before a retry: base * 2**(attempt-1),
    # capped by the max below, plus jitter in [0, base).
    llm_discovery_council_retry_base_backoff_seconds: float = 1.0
    # Hard ceiling (seconds) on a single computed backoff wait. Raised 20->60
    # with the company council (Phase 32A TPM slice).
    llm_discovery_council_retry_max_backoff_seconds: float = 60.0
    # Hard ceiling (seconds) on an honored provider ``retry-after`` value, so a
    # hostile / large header can never blow the wall-time budget. Raised 30->90
    # (Phase 32A TPM slice) so an honored Azure retry-after can span a real TPM
    # refill window instead of firing back into the exhausted one.
    llm_discovery_council_retry_max_retry_after_seconds: float = 90.0
    # HARD total discovery-council wall-time cap (seconds). All retries live
    # under this deadline. CORRECTIVE (live staging, 2026-08-23): raised
    # 300 -> 900. Token pacing makes every agent wait for TPM headroom, so a
    # budget sized for UNPACED execution starves the tail of the agent order:
    # a real 7-candidate run exhausted 300s during the initial pass and both
    # ``run_red_team`` and ``discovery_chair`` failed with ``budget_exhausted``
    # (8 agents x ~3k tokens = ~2.4 windows = ~144s of pure pacing, before any
    # call latency or retries). The discovery council is an async background
    # job with no gateway ceiling, so the larger budget is safe and bounded.
    llm_discovery_council_retry_total_budget_seconds: float = 900.0
    # Wall-time (seconds) reserved out of the total budget for the two protected
    # agents (run_red_team + discovery_chair) so earlier agents draining the
    # budget cannot starve the adversarial check and the synthesis. CORRECTIVE
    # (live staging, 2026-08-23): raised 60 -> 300. The reserve must cover the
    # two protected agents' own PACING waits plus their calls and retries, not
    # just their calls — 60s could not, which is why both starved.
    llm_discovery_council_retry_critical_reserve_seconds: float = 300.0
    # Inter-agent pacing (seconds) inside the discovery council's INITIAL pass
    # when the retry bundle is ON. The initial pass is already strictly
    # sequential (no asyncio.gather), but with no pacing all eight agents fire
    # back-to-back at the same Azure deployment within a few seconds, which — on
    # a large evidence pack, alongside real concurrent staging traffic — trips
    # the provider's short-window token/request-rate limits. A small fixed wait
    # between consecutive agents spreads the load; it costs at most
    # (agents - 1) * delay seconds, negligible against the 300s total budget.
    # Applies to the discovery council ONLY (the shared
    # ``retry_engine.run_with_retries`` defaults to 0.0 = no pacing, so the
    # company and field-review councils are unchanged), never after the last
    # agent, never when the wait would cross the deadline, and never in the
    # retry pass (which has its own jittered backoff). 0.0 disables pacing.
    llm_discovery_council_initial_pass_delay_seconds: float = 1.5

    # ── Deep Field Review (Phase 32A Slice 6D) ─────────────────────────────
    # A THIRD, separate council. It is NOT the discovery council (which triages a
    # candidate LIST before any analysis exists) and NOT the single-company
    # council (which analyses ONE company). The Deep Field Review runs AFTER two
    # or more candidates from the SAME discovery run already have a completed
    # full analysis, and compares those ALREADY-PERSISTED reports to produce an
    # internal RESEARCH-PRIORITY shortlist. It reads persisted data only — it
    # never re-runs an analysis, never fetches new data, and never produces a
    # rating, price target, fair value, or return projection.
    #
    # Gated by BOTH ``llm_council_enabled`` (the shared client gate) AND
    # ``llm_field_review_council_enabled``. OFF by default: with either flag off
    # no LLM call is made and no fake output is ever produced in production.
    llm_field_review_council_enabled: bool = False
    # Hard cap on companies included in ONE field-review pack (bounds prompt size
    # + cost). Companies beyond the cap are excluded with an honest reason.
    llm_field_review_council_max_companies: int = 12
    # Output-token budget for ONE field-review agent call. Mirrors the discovery
    # council's scaling (``llm_discovery_max_output_tokens_*`` above) for the
    # SAME reason, observed live on staging 2026-08-23: EVERY field-review agent
    # emits a ``company_notes`` array with one entry per compared company, so a
    # flat budget truncates the reply mid-object as the field grows. A real
    # 7-company review truncated the CHAIR and surfaced as a PERMANENT
    # ``LLMJsonError`` (unparseable JSON is never retried, and the one-shot
    # repair reuses the same budget, so it failed identically).
    #
    #     non-chair: min(cap, base + per_company * company_count)
    #     chair:     min(cap, base + per_company * company_count
    #                          + chair_base_extra
    #                          + chair_per_company_extra * company_count)
    #
    # The chair needs strictly more than its peers because it emits the
    # per-company ``company_notes`` AND a full ``chair_verdict`` — three
    # priority buckets (strongest / second tier / blocked) in which EVERY
    # company appears exactly once, each entry carrying company_ref, ticker,
    # exchange, rationale, citation_ids, confidence and caveats — plus
    # ``field_uncertainties``. ``chair_base_extra`` covers the three-bucket
    # scaffolding; ``chair_per_company_extra`` covers one verdict entry.
    #
    # ``cap`` is a HARD ceiling that bounds worst-case cost and latency. The
    # default covers the default ``llm_field_review_council_max_companies``
    # (12 -> 6,600 chair tokens) WITHOUT clipping, so the cap exists to stop a
    # raised company cap from making a single call unbounded, not to bite at the
    # supported maximum. Does NOT affect the company or discovery councils.
    #
    # RECALIBRATED after the first live run of the scaled budget (2026-08-23):
    # with all seven companies carrying FULL analyses (rather than thin
    # discovery drafts) the pack grew to ~21.8k prompt tokens per agent and
    # SEVEN of eight agents truncated. The budget was not the whole story — the
    # prompt contract bounded only ``summary``, leaving the per-company
    # ``rationale`` (and ``field_notes`` claims) UNBOUNDED, so richer packs made
    # agents write proportionally more and no fixed cap could ever be "enough".
    # The contract now bounds rationale/claim at <=200 chars (the discovery
    # council bounds its own at <=150, which is why its 200/candidate works),
    # and these constants are sized to that contract with ~5x headroom.
    # SECOND recalibration, from the live run of the bounded contract: 6 of 8
    # agents then completed (up from 1), but ``comparative_financial_quality``
    # still exceeded 3,420 and the chair still exceeded 6,040. Sized from that
    # observed shortfall, with the chair additionally told to leave
    # ``company_notes`` empty (its per-company reasoning belongs in
    # ``chair_verdict``; emitting both made it describe every company twice).
    llm_field_review_max_output_tokens_base: int = 1600
    llm_field_review_max_output_tokens_per_company: int = 400
    llm_field_review_max_output_tokens_chair_base_extra: int = 1200
    llm_field_review_max_output_tokens_chair_per_company_extra: int = 400
    llm_field_review_max_output_tokens_cap: int = 14000
    # Field-review contract version. Bump when the agent set or output schema
    # changes. Independent of the other two councils' versions.
    llm_field_review_council_version: str = "v1"
    # Minimum number of candidates with a usable completed full analysis before a
    # COMPARATIVE review is meaningful. Below this the service returns an explicit
    # ``insufficient_analyzed_candidates`` state — it never silently proceeds.
    field_review_min_candidates: int = 2

    # Bounded retry policy for the field-review council. Mirrors the Slice 4
    # single-company knobs but with a larger wall-budget: the field review runs as
    # an ASYNC background job (not inline in a request), so it is not bound by the
    # ~230s Azure gateway timeout. It is still STRICTLY bounded — attempt caps, a
    # total deadline, and capped jittered backoff. Never an unbounded loop.
    llm_field_review_council_retry_enabled: bool = True
    # Extra attempts (beyond the initial pass) for a transiently-failed agent.
    llm_field_review_council_max_retries: int = 2
    # Extra attempts for a CRITICAL agent (field_red_team + field_chair).
    llm_field_review_council_critical_max_retries: int = 3
    # Exponential-backoff base (seconds): base * 2**(attempt-1), capped below,
    # plus jitter in [0, base).
    llm_field_review_council_retry_base_backoff_seconds: float = 1.0
    # Hard ceiling (seconds) on a single computed backoff wait. Raised 20->60
    # with the company council (Phase 32A TPM slice).
    llm_field_review_council_retry_max_backoff_seconds: float = 60.0
    # Hard ceiling (seconds) on an honored provider ``retry-after`` value, so a
    # hostile / large header can never blow the wall-time budget. Raised 30->90
    # (Phase 32A TPM slice), matching the other two councils.
    llm_field_review_council_retry_max_retry_after_seconds: float = 90.0
    # HARD total wall-time cap (seconds) for the whole field-review council.
    # CORRECTIVE (live staging, 2026-08-23): raised 600 -> 900 for the same
    # reason as the discovery council — token pacing adds real wall time to
    # every agent, and the tail of the agent order must not starve.
    llm_field_review_council_total_budget_seconds: float = 900.0
    # Wall-time (seconds) reserved out of the total budget for the two protected
    # agents (field_red_team + field_chair) so earlier agents draining the budget
    # cannot starve the adversarial check and the synthesis. CORRECTIVE (live
    # staging, 2026-08-23): raised 120 -> 300 to cover their pacing waits too.
    llm_field_review_council_critical_reserve_seconds: float = 300.0

    # ── Async full-analysis job (Phase 32A TPM slice) ──────────────────────
    # Base minutes after which a ``running`` analysis-job envelope written by a
    # dead worker (FastAPI BackgroundTasks are process-local, not durable) is
    # treated as abandoned and becomes restartable. The EFFECTIVE threshold is
    # ``max(this, derived job ceiling + margin)`` — see
    # ``market_discovery_service.analysis_job_stale_after_minutes()`` — so
    # raising the council wall budget can never silently make a legitimately
    # long-running job look stale. Never a magic literal in code.
    analysis_job_stale_after_minutes: int = 45

    # ── Market Candidate Discovery (Phase 25) ──────────────────────────────
    # Internal-only, bounded market scan configuration. Discovery produces
    # internal research candidates ranked by an internal prioritization score.
    # It is NOT a recommendation engine and never runs an uncontrolled scan.
    # Defaults are conservative so a scan stays small and cheap.
    discovery_default_provider: str = "free_real"
    # V3.20 D1 — the default size mandate: a thesis run that does not ask for a size
    # only shortlists companies with a VERIFIED market cap below this (USD). A run can
    # raise or remove it (``max_market_cap_usd``). Set the env value to empty, "none",
    # "off" or "0" for no default ceiling (see ``_ceiling_or_none``).
    discovery_default_max_market_cap_usd: float | None = 2_000_000_000.0

    @field_validator("discovery_default_max_market_cap_usd", mode="before")
    @classmethod
    def _ceiling_or_none(cls, value: object) -> object:
        """An empty / "none" / "off" / non-positive env value means NO default ceiling —
        never a startup crash and never a ceiling of zero that would exclude everything."""
        if value is None:
            return None
        if isinstance(value, str) and value.strip().lower() in ("", "none", "null", "off"):
            return None
        try:
            return None if float(value) <= 0 else value  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return value  # let pydantic report a malformed value
    # Hard cap on the number of tickers processed in a single run. A run above
    # this size is rejected — protecting against an accidental full-market scan.
    discovery_max_universe_size: int = 15
    # Bounded concurrency for per-ticker processing. Kept small (1–2) to be a
    # polite consumer of free upstream sources (SEC EDGAR, GDELT, RSS feeds).
    discovery_max_concurrent_requests: int = 1
    # Default price/catalyst lookback window (days) used for signal extraction.
    discovery_lookback_days: int = 90
    # Per-ticker request timeout budget (seconds).
    discovery_request_timeout_seconds: int = 30
    # Optional cache TTL (hours) for repeated discovery scans. 0 disables caching.
    discovery_cache_ttl_hours: int = 0
    # Comma-separated curated seed universe (US mega-caps by default). Kept small
    # so the default run stays well within discovery_max_universe_size.
    discovery_seed_universe: str = "AAPL,MSFT,NVDA,AMZN,GOOGL,META,TSLA"

    # ── Source Connector Framework (Phase 29B) ─────────────────────────────
    # Gate for wiring the source-registry connectors (SEC EDGAR, company IR,
    # regulator scaffolds) into the single-company evidence pack. OFF by default
    # so CI and a plain deploy keep the exact Phase 29A behaviour (the evidence
    # pack still records planned-source gaps, but adds no connector evidence).
    # When ON, the evidence pack additionally includes bounded, tiered connector
    # EvidenceItems built from already-fetched deterministic data plus honest
    # SourceGap objects for unavailable / non-US sources. No new report-time
    # network calls are made — connectors re-express data the workflow already
    # retrieved. The read-only evidence-preview endpoint may do bounded live
    # fetches only when this flag is on.
    source_connector_enabled: bool = False
    # Hard cap on evidence items taken from ANY single connector (bounds prompt
    # size + cost, and keeps one source from dominating the pack). Applies to
    # EXCERPT / link / metadata items; structured financial facts from the
    # company-IR connector are budgeted separately — see
    # ``company_ir_financial_fact_cap`` — so a small excerpt cap can never make
    # the fact floor mathematically impossible to reach (Phase 32A corrective,
    # Problem A / section 5).
    source_connector_max_items_per_source: int = 5
    # Bounded, SEPARATE cap on the number of structured (validated)
    # financial facts the company-IR connector may contribute, reserved AHEAD
    # of — and independent of — ``source_connector_max_items_per_source``
    # (Phase 32A corrective, Problem A). Sized to comfortably fit one
    # category-diverse pass across the five financial categories (topline has
    # up to 3 distinct metrics, cash 2, position up to 3, earnings 1) PLUS a
    # few segment/business-group representatives, without being unbounded.
    company_ir_financial_fact_cap: int = 12
    # Per-connector live-fetch timeout budget (seconds). Only relevant to the
    # evidence-preview live path; deterministic report-time use makes no calls.
    source_connector_timeout_seconds: int = 10
    # ── Bounded live web fetcher (Phase 29B.1) ─────────────────────────────
    # These only ever apply to the read-only evidence-preview live path (the
    # deterministic report/council path makes no network calls — it re-expresses
    # already-fetched data plus code-defined verified-issuer registry metadata).
    # Hard byte ceiling for a single fetched page — a page larger than this is
    # truncated, never fully buffered (bounds memory + protects against a huge
    # response). ~1 MB is ample for an IR / annual-reports landing page.
    source_connector_max_bytes: int = 1_000_000
    # When True (default), the safe fetcher will only ever fetch HTTPS URLs whose
    # host is inside a verified issuer's ``allowed_domains`` allowlist. There is
    # no arbitrary-URL fetch surface; this flag exists so the guard can never be
    # silently loosened by config drift.
    source_connector_allowlist_only: bool = True
    # Hard cap on links extracted from a single fetched page (bounds annual-report
    # / press-release link discovery). Excess links are dropped, not followed.
    source_connector_max_links_per_page: int = 25
    # W0 (open-web threat model D8): TOTAL wall-clock budget for one guarded fetch —
    # connect, every redirect hop and the whole body — in seconds. The httpx timeouts
    # above are per-operation, so without this a server dripping one byte just inside
    # the read timeout could hold a worker indefinitely. Read by
    # ``safe_web_fetcher.fetch_total_deadline_seconds`` for pages, JSON listings and
    # feeds; documents have their own, longer budget below.
    source_fetch_total_deadline_seconds: float = 90.0
    # The same TOTAL budget for one guarded DOCUMENT fetch (annual reports up to
    # ``source_document_extraction_max_bytes``), which legitimately takes longer than
    # a landing page on a slow issuer host. Read by
    # ``safe_web_fetcher.fetch_total_deadline_seconds(kind="document")``.
    source_document_total_deadline_seconds: float = 180.0

    # ── Macro reference layer (Phase 29C.1) ────────────────────────────────
    # Gate for the reference-only macro source layer (FRED, IMF, Eurostat, World
    # Bank commodity pink sheet, national statistics offices / central banks).
    # OFF by default so CI and the Phase 29A/29B behaviour are unchanged — with
    # the flag off, ``collect_theme_macro_evidence`` is completely dark (no macro
    # evidence, no macro gaps). When ON, that collector emits bounded T2 macro
    # SOURCE REFERENCES (which official dataset covers which indicators) plus an
    # honest ``data_not_sourced`` gap for each — never a fabricated figure, date,
    # or release. NO network is used at report time and NO API key is introduced
    # (FRED-style keys are deliberately not supported); the connectors point only
    # at fixed, public, token-free official dataset landing pages.
    source_macro_enabled: bool = False
    # Hard cap on macro source references collected for one theme/region (bounds
    # prompt size + keeps one macro source from dominating the pack).
    source_macro_max_items: int = 3

    # ── Procurement / tender event-trigger layer (Phase 29D.1) ─────────────
    # Gate for the reference-only procurement / tender EVENT layer (EU TED,
    # USAspending.gov). Independent of ``source_macro_enabled`` and OFF by default
    # so CI and the existing behaviour are unchanged — with the flag off,
    # ``collect_theme_event_evidence`` is completely dark (no event evidence, no
    # event gaps). When ON, that collector emits bounded T2 procurement / tender
    # SOURCE REFERENCES (which tenders / awards a venue publishes for a theme) plus
    # an honest ``data_not_sourced`` gap for each — never a fabricated tender,
    # award, contractor, amount, contract number, or date. Every reference is a
    # WEAK, needs-human-review internal research-priority signal, never a
    # materiality claim or trade signal. NO network is used at report time and NO
    # API key is introduced; the connectors point only at fixed, public,
    # token-free official venue landing pages.
    source_event_enabled: bool = False
    # Hard cap on procurement / tender event references collected for one
    # theme/region (bounds prompt size + keeps one venue from dominating the pack).
    source_event_max_items: int = 3

    # ── Primary-document extraction (Phase 29B.2) ──────────────────────────
    # Bounded extraction of an issuer's OWN annual-report / registration-document
    # text so LLM councils can reason from real T1 primary evidence — not only
    # metadata + price/model data. OFF by default: with the flag off, the exact
    # Phase 29B.1 behaviour is preserved (company-IR metadata evidence + honest
    # gaps only, no document fetch). When ON *and* ``source_connector_enabled``
    # is also on, the company-IR connector may fetch one already-discovered,
    # allowlisted annual-report document, extract a bounded set of excerpts, and
    # parse only high-confidence primary facts. Never fabricates a filing: a
    # blocked / JS-gated / scanned document degrades to an honest SourceGap.
    # Only ever fetches a URL that came from the code-defined verified-issuer
    # registry (or a link already extracted from an allowlisted page) — there is
    # no arbitrary-URL fetch surface.
    source_document_extraction_enabled: bool = False
    # Hard byte ceiling for a single fetched document. A larger document is
    # truncated, never fully buffered. Phase 32A Slice 5B.2 staging validation
    # found the prior 5 MB default silently truncated real large annual-report
    # PDFs (e.g. a genuine 25 MB IFRS annual report) mid-download — a truncated
    # PDF's trailer/xref table (at the END of the file) is corrupted, so it
    # fails to parse and gets misclassified as "scanned, no text layer" rather
    # than "download was cut off". 35 MB comfortably covers real annual-report
    # PDF sizes while staying explicitly bounded (not unbounded).
    # ── V3.11.1.1: routing DeepSeek needs consent, not just a credential ───── #
    # A key in `.env` must NOT silently move the research path to another vendor.
    # Before this flag existed, adding one re-routed Investigator and follow-up work to
    # DeepSeek with no other change — while every acceptance measurement in the release
    # candidate report was taken on Azure OpenAI. `V3_DEEPSEEK_SEARCH_ENABLED` is about
    # the search leg — which DOES exist, on `POST /responses` (V3.11.1.2 corrected
    # V3.11.1.1's finding that it did not) — and this is about the model leg. Both
    # default off, and both are enforced in code: routing for the model leg,
    # `DeepSeekSearchProvider.search` for the search leg.
    v3_deepseek_model_enabled: bool = False

    # ── V3.11: model prices, as CONFIGURATION ─────────────────────────────── #
    # Unset by default. An unpriced run reports a cost of None, never 0.0: "we do not
    # know what this cost" and "this cost nothing" are different statements and only
    # one of them is true. A price change must never be a code change, so nothing here
    # ships with a number baked in — the operator supplies the price they are actually
    # billed, and `v3_price_source` records where it came from so the estimate is
    # auditable rather than merely plausible.
    v3_price_usd_per_million_input_tokens: float | None = None
    v3_price_usd_per_million_output_tokens: float | None = None
    #: Free-text provenance, e.g. "Azure OpenAI gpt-4.1-mini list price, retrieved
    #: 2026-09-06". Carried into the run's consumption record beside the estimate.
    v3_price_source: str = ""

    source_document_extraction_max_bytes: int = 35_000_000
    # Per-document fetch timeout budget (seconds).
    source_document_extraction_timeout_seconds: int = 15
    # Maximum number of leading pages read from a PDF (bounds extraction cost;
    # no OCR in this phase — a scanned PDF returns an honest empty-text gap).
    source_document_extraction_max_pages: int = 20
    # Maximum number of bounded excerpts produced from one document.
    source_document_extraction_max_excerpts: int = 8
    # Hard cap on characters per excerpt (a whole filing is never carried around).
    source_document_extraction_max_chars_per_excerpt: int = 1200
    # Content types the document fetcher will accept. Anything else is rejected
    # with an honest gap (no partial download).
    source_document_extraction_allowed_content_types: str = "application/pdf,text/html,text/plain"

    # ── LLM council evidence budget (Phase 29B.2) ──────────────────────────
    # A deterministic budgeter compresses the evidence pack before it reaches the
    # council so larger primary-source packs cannot balloon the prompt and trip
    # the Azure OpenAI TPM quota (which was partially failing large AAPL packs).
    # It de-duplicates, prefers higher tiers + factual excerpts over metadata, and
    # bounds item count / total characters / per-item characters — while never
    # dropping all source gaps and always preserving stable citation ids.
    llm_council_evidence_max_items: int = 20
    llm_council_evidence_max_chars: int = 24000
    llm_council_evidence_max_chars_per_item: int = 1200

    # ── Category-aware evidence budgets (Phase 32A Slice 2) ────────────────
    # The Phase 29B.2 budgeter above is category-BLIND: it de-dups then re-ranks
    # ALL items by tier and truncates, so a flood of catalyst/news events can
    # crowd structured SEC/XBRL financial facts out of the pack (the AAPL
    # "financial data unavailable" defect). This flag turns on a category-aware
    # selection path that (a) tier-splits the SEC fundamentals blob into
    # correctly-tiered items at build time, (b) carries news materiality onto the
    # pack, and (c) reserves a floor of financial-fact slots + caps price/trend
    # and news categories so news volume can never consume the whole pack. OFF by
    # default → the evidence pack + budgeter behave byte-for-byte as before (dark
    # -safe). This flag ONLY changes behaviour where the Phase 29B.2 budgeter
    # already runs (``source_connector_enabled`` — i.e. staging). No new network,
    # no fabrication, no schema/migration change.
    llm_council_evidence_budgets_enabled: bool = False
    # Guaranteed number of SEC/XBRL financial-fact slots reserved before the
    # global fill, so higher-tier catalysts cannot evict every financial
    # datapoint. Phase 32A corrective (Problem A): the reservation itself is
    # now CATEGORY-DIVERSE (see ``financial_fact_categories``), not a raw
    # rank-order-first cut — this floor is the CEILING on how many of those
    # diverse facts survive, so it is sized (matching
    # ``company_ir_financial_fact_cap``) to comfortably hold a company's
    # Group-level topline/earnings/cash/position facts PLUS a few
    # segment/business-group facts, without enlarging the overall
    # ``llm_council_evidence_max_items`` pack size.
    llm_council_evidence_financial_floor: int = 12
    # Guaranteed number of statement/table-derived (balance sheet, cash flow,
    # segment reporting) evidence slots reserved so this content cannot lose an
    # append-order tie-break against generic narrative prose (Problem C).
    llm_council_evidence_statement_floor: int = 3
    # Ceiling on price / market / trend (T5/T6) metric items.
    llm_council_evidence_price_trend_cap: int = 3
    # Floor of price/market-metric slots RESERVED in the council pack. The
    # Valuation Guard must never tell a human reader "no current market price is
    # provided" while the report itself renders a latest close — see
    # ``_apply_category_budget``. Bounded by the cap above.
    llm_council_evidence_price_trend_floor: int = 2
    # Combined ceiling across all news-ish categories (quality media + aggregator).
    llm_council_evidence_news_cap: int = 8
    # Stricter ceiling on low-tier (T5/T6) aggregator news specifically.
    llm_council_evidence_low_tier_news_cap: int = 4

    # ── Source translation (Phase 30A — foundation) ────────────────────────
    # Bounded, machine-assisted translation of a single non-English evidence
    # excerpt into English so a council can read a foreign-language T1 primary
    # source for research context. OFF by default: with the flag off, the
    # translation provider factory returns the deterministic *fake* provider and
    # nothing is wired into the council / report / evidence collection (that is
    # Phase 30A Task 2). A translation is NEVER presented as official — every
    # result is machine-assisted, needs human review, and carries an honest
    # warning; the original text + source URL are always preserved. Whole
    # documents are never translated — only one bounded excerpt at a time.
    source_translation_enabled: bool = False
    # Hard cap on characters per translated excerpt (bounds both the input and
    # the output so a whole filing is never sent to a translation provider).
    source_translation_max_chars: int = 400
    # Maximum number of excerpts translated for one company/source (bounds cost
    # and keeps one foreign-language source from dominating the pack).
    source_translation_max_excerpts: int = 3
    # Which translation backend to use: "fake" (deterministic honest placeholder,
    # the default and the only one used in tests/CI) or "llm" (composes the shared
    # LLM client). The "llm" provider is only ever resolved when this is "llm"
    # AND ``source_translation_enabled`` is True AND an LLM client is available.
    translation_provider: str = "fake"

    # ── Internal research memo builder (Phase 31) ──────────────────────────
    # Gate for the DETERMINISTIC, source-aware internal research MEMO — a
    # citation-bound synthesis of the ALREADY-ASSEMBLED report content + LLM
    # council metadata + gaps. OFF by default so the existing report body is
    # byte-for-byte unchanged: with the flag off no ``research_memo`` block is
    # attached and legacy output is identical. When ON, ``_build_research_memo``
    # reads ONLY the assembled ``report_content`` sections + ``council_result``
    # metadata (no ORM query, no LLM call, no external fetch, no recompute) and
    # emits a structured memo whose ``what_is_missing`` is prominent and whose
    # sections degrade honestly when evidence is thin (no primary facts / no
    # council / blocked extraction) — never fabricating a figure. The memo NEVER
    # produces a rating (BUY/SELL/HOLD/WATCH) or a valuation conclusion (price
    # target / fair value / intrinsic value / upside / downside); those literal
    # forbidden terms appear ONLY inside its ``disallowed_outputs`` notice, which
    # is exempt from the safety scanner. The memo is additive (not a required
    # section) so ``schema_valid`` is unaffected, and it is always
    # human-review-required and never publication-ready.
    source_research_memo_enabled: bool = False

    # ── LLM council reliability / retry (Phase 32A Slice 4) ────────────────
    # Master gate for the council reliability bundle: transient-error retries,
    # critical-agent reserved budget, and the deterministic committee-chair
    # fallback. OFF by default so the council path is byte-for-byte identical to
    # today — a single attempt per agent, no fallback, chair failure yields a
    # null committee_label. When ON, ``run_council`` runs an initial pass plus a
    # bounded, priority-ordered retry pass for TRANSIENTLY-failed agents (429 /
    # 5xx / timeout only — never a schema/safety failure), honoring a provider
    # ``retry-after`` (capped) with exponential backoff + jitter, under a strict
    # TOTAL wall-time budget that reserves capacity for red_team + committee_chair;
    # and when the LLM chair still does not complete it attaches a deterministic,
    # non-consensus committee summary (committee_label="insufficient_data", empty
    # key_points, no citations). This changes ONLY execution reliability: it never
    # flips publication_ready (stays False) or human_review_required (stays True),
    # never fabricates evidence, and failed agents still create no citations.
    llm_council_retry_enabled: bool = False
    # Extra attempts (beyond the initial pass) for an OPTIONAL agent that failed
    # transiently. Total attempts for an optional agent = 1 + this.
    llm_council_max_retries: int = 2
    # Extra attempts (beyond the initial pass) for a CRITICAL agent (financial_
    # analyst, source_quality_critic, red_team, committee_chair, and valuation_
    # guard when the pack carries financial evidence).
    llm_council_critical_max_retries: int = 3
    # Exponential-backoff base (seconds) before a retry: base * 2**(attempt-1),
    # capped by the max below, plus jitter in [0, base).
    llm_council_retry_base_backoff_seconds: float = 1.0
    # Hard ceiling (seconds) on a single computed backoff wait. Raised 20->60
    # for the async era (Phase 32A TPM slice): a backoff may now usefully span
    # a meaningful part of a provider TPM refill window.
    llm_council_retry_max_backoff_seconds: float = 60.0
    # Hard ceiling (seconds) on an honored provider ``retry-after`` value, so a
    # hostile / large header can never blow the wall-time budget. Raised 30->90
    # (Phase 32A TPM slice): Azure's suggested retry-after under TPM exhaustion
    # is routinely ~60s, and the old 30s cap guaranteed the retry fired INTO
    # the same exhausted window.
    llm_council_retry_max_retry_after_seconds: float = 90.0
    # HARD total council wall-time cap (seconds). All retries live under this
    # deadline. Phase 32A TPM slice: raised 150->600. The old 150s value was
    # sized for the now-REMOVED constraint that the single-company council ran
    # inline in an HTTP request under the ~230s Azure gateway timeout; since
    # PR #119 the full analysis is an async background job, so the budget can
    # span multiple provider TPM refill windows (a ~48k-token council against a
    # 10k-TPM deployment needs >=5 minutes of window). Still strictly bounded —
    # jobs always terminate. The analysis-job stale threshold is derived from
    # this value (see ``analysis_job_stale_after_minutes``), keeping the two
    # coherent by construction.
    # CORRECTIVE (live staging, 2026-08-23): 600 -> 1200. MEASURED: one real
    # NVDA council spent 23,501 provider-reported tokens for 4 agents (~47k for
    # a full 8) and, with three councils running CONCURRENTLY against one
    # 10k-TPM deployment, accumulated 558s of pacing wait — overrunning 600s and
    # leaving 4 agents ``budget_exhausted`` with ZERO 429s (the pacer worked;
    # the budget was simply too small to hold the waiting). 1200s covers a full
    # paced council plus two-way concurrency at 10k TPM. Three-way concurrency
    # needs more PROVIDER CAPACITY, not a bigger budget.
    llm_council_total_budget_seconds: float = 1200.0
    # Wall-time (seconds) reserved out of the total budget for the two protected
    # agents (red_team + committee_chair) so earlier agents draining the budget
    # cannot starve the adversarial check and the synthesis. Raised 45->180 with
    # the total budget (Phase 32A TPM slice): the chair retry now has room to
    # wait out a full TPM refill window inside its reserve.
    # CORRECTIVE (2026-08-23): 180 -> 400. The reserve must cover the two
    # protected agents' PACING waits, not merely their calls.
    llm_council_critical_reserve_seconds: float = 400.0
    # Inter-agent pacing (seconds) inside the company council's INITIAL pass
    # when the retry bundle is ON (same mechanism the discovery council already
    # uses). 0.0 disables pacing (default — byte-identical initial pass).
    llm_council_initial_pass_delay_seconds: float = 0.0

    # ── Provider-aware token pacing (Phase 32A TPM slice) ──────────────────
    # Shared by ALL THREE councils (company / discovery / field review): they
    # call the same Azure OpenAI deployment, so they share ONE process-local
    # sliding-window token budget (``token_pacer.get_shared_pacer``).
    #
    # The deployment's tokens-per-minute capacity. 0 (default) disables pacing
    # entirely — a plain deploy is byte-identical to the pre-slice behaviour.
    # Staging: set to the real deployment quota (e.g. 10000 for the current
    # GlobalStandard capacity-10 gpt-4.1-mini deployment).
    llm_council_tpm_capacity: int = 0
    # Tokens withheld from NON-chair agents inside each TPM window so the chair
    # (last and largest request) always finds headroom. Clamped to at most half
    # the capacity by the pacer. Only meaningful when pacing is enabled.
    llm_council_chair_token_reserve: int = 4000
    # Hard ceiling (seconds) a single paced request may WAIT for window
    # headroom before proceeding anyway (the provider 429 + bounded retries are
    # the correctness backstop — pacing is advisory and can never wedge a
    # council or skip an agent). CORRECTIVE (live staging, 2026-08-23): the
    # sliding window is 60s, so the maximum USEFUL wait is one full window
    # rotation; the original 240s let a SINGLE agent's advisory wait consume
    # most of a council's wall budget, which is how the discovery council's
    # red_team + chair hit ``budget_exhausted`` before they could start.
    llm_council_pacing_max_wait_seconds: float = 90.0
    # Per-agent cap (characters) applied to each PRIOR agent summary inside the
    # committee chair's user message. 0 (default) = no compaction, byte-identical
    # chair prompt. When > 0 each completed agent's line keeps its truncated
    # summary PLUS deterministic extracts of its structured fields (top risk
    # items, cited evidence ids, unsupported-claim count) — the chair's input
    # shrinks without losing any agent's conclusion, dissent, or citations.
    llm_council_chair_prior_summary_max_chars: int = 0

    # ── Report source/citation persistence + reconciliation (Phase 32A Slice 3)
    # Gate for PERSISTING the source/citation lineage of a report and RECONCILING
    # the honest source counts on the final-report appendix. OFF by default so the
    # existing report body + appendix wording are byte-for-byte unchanged: with the
    # flag off the draft-citation backfill stays the historic no-op, the appendix
    # loader is unchanged (report_id filter only), and no council claim→evidence
    # citations are persisted. When ON: (a) the company-analysis draft links its
    # deterministic profile/price/SEC-XBRL citations to the report it produced
    # (idempotent UPDATE scoped by this run's agent_run_id); (b) the final report
    # carries its lineage (company_id + created_by_agent_run_id from the source
    # report or workflow state — never fabricated); (c) the appendix loader falls
    # back to the lineage agent_run when no citation matches by report_id (so the
    # draft's deterministic citations surface WITHOUT duplicating rows); (d) each
    # COMPLETED council agent's cited evidence (E# → canonical Source + Citation)
    # is persisted in the SAME transaction, deduped by a synthesized content_hash
    # so re-runs never accumulate duplicate sources; and (e) the appendix reports
    # SIX honest side-by-side counts (never summed). No schema/migration change, no
    # new network fetch, no fabrication: metadata-only references are persisted as
    # references and NEVER counted or labelled as financial facts. publication_ready
    # stays False and human_review_required stays True.
    report_citation_persistence_enabled: bool = False

    # ── Primary-document ingestion (Phase 32A Slice 5 — foundation only) ────
    # FOUNDATION ONLY: these knobs (plus the ``extracted_documents`` /
    # ``extracted_facts`` tables + ORM models added this slice) prepare bounded
    # ingestion of an issuer's OWN primary documents (annual report / registration
    # document) into structured, citation-bound rows so LATER slices can feed the
    # council real T1 primary evidence — not only metadata + price/model data.
    # NOTHING is wired yet: with every flag off (the default) the existing
    # extraction / connector / council paths are byte-for-byte unchanged and these
    # knobs are inert. When a later slice turns ingestion on it stays bounded,
    # allowlist-only (no arbitrary-URL fetch surface), never fabricates a filing —
    # a blocked / JS-gated / scanned document degrades to an honest gap — and every
    # extracted fact is human-review-required and never a recommendation.
    # ── Live regulated disclosures (private-use readiness PR-E) ───────────
    # Master switch for BOUNDED LIVE retrieval from an official regulated-
    # disclosure venue. OFF by default: with it off every venue connector keeps
    # its existing reference-only behaviour byte-for-byte, so enabling live
    # retrieval is a deliberate operator decision, not a deploy side-effect.
    source_live_disclosures_enabled: bool = False
    # Hard per-issuer bounds. A regulated-disclosure feed is a CURRENT-state
    # signal, so a wide lookback buys little and costs prompt budget.
    live_disclosure_lookback_days: int = 400
    live_disclosure_max_events: int = 15
    # Wall-clock budget for ALL venue retrieval for ONE company. Exceeding it
    # stops STARTING new venue calls and records an honest limitation — it
    # never truncates a response mid-parse into a partial event.
    live_disclosure_budget_seconds: int = 20

    # ── Historical financial series (private-use readiness PR-B) ──────────
    # How many comparable annual periods a single metric/scope series may
    # carry. The newest win; older periods are dropped, never averaged away.
    # Bounded because the extractor can produce ~50 period-scoped facts for one
    # issuer and an unbounded series would grow both the report and the council
    # prompt without adding research value.
    financial_history_max_periods: int = 5
    # How many series LINES the council evidence pack may carry. Each line is
    # one dense string covering up to ``financial_history_max_periods`` periods,
    # so this is a TOKEN bound, not a research bound — the full history still
    # reaches the deterministic report surfaces.
    llm_council_history_max_series: int = 8

    primary_document_ingestion_enabled: bool = False
    # Optional OCR pass for scanned (image-only) PDFs. OFF by default AND gated
    # behind the master flag; kept separate so OCR (which needs a raster path added
    # in a later slice) can never be enabled implicitly.
    primary_document_ocr_enabled: bool = False
    # Hard byte ceiling for a single fetched document — a larger document is
    # rejected/truncated, never fully buffered (bounds memory).
    primary_document_max_download_bytes: int = 8_000_000
    # Maximum number of leading pages read from a PDF (bounds native extraction
    # cost). Pages beyond this are ignored by the initial pass — see
    # ``primary_document_max_supplemental_pdf_pages`` for the bounded, targeted
    # look-beyond pass.
    primary_document_max_pdf_pages: int = 40
    # Phase 32A corrective (Problem C): a SMALL, bounded number of ADDITIONAL
    # pages the native-PDF extractor may read beyond the leading-page window,
    # targeted ONLY at pages whose bookmark/outline title matches a known
    # financial-statement heading (income statement / balance sheet / cash flow
    # / segment information — see ``ocr_provider._HEADING_KEYWORDS``). This is
    # NOT a larger prefix window: it never reads pages sequentially past the
    # cap, only the specific pages a real PDF outline points to. 0 disables the
    # look-beyond pass entirely (byte-identical to the pre-corrective behaviour).
    primary_document_max_supplemental_pdf_pages: int = 12
    # Maximum number of pages rastered + OCR'd when OCR is enabled (kept far
    # smaller than the native page cap because OCR is much more expensive).
    primary_document_max_ocr_pages: int = 5
    # Per-document fetch timeout budget (seconds).
    primary_document_fetch_timeout_seconds: int = 15
    # Per-document text-extraction timeout budget (seconds).
    #
    # Phase 32D raised this from 20s. Parsing a page of a glossy annual report
    # IS the cost of extracting it — measured on the real 169-page Pandora
    # Annual Report 2025, ``page.objects`` alone (which every one of
    # ``extract_words`` / ``extract_text`` / ``extract_tables`` needs first)
    # accounts for essentially all of it, so there is no cheaper relevance
    # pre-scan to run and no per-page work that can be skipped. On staging's
    # B1 tier that document extracted ~1.95s/page, and the old 20s budget
    # stopped at page ELEVEN — while its five-year summary, and every reported
    # financial figure on it, is on page 14. The extraction was not failing;
    # it was simply never reaching the page. 60s reaches ~30 pages on B1 and
    # the full ``primary_document_max_pdf_pages`` window on faster hardware.
    primary_document_extraction_timeout_seconds: int = 60
    # HARD per-document total timeout (seconds): fetch + extract + parse for ONE
    # document must complete inside this. Must stay above
    # ``primary_document_fetch_timeout_seconds`` +
    # ``primary_document_extraction_timeout_seconds`` or the inner budget can
    # never be spent.
    primary_document_total_timeout_seconds: int = 90
    # AGGREGATE ingestion wall-time budget (seconds) across ALL documents in one
    # request.
    #
    # This was held at 60s because ingestion ran INLINE, before the council's
    # ~150s wall-budget, inside a request bound by the ~230s Azure gateway
    # timeout. Full Analysis is now an ASYNC background job (see
    # ``run_candidate_analysis`` / ``analysis_job_stale_after_minutes``, which
    # derives its own staleness threshold from this value), so that ceiling no
    # longer applies and an issuer's primary documents are no longer read
    # against a clock set by a browser request. Still a hard ceiling, not a
    # target: a document that finishes early spends nothing.
    #
    # ⚠ COUPLED TO THE GUNICORN WORKER TIMEOUT. This must stay UNDER
    # ``DEPLOYED_GUNICORN_WORKER_TIMEOUT_SECONDS`` (top of this module): the two
    # drifted apart (180 vs 120), so one slow document was PERMITTED to outlive
    # the worker, which gunicorn then SIGKILLed mid-run. Enforced by
    # ``tests/test_worker_timeout_invariant.py``.
    primary_document_ingestion_budget_seconds: int = 180
    # Hard cap on documents ingested for one issuer in a single request (bounds
    # cost + keeps one issuer from draining the aggregate budget).
    primary_document_max_docs_per_issuer: int = 3
    # Maximum number of bounded excerpts produced from one document. Phase 32A
    # corrective (raised 8→14, then 14→20): a real, live-observed CFR annual
    # report run (85 pages) never surfaced its own Group headline sales/margin
    # figures at 8 excerpts — the relevance-ranked top-8 blocks did not include
    # the page carrying them, even though several distinct segment/detail
    # pages did. The 14→20 follow-up bump (financial excerpt relevance
    # -ranking dedicated slice) is paired with a genuine ranking-quality fix
    # (a real column-reconstruction fragmentation bug plus a pattern-aware,
    # category-diverse selector — see ``financial_metric_signal`` /
    # ``financial_fact_categories.select_category_diverse``) rather than a
    # cap-only workaround: a much larger cap alone (tested up to 500) did NOT
    # reliably surface the Group headline sentence before that ranking fix
    # landed, but a modest 20 now reliably covers it plus every segment
    # -level headline figure on the same real document. Ranking already
    # scores the WHOLE document's blocks before truncating, so this only
    # keeps more of an already-computed ranking — no extra parsing cost —
    # and stays well inside ``primary_document_total_timeout_seconds``.
    primary_document_max_excerpts_per_document: int = 20
    # Hard cap on characters per excerpt (a whole filing is never carried around;
    # aligned with ``llm_council_evidence_max_chars_per_item``).
    primary_document_max_excerpt_chars: int = 1200
    # Minimum extraction confidence [0..1] for a parsed primary fact to be kept as
    # a validated fact; lower-confidence text is retained excerpt-only.
    primary_document_min_extraction_confidence: float = 0.6
    # Pillow decompression-bomb guard for the future OCR raster path: refuse to
    # decode an image larger than this many pixels.
    primary_document_max_image_pixels: int = 40_000_000
    # Evidence-pack integration (later slice): guaranteed floor + hard cap on the
    # number of primary-document facts contributed to the council evidence pack.
    # Phase 32A corrective (cap raised 6→10, alongside the excerpt-count raise
    # above): a real annual report legitimately carries more than 6 distinct
    # high-confidence facts worth the council's attention (Group AND
    # per-segment figures are each their own distinct fact — see
    # ``primary_fact_parser`` scope inference), and 6 was silently evicting
    # some of them even when they had already been correctly extracted.
    primary_document_evidence_floor: int = 1
    primary_document_evidence_cap: int = 10
    # Phase 32A Slice 5 (3c-iii): freshness window (hours) for REUSING a previously
    # extracted primary document across a report regeneration. A persisted
    # ``extracted`` document whose ``retrieved_at`` is within this TTL is rebuilt
    # from its stored excerpts + validated facts and reused (no re-fetch /
    # re-extract); older documents are re-fetched. Only ever consulted when BOTH
    # ``primary_document_ingestion_enabled`` and
    # ``report_citation_persistence_enabled`` are on — with either off there is no
    # reuse lookup and the path is byte-identical.
    primary_document_reuse_ttl_hours: int = 24

    # ── Primary-document reachability + secure fetch (Phase 32A Slice 5B.1) ──
    # Slice 5A shipped the ingestion foundation but reached 0 successful live
    # extractions: US issuers had no SEC filing-BODY path at all, and modern
    # issuer IR pages are JS-rendered so an <a href>-only scan found nothing.
    # These knobs bound the fixes. All of them are inert unless
    # ``primary_document_ingestion_enabled`` (the master flag) is on.
    #
    # Resolve-then-connect IP pinning (closes the ADR-014 DNS-rebinding TOCTOU).
    # ON by default because it is a security fix, but kept as a kill-switch: with
    # it off the Slice 5A behaviour (resolve + check, unpinned connect) applies
    # and the degradation is recorded honestly rather than silently.
    primary_document_pin_dns_enabled: bool = True
    # Hard cap on document candidates kept from ONE issuer page across ALL
    # discovery strategies (bounds parsing + ranking cost).
    primary_document_max_discovery_candidates: int = 12
    # Ordered, comma-separated discovery strategies. Bounded, non-browser methods
    # only — there is deliberately no crawler and no headless browser here.
    primary_document_discovery_strategies: str = (
        "anchors,json_ld,next_data,embedded_json,next_flight"
    )
    # NOTE: there is deliberately NO "JSON endpoint fetch" knob. The discovery
    # layer's ``find_json_endpoints`` only REPORTS same-origin endpoints it saw on
    # a page; nothing fetches them, so a setting bounding such a hop would be
    # documenting a capability that does not exist.
    # Official SEC filing-BODY retrieval for US issuers. Supplements — never
    # replaces — the SEC/XBRL structured facts, which stay authoritative.
    primary_document_sec_body_enabled: bool = True
    # Hard cap on SEC filing bodies fetched for one issuer in a single request.
    primary_document_sec_max_bodies: int = 2
    # Client-side throttle between SEC requests (milliseconds). SEC asks
    # automated clients to declare a User-Agent and stay under ~10 requests/sec;
    # this is deliberately more conservative than the published ceiling.
    sec_request_min_interval_ms: int = 120
    # ADR-081: the contact every outbound request declares in its User-Agent (SEC
    # fair-access asks for one). A SERVICE mailbox, never a person's: the value is
    # validated in ``app.core.outbound_identity`` and a consumer-mail address or
    # anything matching the local OS/git identity is refused (fail closed) in
    # favour of the default. Never logged at normal levels.
    outbound_contact: str = "research@investingbuddy.example"

    # ── V3.0: durable job execution ─────────────────────────────────────────
    # Master switch for the V3 durable job path (durable record + leased worker
    # instead of a process-local FastAPI BackgroundTask). OFF by default: with it
    # off nothing reads or writes ``research_jobs`` and every entry point keeps
    # the V2 behaviour byte-for-byte.
    #
    # Slice 1 ships the contract and the table only — nothing consults this flag
    # yet. It exists now so the migration and the flag land together and the
    # later slices are pure wiring.
    v3_durable_jobs_enabled: bool = False
    # How long a worker's claim on a job lasts before another worker may reclaim
    # it. Must exceed ``v3_job_heartbeat_seconds`` by enough that a working
    # worker always renews in time, and must stay well under
    # ``research_job.stale_after_minutes`` — the lease is the FASTER of the two
    # abandonment detectors, and a lease longer than the elapsed-time rule would
    # make it pointless.
    v3_job_lease_seconds: int = 120
    # How often a running worker renews its lease. One third of the lease, so two
    # consecutive missed heartbeats still leave room for a third to land.
    v3_job_heartbeat_seconds: int = 40
    # Attempts before a job is dead-lettered. Only TRANSIENT failures consume an
    # attempt-and-retry; a permanent error fails immediately with attempts left,
    # because retrying it would spend budget reproducing the same result.
    v3_job_max_attempts: int = 3
    # Run the durable worker INSIDE the API process. Only consulted when
    # ``v3_durable_jobs_enabled`` is also on.
    #
    # True is the honest default for the current single-App-Service deployment:
    # a separate worker App Service is OPEN DECISION #2 and costs money nobody
    # has approved. An in-process worker is still a real improvement over
    # ``BackgroundTasks`` — the job row survives a recycle and the NEXT process
    # reclaims it automatically, which is the whole point — but it does NOT move
    # CPU-heavy extraction off the API process. Setting this False and running
    # ``python -m app.services.jobs.worker`` elsewhere does, with no code change.
    v3_job_worker_in_process: bool = True
    # How long an idle worker waits before polling for work again.
    v3_job_poll_interval_seconds: float = 2.0
    # W6a — run Discovery scans (POST /market-discovery/runs and /thesis-runs) as a
    # ``discovery_research`` durable job instead of a FastAPI BackgroundTask, so a
    # reload, a closed tab or an App Service recycle does not lose the run. Only
    # consulted when ``v3_durable_jobs_enabled`` is also on. OFF by default.
    # Consumer: ``api/v1/market_discovery.py`` via ``discovery_research_job.durable_enabled``.
    v3_discovery_durable_enabled: bool = False

    # ── V3.0: run consumption telemetry and budgets ─────────────────────────
    # Persist one ``research_run_consumption`` row per research run. OFF by
    # default and paired with migration 020: turn it on only where 020 has been
    # applied. Recording is what UNBLOCKS the budget numbers below — OPEN
    # DECISION #14 asks for them to be derived from measured live runs rather
    # than guessed, and nothing measures them today.
    v3_run_consumption_enabled: bool = False

    # Per-run budget ceilings. 0 means UNBOUNDED, and every one of them defaults
    # to 0 deliberately: the real numbers are OPEN DECISIONS #13 and #14, both
    # USER-owned, and inventing a ceiling here would be answering a question that
    # was asked of somebody else — with the failure mode that a guessed ceiling
    # silently truncates a legitimate research run.
    # ── V3.4 Slice 4.11: research-depth presets (ADR-052) ───────────────────
    # "quick" | "standard" | "deep" | "max". Depth presets, NOT price tiers: no
    # subscription price is attached to any of them, and MAX takes the highest
    # bounded limits and is still FINITE. An unrecognised name runs STANDARD —
    # never the deepest one.
    v3_research_mode_default: str = "standard"

    # ── V3.4 Slice 4.7: macro observation sources ───────────────────────────
    # OFF by default. With it off no macro source makes a network call and a
    # fetch returns `not_configured` — an honest state, never an empty series.
    # The first live source is the World Bank Indicators API: free, public, no
    # credential, CC BY 4.0. No subscription is required or implied.
    v3_macro_sources_enabled: bool = False

    # ── V3.4 Slice 4.10: bounded issuer-site traversal ──────────────────────
    # OFF by default. A bounded walk of ONE issuer's own site on the existing
    # guarded fetcher — not a crawler, not a spider, and never a browser. A
    # JS-gated IR page is recorded as partially inaccessible, which is a research
    # gap somebody can act on, rather than worked around with a paid service.
    v3_issuer_traversal_enabled: bool = False

    # ── V3.9: monitoring, watchlists and change detection ───────────────────
    # OFF by default in code. With the flag off, a detection pass observes nothing
    # and says so. V3.21.2 (ADR-109) resolves OPEN DECISION #15 for monitoring: a
    # DAILY monitoring pass runs on the durable worker's periodic-task registry
    # (below). Staging turns this flag on (`V3_MONITORING_ENABLED=true`, see
    # docs/DEPLOYMENT.md); the pass reads only what the platform already holds —
    # no network call, and it never starts research by itself.
    v3_monitoring_enabled: bool = False
    # V3.21.2 (ADR-109) — the periodic-task registry on the durable worker's sweep
    # hook (`services/scheduling/periodic.py`). Master switch for every periodic
    # task; each task also has its own flag. Inert unless V3_DURABLE_JOBS_ENABLED.
    v3_periodic_tasks_enabled: bool = True
    # V3.21.2 — the daily `monitoring_pass` periodic task over the team Shortlist and
    # Watchlist. Writes signals only when V3_MONITORING_ENABLED is also on.
    v3_monitoring_pass_enabled: bool = True
    # V3.22 (ADR-124) — each user's simulated portfolio: /api/v1/me/simulated and its UI.
    # Off -> those routes answer 404; stored trades are kept.
    v3_simulated_portfolio_enabled: bool = True
    # V3.22 — the daily end-of-day refresh for listings with an open simulated trade, and
    # its ceiling of provider calls per day. The default leaves room on EODHD's free plan
    # (20 calls a day, shared with reports and discovery); raise it on a paid plan.
    v3_simulated_price_refresh_enabled: bool = True
    v3_simulated_price_daily_calls: int = Field(default=12, ge=0, le=1000)
    # V3.22 — the ceiling of provider calls a day that users' own quotes, purchases and
    # sales may cause (one per listing and 6 h at most; counted per process).
    v3_simulated_quote_daily_calls: int = Field(default=20, ge=0, le=100_000)
    # V3.21.6 (ADR-113) — trade press by electricity layer: the 6-hourly `trade_press_poll`
    # periodic task over nine RSS feeds (robots-checked, conditional GET, host-pinned,
    # 2 MB cap), stored as T4 theme documents (title + 600-char feed summary + link only);
    # the `trade_press` change-events input and the report's `trade_press_mentions`
    # block; layer-routed include_domains for the trade-press web queries. Off -> no
    # poll, and reports and plans unchanged.
    v3_trade_press_feeds_enabled: bool = True
    # V3.21.6 — press leads in discovery: recent (90-day) press items matching a run's
    # segment terms or electricity layers; ONE bounded research-model JSON call per run
    # extracts up to 20 company names, which go through normal identity / venue / size
    # verification. Inert (with a warning) without a configured research provider.
    v3_press_leads_enabled: bool = True
    # V3.20 slice 9.4: the six record-derived kinds (earnings, consensus revision,
    # passive ownership, relationships, competitor capacity, change events). Read only
    # when V3_MONITORING_ENABLED is on; no network call. Run by the daily monitoring
    # pass (V3.21.2, ADR-109).
    v3_monitoring_research_signals_enabled: bool = True

    # ── V3.21.4 (ADR-111): live industry data into the macro store ──────────
    # Ember yearly electricity data (CC BY 4.0, one bounded CSV), IRENA IRENASTAT
    # (PxWeb, attribution), and the US EIA API v2 (public domain; needs a key). Fetched
    # by the WEEKLY `industry_data_refresh` periodic task and by
    # `scripts/ingest_industry_data.py`; a report only READS the store (the
    # `industry_context` block in industry_and_market) and makes no network call.
    # All three off -> no block, report unchanged.
    v3_industry_data_ember_enabled: bool = True
    v3_industry_data_irena_enabled: bool = True
    # On, but INERT without EIA_API_KEY: the source says so and fetches nothing.
    v3_industry_data_eia_enabled: bool = True
    # The weekly refresh task's own switch (master: V3_PERIODIC_TASKS_ENABLED).
    v3_industry_data_refresh_enabled: bool = True
    # ISO-3166 alpha-3 codes refreshed weekly. A modest OECD + key Asian list; a company
    # listed or domiciled elsewhere gets an explicit "not refreshed" state, never a zero.
    v3_industry_data_countries: str = (
        "USA,CAN,MEX,BRA,GBR,IRL,FRA,DEU,ITA,ESP,PRT,NLD,BEL,AUT,CHE,DNK,NOR,SWE,FIN,"
        "POL,JPN,KOR,CHN,TWN,IND,AUS,NZL,ZAF"
    )
    # Credential. `repr=False` and listed in CREDENTIAL_SETTING_FIELDS. Free registration
    # at eia.gov/opendata. Sent ONLY as the `api_key` query parameter on api.eia.gov; every
    # stored or logged URL omits it. Empty (the default) leaves the EIA source inert.
    eia_api_key: str = Field(default="", repr=False)

    # ── V3.10: the V3 research pipeline at the real front door ──────────────
    # OFF by default. With it off the company-research entry point behaves
    # byte-for-byte as it does on `main`. With it on, the V3 pipeline runs
    # ALONGSIDE the existing assembly and its research state is attached to the
    # produced report under `source_summary_json["v3_research"]` — the report's
    # own narrative is still assembled by the existing generator, so every
    # section, the safety gate, the numeric verification and the frontend are
    # untouched. A V3 failure must never cost a report the V2 path would have
    # produced, and it cannot: the pipeline never raises.
    v3_pipeline_enabled: bool = False

    # The first agent tool that reaches OUTSIDE the platform (`get_recent_filings`).
    # Gated separately from the tool surface itself, and OFF by default: with it off
    # the tool returns an honest empty result naming this flag, never a silent zero.
    v3_filings_tool_enabled: bool = False
    # V3.16 — the filing-to-corpus evidence bridge. Separate from the discovery flag
    # above on purpose: `get_recent_filings` returns regulator METADATA, and this one
    # governs whether the platform may go on to acquire a filing's BODY so a specialist
    # can actually search and cite it. Off by default; turning on discovery must not
    # silently start fetching filing bodies.
    v3_filing_body_bridge_enabled: bool = False
    # How many acquisition ATTEMPTS one discovery call may make. `get_recent_filings`
    # returns up to 50 rows, and attempting every one would turn a single question into
    # fifty SEC round-trips — the "download every filing the issuer ever made" failure.
    #
    # ATTEMPTS, not successful body fetches: an attempt that fails before the body still
    # made SEC index requests, so budgeting on success let a list of unresolvable
    # filings run unbounded. A filing already searchable is free, because answering it
    # costs a database query.
    #
    # Three covers an annual report plus the two most recent interim filings, which is
    # what the biotech playbook's blocking questions actually read.
    v3_filing_body_bridge_max_attempts: int = 3

    # --- Non-US primary disclosures (UK FCA NSM, ASX announcements) -----------
    # Each OFF by default. On, the research secures a bounded set of the issuer's own
    # official disclosures (latest annual / interim / quarterly and a few recent
    # research-relevant announcements) into the corpus BEFORE its questions are asked,
    # and ``get_recent_filings`` can acquire more for LSE / ASX issuers.
    #
    # TERMS: the FCA restricts automated access to NSM content without its written
    # consent; the ASX permits announcements for private and personal use only. The
    # owner enabled both for the private-use deployment (2026-09-27). Before ANY public
    # or commercial use, obtain FCA consent and ASX authority or turn these off.
    v3_uk_nsm_disclosures_enabled: bool = False
    v3_asx_announcements_enabled: bool = False
    # V3.20 slice 11.2 — EDINET (Japan FSA). The issuer's securities reports, half-year
    # reports and extraordinary reports, listed from EDINET's daily document index and
    # fetched as the official PDF into the corpus. Needs ``EDINET_API_KEY`` (free,
    # issued by the FSA to a registered user; sent as a request HEADER, never in a URL);
    # without a key the source is off whatever this flag says. EDINET data is published
    # by the FSA for reuse; cite EDINET as the source.
    v3_edinet_disclosures_enabled: bool = True
    edinet_api_key: str = Field(default="", repr=False)
    # Day listings read per research run when the index has gaps in the lookback
    # window (one request each). ``scripts/edinet_index_backfill.py`` fills the whole
    # window ahead of time; a run then reads only the days since.
    v3_edinet_index_days_per_run: int = 40
    # V3.20 slice 11.3 — OpenDART (Korea FSS). A KOSPI / KOSDAQ issuer's business,
    # half-year and quarterly reports, major-matters reports and exchange disclosures,
    # listed per company and read from the filing's original document (``document.xml``)
    # into the corpus. Needs ``OPENDART_API_KEY`` (free, issued by the FSS); OpenDART
    # accepts it only as a query parameter, so it is passed to the transport as one and
    # never written into a stored or logged URL. Without a key the source is off.
    v3_opendart_disclosures_enabled: bool = True
    opendart_api_key: str = Field(default="", repr=False)
    # Measured 2026-11-17: OpenDART served this project at ~7 KB/s — a quarterly
    # report's original document (367 KB) took 52 s, the corp-code list (3.6 MB) 499 s.
    # A document fetch gets this many seconds (the shared 15 s default would refuse
    # every one). The corp-code list is HELD (migration 060) and refreshed by
    # ``scripts/opendart_corp_codes_refresh.py``; a run downloads it only when nothing
    # is held, and trusts what is held for ``…_MAX_AGE_DAYS``.
    v3_opendart_fetch_timeout_seconds: int = 240
    v3_opendart_corp_codes_max_age_days: int = 30
    # V3.20 slice 11.3b — when a business / half-year / quarterly report is read, its
    # consolidated statements as DART holds them (``fnlttSinglAcntAll``, the filing's
    # XBRL) become statement facts of that document, tied to its receipt number. One
    # extra request per periodic report; off → only the text reading.
    v3_opendart_statements_enabled: bool = True
    # V3.20 slice 11.3c — the issuer's major-matters decisions (capital increases, bond
    # issues, buybacks, asset / stake deals, mergers, distress) read from OpenDART's typed
    # endpoints into the report's change-events block as corporate actions. Only the
    # decision types the issuer's own listing names are read; needs the key, a HELD corp
    # code and ``V3_CHANGE_EVENTS_ENABLED``.
    v3_opendart_major_matters_enabled: bool = True
    # Documents secured per research run before the questions are asked. Each is one
    # fetch and one extraction; the latest annual report alone can be 80 pages.
    v3_disclosure_core_max_documents: int = 5
    # How far back a disclosure listing is read. A research run needs the latest
    # annual report (at most ~15 months old) and recent material announcements, not an
    # issuer's history. Item 21 review H4: at least 548 days (18 months) — the window
    # "the issuer has not reported an annual report" is judged over; 540 made that
    # state unreachable.
    v3_disclosure_lookback_days: int = 560
    # Wall-clock budget for securing core disclosures before the questions are asked.
    # Once spent, remaining documents are answered from the database only.
    v3_disclosure_core_budget_seconds: float = 300.0
    # Extraction budget for ONE official announcement (the generic primary-document
    # budget is 60 s). Measured: a 32-page ASX half-year report takes ~24 s on a dev
    # machine, and on the 1-vCPU production host with two jobs running a 60 s budget
    # read the cover page only, so the issuer's name was never reached. Bounded by the
    # core wall budget above.
    v3_disclosure_extraction_timeout_seconds: int = 150

    # --- V3.17 research escalation ------------------------------------------
    # The master switch. OFF by default and ABSENT in production: escalation creates
    # PAID research runs without a human clicking anything, so it must be turned on
    # deliberately rather than inherited by a deploy.
    v3_research_escalation_enabled: bool = False
    # V3.19.3 — a V3 professional report older than this is STALE research: dated context
    # for a discovery council, never current evidence. Legacy (pre-V3.18) reports are never
    # current at any age. See app/services/discovery/freshness.py.
    v3_research_fresh_days: int = 120
    # V3.19.4 — dynamic discovery: external company leads, listing verification,
    # lightweight screening and evidence-backed constraints. OFF by default: it spends on
    # the external research provider. Every bound is capped again in code.
    v3_dynamic_discovery_enabled: bool = False
    # V3.19.7 — externally discovered, listing-verified peers in get_peer_set.
    v3_dynamic_peer_discovery_enabled: bool = False
    # V3.21.1 (ADR-107) — one bounded JSON call to the research model proposing synonyms
    # for a free-form segment's terms. Inert without a configured research provider; a
    # failed call means terms only, never a failed run.
    v3_segment_expansion_enabled: bool = True
    v3_discovery_max_lead_queries: int = 4
    v3_discovery_max_raw_leads: int = 60
    v3_discovery_max_verified: int = 30
    # V3.21.16 (ADR-127): under a hard size ceiling, a lead whose public float (SEC) proves
    # it above the ceiling takes no verification slot; it is listed with that figure.
    v3_discovery_size_prefilter_enabled: bool = True
    # V3.21.17 (ADR-128): with live web search, a model-named company whose own 10-K / 20-F
    # business section says it does what the thesis asks for may enter the shortlist.
    v3_discovery_recall_filing_enabled: bool = True
    # V3.21.18 (ADR-129): failing a statement, the SEC's industry code (SIC) of such a
    # company may place it in a segment with unambiguous codes (medical devices …).
    v3_discovery_recall_sic_enabled: bool = True
    v3_discovery_max_screened: int = 16
    v3_discovery_screening_concurrency: int = 4
    v3_discovery_max_verifications_per_issuer: int = 5
    # V3.21.3 (ADR-110) — one durable company-research job for the best eligible
    # candidate of each completed THESIS run. ON by default (an owner request); spend is
    # bounded by the per-day cap below, a fresh report is linked instead of re-run, and
    # it needs V3_DURABLE_JOBS_ENABLED (it is recorded as skipped otherwise).
    v3_discovery_auto_report_enabled: bool = True
    # Research depth of the auto-queued job: quick | standard | deep.
    v3_auto_report_mode: str = "standard"
    # At most this many auto-reports are QUEUED per UTC day, across all runs.
    v3_auto_report_max_per_day: int = 5
    # A completed final report newer than this is linked instead of re-researched.
    v3_auto_report_fresh_days: int = 14
    # V3.18.5 — fetch commodity statistics (IMF prices via FRED, USGS Mineral Commodity
    # Summaries) into the macro store and expose them as `get_industry_series`. Public,
    # keyless publishers through the guarded fetcher; off by default like every source.
    v3_commodity_sources_enabled: bool = False
    # How many rounds one decision may have. Two, because the second is the round that
    # demonstrates whether escalation helps and the third has never been shown to.
    v3_escalation_max_rounds: int = 2
    # How many decisions one discovery run may create. A thesis run can return fifty
    # candidates, every one of which can satisfy the per-candidate clauses at once.
    v3_escalation_max_decisions_per_run: int = 5
    # Cumulative USD cap per decision. 0.0 means "no cap configured" — which does NOT
    # mean unlimited: unknown spend blocks escalation on its own (see
    # `escalation/predicates._clause_budget`), so an unpriced platform stops after one
    # round whatever this is set to.
    v3_escalation_cost_cap_usd: float = 0.0

    v3_run_max_model_calls: int = 0
    v3_run_max_model_tokens: int = 0
    v3_run_max_web_searches: int = 0
    v3_run_max_documents: int = 0
    v3_run_max_browser_minutes: float = 0.0
    v3_run_max_wall_seconds: float = 0.0
    v3_run_max_external_cost_usd: float = 0.0
    # ^ These are the OPERATOR'S hard caps, not the run's budget. 0 means "no
    # opinion"; a non-zero value NARROWS whatever the research mode proposes and
    # can never widen it. `max_external_cost_usd` is the one ceiling no mode sets,
    # because money is derived from a price book nobody has filled in and a limit
    # in a unit the platform cannot measure would stop nothing (ADR-052).

    # Unit prices, in USD. Cost is DERIVED from vendor-neutral units so a price
    # change is a config change and historical runs stay comparable. All 0 by
    # default, which yields a cost of NULL — "we do not know what this cost",
    # never "this cost nothing".
    # V3.17.9.2 — PER-VENDOR, PER-CACHE-CLASS rates, because the flat pair below
    # cannot express what providers actually bill. JSON, because the vendor set is not
    # fixed in code and a setting per vendor would need a release to add one:
    #
    #   {"deepseek": {"input_per_million": 0.3,
    #                 "cached_input_per_million": 0.006,
    #                 "output_per_million": 1.2},
    #    "azure_openai": {...}}
    #
    # A vendor absent from the map is UNPRICED, and a run that used it reports a cost of
    # None — never a cost computed at some other vendor's rate. Malformed JSON yields an
    # empty book for the same reason: unknown is better than wrong.
    v3_price_vendor_rates: str = ""
    v3_price_per_million_input_tokens: float = 0.0
    v3_price_per_million_output_tokens: float = 0.0
    v3_price_per_thousand_web_searches: float = 0.0
    v3_price_per_thousand_url_fetches: float = 0.0
    v3_price_per_provider_research_run: float = 0.0
    v3_price_per_thousand_index_queries: float = 0.0
    v3_price_per_browser_minute: float = 0.0

    # ── V3.1: Research Corpus ───────────────────────────────────────────────
    # Master switch for the whole corpus: raw-artifact retention, the document/
    # version records, the parsed representation and corpus search. OFF by
    # default, and with it off nothing in ``app.services.corpus`` issues a query,
    # writes a row or stores a byte — the V2 ingestion path is byte-for-byte
    # unchanged.
    v3_corpus_enabled: bool = False

    # Which artifact store backs raw-byte retention:
    #   "none"       — record lineage, store no bytes. The safe default.
    #   "memory"     — in-process; tests only, never durable.
    #   "local"      — filesystem under ``v3_artifact_store_local_root``.
    #   "azure_blob" — the ``investingbuddy-documents`` container that
    #                  ``infra/azure/modules/storage.bicep`` has provisioned
    #                  (and left empty) since it was written.
    # Defaulting to "none" means turning the corpus on does not by itself start
    # writing bytes anywhere: retention is a second, deliberate decision.
    v3_artifact_store_backend: str = "none"
    # Root directory for the "local" backend. Required when that backend is
    # selected; a relative path is resolved against the process working directory.
    v3_artifact_store_local_root: str = ""
    # Blob account URL (https://<account>.blob.core.windows.net) and container for
    # the "azure_blob" backend. A CONNECTION STRING is deliberately not accepted
    # anywhere: a connection string is a key, and this repository has already had
    # one incident where a too-broad query briefly exposed a real one. Credentials
    # come from managed identity (``DefaultAzureCredential``).
    v3_artifact_store_account_url: str = ""
    v3_artifact_store_container: str = "investingbuddy-documents"
    # Hard ceiling on one stored artifact, so an upstream BUG cannot push an
    # unbounded blob into storage. The fetch layer's streaming cap is
    # ``source_document_extraction_max_bytes`` (35 MB), just below this.
    # (``primary_document_max_download_bytes``, 8 MB, is NOT a fetch cap: it only sets
    # the extractor's honest ``truncated`` flag after the bytes are already held.)
    v3_artifact_max_bytes: int = 32_000_000

    # Days after which a stored artifact's raw BYTES become eligible for deletion.
    # 0 — the default — means NO TTL is recorded, which reads as "no retention
    # policy is configured" and never as "keep forever".
    #
    # OPEN DECISION #12 (raw page and document retention) is USER-owned and still
    # open: bytes indefinitely, bytes with a TTL, or text only. Encoding a default
    # number here would answer it. What ships instead is the primitive — the
    # column, the policy value and an explicit, callable sweep — so the decision
    # can be applied later by changing this setting rather than by a migration.
    # Nothing schedules the sweep; expiry never happens on its own.
    v3_artifact_retention_days: int = 0

    # Per-block character cap when the corpus captures a document's full parsed
    # text. A page of an annual report is a few thousand characters; this bounds a
    # BUG (a parser that returns a whole document as one block), not a policy.
    v3_corpus_max_page_chars: int = 120_000
    # Hard ceiling on pages persisted for one derivation. 0 means "every page the
    # extractor actually opened", which is already bounded upstream by
    # ``primary_document_max_pdf_pages`` (40) plus the targeted supplemental pass
    # (12). Raising THAT cap is what a deferred reprocessing run does (Slice 1.7),
    # from the retained raw bytes and off the live request path.
    v3_corpus_max_pages_persisted: int = 0

    # Chunking, in CHARACTERS rather than tokens: a character count is exact and
    # model-independent, where every token estimate is a different vendor's guess.
    #
    # The chunker is structural first — it never crosses a section boundary,
    # prefers to break at a page boundary and then at a paragraph boundary — so
    # these are the sizes it aims for, not a fixed window it imposes. There is
    # deliberately no overlap setting: overlap is the patch for fixed-width
    # splitting cutting through meaning, and a chunker that breaks at paragraph
    # boundaries does not need it. Two chunks sharing a sentence would produce two
    # hits for one piece of evidence and a citation that could name either.
    v3_corpus_chunk_target_chars: int = 1_200
    v3_corpus_chunk_max_chars: int = 2_000
    # Below this, a page boundary is not yet worth taking as a break: a chunk that
    # short is not worth citing on its own.
    v3_corpus_chunk_min_chars: int = 300

    # ── V3.4 Slice 4.9: the production search backend (ADR-047 / ADR-053) ───
    # "memory" | "postgres". Default "memory" so nothing reroutes by upgrade —
    # switching a running system's retrieval is a behaviour change on a live path
    # and gets the same treatment as every other V3 flag. An unknown name RAISES;
    # falling back would look like a working search that forgets everything.
    v3_search_backend: str = "memory"
    # The semantic leg. OFF, and it is not merely unconfigured: `pgvector` is not
    # installed on the PostgreSQL this project runs, so without it the semantic
    # leg is a bounded RERANK of the lexical candidates rather than a
    # nearest-neighbour search (ADR-053). The lexical leg is independent of this
    # and is the production path.
    v3_corpus_semantic_search_enabled: bool = False
    # How many filtered rows the semantic leg may score without a vector index. A
    # bound on a Python loop, not a quality knob.
    v3_corpus_semantic_candidate_limit: int = 500
    # Which model produced the stored embeddings. EMPTY means none is configured,
    # and an embedding may not be stored without it: two models' vectors share a
    # dimension and nothing else, so comparing across them returns a number that
    # means nothing and raises nothing.
    v3_corpus_embedding_model: str = ""

    # ── V3.1: reprocessing (the "deep" extraction profile) ──────────────────
    # How many PDF pages a REPROCESSING run may open, from the retained raw bytes
    # and off the live request path. 0 — the default — means no deep profile is
    # configured and reprocessing runs under the same caps as the live path.
    #
    # This is deliberately separate from ``primary_document_max_pdf_pages`` (40)
    # rather than a raise of it. That setting is bounded by the deployed gunicorn
    # worker timeout, and the two drifted apart once and cost six live outages;
    # raising it would put every request back under that risk. A reprocessing run
    # has no request waiting on it and no worker heartbeat at stake, so it can read
    # the whole document — which is the entire reason the raw bytes are retained.
    #
    # The pages a parse was allowed to open are part of what the parse IS, so a
    # deep run is a SEPARATE derivation (``extraction_profile``) rather than an
    # overwrite of the live one.
    v3_corpus_reprocess_max_pdf_pages: int = 0
    # Wall-clock budget for one deep extraction. Generous on purpose: nothing is
    # waiting. Never consulted on the live path.
    v3_corpus_reprocess_timeout_seconds: int = 600

    # ── V3.2: Entity master ─────────────────────────────────────────────────
    # Master switch for legal-entity / security / listing identity. OFF by
    # default, and with it off every writer and reader in
    # ``app.services.entities.master`` returns None (or an empty list) WITHOUT
    # issuing a query — the same contract ``v3_corpus_enabled`` has. ``companies``
    # is untouched by this phase either way, so the V2 identity path is
    # byte-for-byte unchanged.
    #
    # Deprecation plan: removed once slice 2.2's backfill is validated and
    # ``companies.legal_entity_id`` is populated for every row. A flag exists to
    # make a migration safe, not to become a permanent configuration.
    v3_entity_master_enabled: bool = False

    # Provider-neutral universe generation (V3.2 Slice 2.5). OFF by default, and
    # with it off ``build_universe`` in ``market_universe_builder`` is the universe
    # exactly as it is today — the V2 discovery path is byte-for-byte unchanged.
    #
    # With it on, the curated theme registry becomes ONE source among several rather
    # than the definition of the universe, candidates are de-duplicated by LISTING
    # identity instead of by ticker string, and every member records which provider
    # supplied it.
    #
    # ``HARD_MAX_UNIVERSE_SIZE`` (50) remains the absolute ceiling either way. A
    # research run is 261-451s, so an uncontrolled universe is not a slow feature,
    # it is an outage.
    v3_universe_providers_enabled: bool = False
    # V3.20 slice 1.3: re-read the exchange's own market cap at ANALYSIS time for the
    # report's size check (market caps move between discovery and research). Off = the
    # discovery snapshot is used, dated and flagged when older than 30 days.
    v3_size_recheck_enabled: bool = True

    # V3.20 slice 1.5 (live finding 2026-11-22): a US domestic filer's market cap from its
    # own cover-page share count × a dated EODHD close, preferred to the 10-K public float
    # (a lower bound that can never place a company UNDER the size ceiling). Without it,
    # every US small cap ended "size unverified" unless a web page stated its cap. Off =
    # the float floor only, as before. Needs EODHD_API_KEY; without one nothing changes.
    v3_discovery_shares_x_price_enabled: bool = True
    # V3.21 acceptance (run 09567859): a thesis that asks for growth gets a verified
    # revenue_pair from a US filer's own annual XBRL (data.sec.gov companyconcept, at most
    # three small reads per candidate) when nothing else verified growth. Off = unknown.
    v3_discovery_sec_revenue_growth_enabled: bool = True
    # V3.21.1b (ADR-115, live finding 2026-11-22): a US SEC filer whose own website gave no
    # verified exposure statement has its latest 10-K (or 20-F) "Item 1. Business" section
    # read from EDGAR (data.sec.gov + www.sec.gov only, first 3 MB, one filing per issuer,
    # cached per CIK per day) as T1 exposure evidence for the segment check. Off = issuer
    # pages and web evidence only, as before.
    v3_discovery_sec_business_exposure_enabled: bool = True

    # V3.20 slice 2.2: GLEIF Level 2 (direct / ultimate parent, reporting exceptions) is
    # looked up for the company's verified LEI during research and written to the
    # relationship graph. CC0, free, no key; ~4 requests per company. Needs the entity
    # master (V3_ENTITY_MASTER_ENABLED).
    v3_gleif_parents_enabled: bool = True
    # When the entity master holds no LEI for the company, ask GLEIF for one by EXACT
    # legal name through the gated identifier promotion (an ambiguous or partial name
    # match is withheld, never guessed). Off = only an LEI already on file is used.
    v3_gleif_lei_promotion_enabled: bool = True
    # V3.20 slice 2.3: for an SEC registrant, research reads the latest 10-K Exhibit 21
    # (20-F Exhibit 8) subsidiary list and the newest structured Schedule 13D/13G filings
    # (≤ 12, XML since 2024-12) into the relationship graph. Free, ~15 EDGAR requests.
    v3_sec_relationships_enabled: bool = True
    # V3.20 slice 2.4: inside that step, the newest 10-K's inline XBRL is read ONCE per
    # filing for customer concentration (ConcentrationRiskPercentage1 × MajorCustomersAxis)
    # → supplier_of edges with % of revenue / receivables. One 2–15 MB download per 10-K.
    v3_xbrl_concentration_enabled: bool = True
    # V3.20 slice 2.5: research reads ONE unread held primary document per run (annual
    # report / filing first) with the investigator-slot model for named customers,
    # suppliers, offtakers and framework partners. Every claim must pass the verbatim,
    # figure, role, framing, ADR-083 attribution and period gates before an edge is
    # written. One model call per run when an unread document exists; none otherwise.
    v3_text_counterparties_enabled: bool = True
    # V3.20 slice 3.4: the report's "Passive ownership" block, read from the stored
    # N-PORT aggregates (offline ingest, scripts/ingest_nport.py). One SEC request (the
    # cover-page share count) per report, and only when a US-registered fund holds it.
    v3_passive_ownership_enabled: bool = True
    # V3.20 slice 3.6: show the ETF sponsors' daily holdings files (offline ingest,
    # scripts/ingest_issuer_holdings.py; private use, own risk — D8) beside N-PORT: US
    # funds as dated figures never added to N-PORT totals, UCITS funds listed separately.
    # Turn OFF before any public launch unless the files are licensed.
    v3_issuer_holdings_enabled: bool = True
    # V3.20 slice 4.1: quarterly revenue and diluted EPS per fiscal quarter from SEC XBRL
    # (companyconcept + submissions; ~6 requests per SEC filer per run) into
    # earnings_results. Non-SEC issuers are skipped (state no_cik).
    v3_earnings_actuals_enabled: bool = True
    # V3.20 slice 4.3: compare ledger guidance findings (statement_kind=guidance) with the
    # stored actuals and write earnings_results.guidance_* / vs_guidance. No external call.
    v3_earnings_guidance_enabled: bool = True
    # V3.20 slice 4.2: Alpha Vantage EARNINGS + EARNINGS_ESTIMATES snapshots into
    # consensus_snapshots (2 calls per US-listed company per UTC day; free-tier budget 25
    # calls/day counted in vendor_api_calls). Private use only (ADR-097, registry
    # ``alpha_vantage``). With no key the step makes no call (state no_api_key).
    v3_consensus_snapshots_enabled: bool = True
    # V3.20 slice 4.4: fill earnings_results consensus / surprise columns from dated
    # pre-report snapshots and add the "Earnings track record" block to the report
    # (financial_capacity section). No external call.
    v3_earnings_track_record_enabled: bool = True
    # V3.20 slice 5.2: classify the company into the electricity taxonomy's layers from
    # its held description and segment revenue facts, and add the "Electricity layers"
    # block to the report (business_model section). No external call.
    v3_electricity_classifier_enabled: bool = True
    # V3.21 slice 21.5 (ADR-112): give each certificate in the real-asset block a
    # verification state (issuer_claim / third_party_corroborated / body_unrecognised /
    # unverified) against the STL members list and a curated list of labs, and add the
    # "Qualification evidence" block (competitive_position section). Reads held documents;
    # refreshes the STL members page at most monthly (one GET, stl-liaison.org); with
    # V3_WEB_SEARCH_ENABLED, at most 5 body-host searches per run. Off -> report unchanged.
    v3_certification_bodies_enabled: bool = True
    # V3.21 slice 21.7 (ADR-114): the research coverage index (migration 064). Weekly
    # periodic task ``research_coverage_refresh`` reads Edison Group's public sitemap
    # (robots checked, host pinned, one GET); the report gains
    # evidence_quality_and_gaps.independent_research and the obscurity score gains
    # ``independent_research_coverage``. With V3_WEB_SEARCH_ENABLED, at most one
    # host-restricted search per company per 30 days (Redeye, Research Tree, mwb
    # research). Off -> no task, report and obscurity block unchanged.
    v3_research_coverage_enabled: bool = True
    # V3.20 slice 6.3: the obscurity score block (valuation_context section) from held
    # data — analyst count, N-PORT passive %, theme-fund holders, sector mis-tag, filing
    # language. No external call unless the news-volume component is switched on.
    v3_obscurity_score_enabled: bool = True
    # V3.20 slice 6.3: add GDELT's English article count (3-month window) as a component.
    # One GDELT DOC API call per company research run. Off by default.
    v3_obscurity_news_volume_enabled: bool = False
    # V3.20 slice 6.2: label the titles of the company's held primary disclosures with the
    # report schema's event_trigger vocabulary (growth_and_catalysts "Change events"
    # block). No external call.
    v3_change_events_enabled: bool = True
    # V3.20 slice 6.2: read the issuer's SEC Form 4 filings (submissions + up to 40 raw
    # XML documents, research User-Agent, SEC rate limiter) and detect open-market
    # insider purchase clusters (>= 3 insiders within 30 days). Needs a CIK.
    v3_insider_clusters_enabled: bool = True
    # V3.20 slice 6.4: record every name a discovery run evaluates in ``discovery_seen``
    # (and stamp it when company research runs). Bookkeeping only.
    v3_discovery_seen_enabled: bool = True
    # V3.20 slice 6.4: hold back from the shortlist a name researched within the window
    # unless a held disclosure carries a change event newer than that research.
    v3_discovery_novelty_gate_enabled: bool = True
    v3_discovery_novelty_window_days: int = 90
    # V3.20 slice 6.4: at most N shortlisted names per electricity layer x driver x
    # regime before the rest move behind (reorders, never shrinks). 0 = off. Names with
    # no electricity-layer hint are never moved.
    v3_discovery_diversity_max_per_cell: int = 2
    # V3.21.11 (ADR-121): one more model-recall call per query whose answer named fewer
    # than 8 matching companies, without the names already given.
    v3_discovery_recall_followup_enabled: bool = True
    # V3.20 slice 8.1: enterprise value (dated market cap + filed net debt, same currency,
    # no FX) and EV/EBIT, EV per capacity unit (valuation_context section). No external
    # call: the market cap is the run's own analysis-time observation.
    v3_enterprise_value_enabled: bool = True
    # V3.20 slice 8.1: without a thesis observation, re-read the exchange's market cap for
    # the EV block (one exchange-directory read). Off by default.
    v3_enterprise_value_recheck_enabled: bool = False
    # V3.21.9 (ADR-118): with no filed "total debt" fact, take net-debt inputs from the
    # SEC normaliser's annual record (total debt incl. convertible notes, and cash).
    v3_enterprise_value_sec_debt_enabled: bool = True
    # V3.21.13 (ADR-123): read the newest earnings release (8-K Item 2.02, exhibit 99.1)
    # with the core filings; read the held filings' key passages before the Council
    # (at most eleven model calls); newest quarter + trailing twelve months from XBRL.
    v3_results_release_enabled: bool = True
    v3_held_reading_enabled: bool = True
    v3_latest_period_enabled: bool = True
    # V3.21.14 (ADR-125): a few model calls propose which findings answer an open
    # gap; each proposal is checked deterministically before the gap closes.
    v3_gap_answers_enabled: bool = True
    # V3.21.9 (ADR-118): link the researched company to the entity master (same rules as
    # the operator backfill, this one row only) before the SEC identity step.
    v3_research_entity_link_enabled: bool = True
    # V3.20 slice 9.1: write one comparable-set record per completed research run
    # (``company_research_records``, migration 053), read from the report's own blocks.
    v3_research_records_enabled: bool = True
    # V3.20 slice 8.2: "Layer peers" block (valuation_context) — the newest research record
    # of every other company in the subject's electricity layer. No external call.
    v3_layer_peers_enabled: bool = True
    # V3.23 (ADR-133): the investor brief block (professional_research.investor_brief).
    # Competitors from the 10-K "Competition" passage; model recall verified by the SEC's
    # directory and industry group; the relative-valuation table; five checked paragraphs.
    # Off until the staging acceptance; the admin "Rebuild brief" action uses them too.
    v3_competitor_set_enabled: bool = False
    v3_competitor_recall_enabled: bool = False
    v3_relative_valuation_enabled: bool = False
    v3_brief_narrative_enabled: bool = False
    # Fresh peer-close reads per UTC day (Massive, else EODHD); a cached close is free.
    v3_relative_valuation_peer_price_daily_calls: int = 60
    # V3.20 slice 8.3: "Precedent transactions" block (valuation_context) — admin-APPROVED
    # deals in the subject's electricity layer (``precedent_transactions``, migration 056),
    # and, with at least three on an EV basis, a precedent EV/EBIT method for the engine.
    # A database read only; an empty table leaves every report unchanged.
    v3_precedent_transactions_enabled: bool = True
    # V3.20 slice 7.1: ENTSO-E TYNDP 2026 project portfolio in ``grid_capex_plans``
    # (migration 057). ENTSO-E's site terms allow downloads for non-commercial, personal
    # use only (owner decision 2026-11-16: private use, OFF by default). Gates both the
    # operator ingest (scripts/ingest_grid_plans.py) and every read of its rows.
    v3_grid_plans_entsoe_enabled: bool = False
    # V3.20 slice 7.2: AEMO NEM Transmission Augmentation Information (AEMO copyright
    # permissions: any purpose, with attribution) and Berkeley Lab "Queued Up" (CC BY 4.0,
    # attribution LBNL + GridTracker) in ``grid_capex_plans``. Operator ingest only.
    v3_grid_plans_aemo_enabled: bool = True
    v3_grid_plans_lbl_enabled: bool = True
    # V3.20 slice 7.4: NESO Transmission Entry Capacity register (NESO Open Data Licence,
    # attribution "Supported by National Energy SO Open Data"). Operator ingest only.
    v3_grid_plans_neso_enabled: bool = True
    # V3.20 slice 11.5: OCCTO's aggregation of Japan's supply plans, chapter 4 main
    # transmission lines and substations (OCCTO copyright page: free use with the source
    # credited and edits marked). Operator ingest only.
    v3_grid_plans_occto_enabled: bool = True
    # V3.20 slice 11.5: CEA's monthly reports of India's under-construction transmission
    # projects (TBCB and RTM). CEA's website policy requires prior permission to reproduce;
    # none has been sought, so private use only and OFF by default (ADR-104).
    v3_grid_plans_cea_enabled: bool = False
    # V3.20 slice 11.1: the Taiwan Stock Exchange's open-data company and closing-price
    # files as an official exchange directory (listing verification + market cap =
    # issued shares × close). Open Government Data License v1.0 (any use, attribution).
    v3_directory_twse_enabled: bool = True
    # V3.20 slice 11.4: TWSE material announcements (重大訊息) from the OpenAPI open-data
    # feed t187ap04_L (Open Government Data License v1.0; attribution). The feed covers
    # one announcement day, so its rows are HELD (twse_material_announcements, migration
    # 061) by research runs and scripts/twse_material_refresh.py; a TWSE company's
    # disclosure listing reads the held rows. Needs V3_DIRECTORY_TWSE_ENABLED (identity).
    v3_twse_material_info_enabled: bool = True
    # V3.20 slice 10.1: the parallel English corpus (spec §3.12). Held non-English
    # document chunks are machine-translated (Azure OpenAI; operator job
    # scripts/translate_corpus.py) into research_chunk_translations, and corpus search
    # also matches the English text — citations and figure checks stay on the original.
    # Slice 10.2 turns it on: search, agent hits and the report's translated citations
    # read the held translations. Nothing schedules the translation job, so on its own
    # this spends nothing; the operator script is what calls Azure OpenAI.
    v3_translation_enabled: bool = True
    v3_translation_max_chunks_per_document: int = 400
    # V3.20 slice 7.3: "Demand triangulation" (business_model) — do the named customers
    # publish active grid projects in the subject's technology? A read of the held grid
    # plans (enabled sources only); None for a company outside the electricity stack.
    v3_demand_triangulation_enabled: bool = True
    # V3.20 slice 8.4: "What today's price implies" block (valuation_context) — peer
    # position, implied margin at the peer median, implied perpetual growth on a named
    # discount-rate grid, observed discount characteristics. Filed facts only; no call.
    v3_market_implied_enabled: bool = True
    # V3.20 slice 8.5: "Financial depth" block (financial_capacity) — debt maturity ladder,
    # diluted share series, contract assets/liabilities from SEC XBRL (nine companyconcept
    # reads per company with a CIK; research User-Agent, SEC rate limiter).
    v3_financial_depth_enabled: bool = True
    # V3.20 slice 9.2 (ADR-098): the eight-pillar rubric and the computed verdict
    # (PASS / WATCHLIST / SHORTLIST) at ``professional_research.verdict``. Deterministic;
    # no call. Off by default: it is an investment-research opinion, private use only.
    v3_research_verdict_enabled: bool = False
    # V3.20 slice 8.6 wiring (ADR-099): the deterministic valuation engine on this run's
    # cited blocks → ``professional_research.valuation`` (a per-share range beside a dated
    # price). Off by default: an investment-research opinion, private use only.
    v3_valuation_engine_enabled: bool = False
    # Fetch the newest FRED DGS10 observation (one CSV read, no key) as the cited USD
    # risk-free rate. Read only when the engine is on.
    v3_valuation_risk_free_fetch_enabled: bool = True
    # The equity risk premium, entered by the owner WITH its publication, as JSON:
    # {"value": 0.045, "source_url": "https://…", "as_of": "2026-11-01"}. Empty (the
    # default) leaves the DCF ``insufficient_evidence``: no ERP is ever made up.
    v3_equity_risk_premium_json: str = ""
    # V3.20 slice 9.3: the report's mandatory ``self_critique`` (bear case, weakest links,
    # data-quality warnings, disconfirming search), assembled from the Red Team round and
    # the report's own adverse evidence. Deterministic; no call.
    v3_self_critique_enabled: bool = True
    # Credential. `repr=False` and listed in CREDENTIAL_SETTING_FIELDS. Consumer:
    # ``integrations/alpha_vantage.py`` (query parameter ``apikey``; never stored — every
    # recorded URL omits it). Key Vault reference in a deployed environment.
    alpha_vantage_api_key: str = Field(default="", repr=False)

    # ── V3.3: Agent tools ───────────────────────────────────────────────────
    # Master switch for the agent tool surface. OFF by default, and with it off
    # ``ToolSession.call`` refuses every tool with reason ``disabled`` — recorded,
    # not silent, because "the tooling was off" is a real explanation for a thin
    # run and a missing row is not.
    #
    # Nothing is wired to an agent in slice 3.1: the flag exists so the surface can
    # be exercised in tests and validated before any live path reaches it.
    v3_agent_tools_enabled: bool = False

    # ── V3.4: Provider runtime ──────────────────────────────────────────────
    # Master switch for the multi-provider runtime. OFF by default; with it off no
    # provider is consulted and the platform behaves exactly as it does today.
    v3_provider_runtime_enabled: bool = False

    # Model ROUTING SLOTS. Domain logic names a slot, never a model — `gpt-5.6-sol`
    # will not be the strongest synthesis model for long, and a codebase with its
    # name in a council prompt has hard-coded a vendor's release schedule.
    #
    # Every slot defaults to EMPTY, which means "unassigned" and degrades to the
    # deterministic path. Which model fills each is OPEN DECISION #5, user-owned,
    # and its own recommendation notes that absolute cost is small (~$0.19/report
    # for a cheap-analyst/strong-Chair split) so the decision is about rate-limit
    # headroom rather than the bill. Guessing a default would answer a question
    # asked of somebody else.
    v3_model_slot_classification_model: str = ""
    v3_model_slot_cheap_research_model: str = ""
    v3_model_slot_document_reasoning_model: str = ""
    v3_model_slot_research_director_model: str = ""
    # Prefer a DIFFERENT vendor here: a model challenging its own family's output
    # shares its blind spots, which is most of what a Red Team is for (#7).
    v3_model_slot_red_team_model: str = ""
    v3_model_slot_chair_model: str = ""
    v3_model_slot_deep_research_provider: str = ""
    v3_model_slot_translation_model: str = ""

    # ── DeepSeek: the PRIMARY external research provider (ADR-048/049) ───────
    # Approved on pay-as-you-go usage. NEVER hardcode a key; load from Azure Key
    # Vault in a deployed environment.
    deepseek_api_key: str = Field(default="", repr=False)
    # A SERVED model name, verified against `GET /models` on 2026-09-06. The previous
    # default, `deepseek-chat`, came from documentation and is not served: both
    # endpoints accept it with a 200 and silently answer as `deepseek-v4-flash`, so
    # every cost attribution and every benchmark naming it was recording a model that
    # never ran. Served: deepseek-v4-flash, deepseek-v4-pro, deepseek-v4-flash-vision-exp.
    deepseek_model: str = "deepseek-v4-flash"
    deepseek_base_url: str = "https://api.deepseek.com"
    # The builtin web-search tool on POST /responses, verified live 2026-09-06.
    # Still configurable — a vendor may rename a builtin — but no longer a guess.
    deepseek_search_tool_name: str = "web_search"
    # The output-token ceiling for ONE search request. It bounds what the model WRITES:
    # pages it opens come back as INPUT tokens, which no request parameter bounds, and
    # that is where most of an observed ~41k-token request went. `max_tool_calls` is
    # accepted and ignored (sending 1 still made two calls), so the timeout is the only
    # other control the API honours. See `app.integrations.deepseek.transport`.
    deepseek_search_max_output_tokens: int = 4000
    # Server-side web search. Verified to EXIST as of V3.11.1.2 — and still OFF by
    # default, because a verified capability is not the same as a decision to spend on
    # it. A credential is not consent; neither is a working endpoint.
    v3_deepseek_search_enabled: bool = False
    # Seconds one external investigation (``search_web``, discovery leads, issuer
    # screening) may take. Read directly by ``agent_tools/external.py``,
    # ``discovery/leads.py`` and ``discovery/screening.py``; the provider clamps it to
    # [10, 300]. It was read via ``getattr(..., 180)`` for months without ever being
    # defined, so an operator setting it had no effect on a documented knob (W0).
    v3_external_search_timeout_seconds: int = 180

    # ── Open-web research W1: the web search provider (spec §8, §26.2) ───────
    # Master switch for ANY call to a web search provider. Consumer:
    # ``services/web_research/search.py``. Off → state ``web_search_disabled`` and no
    # row, no socket.
    v3_web_search_enabled: bool = False
    #: Discovery Path B search quality: a bounded candidate-specific query family for
    #: listing-verified leads that no regulated or official document tied to the theme.
    #: A kill switch for its (small, capped) search spend.
    v3_discovery_candidate_evidence_enabled: bool = True
    # ``none`` | ``fake`` | ``tavily``. Consumer: ``integrations/search``'s factory.
    # DeepSeek is deliberately NOT a value here (spec §8.2): an unknown value is
    # reported as unavailable, never mapped to some other provider.
    v3_web_search_provider: str = "none"
    # Platform-wide cap on search calls per UTC day, counted from
    # ``web_search_queries`` rows (failed calls included). Consumer:
    # ``services/web_research/budget.py``. 0 means no calls at all, not unbounded.
    v3_web_search_max_queries_per_day: int = 300
    # Credential. `repr=False` and listed in CREDENTIAL_SETTING_FIELDS. Consumer:
    # ``integrations/search/tavily.py``. Key Vault reference in a deployed environment.
    tavily_api_key: str = Field(default="", repr=False)
    # Only ``https://api.tavily.com`` is accepted by the adapter's host allowlist; any
    # other value makes the provider refuse to call out (``host_not_allowed``).
    tavily_base_url: str = "https://api.tavily.com"

    # ── Open-web research W2: the open-web fetch policy (spec §9.2, §26.2) ───
    # Master switch for fetching NON-allowlisted hosts. The ONLY consumer is
    # ``services/web_research/fetch.py``: off → refusal ``web_fetch_disabled``, no
    # socket, no row. Allowlisted connector fetches are unaffected either way.
    v3_web_fetch_enabled: bool = False

    # ── Open-web research W3: web documents into the Research Corpus (spec §10, §12) ─
    # Master switch for writing fetched web pages / PDFs into the corpus. The ONLY
    # consumer is ``services/web_research/ingest.py``: off → ``web_ingest_disabled``, no
    # extraction, no row. Also needs ``V3_CORPUS_ENABLED`` (the corpus itself).
    v3_web_corpus_ingest_enabled: bool = False
    # Worker processes for untrusted web extraction (HTML/PDF parsing runs OUT of the
    # API process, with a hard kill timeout — threat model FILE-07). 1 on B1-class
    # hosts. Consumer: ``services/web_research/pool.py``.
    v3_web_extraction_workers: int = 1
    # Address-space limit of each extraction worker (RLIMIT_AS; enforced on Linux), so a
    # decompression bomb ends the worker rather than the instance. Consumer:
    # ``services/web_research/pool.py``.
    v3_web_extraction_memory_mb: int = 768
    # Hard kill timeouts for one extraction inside the pool (spec §10.1/§10.2). A
    # worker still running at the deadline is killed and the document is recorded
    # ``extraction_failed`` / ``extraction_timeout``. Consumer: ``web_research/ingest.py``.
    v3_web_html_extraction_timeout_seconds: int = 20
    v3_web_pdf_extraction_timeout_seconds: int = 120
    # Raw-byte retention for web documents whose ``use_constraint`` is ``unknown``
    # (decision U4: a 30-day TTL). Documents with a known constraint use
    # ``V3_ARTIFACT_RETENTION_DAYS`` as before; the global default is unchanged.
    # Consumer: ``services/web_research/ingest.py``. 0 = no TTL configured.
    v3_web_artifact_retention_days: int = 30

    # ── Open-web research W5: company research uses live multi-query web search ──
    # Master switch for the company web stage (``ensure_web_context``) and for the
    # Investigator's ``search_web`` external rung on the configured search provider.
    # The ONLY consumers are ``services/web_research/stage.py`` (the stage) and
    # ``services/agent_tools/external.py`` (tool registration). Off (default): no
    # query, no fetch, no row, and the pipeline behaves exactly as before. The stage
    # still needs ``V3_WEB_SEARCH_ENABLED`` (+ a provider), ``V3_WEB_FETCH_ENABLED``
    # and — to put documents in the corpus — ``V3_WEB_CORPUS_INGEST_ENABLED``.
    v3_company_web_research_enabled: bool = False

    # ── Open-web research W6b: Discovery uses live web search ───────────────────
    # Wave 1 of the open-web Discovery flow (spec §4.4, §6): planned queries ->
    # REAL search -> entity extraction from fetched pages -> official listing
    # verification -> theme-relevance evidence -> admission (A1-A4). The ONLY consumer
    # is ``services/discovery/pipeline.py`` (``run_dynamic_stage``). Off (default):
    # Discovery is byte-identical to V3.19 (no query, no fetch, no row, no key). On, it
    # still needs ``V3_DYNAMIC_DISCOVERY_ENABLED``, ``V3_WEB_SEARCH_ENABLED`` (+ a
    # provider) and ``V3_WEB_FETCH_ENABLED``; with search unavailable the run falls back
    # to V3.19 recall + directories, labelled ``model_recall`` — never ``search``.
    v3_discovery_web_search_enabled: bool = False
    # ``standard`` (24 queries) | ``deep`` (48), spec §19.1. Consumer:
    # ``services/web_research/discovery_stage.py``. An unknown value means ``standard``.
    v3_discovery_web_depth: str = "standard"

    # ── Open-web research W7: the bounded follow-up research loop ────────────
    # Adds a WEB rung to the Director's acquisition ladder: an open, closable gap whose
    # field a web search could plausibly answer gets targeted GAP queries (generic
    # wording, never an issuer name from a page), fetched and ingested like the W5
    # stage, then re-read by the specialist; plus one RISK "challenge wave" feeding the
    # Red Team with fetched evidence. Bounded by the mode's round limit, the "followup"
    # web budget profile (<=6 queries, <=12 fetches, <=3 PDFs per round) and the run's
    # operator/daily caps; stops on answered / saturation / budget / rounds / wall.
    # The ONLY consumer is the Director loop wiring in ``services/pipeline/v3_pipeline.py``
    # (it builds ``services/web_research/followup.WebFollowup`` and passes it to
    # ``services/director/loop.run_investigation``). Needs V3_COMPANY_WEB_RESEARCH_ENABLED,
    # V3_WEB_SEARCH_ENABLED (+ provider) and V3_WEB_FETCH_ENABLED. Off (default): the
    # Director plans, loop and Red Team input are byte-identical to W6b.
    v3_web_followup_enabled: bool = False

    # ── Real OCR: Azure Document Intelligence (Phase 32A Slice 5B.2) ─────────
    # Only ever consulted when ``primary_document_ocr_enabled`` (Slice 5,
    # default False) is also True. With the endpoint left empty (the default),
    # ``get_ocr_provider()`` falls back to ``NoOpOcrProvider`` even if the flag
    # is on — this lets the flag be flipped safely before the Azure resource
    # is provisioned. Never hardcode. Load from Azure Key Vault in
    # staging/production; managed identity (``DefaultAzureCredential``) is
    # preferred over the API key when both are unset/set respectively.
    azure_document_intelligence_endpoint: str = ""
    azure_document_intelligence_api_key: str = Field(default="", repr=False)
    # Hard cap for ONE OCR call (submit + poll), carved OUT OF — never added on
    # top of — ``primary_document_total_timeout_seconds`` (45s).
    primary_document_ocr_timeout_seconds: int = 20
    # Fixed poll interval (seconds) for the Azure long-running-operation status
    # check. Injectable in tests so nothing really sleeps.
    primary_document_ocr_poll_interval_seconds: float = 1.0
    # Cross-document cap on how many documents may go through OCR in a single
    # report-generation request. Smaller than ``primary_document_max_docs_per_issuer``
    # (3) because OCR is materially more expensive than native extraction.
    primary_document_max_ocr_documents_per_run: int = 2
    # Bounded retry count for a single transient (429 / 5xx) OCR failure.
    # Never unbounded — mirrors the ``_INDEX_ATTEMPTS_PER_DOCUMENT`` pattern.
    primary_document_ocr_max_retries: int = 1
    # Below this confidence [0..1], OCR excerpts are retained as bounded
    # evidence but never become validated-fact candidates.
    primary_document_ocr_min_confidence: float = 0.4


settings = Settings()
