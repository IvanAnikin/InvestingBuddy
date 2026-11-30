# Database Schema

## Status: Phase 16 — Final Report Generator columns added (reports table)

---

## Database

```
Engine:     PostgreSQL 16
ORM:        SQLAlchemy async (2.0+)
Migrations: Alembic
Local:      Docker container (docker-compose.yml)
Production: Azure Database for PostgreSQL Flexible Server
```

Connection string format (async driver):
```
postgresql+psycopg://user:password@host:5432/investingbuddy
```

---

## Running Migrations

```bash
cd apps/api
source .venv/bin/activate

alembic upgrade head       # apply all pending migrations
alembic downgrade -1       # roll back one migration
alembic history            # show migration history
alembic current            # show current migration

# generate migration from model changes
alembic revision --autogenerate -m "short description"
```

---

## Applied Migrations

| Revision | File | Tables / Columns Changed |
|---|---|---|
| 001 | `001_add_initial_tables.py` | creates companies, agent_runs, agent_steps, reports |
| 002 | `002_add_sources_and_citations.py` | creates sources, citations |
| 003 | `003_add_citation_provenance_fields.py` | adds field_path, source_tier, data_quality to citations |
| 004 | `004_add_review_workflow.py` | adds review_status, reviewed_at, reviewer_note, review_decision_reason, human_review_required, approved_by, rejected_by to reports; creates report_review_events |
| 005 | `005_add_financial_snapshots.py` | creates company_financial_snapshots (JSONB snapshot storage with SHA-256 dedup hash, FK to companies and agent_runs) |
| 006 | `006_add_discovery_screener.py` | creates screening_universes, screening_runs, screening_candidates (Phase 14 company discovery funnel) |
| 007 | `007_add_scorecards.py` | creates scorecards (Phase 15 multi-dimension research attractiveness scoring) |
| 008 | `008_add_final_report_fields.py` | adds `final_report_version`, `safety_validation_json`, `schema_validation_json`, `source_summary_json`, `scorecard_id` to reports (Phase 16 Final Report Generator) |
| 009 | `009_add_backtesting_tables.py` | creates `backtest_runs`, `backtest_results`, `thesis_tracking_events` (Phase 22 Judge + Backtesting Framework) |
| 010 | `010_add_market_discovery.py` | creates `discovery_runs`, `discovery_candidates` (Phase 25 Real Market Candidate Discovery) |
| 011 | `011_add_thesis_discovery.py` | adds thesis columns to `discovery_runs` (`mode`, `thesis_text`, `parsed_thesis_json`, `universe_json`) + `discovery_candidates` (`thesis_relevance_score`, `combined_internal_score`, `thesis_match_json`) (Phase 27 Thesis-to-Universe Discovery) |
| 012 | `012_add_report_company_id.py` | adds `company_id` (UUID FK → companies.id, SET NULL) + index `ix_reports_company_id` to `reports` (Phase 32A hotfix — company-scoped `from-company` final-report selection) |
| 013 | `013_add_extracted_documents.py` | creates `extracted_documents`, `extracted_facts` (Phase 32A Slice 5A primary-document ingestion). Reversible, additive, backfill-free. **APPLIED on staging 2026-08-04** — Slice 5A CLOSED + STAGING-VALIDATED (`354a5ba`). |
| 014 | `014_add_document_ingestion_attempts.py` | creates `document_ingestion_attempts` — one honest row per primary-document ingestion attempt, **including the failed ones** (Phase 32A Slice 5B.1). Reversible, additive, backfill-free. **APPLIED + verified on staging 2026-08-05** — Slice 5B.1 CLOSED + STAGING-VALIDATED. |
| 015 | `015_add_field_review.py` | creates `field_review_runs`, `field_review_candidate_summaries` — the Deep Field Review, a COMPARATIVE council over the already-completed analyses of 2+ candidates from one discovery run (Phase 32A Slice 6D). Reversible, additive, backfill-free. **APPLIED + schema-verified on staging 2026-08-10** (`alembic current` = `015`, head) — Slice 6D CLOSED + STAGING-VALIDATED (PR #91 `dee5998` + hotfix PR #96 `b2aa1be`). |
| 016 | `016_add_extracted_document_pipeline_version.py` | adds a single nullable `pipeline_version` INTEGER column to `extracted_documents` (Phase 32A corrective, Problem B — derived-fact cache versioning). Existing rows are left NULL (treated as legacy/stale, never assumed compatible with the current parser/validator). Reversible, additive, backfill-free. |
| 017 | `017_add_extracted_fact_is_active.py` | adds a NOT NULL `is_active` BOOLEAN column (server default `true`) + index `ix_extracted_facts_document_active` to `extracted_facts` (Phase 32A corrective — active-vs-historical fact semantics, closing the MC table-loss regression where a partial revalidation had no honest way to supersede a document's prior fact set). Existing rows backfill to `true` (unchanged current behaviour). Reversible, additive. |
| 018 | `018_add_extracted_fact_scope.py` | adds three nullable columns `scope_type` / `scope_name` / `scope_key` + index `ix_extracted_facts_document_scope` to `extracted_facts` (private-use readiness PR-A — PERSIST FACT SCOPE). `ValidatedFact.scope` existed only in memory: the writer dropped it and the cache-reuse rebuild defaulted it to `None`, so a reused document handed the report layer segment facts with no scope — and an absent scope is the pipeline's implicit "this is the Group figure" convention. **Backfill: none.** No pre-existing row carries a recoverable scope signal, so every one stays NULL — unknown remains unknown; guessing `group` would manufacture the exact false Group attribution the column prevents. Reversible, additive, non-destructive. |
| 019 | `019_add_research_jobs.py` | **V3.0 Slice 1 — `develop/v3` ONLY. NOT APPLIED TO ANY DEPLOYED ENVIRONMENT.** Creates `research_jobs`: one row per long-running research job, committed before any expensive work starts and owned by exactly one worker at a time through a lease. Columns for idempotency (`idempotency_key`, UNIQUE — enforced by the DATABASE, because a read-then-write check in application code loses to a concurrent duplicate submit), leasing (`lease_owner` / `lease_expires_at` / `last_heartbeat_at`), retry (`attempt` / `max_attempts` / `available_at`), cooperative cancellation (`cancel_requested`) and dead-lettering (`dead_letter_reason`). **`interrupted` is deliberately NOT a column** — it is derived at read time from a lapsed lease, because a stored `interrupted` would need a writer that is running, which is exactly what is absent in the case it describes. Both FKs are `SET NULL`, never `CASCADE`. **Additive only:** creates one table and touches nothing existing, so `release/v2-current` code runs unchanged against a database with 019 applied. Reversible; `upgrade`/`downgrade`/`upgrade` verified against real PostgreSQL 16. |
| 020 | `020_add_research_run_consumption.py` | **V3.0 Slice 5 — `develop/v3` ONLY. NOT APPLIED TO ANY DEPLOYED ENVIRONMENT.** Creates `research_run_consumption`: one row per research run recording what it consumed in **vendor-neutral units** (tokens, calls, documents, seconds) with cost **derived** from a configurable price book, so a vendor price change is a config change and historical runs stay comparable. Exists because two user-owned decisions depend on measurements nothing currently takes — OPEN DECISION #14 asks for the research-mode budgets to be "derived from measured live runs rather than guessing", and the provider benchmark's `cost_per_verified_finding` needs the numerator recorded per run. `estimated_cost_usd` is **nullable and NULL means "no price book configured", never "free"**; `consumption_json` names which units were actually instrumented, because a `web_search_calls: 0` on a path with no search provider would be asserting that no searches happened rather than that nothing counts them. Every FK is nullable and `SET NULL` — a run that failed before producing a report still consumed a budget, and dropping those rows would bias every average towards the runs that went well. Three indexes: `created_at` (what has research cost lately), `company_id` (per-issuer comparison on the SAME company), `run_type` (company research and a discovery run have different cost shapes). Nothing writes to it unless `V3_RUN_CONSUMPTION_ENABLED` is on (default **off**). **Additive only.** Reversible; `upgrade` → `downgrade 019` → `upgrade` verified against real PostgreSQL 16 on a SCRATCH database (`ib_v3_migcheck_020`, created and dropped; the dev database stayed at 018 throughout), with all four FKs confirmed `confdeltype = n` (SET NULL). |
| 021 | `021_add_research_artifacts.py` | **V3.1 Slice 1.1 — `develop/v3` ONLY. NOT APPLIED TO ANY DEPLOYED ENVIRONMENT.** Creates `research_artifacts`: one row per distinct set of retrieved bytes, addressed by SHA-256 (`content_hash`, UNIQUE — deduplication enforced by the DATABASE, not by a check-then-insert two concurrent ingestions can both pass). It is what turns `extracted_documents.blob_path` — a column created by migration 013 that has been NULL on every row ever written — into a real retrieval path, which is the prerequisite for re-extracting a document when a parser improves (the extraction pipeline version is at **15**, and several past correctives could only be applied by re-fetching documents that may no longer be online). **`storage_key` is nullable and NULL means the BYTES ARE NOT RETAINED** — policy forbade them, or a retention sweep removed them; `storage_backend` is NOT NULL and carries `'none'` in that case, so "deliberately not retained" is always distinguishable from "code that forgot to record where". The lineage row is never deleted: a citation must keep resolving to its canonical URL after the bytes are gone. The six governance permissions (`policy_stored` / `policy_indexed` / `policy_external_model` / `policy_quoted` / `policy_retained_long_term`, plus `access_class`) are **columns rather than a JSON blob because they are queried** as filters at a later tool boundary. `retention_expires_at` is nullable and NULL means **"no TTL configured"**, never "expired" and never "keep forever" — OPEN DECISION #12 is user-owned and still open, so the column exists to let the decision be applied by configuration rather than by a migration. **No foreign keys, deliberately:** an artifact is bytes, and which company/run/report cites it is a property of the document built on top (Slice 1.2); a `company_id` here would make the same bytes serving two documents unrepresentable and would put research history one `ondelete` away from disappearing (CLAUDE.md rule 15). Two indexes: `content_hash` (UNIQUE, the identity) and `retention_expires_at` (the only scheduled question this table will be asked). Nothing writes to it unless `V3_CORPUS_ENABLED` is on (default **off**), and even then `V3_ARTIFACT_STORE_BACKEND` defaults to `none` so enabling the corpus does not by itself start writing bytes anywhere. **Additive only.** Reversible; `upgrade` → `downgrade 020` → `upgrade` verified against real PostgreSQL 16 on a SCRATCH database (`ib_v3_migcheck_021`, created and dropped; the dev database stayed at 018 throughout), and the UNIQUE constraint confirmed by a rejected duplicate insert. |
| 022 | `022_add_research_documents.py` | **V3.1 Slice 1.2 — `develop/v3` ONLY. NOT APPLIED TO ANY DEPLOYED ENVIRONMENT.** Creates `research_documents` (the LOGICAL document — "Pandora Annual Report 2025") and `research_document_versions` (one RETRIEVAL of it). The distinction exists because a content hash identifies *bytes* and cannot say whether two retrievals are the same document: a restated annual report, a re-typeset PDF and the same report from a different CDN path are three hashes and one document. As one row the restatement silently overwrites the original and every citation into the old text stops meaning what it said; as versions the restatement is a visible delta and old citations keep resolving. **`ix_research_document_versions_one_current` is a UNIQUE PARTIAL index (`WHERE is_current`)** — "exactly one current version" is a database constraint, not a convention the writer is trusted to maintain, and it was verified by a rejected second insert against real PostgreSQL. Identity is `UNIQUE (company_id, document_key)`; `document_key` is `"<kind>:<period>"` when the document declares both and `"url:<sha256-prefix>"` otherwise — the fallback asserts only "the same address", because merging two documents attributes one issuer's pages to another whereas splitting merely duplicates. FKs, each chosen deliberately: `research_document_id` is **CASCADE** (composition — a version without its document is meaningless, following the `extracted_facts` precedent), and `company_id` / `research_artifact_id` / `extracted_document_id` are all **SET NULL** (lineage — CLAUDE.md rule 15), confirmed `confdeltype = c, n, n, n`. `extracted_document_id` is the **V2 compatibility bridge**: the V2 writer keeps writing `extracted_documents` unchanged and the corpus record is created beside it, so nothing is migrated en masse. ⚠️ **V3.16 CORRECTION — this row's note previously said a corpus read for a not-yet-reprocessed document "falls back to that row's bounded `excerpts_json`". NO SUCH FALLBACK EXISTS**, and none ever did: `search_company_corpus` reads `research_document_chunks` and nothing else, and there is no excerpts path in `corpus/retrieval.py`, `corpus/indexing.py` or the Postgres backend. A version row without chunks is **not searchable** — see `app/services/corpus/filing_evidence.is_corpus_search_ready`, which is now the single definition. `period_key` / `period_type` NULL mean the document stated no period — never coerced to a bare year, which is where the `INTERIM_AS_ANNUAL` contradiction starts. `published_at` NULL means no publication date was printed and is **never** filled from `retrieved_at`. `content_origin` is separate from `transport` so a vendor can never set the tier of what it delivers. Nothing writes to either table unless `V3_CORPUS_ENABLED` is on (default **off**). **Additive only.** Reversible; `upgrade` → `downgrade 021` → `upgrade` verified against real PostgreSQL 16 on a SCRATCH database (`ib_v3_migcheck_022`, created and dropped; the dev database stayed at 018 throughout). |
| 023 | `023_add_research_document_derivations.py` | **V3.1 Slice 1.3 — `develop/v3` ONLY. NOT APPLIED TO ANY DEPLOYED ENVIRONMENT.** Creates `research_document_derivations` + `research_document_pages` / `_sections` / `_tables`: the FULL parsed representation of a document version, replacing "20 bounded excerpts of ≤1,200 chars" as the only thing that survives a fetch. **The derivation layer exists because a version is immutable and a parse is not** — the extraction pipeline version is at 15 and versions 9-15 each changed how already-fetched text is read, so hanging pages off the version would mean improving a parser silently rewrites the record of what was retrieved. Each parse is one row stamped with its `pipeline_version`; exactly one is `is_active` (`ix_research_document_derivations_one_active`, UNIQUE PARTIAL, verified by a rejected insert on real PostgreSQL) and superseded ones are KEPT, never deleted (CLAUDE.md rule 15). **The full text is derived, not stored twice:** it is the ordered concatenation of pages joined by `\n`, and pages/sections carry `char_start`/`char_end` offsets into exactly that, so any span is locatable and half a megabyte is not duplicated. **`status='partial'` is the honest common answer** — the live path reads 40 pages plus a 12-page targeted supplemental pass, so a 169-page annual report stores `pages_persisted=40, page_count=169`; `page_count` is NEVER backfilled from `pages_persisted`, because a corpus that cannot distinguish "we never read that page" from "that page does not say it" would be worse than the excerpt model it replaces. Tables are stored as GRIDS (`rows_json`) with `column_periods` and `reconstructed`, because flattening a borderless five-year summary destroys the column→year map that is its entire value. Sections carry the same typed `(scope_type, scope_name, scope_key)` triple as `extracted_facts`, resolved through the extractor's own heading-scope vetting. All four FKs are **CASCADE** (composition), confirmed `confdeltype = c`. Nothing writes to these tables unless `V3_CORPUS_ENABLED` is on (default **off**), and the extractor's block capture is opt-in so the V2 extraction output is byte-identical either way. **Additive only.** Reversible; `upgrade` → `downgrade 022` → `upgrade` verified against real PostgreSQL 16 on a SCRATCH database (`ib_v3_migcheck_023`, created and dropped; the dev database stayed at 018 throughout). **Exercised on a real 169-page, 25.9 MB Pandora Annual Report 2025:** 40 pages / 108,000 chars persisted against 19,232 chars of excerpts, every page offset exact, and the borderless five-year summary recovered as a grid with `['2025','2024','2023','2022','2021']`. |
| 024 | `024_add_research_document_chunks.py` | **V3.1 Slice 1.5 — `develop/v3` ONLY. NOT APPLIED TO ANY DEPLOYED ENVIRONMENT.** Creates `research_document_chunks`: the retrieval unit — what search returns and what a citation points at. Deliberately neither a page (a printing artifact) nor a section (which can run twenty pages of an annual report). **`chunk_id` is DERIVED, not assigned** — a hash of (version, pipeline version, kind, ordinal, offsets, table location) rather than a row id, because a row id belongs to whichever database wrote it and rebuilding the corpus would invalidate every citation; re-running the same parser reproduces the same ids exactly, and a NEW pipeline version deliberately produces new ones because it is a different reading of the document. Every filter key (`company_id`, `document_type`, `source_tier`, `access_class`, `period_key`, `period_type`, the scope triple, `language`, `published_at`) is **denormalized onto the row even though each is reachable by a join**, because filters must be applied INSIDE the search: a retrieval that takes the ten best matches and then discards the wrong-period ones returns the ten best matches from the wrong periods, and a join a search backend cannot perform is a filter that will not be applied. `research_document_table_id` makes a table chunk point AT the stored grid rather than replace it — the grid's column→year map is the whole reason the geometric reconstructor exists, so a hit resolves to the grid and never to the flattened text it was found by; `char_start`/`char_end` are 0 on a table chunk because a table has no span in the prose coordinate system. `indexable` is stamped at WRITE time from the version's access class, so a governance constraint travels with the data into every backend rather than depending on each read path to re-check it. FKs: `derivation_id` / `research_document_version_id` / `research_document_table_id` **CASCADE** (composition), `company_id` **SET NULL** (lineage), confirmed `confdeltype = c, c, c, n`. Nothing writes to it unless `V3_CORPUS_ENABLED` is on (default **off**). **Additive only.** Reversible; `upgrade` → `downgrade 023` → `upgrade` verified against real PostgreSQL 16 on a SCRATCH database (`ib_v3_migcheck_024`, created and dropped; the dev database stayed at 018 throughout). **Exercised on the real Pandora Annual Report 2025:** 113 chunks (103 prose, 10 table), 107,870 of 108,000 characters retained, sizes 76-1,998 with none over the bound, all ids unique and reproducible. |
| 025 | `025_add_derivation_extraction_profile.py` | **V3.1 Slice 1.7 — `develop/v3` ONLY. NOT APPLIED TO ANY DEPLOYED ENVIRONMENT.** Adds `extraction_profile` (`live` \| `deep`) to `research_document_derivations` and widens the unique index to `(version_id, pipeline_version, extraction_profile)`. **Why a schema change was needed:** the derivation recorded which parser ran, not how much of the document that parser was ALLOWED to read — and on the live path the answer is 40 pages of 169. Without the column, re-running the same parser under a larger budget would find the existing derivation and skip, so a document would stay at a quarter of itself forever and the whole argument for retaining raw bytes would go unrealised. `extraction_pipeline_version`'s own note says a cap/budget change that lets the extractor reach content it never read makes a row genuinely INCOMPLETE rather than merely under-interpreted; this column is that statement made durable per row instead of requiring a global version bump every time a budget differs. `deep` is a SEPARATE setting rather than a raise of `primary_document_max_pdf_pages` — the live cap is bounded by the deployed gunicorn worker timeout, the two drifted apart once and cost six live outages, and a reprocessing run has no request waiting on it. **`NOT NULL` is safe here and is not the general rule:** the table does not exist in V2 at all (created by 023, on this branch, applied nowhere), so no `release/v2-current` code path can be affected, and the `'live'` server default populates any row that could exist. Reversible; `upgrade` → `downgrade 024` → `upgrade` verified against real PostgreSQL 16 on a SCRATCH database (`ib_v3_migcheck_025`, created and dropped; the dev database stayed at 018 throughout), with the index confirmed to widen and narrow correctly. **Exercised on the real Pandora Annual Report 2025:** a deep reprocess from the retained bytes took the corpus from 40 to **169 of 169 pages** and 113 to **602 chunks** in 27.8s with no re-fetch, the superseded derivation kept, and a citation recorded before the reprocess still resolving. |

**Phase 32A Slice 6D adds migration `015` → head `015` — applied and
schema-verified on staging 2026-08-10 (`alembic current` = `015`).** It is reversible,
additive and backfill-free, and both new tables stay **unwritten** unless BOTH
`LLM_COUNCIL_ENABLED` and `LLM_FIELD_REVIEW_COUNCIL_ENABLED` are on (the feature
ships **default-OFF**), so with the flags off the DB is effectively unchanged even
after the migration is applied. Verified locally against PostgreSQL 16:
`alembic upgrade head` (014 → 015) → `alembic downgrade -1` (015 → 014) →
`upgrade head` again, all clean, with the downgrade dropping **only** the two new
tables and their six indexes. See the
`Deep Field Review (Phase 32A Slice 6D)` tables section below.

**Phase 32A Slice 5B.1 added migration `014` (on top of Slice 5A's `013`).**
Slice 5B.1 is **CLOSED + STAGING-VALIDATED** — `014` was applied and verified on
staging 2026-08-05. It is reversible, additive and backfill-free, and the new
`document_ingestion_attempts` table stays **unwritten** unless BOTH
`PRIMARY_DOCUMENT_INGESTION_ENABLED` and `REPORT_CITATION_PERSISTENCE_ENABLED` are
on. See the `Document Ingestion Attempts (Phase 32A Slice 5B.1)` tables section
below.

Migration `013` (Phase 32A Slice 5A) is reversible, additive and backfill-free,
and its two tables stay **unwritten** unless `PRIMARY_DOCUMENT_INGESTION_ENABLED`
is on (with the ingestion flag off the DB is effectively unchanged even after the
migration is applied). See the `Primary-Document Ingestion (Phase 32A Slice 5)`
tables section below.

**DB head = `012`** (before Slice 5's `013`). **Phase 32A Slice 3 (source/citation persistence + honest
reconciliation) adds NO migration — head stays `012`.** It persists into the
EXISTING `sources` / `citations` tables using columns that already exist:
`citations.report_id` / `agent_run_id` / `source_tier` / `data_quality` (002/003),
`reports.company_id` / `created_by_agent_run_id` (012 / earlier), and
`sources.content_hash` (002). Behind the OFF-by-default flag
`REPORT_CITATION_PERSISTENCE_ENABLED`, the company-analysis draft backfills
`citations.report_id` for its run (scoped by `agent_run_id`, idempotent via the
`report_id IS NULL` guard); the final report carries `company_id` +
`created_by_agent_run_id` as lineage; completed-agent council claim→evidence is
written as canonical `Source` + `Citation` rows (a synthesized `content_hash` on
the `Source` dedups url-less SEC/XBRL facts so re-runs never accumulate duplicates;
`citations.field_path` is prefixed `council:<agent>` so the loader can keep
council rows report-scoped while surfacing deterministic lineage rows). A DB
UNIQUE constraint on `sources`/`citations` was deliberately **not** added (the
nullable `url` / `content_hash` / `field_path` columns defeat a useful uniqueness
key and would break the ALTER on existing staging duplicates). **Deferred future
refactor:** a dedicated `evidence` / `claim_evidence_link` table + a Source
canonical-key unique constraint. **Legacy policy:** reports created before the
slice keep honest zero-count appendices (their citations were never linked and
their final reports were never lineage-connected — NOT force-backfilled, safely
unrecoverable); `reports.company_id = NULL` behavior stays explicit.

---

## Implemented Tables

### Company Intelligence

**companies**
```
id              UUID PK
ticker          VARCHAR(20) NOT NULL
exchange        VARCHAR(20) NOT NULL
name            VARCHAR(200) NOT NULL
country         VARCHAR(100) NULLABLE
region          VARCHAR(100) NULLABLE
sector          VARCHAR(100) NULLABLE   -- CANONICAL (sector_taxonomy vocabulary)
industry        VARCHAR(100) NULLABLE   -- CANONICAL (e.g. 'Biotechnology')
market_cap      NUMERIC(20,2) NULLABLE
currency        VARCHAR(10) NULLABLE
website         VARCHAR(500) NULLABLE
description     TEXT NULLABLE
status          VARCHAR(50) NOT NULL DEFAULT 'new'
created_at      TIMESTAMP WITH TIME ZONE
updated_at      TIMESTAMP WITH TIME ZONE

-- V3.15, migration 039 — classification provenance. All nullable, no backfill.
industry_raw              VARCHAR(200) NULLABLE  -- the source's own words
sic_code                  VARCHAR(8)   NULLABLE  -- SEC SIC the industry came from
classification_tier       VARCHAR(40)  NULLABLE  -- T2_regulator_or_gov / T5 / T6
classification_updated_at TIMESTAMP WITH TIME ZONE NULLABLE

UNIQUE: (ticker, exchange)
INDEX: ticker, exchange, status
```

**Classification (V3.15).** `sector` / `industry` hold the **canonical** classification —
the vocabulary `app/services/sector_taxonomy.py` defines and the playbooks are matched
in — and are written by exactly one function,
`app.services.classification.service.ensure_company_classification`. One writer is what
makes the provenance columns trustworthy.

`industry_raw` keeps the classification source's own words beside the translation. For a
US filer that is the SEC's SIC description: `industry = 'Biotechnology'` with
`industry_raw = 'Biological Products, (No Diagnostic Substances)'` and `sic_code = '2836'`,
so a reader can check the canonical label against the regulator instead of taking it on
faith.

`classification_tier` is the **supersede rule**. A write happens only when the new answer
is at least as well-sourced as the stored one, so a `T6_model_estimate` inferred from a
description can never overwrite a `T2_regulator_or_gov` classification — the failure that
would otherwise happen silently the first time the SEC was briefly unreachable. Unknown
never overwrites known.

NULL across all four means **not yet classified**, never "classified as nothing". There is
no backfill: a company is classified on its next research run, and `sic_code` is persisted
so the SEC is asked once per company rather than once per run.

Company status values: `new`, `researching`, `analyzed`, `watchlist`,
`recommended_buy`, `recommended_sell`, `rejected`, `archived`

---

### Agent Auditability

**agent_runs**
```
id                      UUID PK
workflow_name           VARCHAR(100) NOT NULL
workflow_version        VARCHAR(50) NOT NULL DEFAULT '1.0.0'
status                  VARCHAR(50) NOT NULL DEFAULT 'running'
started_at              TIMESTAMP WITH TIME ZONE
finished_at             TIMESTAMP WITH TIME ZONE NULLABLE
trigger_type            VARCHAR(50) NOT NULL DEFAULT 'manual'
created_by_user_id      UUID NULLABLE
total_tokens            INTEGER NULLABLE
total_cost              NUMERIC(10,6) NULLABLE
error_message           TEXT NULLABLE

INDEX: workflow_name, status
```

Trigger types: `manual`, `scheduled`, `system`, `judge_requested`
Status values: `running`, `completed`, `failed`

**agent_steps**
```
id                  UUID PK
agent_run_id        UUID FK → agent_runs.id (CASCADE)
agent_name          VARCHAR(100) NOT NULL
step_name           VARCHAR(100) NOT NULL
status              VARCHAR(50) NOT NULL DEFAULT 'running'
input_json          JSON NULLABLE
output_json         JSON NULLABLE
model_name          VARCHAR(100) NULLABLE
tokens_used         INTEGER NULLABLE
cost                NUMERIC(10,6) NULLABLE
started_at          TIMESTAMP WITH TIME ZONE
finished_at         TIMESTAMP WITH TIME ZONE NULLABLE
error_message       TEXT NULLABLE

INDEX: agent_run_id
```

---

### Reports

**reports**
```
id                          UUID PK
title                       VARCHAR(500) NOT NULL
slug                        VARCHAR(500) NOT NULL UNIQUE
report_type                 VARCHAR(50) NOT NULL
period_start                DATE NULLABLE
period_end                  DATE NULLABLE
status                      VARCHAR(50) NOT NULL DEFAULT 'draft'
summary                     TEXT NULLABLE
content_markdown            TEXT NULLABLE
content_html                TEXT NULLABLE
created_by_agent_run_id     UUID FK → agent_runs.id NULLABLE
published_at                TIMESTAMP WITH TIME ZONE NULLABLE

-- Phase 11 review workflow columns
review_status               VARCHAR(50) NOT NULL DEFAULT 'draft'
reviewed_at                 TIMESTAMP WITH TIME ZONE NULLABLE
reviewer_note               TEXT NULLABLE
review_decision_reason      TEXT NULLABLE
human_review_required       BOOLEAN NOT NULL DEFAULT true
approved_by                 VARCHAR(200) NULLABLE
rejected_by                 VARCHAR(200) NULLABLE

-- Phase 16 Final Report Generator columns
final_report_version        VARCHAR(20) NULLABLE   -- e.g. "16.0.0"
safety_validation_json      JSONB NULLABLE          -- SafetyValidationResult; blocks_approval=True if forbidden terms found
schema_validation_json      JSONB NULLABLE          -- schema validation errors and warnings
source_summary_json         JSONB NULLABLE          -- aggregated source/citation counts
scorecard_id                UUID FK → scorecards.id (SET NULL) NULLABLE

-- Phase 32A hotfix column (migration 012)
company_id                  UUID FK → companies.id (SET NULL) NULLABLE  -- company this report is about; enables company-scoped from-company selection

created_at                  TIMESTAMP WITH TIME ZONE
updated_at                  TIMESTAMP WITH TIME ZONE

INDEX: slug, status, review_status, report_type, published_at, scorecard_id, company_id
```

Report types: `weekly`, `monthly`, `quarterly`, `yearly`,
`company_deep_dive`, `theme_report`, `personalized`

Report status values (lifecycle): `draft`, `review`, `published`, `archived`

Review status values (Phase 11 human review workflow): `draft`, `under_review`, `approved_internal`, `rejected_internal`, `needs_revision`, `archived`

Note: `status` tracks publication lifecycle; `review_status` tracks the human review workflow. They are separate columns. Internal approval (`approved_internal`) does not change `status` to `published` — public publishing is not implemented.

---

### Review Audit Log (Phase 11)

**report_review_events**
```
id              UUID PK
report_id       UUID FK → reports.id (CASCADE)
action          VARCHAR(50) NOT NULL     mark_under_review | approve | reject | needs_revision
from_status     VARCHAR(50) NULLABLE     previous review_status
to_status       VARCHAR(50) NOT NULL     new review_status after this action
note            TEXT NULLABLE            reviewer note (required for reject/needs_revision)
actor_label     VARCHAR(200) NULLABLE    reviewer label (email/name — no FK to users yet)
created_at      TIMESTAMP WITH TIME ZONE NOT NULL

INDEX: report_id, action
```

Immutable — records are never updated or deleted. One row per human review action.
`actor_label` is a plain string (no FK to `users`) — user accounts are Phase 12 future work.

---

### Financial Data Snapshots (Phase 13)

**company_financial_snapshots**
```
id                  UUID PK (default gen_random_uuid())
company_id          UUID NULLABLE FK → companies.id (SET NULL on delete)
ticker              VARCHAR(20) NOT NULL
exchange            VARCHAR(20) NULLABLE
agent_run_id        UUID NULLABLE FK → agent_runs.id (SET NULL on delete)
provider_name       VARCHAR(50) NOT NULL       "eodhd" | "mock" | etc.
source_tier         VARCHAR(50) NOT NULL       always "T5_api_aggregator" for EODHD
snapshot_type       VARCHAR(50) NOT NULL       "fundamentals" | "profile" | "price_history"
retrieved_at        TIMESTAMP WITH TIME ZONE NOT NULL
data_quality        VARCHAR(50) NOT NULL       DataQuality enum value
raw_payload_json    JSONB NULLABLE             full raw provider response
raw_payload_hash    VARCHAR(64) NULLABLE       SHA-256 hex digest for deduplication
datapoints_json     JSONB NULLABLE             extracted FundamentalDataPoint list
created_at          TIMESTAMP WITH TIME ZONE NOT NULL default now()

INDEX: ix_cfs_provider_ticker (provider_name, ticker) — compound
INDEX: ix_cfs_snapshot_type (snapshot_type)
INDEX: ix_cfs_company_id (company_id)
INDEX: ix_cfs_agent_run_id (agent_run_id)
INDEX: ix_cfs_retrieved_at (retrieved_at)
INDEX: ix_cfs_raw_payload_hash (raw_payload_hash) — for deduplication
```

`raw_payload_hash` enables deduplication: before persisting, callers can check whether an identical payload was already stored (same SHA-256). `company_id` and `agent_run_id` are SET NULL on referenced row deletion to preserve the snapshot history.

---

### Research Knowledge Base

**sources**
```
id                  UUID PK
source_type         VARCHAR(50) NOT NULL
title               VARCHAR(500) NOT NULL
url                 VARCHAR(2000) NULLABLE
publisher           VARCHAR(200) NULLABLE
published_at        TIMESTAMP WITH TIME ZONE NULLABLE
retrieved_at        TIMESTAMP WITH TIME ZONE NOT NULL
credibility_score   NUMERIC(4,3) NULLABLE
content_hash        VARCHAR(64) NULLABLE
blob_path           VARCHAR(1000) NULLABLE
created_at          TIMESTAMP WITH TIME ZONE

INDEX: source_type, content_hash, url
```

Valid source_type values: `annual_report`, `quarterly_report`, `investor_presentation`,
`news_article`, `analyst_report`, `industry_report`, `regulatory_filing`,
`earnings_call_transcript`, `press_release`, `financial_data_feed`,
`web_page`, `internal_document`, `placeholder`,
`financial_data_api` (T5, Phase 6), `government_data` (T2, Phase 6),
`company_filing` (T1, Phase 6), `model_estimate` (T6, Phase 6)

Source deduplication: `get_or_create_source()` checks `content_hash` first, then `url`.

**citations**
```
id              UUID PK
source_id       UUID FK → sources.id (RESTRICT)
report_id       UUID FK → reports.id (CASCADE) NULLABLE
agent_run_id    UUID FK → agent_runs.id (SET NULL) NULLABLE
claim_text      VARCHAR(500) NULLABLE
source_quote    TEXT NULLABLE
url             VARCHAR(2000) NULLABLE
retrieved_at    TIMESTAMP WITH TIME ZONE NULLABLE
field_path      VARCHAR(200) NULLABLE   Phase 6: e.g. "identity.legal_name"
source_tier     VARCHAR(50) NULLABLE    Phase 6: T1–T6 from source taxonomy
data_quality    VARCHAR(50) NULLABLE    Phase 6: A_verified … D_weak_or_stale
created_at      TIMESTAMP WITH TIME ZONE

INDEX: source_id, report_id, agent_run_id, field_path, source_tier
```

`field_path` encodes which report schema field this citation covers.
`source_tier` and `data_quality` mirror the provenance metadata from the provider.
All three are nullable for backward compatibility with Phase 2/3 placeholder citations.

---

---

### Company Discovery / Screener (Phase 14)

**screening_universes**
```
id              UUID PK
name            VARCHAR(200) NOT NULL
description     TEXT NULLABLE
region          VARCHAR(100) NULLABLE
exchange        VARCHAR(50) NULLABLE
sector_filter   VARCHAR(100) NULLABLE
theme           VARCHAR(100) NULLABLE    one of: energy_transition | electrification_grid | defense_security | industrial_resilience | real_assets | materials_mining
provider_name   VARCHAR(50) NOT NULL DEFAULT 'mock'
created_at      TIMESTAMP WITH TIME ZONE NOT NULL

INDEX: theme, region, provider_name
```

**screening_runs**
```
id                  UUID PK
universe_id         UUID FK → screening_universes.id (RESTRICT)
status              VARCHAR(50) NOT NULL DEFAULT 'pending'   pending | running | completed | failed | cancelled
provider_name       VARCHAR(50) NOT NULL
started_at          TIMESTAMP WITH TIME ZONE NULLABLE
completed_at        TIMESTAMP WITH TIME ZONE NULLABLE
parameters_json     JSONB NULLABLE                           run parameters (max_candidates, market_cap range, keyword)
summary_json        JSONB NULLABLE                           result summary (total_candidates, status_counts, etc.)
error_message       TEXT NULLABLE
created_at          TIMESTAMP WITH TIME ZONE NOT NULL

INDEX: universe_id, status, provider_name, created_at
```

**screening_candidates**
```
id                      UUID PK
screening_run_id        UUID FK → screening_runs.id (CASCADE)
company_id              UUID NULLABLE FK → companies.id (SET NULL)   set on promotion
ticker                  VARCHAR(20) NOT NULL
exchange                VARCHAR(20) NULLABLE
name                    VARCHAR(200) NULLABLE
country                 VARCHAR(100) NULLABLE
sector                  VARCHAR(100) NULLABLE
provider_symbol         VARCHAR(50) NULLABLE        EODHD-format symbol (TICKER.EXCHANGE)
market_cap              NUMERIC(20,2) NULLABLE
currency                VARCHAR(10) NULLABLE
candidate_status        VARCHAR(50) NOT NULL DEFAULT 'candidate_found'
discovery_reasons_json  JSONB NULLABLE               list of human-readable discovery reason strings
available_data_json     JSONB NULLABLE               list of available field names
missing_data_json       JSONB NULLABLE               list of missing field names
source_tier             VARCHAR(50) NULLABLE         T5_api_aggregator for EODHD; T6_model_estimate for mock
data_quality            VARCHAR(50) NULLABLE         DataQuality enum value
warnings_json           JSONB NULLABLE               list of warning strings (T5 validation warning always present for EODHD)
created_at              TIMESTAMP WITH TIME ZONE NOT NULL

INDEX: screening_run_id, candidate_status, ticker, company_id
```

**candidate_status allowed values (internal only — never public recommendations):**

| Status | Meaning |
|---|---|
| `candidate_found` | Raw find; minimal data; not yet assessed |
| `needs_data` | More data needed before analysis can start |
| `needs_primary_sources` | T5/T6 data only; T1/T2 validation required |
| `ready_for_deeper_analysis` | Sufficient data for company-analysis workflow |
| `rejected_by_screen` | Did not meet screen criteria on closer inspection |
| `error` | Error occurred during candidate processing |

**Forbidden values (never stored in candidate_status):**
`BUY`, `SELL`, `HOLD`, `WATCH`, `price_target`, `fair_value`, `upside_percent`

---

---

### Research Attractiveness Scoring (Phase 15)

**scorecards**
```
id                          UUID PK
company_id                  UUID NULLABLE FK → companies.id (SET NULL)
screening_candidate_id      UUID NULLABLE FK → screening_candidates.id (SET NULL)
report_id                   UUID NULLABLE FK → reports.id (SET NULL)
score_type                  VARCHAR(50) NOT NULL   "candidate_scoring" | "company_analysis_scoring"
overall_score               INTEGER NOT NULL        0–100 composite (T6/mock ≤ 30, T5 ≤ 60, T1/T2 ≤ 100)
internal_status             VARCHAR(100) NOT NULL   from ALLOWED_INTERNAL_STATUSES (research queue label only)
scores_json                 JSONB NULLABLE          {dimension_name: {score, explanation, evidence_used, missing_data, warnings}}
warnings_json               JSONB NULLABLE          list of warning strings
missing_data_json           JSONB NULLABLE          list of missing data field names
source_quality_summary_json JSONB NULLABLE          {source_tier, is_mock, quality_score, ...}
provider_name               VARCHAR(100) NULLABLE
created_at                  TIMESTAMP WITH TIME ZONE NOT NULL

INDEX: company_id, screening_candidate_id, report_id, score_type, overall_score DESC, created_at DESC
```

**10 scoring dimensions (all 0–100 integers):**

| Dimension | Weight | What it measures |
|---|---|---|
| `source_quality_score` | 20% | T1–T6 tier quality; T5/T6 produce warnings |
| `data_completeness_score` | 18% | Ratio of available vs expected fields |
| `theme_alignment_score` | 15% | Match against 6 investment themes |
| `business_quality_score` | 12% | Identity completeness (ticker, name, sector, country) |
| `financial_strength_score` | 12% | Financial data fields present |
| `valuation_readiness_score` | 10% | Readiness for future valuation work (not a valuation) |
| `growth_context_score` | 8% | Growth indicators in discovery reasons + sector |
| `catalyst_visibility_score` | 5% | Catalysts/triggers visible |
| `risk_penalty_score` | -20% | Source risk, mock data, missing data (subtracted) |

**ALLOWED_INTERNAL_STATUSES (research queue labels — never public recommendations):**

| Status | Meaning |
|---|---|
| `not_enough_data` | Insufficient data to score; further data collection required |
| `low_priority_research` | Low score; deprioritise for now |
| `needs_primary_sources` | T5/T6 only; T1/T2 validation required before progress |
| `ready_for_deeper_analysis` | Sufficient data quality for company-analysis workflow |
| `high_priority_for_human_review` | High score; admin should review for analysis pipeline |
| `reject_due_to_data_quality` | Data quality too poor to proceed |

**Forbidden values (never stored):**
`BUY`, `SELL`, `HOLD`, `WATCH`, `price_target`, `fair_value`, `upside_percent`

---

### Final Report Generator (Phase 16)

Phase 16 adds 5 columns to the existing **reports** table (migration 008) and does not create new tables.

**New reports columns (migration 008):**

| Column | Type | Description |
|---|---|---|
| `final_report_version` | VARCHAR(20) NULLABLE | Generator version, e.g. `"16.0.0"` |
| `safety_validation_json` | JSONB NULLABLE | Safety gate result; `blocks_approval=True` if forbidden language found |
| `schema_validation_json` | JSONB NULLABLE | Schema validation errors and warnings |
| `source_summary_json` | JSONB NULLABLE | Aggregated source/citation counts per section |
| `scorecard_id` | UUID FK → scorecards.id (SET NULL) NULLABLE | Links report to its Phase 15 scorecard |

**19 required report sections** (stored in `content_json`):`admin_disclaimer`, `executive_summary`, `company_identity`, `discovery_rationale`, `data_availability_summary`, `financial_snapshot`, `internal_scorecard`, `valuation_readiness`, `bull_case`, `bear_case`, `risk_analysis`, `source_quality_review`, `citation_validation_review`, `research_completeness_review`, `missing_information`, `committee_chair_summary`, `workflow_status`, `human_review_checklist`, `source_citation_appendix`

**Safety gate forbidden terms (never stored in report text):**
`BUY`, `SELL`, `HOLD`, `WATCH`, `price target`, `target price`, `fair value`, `intrinsic value`, `upside of`, `upside percentage`, `guaranteed return`, `will go up`, `will go down`

**Exempt field names** (scanned content but term allowed as meta-documentation):
`disallowed_outputs`, `blocked_methods`, `forbidden_terms_found`, `forbidden_terms`, `prohibited_outputs`

---

### Market Candidate Discovery (Phase 25)

Migration `010` creates two internal-only tables. No BUY/SELL/HOLD/WATCH labels,
price targets, fair values, or recommendations are ever stored. Every candidate
is `human_review_required=true` and `is_public=false`.

**`discovery_runs`** — one execution of a bounded, internal market scan.

| Column | Type | Description |
|---|---|---|
| `id` | UUID PK | |
| `status` | VARCHAR(50) | `pending` / `running` / `completed` / `completed_with_warnings` / `failed` / `cancelled` |
| `provider_name` | VARCHAR(50) | `free_real` (default) / `eodhd_free_real` / `mock` |
| `universe_source` | VARCHAR(50) | `curated_seed` / `manual_tickers` |
| `universe_count` / `processed_count` / `candidate_count` / `error_count` | INT | Run progress counters |
| `requested_tickers` / `warnings` / `config_json` / `safety_notes` | JSONB | Run inputs, warnings, config, safety metadata |
| `lookback_days` | INT | Price/catalyst lookback window |
| `human_review_required` | BOOL (default true) | Always true |
| `started_at` / `completed_at` / `created_at` / `updated_at` | TIMESTAMPTZ | |

**`discovery_candidates`** — a ranked internal research candidate.

| Group | Columns |
|---|---|
| Identity | `ticker`, `exchange`, `company_name`, `legal_name`, `sector`, `industry`, `country`, `lei`, `website` |
| Scoring (internal only) | `candidate_score`, `candidate_score_grade`, `rank`, `momentum_score`, `fundamentals_score`, `catalyst_score`, `source_quality_score`, `data_completeness_score`, `risk_penalty_score`, `labels_json`, `score_explanation` |
| Trend (T6) | `momentum_label`, `return_1m/3m/6m`, `pct_above_ma50/ma200` |
| Catalysts | `catalyst_coverage_status`, `latest_catalyst_date`, `positive_catalyst_count`, `high_strength_catalyst_count`, `press_release_event_count`, `news_event_count`, `filing_event_count`, `primary_or_regulator_event_count`, `aggregator_only_event_count` |
| Financial/market | `latest_close`, `market_cap_mln`, `enterprise_value_mln`, `pe_ratio`, `revenue_mln`, `revenue_growth_yoy_pct`, `net_income_mln`, `free_cash_flow_mln`, `total_debt_mln`, `cash_mln`, `latest_annual_fy` |
| Completeness/source | `source_quality`, `missing_info_count`, `blocking_gap_count`, `source_tiers_json`, `warnings_json`, `missing_sources_json`, `missing_fields_json`, `raw_signal_json`, `snapshot_json` |
| Workflow linkage | `analysis_report_id` (FK reports SET NULL), `agent_run_id` (FK agent_runs SET NULL) |
| Safety | `human_review_required` (true), `is_public` (false), `safety_valid`, `schema_valid`, `safety_notes` |

Constraint: `UNIQUE(discovery_run_id, ticker, exchange)`. Indexes on
`discovery_run_id`, `ticker`, `candidate_score`, `sector`, `candidate_score_grade`.

Note: `schema_valid` is expected to be `false` for generated reports at this
phase and is **not** a blocker for candidate creation.

### Thesis-to-Universe Discovery (Phase 27)

Migration `011` extends the two Phase 25 tables (no new tables) so a discovery
run can be driven by a natural-language **market thesis**. All added fields are
internal prioritization signals only — never a recommendation, price target,
fair value, or BUY/SELL/HOLD/WATCH label. Fully reversible.

**`discovery_runs`** — added columns:

| Column | Type | Description |
|---|---|---|
| `mode` | VARCHAR(20) NOT NULL default `ticker` | `ticker` (Phase 25 manual/curated) / `thesis` (segment-generated) |
| `thesis_text` | TEXT (nullable) | Raw admin thesis (NULL for ticker runs) |
| `parsed_thesis_json` | JSONB (nullable) | Structured parse: themes / sectors / industries / regions / countries / keywords / confidence / needs_narrowing |
| `universe_json` | JSONB (nullable) | Generated universe (`items[]`, `excluded[]` with reasons, `source_summary`) |

`universe_source` gains a `thesis_generated` value. New index
`ix_discovery_runs_mode`.

**`discovery_candidates`** — added columns:

| Column | Type | Description |
|---|---|---|
| `thesis_relevance_score` | FLOAT (nullable) | Pre-scan thesis match (0–100, internal only) |
| `combined_internal_score` | FLOAT (nullable) | Blend of thesis relevance + Phase 25 discovery signals (0–100, internal only) |
| `thesis_match_json` | JSONB (nullable) | Matched keywords, relevance reason, `internal_interest_label`, universe source/tier |

New index `ix_discovery_candidates_combined_score`. All thesis columns are NULL
for ticker runs.

### Phase 27.1B — no migration

Phase 27.1B (luxury/watch theme, sector taxonomy, supported themes,
company-name backfill fix) adds **no columns and no migration**. It reuses the
existing JSONB payloads:

| Column | Phase 27.1B additions |
|---|---|
| `discovery_runs.universe_json` | `items[]` now include curated luxury issuers (`UHR.SW`, `CFR.SW`, `MC.PA`, …); shape unchanged |
| `discovery_candidates.thesis_match_json` | `company_name`, `company_name_source`, `company_name_source_tier` |
| `discovery_candidates.raw_signal_json` | `identity.company_name` (resolved display name), `identity.company_name_source`, `identity.company_name_source_tier` |
| `discovery_candidates.missing_fields_json` | `fundamentals_not_sourced_non_us_exchange` for non-SEC venues (Phase 27.1A behaviour, now routinely exercised by the mostly-European luxury universe) |

`company_name_source` ∈ `provider_profile` | `curated_theme_registry` | `null`;
`company_name_source_tier` ∈ `T3_curated_reference_list` | `null`.

Attribution is decided by `data_coverage.profile_source` (a `not_sourced`
provider is never credited) **and** by value (a name equal to the curated
registry string is attributed to the registry) — not by whether the stored name
looks like a bare ticker. `ensure_company` seeds the row with the curated name
and the workflow echoes it back, so the placeholder test alone mis-credited
curated names to `provider_profile`; corrected after Phase 27.1B staging.

A curated display name is never attributed to SEC or a provider, and
`discovery_candidates.legal_name` is left exactly as the scan produced it (the
bare ticker when the provider sourced no profile) — a curated name is not
evidence of a legal name.

Existing rows are unaffected: absent keys simply read as `None`.

The `companies.name` column can now be **upgraded in place** when it holds a
bare-ticker stub (created by a discovery scan) and a curated name is available.
A name that is not a bare ticker is never overwritten.

---

### Primary-Document Ingestion (Phase 32A Slice 5)

> **Implemented — PR open, pending staging validation.** Migration `013`
> (`013_add_extracted_documents.py`, reversible / additive / backfill-free) creates
> two internal-only tables. Rows are only ever written when
> `PRIMARY_DOCUMENT_INGESTION_ENABLED` is on; with the flag off (default) the tables
> stay empty. No BUY/SELL/HOLD/WATCH labels, no valuations, no recommendations —
> extracted facts are research evidence that **always** requires human review.

`extracted_documents` records the lineage + status of ONE ingested issuer primary
document (annual report / registration document), deduped by `content_hash` — a
sha256 of the RAW fetched bytes (UNIQUE index). It carries the BOUNDED excerpts
(`excerpts_json`) produced for the document so a later report regeneration can
rebuild + reuse the extraction without re-fetching / re-extracting — never the full
document text or the raw table grid.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `content_hash` | str(64) | sha256 of raw fetched bytes; **UNIQUE** index (`ix_extracted_documents_content_hash`) — the document dedup key |
| `canonical_url` | str(2000) | credential-stripped canonical URL (never a signed/secret URL) |
| `provider` | str(100) | which connector/provider fetched it |
| `source_type` | str(50) | e.g. issuer annual report / registration document |
| `source_tier` | str(50) | evidence tier (e.g. `T1_primary_filing`) |
| `mime_type` | str(100) | |
| `title` | str(500) nullable | |
| `doc_date` | date nullable | |
| `period` | str(50) nullable | |
| `retrieved_at` | timestamptz | drives the reuse TTL (`PRIMARY_DOCUMENT_REUSE_TTL_HOURS`) |
| `extraction_method` | str(50) | native pdf / html / ocr |
| `page_count` | int nullable | |
| `status` | str(50) | `extracted` / `metadata_only` / `extraction_failed` |
| `company_id` | UUID FK → companies.id | `ON DELETE SET NULL`; index `ix_extracted_documents_company_id` |
| `agent_run_id` | UUID FK → agent_runs.id | `ON DELETE SET NULL`; index `ix_extracted_documents_agent_run_id` |
| `blob_path` | str(1000) nullable | **unused hook** — reserved for the deferred blob-storage document-body cache (ADR-014) |
| `excerpts_json` | JSONB nullable | a bounded JSON ARRAY of excerpt dicts (never full text / raw table grid); each carries its own `extraction_method`. **Phase 32A Slice 5B.2**: an OCR-recovered excerpt (`extraction_method: "ocr"`) persists through this SAME unchanged path once OCR has promoted the document to `extracted` — no schema change was needed for excerpts. **Still-open gap:** `PrimaryDocumentExtraction.tables` is not persisted anywhere — a validated fact's own `page_number`/`table_location` (on `extracted_facts`, below) is the only durable table provenance today. **Phase 32A corrective (cache/derivation correctness):** because the table grid is never cached, a revalidation whose active facts include a table-derived one can no longer be safely rebuilt from `excerpts_json` alone (see `pipeline_version` below) — `load_reusable_documents` instead performs ONE bounded full re-extraction from this row's own `canonical_url`. Persisting the bounded table grid itself (and sanitized OCR provider/model/version metadata) remains a follow-up that would let that path skip the re-fetch, tracked in ADR-016. |
| `pipeline_version` | int nullable | The extraction/parsing/validation pipeline version (`app.services.sources.extraction_pipeline_version.CURRENT_EXTRACTION_PIPELINE_VERSION`, currently **3** — migration 016 added the column, this corrective slice bumped 2→3) active when this row's active `extracted_facts` were produced. NULL = written before this column existed — treated as legacy/stale. On a version mismatch, `load_reusable_documents` classifies the document: if no active fact is table-derived, it RE-DERIVES facts from the reused `excerpts_json` under current-code semantics (no re-fetch); if a table-derived active fact exists, excerpts alone are insufficient, so it attempts one bounded full re-extraction from `canonical_url` instead. Either path, on success, ATOMICALLY supersedes the active `extracted_facts` set (see `is_active` below) before stamping this column current — a failed/incomplete re-extraction leaves this column stale rather than restamping from a partial result (the exact regression a live MC report hit under the old always-excerpts-only revalidation). |
| `created_at` / `updated_at` | timestamptz | |

`extracted_facts` stores the bounded primary facts parsed from a document, each
with provenance (page / table location), an extraction confidence, a validation
status and a human-review flag. Table/OCR-derived facts must clear stricter
validation (label/value/unit/period + table-column alignment + cross-field
arithmetic + cross-method agreement; OCR downgraded); anything short of the bar is
retained `excerpt_only` and is never a structured fact.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `extracted_document_id` | UUID FK → extracted_documents.id | `ON DELETE CASCADE`; index `ix_extracted_facts_extracted_document_id` |
| `label` | str(200) | |
| `value_numeric` | numeric nullable | |
| `value_text` | text nullable | |
| `unit` / `currency` / `scale` / `period` | str nullable | |
| `page_number` | int nullable | provenance |
| `table_location` | str(200) nullable | provenance (table/cell) |
| `extraction_method` | str(50) | native / table / ocr |
| `confidence` | float | |
| `validation_status` | str(50) | `validated` / `excerpt_only` / `rejected` |
| `needs_human_review` | bool (default true) | always true for extracted facts |
| `is_active` | bool (default true) | **Migration 017 (Phase 32A corrective).** True for the CURRENT active representation of this (document, label, period, scope); a document revalidation that completely re-derives its fact set flips the prior active rows to `false` (never deleted — audit/history preserved) and inserts the new set active. Every query feeding a current report filters `is_active = true`; index `ix_extracted_facts_document_active` on `(extracted_document_id, is_active)`. |
| `scope_type` | varchar(20) nullable | **Migration 018 (private-use readiness PR-A).** `'group'` \| `'segment'` \| NULL. The COARSE, decidable semantic the report layer branches on, so "is this the consolidated figure?" never depends on string-matching a label table at read time. NULL means UNKNOWN and is **never** coerced to `group` at write time. Derived by `app.services.sources.fact_scope.parse_scope`, the single vocabulary shared by the parser, the writer and every reader. |
| `scope_name` | varchar(200) nullable | The normalized as-found segment label (e.g. `Specialist Watchmakers`) for display and diagnostics. NULL for `group` and for unknown. |
| `scope_key` | varchar(220) nullable | Derived identity — `'group'` \| `'segment:<casefolded name>'` \| NULL — and part of a fact's dedupe/supersession IDENTITY alongside `(label, period, value)`. Without it a Group and a segment figure that share a value collapse into one row. Casefolded so label whitespace/casing drift cannot split one series in two; the distinct NAME is still preserved on `scope_name`. Index `ix_extracted_facts_document_scope` on `(extracted_document_id, scope_key)`. |
| `created_at` | timestamptz | |

ORM models: `ExtractedDocument` / `ExtractedFact` in
`apps/api/app/models/extracted_document.py`.

---

### Document Ingestion Attempts (Phase 32A Slice 5B.1)

> **Implemented — PR open, pending staging validation.** Migration `014`
> (`014_add_document_ingestion_attempts.py`, reversible / additive / backfill-free)
> creates one internal-only table. Rows are only ever written when BOTH
> `PRIMARY_DOCUMENT_INGESTION_ENABLED` and `REPORT_CITATION_PERSISTENCE_ENABLED`
> are on; with either flag off the writer issues no query and the table stays
> empty. No financial numbers, no valuations, no recommendations — this is
> ingestion telemetry, not evidence.

Slice 5A only wrote an `extracted_documents` row when a document reached
`status = 'extracted'`, so every FAILED attempt persisted nothing: a staging run
that tried documents across seven issuers left `extracted_documents` /
`extracted_facts` at 0/0 with no durable record of what was tried or why it
failed. `document_ingestion_attempts` is that record — one row per
`(company_id, agent_run_id, url_hash)` attempt, **updated in place** when the same
URL is re-attempted in the same run.

Bounded and secret-free by construction. **Never stored:** raw provider or
exception text, secrets / signed query strings (the URL is canonicalized +
credential-stripped before it is hashed or stored), exact HTTP status codes (only
the class), document bodies, extracted excerpts or OCR text.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `company_id` | UUID FK → companies.id nullable | `ON DELETE SET NULL`; index `ix_document_ingestion_attempts_company_id` |
| `agent_run_id` | UUID FK → agent_runs.id nullable | `ON DELETE SET NULL`; index `ix_document_ingestion_attempts_agent_run_id` |
| `canonical_url` | str(2000) | credential-stripped canonical URL (truncated, never rejected) |
| `url_hash` | str(64) | sha256 of `canonical_url`; index `ix_document_ingestion_attempts_url_hash` — signed-token variants of one document hash identically |
| `source_type` | str(50) | e.g. `company_ir_primary_document` |
| `source_tier` | str(50) | evidence tier (e.g. `T1_primary_filing`) |
| `doc_kind` | str(50) nullable | e.g. annual report / registration document / IR page |
| `discovery_strategy` | str(50) nullable | how the candidate URL was found |
| `attempted_at` | timestamptz | server default `now()` |
| `status` | str(50) | **CLOSED vocabulary**: `extracted`, `metadata_only`, `unsupported`, `encrypted`, `password_protected`, `malformed`, `rejected_security`, `timeout`, `extraction_failed` — an unrecognised status is SKIPPED, never stored. `discovered` and `fetched` are RESERVED members of the vocabulary that no writer currently emits (a candidate ranked out before a fetch produces no row in Slice 5B.1) |
| `failure_code` | str(50) nullable | **CLOSED, sanitized vocabulary**: `blocked_host`, `blocked_scheme`, `blocked_private_ip`, `blocked_redirect`, `redirect_limit`, `unsupported_content_type`, `http_client_error`, `http_server_error`, `fetch_timeout`, `extraction_timeout`, `not_a_pdf`, `encrypted_pdf`, `password_protected_pdf`, `malformed_pdf`, `scanned_no_text`, `empty_extraction`, `budget_exhausted`, `client_unavailable`, `missing_cik`, `conflicting_cik`, `malformed_accession`, `invalid_sec_url`, `no_primary_filing_document`, `preflight_budget_exhausted`, `ocr_document_too_large`, `ocr_page_limit_exceeded`, `ocr_timeout`, `ocr_provider_throttled`, `ocr_provider_error`, `ocr_malformed_result`, `ocr_low_confidence`, `ocr_budget_exhausted`, `unknown` — anything else is downgraded to `unknown` so raw provider text can never reach the DB. The six `*_cik`/`*_accession`/`*_sec_url`/`*_document`/`preflight_*` codes (Slice 5B.1 hotfix) cover a KNOWN candidate that never reached a network fetch — an unresolvable or conflicting SEC filer identity, a malformed accession, an unsafe filename, no selectable primary document, or the preflight time/attempt budget running out before this candidate's own fetch could start. The eight `ocr_*` codes (Phase 32A Slice 5B.2) cover a real-OCR attempt that did not produce usable content — each maps onto one of the THREE pre-existing statuses (`metadata_only` / `timeout` / `extraction_failed`), never a new status |
| `pinned` | bool nullable | tri-state: `true` = the connection was pinned to a pre-validated address (ADR-015); `false` = an honest "not pinned" (kill-switch off, or pinning unavailable); NULL = no fetch happened. Never claims pinning that did not occur. |
| `mime_type` | str(100) nullable | |
| `http_status_class` | str(10) nullable | `2xx` / `3xx` / `4xx` / `5xx` **only** — never the exact code |
| `extraction_method` | str(50) nullable | native pdf / html / ocr (NULL when nothing was extracted) |
| `page_count` | int nullable | |
| `content_hash` | str(64) nullable | sha256 of the raw bytes when a body was obtained — ties the attempt to its `extracted_documents` row without duplicating it |
| `fetch_ms` / `extraction_ms` / `total_ms` | int nullable | wall-clock telemetry |
| `created_at` / `updated_at` | timestamptz | |

Idempotency key: UNIQUE `uq_document_ingestion_attempts_run_url` on
`(company_id, agent_run_id, url_hash)`. PostgreSQL NULLs never collide inside a
UNIQUE constraint, so a NULL `company_id` / `agent_run_id` is not protected by the
constraint alone — the writer service **also** pre-queries for the existing row
and updates it in place (the constraint is the backstop, the pre-query is the
guarantee).

ORM model: `DocumentIngestionAttempt` in
`apps/api/app/models/document_ingestion_attempt.py`. Writer + bounded per-status
summary reader: `apps/api/app/services/document_ingestion_attempt_service.py`
(flush-only — the caller owns the commit).

---

### Deep Field Review (Phase 32A Slice 6D)

Migration `015`. Two tables recording a **comparative** review of the
already-completed analyses of 2+ candidates from ONE discovery run. This is a
THIRD council, distinct from the discovery council (candidate-list triage) and
the single-company council. **Nothing here is recomputed**: every stored summary
re-presents data already persisted on the candidate's report.

**`field_review_runs`** — one Deep Field Review job.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `discovery_run_id` | UUID FK → discovery_runs.id | `ON DELETE CASCADE`; index `ix_field_review_runs_discovery_run_id` |
| `status` | str(50) | **CLOSED vocabulary**: `pending`, `running`, `completed`, `completed_with_warnings`, `failed`, `insufficient_candidates`. Index `ix_field_review_runs_status` |
| `included_candidate_count` | int | how many candidates were actually compared |
| `missing_candidate_count` | int | how many could NOT be compared (all of them are recorded — see below) |
| `llm_used` | bool | honest: `true` only when a client really ran the council |
| `council_version` / `provider` / `model` | str nullable | never the Azure *deployment* name |
| `agents_completed` / `agents_failed` | int | honest per-run tallies |
| `field_quality` | str(20) nullable | `strong` \| `adequate` \| `thin` \| `failed` — an internal field-quality label, **never a rating** |
| `safety_valid` | bool nullable | `false` when the defensive re-scan flagged the payload (flagged, never silently stripped) |
| `review_json` | JSONB nullable | the full safety-scanned result (all eight agents' outputs, the three priority buckets, the disclaimer). **Never raw prompts or completions** |
| `warnings_json` | JSONB nullable | citation/safety issue notes |
| `error` | str(200) nullable | short, safe reason code only — never a raw exception string |
| `human_review_required` | bool | server default `true`; nothing here is publishable |
| `started_at` / `completed_at` / `created_at` / `updated_at` | timestamptz | index `ix_field_review_runs_created_at` |

**`field_review_candidate_summaries`** — one row per candidate **considered**,
included **or** excluded. An excluded candidate is never silently dropped
(CLAUDE.md rule 8: rejected cases are learning data).

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `field_review_run_id` | UUID FK → field_review_runs.id | `ON DELETE CASCADE`; index `ix_field_review_candidate_summaries_run_id` |
| `discovery_candidate_id` | UUID FK → discovery_candidates.id nullable | `ON DELETE SET NULL` — research history survives a candidate deletion. Constraint name shortened to `fk_field_review_summaries_candidate_id_discovery_candidates` (the fully symmetrical name is 69 chars; PostgreSQL rejects identifiers over 63). Index `ix_field_review_candidate_summaries_candidate_id` |
| `report_id` | UUID FK → reports.id nullable | `ON DELETE SET NULL`; index `ix_field_review_candidate_summaries_report_id` |
| `citation_ref` | str(20) | the id the council cited this company by (`F1`, `F2`, …); excluded candidates get an `X`-prefixed ref so they can never collide with a cited company id |
| `ticker` / `exchange` | str nullable | |
| `included` | bool | server default `false` |
| `exclusion_reason` | str(50) nullable | **CLOSED vocabulary**: `no_analysis_run`, `report_deleted`, `draft_only`, `not_schema_valid`, `over_company_cap`. NULL when `included` |
| `data_provenance` | str(20) nullable | `real` \| `mock` \| `mixed` \| `unknown`, carried from the report — never guessed. A non-`real` company is **included with a caveat**, never dropped |
| `priority_tier` | str(50) nullable | **CLOSED vocabulary**: `strongest_candidates`, `second_tier`, `blocked_insufficient_evidence` — internal research buckets, **never** BUY/SELL/HOLD/WATCH |
| `summary_json` | JSONB nullable | the bounded `FieldReviewCompanySummary` actually sent to the council (NULL for an excluded candidate) |
| `created_at` | timestamptz | |

Uniqueness: UNIQUE `uq_field_review_candidate_summary_run_ref` on
`(field_review_run_id, citation_ref)` — one company can occupy a given citation
id at most once per review.

**Input linkage rule (load-bearing):** a candidate's report is resolved through
`discovery_candidates.analysis_report_id` **only**. There is deliberately **no**
"latest report for this company_id" fallback — that would resurrect the
from-company scoping bug fixed earlier in Phase 32A and could silently substitute
a report generated for a *different* run of the same company.

ORM models: `FieldReviewRun`, `FieldReviewCandidateSummary` in
`apps/api/app/models/field_review.py`. Resolution + async job orchestration:
`apps/api/app/services/field_review_service.py`.

---

### Research Corpus (V3.1) — `develop/v3` ONLY, NOT DEPLOYED

**Migrations 021-025. None applied to any deployed environment; the local dev
database is at 018.** Nothing writes to any of these tables unless
`V3_CORPUS_ENABLED` is on, which is off by default — and even then
`V3_ARTIFACT_STORE_BACKEND` defaults to `none`, so enabling the corpus does not by
itself store a byte anywhere.

```
research_artifacts                     raw bytes, content-addressed        (021)
   └─< research_document_versions      one RETRIEVAL                       (022)
research_documents                     the LOGICAL document                (022)
   └─< research_document_versions
          └─< research_document_derivations   one PARSE (version + budget) (023/025)
                 ├─< research_document_pages        full page text         (023)
                 ├─< research_document_sections     heading path + scope   (023)
                 ├─< research_document_tables       the GRID               (023)
                 └─< research_document_chunks       the retrieval unit     (024)
```

The five layers are separate because they answer different questions and change
at different rates:

| Layer | Identity | Changes when |
|---|---|---|
| `research_artifacts` | SHA-256 of the raw bytes | Never. Bytes are immutable; only the storage key and the retention state move. |
| `research_documents` | `(company_id, document_key)` — `annual_report:2025`, or `url:<digest>` when the document declares nothing | A new logical document is seen. |
| `research_document_versions` | `(document, content_hash)` | The document is re-published or restated. Immutable once written; exactly one is `is_current`. |
| `research_document_derivations` | `(version, pipeline_version, extraction_profile)` | A parser improves, or a larger budget re-reads the document. Exactly one is `is_active`; superseded ones are **kept**. |
| `research_document_chunks` | a derived `chunk_id`, stable across reindexing | Only with a new derivation. |

Three properties are worth knowing before querying any of it:

1. **A NULL is a statement.** `storage_key` NULL means the bytes are not
   retained (policy, or a retention sweep) — `storage_backend` says `'none'` so it
   is never ambiguous. `period_key` NULL means the document stated no period, never
   a bare year. `published_at` NULL means no publication date was printed, and it
   is never filled from `retrieved_at`. `page_count` is never backfilled from
   `pages_persisted`, so "we read 40 of 169" cannot become a claim of completeness.
2. **Nothing is deleted.** A superseded derivation keeps its pages, sections,
   tables and chunks, so an evidence id recorded before a reprocess still resolves
   (CLAUDE.md rule 15). Only the search *index* is reconciled to the active
   derivation.
3. **The V2 path is untouched.** `extracted_documents` keeps being written exactly
   as before; `research_document_versions.extracted_document_id` points back at it,
   so a corpus read for a document not yet re-ingested falls back to that row's
   bounded `excerpts_json`.

ORM models: `apps/api/app/models/research_artifact.py`,
`research_document.py`, `research_derivation.py`, `research_chunk.py`.
Services: `apps/api/app/services/corpus/`.

---

### Entity Master (V3.2) — `develop/v3` ONLY, NOT DEPLOYED

**Migrations 026-027. Not applied to any deployed environment; the local dev database
is at 018.** Nothing writes to any of these tables unless
`V3_ENTITY_MASTER_ENABLED` is on, which is off by default. **`companies` is not
touched by this migration** — no column added, no constraint changed, no FK
pointed at it. The link between the two identity models is
`companies.legal_entity_id` and it arrives in slice 2.2, with the backfill, in one
place.

```
legal_entities                     the issuer as a LEGAL PERSON        (026)
   +-< securities                  one INSTRUMENT it issued            (026)
   |      +-< security_listings    one VENUE listing                   (026)
   |      +-< entity_identifiers   isin, figi                          (026)
   +-< entity_identifiers          lei, cik, company_register          (026)
   +-< entity_aliases              former names, trade names           (026)
```

Why this exists, in this repository's own incident history: `companies` is keyed
`UNIQUE (ticker, exchange)`, and looking a bare ticker up in SEC's
`company_tickers.json` returned **Boeing's** CIK for BAE Systems, Moelis for LVMH
and Estee Lauder for EssilorLuxottica. After 026 a CIK is an identifier *of a legal
entity*, reachable only through listing -> security -> entity, and it is never
derived from a ticker string.

| Table | Identity | Changes when |
|---|---|---|
| `legal_entities` | `entity_key` — `lei:...`, `cik:...`, `register:DK:...`, or `listing:XCSE:PNDORA` | A new issuer is seen. The key is **never rewritten**; a stronger identifier arriving later does not renumber the entity, because that would be an implicit merge. |
| `securities` | `(legal_entity_id, security_key)` | A new instrument — a share class, an ADR. |
| `security_listings` | `(venue_key, ticker)` **while the window is open** | A listing starts, changes symbol or is delisted. A ticker change **closes one window and opens another**; it is never an `UPDATE` to `ticker`, which would rewrite history. |
| `entity_identifiers` | `(scheme, value_normalized, scope_key)` **while the window is open** | An identifier is established, superseded or re-verified. |
| `entity_aliases` | `(legal_entity_id, alias_type, normalized_alias)` | A rename or a trade name is recorded. |

Four properties are worth knowing before querying any of it:

1. **Four uniqueness guarantees are enforced by the DATABASE, not by a writer.**
   `ix_security_listings_current_venue_ticker` makes two live issuers sharing a
   ticker on one venue impossible; `ix_entity_identifiers_current_value` makes two
   subjects currently holding one LEI/CIK/ISIN impossible;
   `ix_securities_one_primary` and `ix_security_listings_one_primary` make "at most
   one primary" a constraint. All four are **partial** unique indexes, and both
   `venue_key` and `scope_key` are `NOT NULL` precisely because PostgreSQL treats
   NULLs as distinct in a unique index — a nullable discriminator would have
   silently permitted the collisions the indexes exist to prevent.
2. **Identifiers are validated on write, not stored on trust.** A LEI failing its
   ISO 7064 MOD 97-10 checksum and an ISIN failing its Luhn check digit are
   **refused**, never recorded at a low confidence. `checksum_verified` is a column
   rather than an assumption: it is `true` only for LEI and ISIN. A CIK has no
   check digit, and a FIGI's is deliberately not validated —
   [OPEN DECISION #10](v3/OPEN_DECISIONS.md#10-openfigi-usage-and-licensing) is the
   user's and no source populates one. CUSIP is **not** a recognised scheme: it is
   licensed data, so adding it is a governance decision.
3. **`security_listings.quote_currency` is the price-QUOTE unit**, from
   `price_quote_currency_for_exchange` — LSE main-market equities are quoted in
   pence (`GBX`). It is deliberately not called `currency`, because joining it
   against an issuer's *reporting* currency mislabels every London price as 100x
   its real pound value.
4. **Names are never identity.** There is no unique index on `legal_name`: two
   entities may legally share a name in different jurisdictions, and a unique name
   would force exactly the merge this schema exists to prevent. `normalized_name`
   and `entity_aliases` are candidate-generation inputs for slice 2.3's resolver,
   which weighs them beside identifiers; nothing resolves an entity from a name
   alone.

**Migration 027 links the two identity models**: `companies.legal_entity_id`, a
**nullable** FK with `ON DELETE SET NULL`. That direction is lineage, not
composition — deleting a legal entity must never delete the `companies` row a
thousand reports point at — which is the opposite of every FK *inside* the entity
master, deliberately. `companies` is otherwise unchanged: `UNIQUE (ticker,
exchange)` remains and exactly one nullable column was added, so
`release/v2-current` code runs against it unmodified.

`legal_entity_id` NULL is a permanent, meaningful state and not only a
transitional one. `backfill_entities_from_companies` refuses to link a row when two
`companies` rows derive one entity key with **different names** — NYSE and NASDAQ
collapse onto one venue key, so that is reachable — because picking one would be
the silent merge the entity master exists to prevent. The compatibility adapter
(`app/services/entities/compatibility.py`) falls back to the `companies` row and
**reports which of the two answered**, so a caller that must not attach a CIK or a
financial fact to a ticker-string identity can tell.

The backfill is resumable, idempotent, bounded, and **called by nothing** — a
backfill that starts itself on the first request after a deploy is how a migration
becomes an outage.

ORM models: `apps/api/app/models/legal_entity.py`, `company.py`.
Services: `apps/api/app/services/entities/`.

---

## Planned Tables (Phase 4+)

These tables are designed in the tech spec but not yet migrated:

### Users & Accounts
- `users` — id, email, name, role
- `user_preferences` — sector/region preferences, risk level
- `portfolios`, `portfolio_positions` — manual portfolio input (no broker)

### Research Knowledge Base
- `source_chunks` — text chunks for RAG (Phase 4)
- `research_packages` — per-company research collection (Phase 4)

### Analysis & Recommendations
- `analyses` — bull/bear case, ratings, confidence scores
- `recommendations` — published investment signals with performance tracking

### Prompt Management
- `prompt_templates`, `prompt_versions` — versioned agent prompts
- `judge_evaluations` — recommendation quality scores

See `Implementation_docs/INVESTINGBUDDY_TECH_SPEC.md` Section 12 for full column-level schema.

---

## Migration 041 — research question graph, finding ownership, thesis lineage (V3.18)

**Additive only**: nullable columns and two non-unique indexes on six existing tables. No
column altered, renamed or dropped, no constraint changed, no backfill. `NULL` means
"written before V3.18" on every one. Downgrade drops only what it added. Verified
`040 → 041 → 040 → 041` on PostgreSQL 16.

| Table | Columns | Why |
|---|---|---|
| `research_questions` | `domain`, `why_it_matters`, `owner_role`, `depends_on_json`, `required_metrics_json`, `evidence_contract_json`, `search_intents_json`, `contract_status`, `contract_detail_json`, `unresolved_reason`, `acquisition_log_json` | The flat question list becomes a graph whose nodes say who owns them, what answers them, what was tried and why it stopped. `resolution_status` and its CHECK are untouched — the contract outcome has its own column. |
| `research_findings` | `topic_key`, `domain`, `claim_key`, `references_finding_ids_json`, `source_kinds_json` | One owner per observation; a restatement becomes a reference. |
| `research_gaps` | `knowledge_state` | Whose gap it is: `not_acquired_by_platform` vs `not_disclosed_by_issuer`. |
| `research_runs` | `thesis_json` | The discovery thesis that caused the research. |
| `research_leads` | `matched_excerpt`, `claimed_metric`, `claimed_geography` | What verification actually matched, and what the number was about. |
| `macro_series` | `commodity` | External quantitative series queryable by material. |

**Deploy order.** 041 ships in a PR with **no ORM change**, so applying it is inert and it
may be applied any time before the slices that map these columns are deployed. The reverse
order (ORM columns on a schema without them) fails every query on the table. Apply with
the SSH runbook in `docs/DEPLOYMENT.md`; the deploy workflow never runs migrations.

## Migration 042 — web search and fetch provenance (open-web W1)

**Additive only**: three new tables, no existing column touched, no unique index. Every
lineage FK (`research_jobs`, `discovery_runs`, `agent_runs`, `companies`) is nullable with
`ON DELETE SET NULL`, so deleting a job never deletes its search audit. Downgrade drops
exactly these three tables. Verified `041 → 042 → 041 → 042` on PostgreSQL 16
(`tests/test_web_w1_search_postgres.py`). Spec: `docs/open-web-research-spec.md` §15.1,
§22.3, §26.3.

| Table | Columns | Why |
|---|---|---|
| `web_search_queries` | `research_job_id`, `discovery_run_id`, `agent_run_id`, `company_id`, `stage`, `family`, `origin`, `template_version`, `query_text`, `request_hash`, `filters_json`, `provider`, `executed`, `provider_request_id`, `http_status`, `network_call_count`, `latency_ms`, `result_count`, `cost_units_json`, `error_code`, `served_from_query_id` (self-FK, SET NULL), `created_at` | The network fact of every query issued **or refused**. `executed=true` only on a 2xx with a request id and a parsed result list. A query refused for a private token (rule G1) or a credential is stored as `[withheld: <code>]` with `request_hash = withheld:<code>` — never its text or a hash of it. `filters_json` = `{requested, enforced_by, client_filtered_count, date_unchecked_count}`. A cache serve or in-batch duplicate is `executed=true`, `network_call_count=0`, `provider_request_id=NULL` and points at the original through `served_from_query_id`. Every query, including refused ones, is checked for credentials and private tokens (text AND filters) first; other refused text is stored URL-secret-stripped and truncated to 400 characters. Result URLs are stored without credential-bearing parameters. |
| `web_search_results` | `query_id` (CASCADE), `rank`, `url`, `canonical_url`, `domain`, `title`, `snippet`, `published_hint`, `language_hint`, `provider_score`, `disposition`, `disposition_reason`, `created_at` | One row per normalised result. Title/snippet are untrusted and NULL when the provider's `result_storage` forbids keeping them. `disposition` is `candidate` until W2 selection. |
| `web_fetch_attempts` | `research_job_id`, `discovery_run_id`, `web_search_result_id`, `parent_attempt_id`, `origin`, `requested_url`, `final_url`, `canonical_url`, `redirect_chain_json`, `policy_decision`, `robots_decision`, `tdm_decision`, `http_status`, `mime_served`, `mime_sniffed`, `bytes`, `truncated`, `content_hash`, `fetch_ms`, `status`, `failure_code`, `created_at` | Open-web fetch audit. Schema only in W1; written from W2. |

Indexes: `web_search_queries(research_job_id)`, `(discovery_run_id)`,
`(request_hash, provider, created_at)` (the 24 h search cache), `web_search_results(query_id,
rank)`, and the two lineage columns plus `web_search_result_id` on `web_fetch_attempts`.

**Deploy order.** Nothing reads or writes these tables while `V3_WEB_SEARCH_ENABLED` is off
(the default), so the W1 code is inert on a database without 042; the admin audit endpoint
answers 503 naming the migration. Apply 042 before turning the flag on (decision U9).

## Migration 043 — report reconciliation: gap closure and temporal supersession

**Additive only**: four nullable columns, one self-referencing foreign key
(`ON DELETE SET NULL`) and three CHECKs every existing row satisfies. No backfill. Verified
`041 → 043 → 041 → 043` on PostgreSQL. (`down_revision` is `042`, the web-search
provenance migration; the chain is `041 → 042 → 043`.)

| Table | Columns | Why |
|---|---|---|
| `research_gaps` | `reconciliation_status`, `reconciliation_json` | The final reconciliation's verdict — `closed` / `partially_closed` / `superseded` / `still_open` — with the fields the gap is about and the findings, fact or document that addressed it. `ck_research_gaps_reconciled_closed_names_a_finding`: a gap is reconciled `closed` only when `closed_by_finding_id` is set (written through `ledger.close_gap`). |
| `research_findings` | `source_published_at`, `superseded_by_finding_id` | When the cited source was published (newest cited date, only when every cited item is dated), and the newer finding that replaced this one as current guidance. `ck_research_findings_not_superseded_by_itself`. |

`research_findings.claim_key` (041, previously never written) now carries the fields a
finding states from the closed vocabulary in `services/research_fields.py`, plus the project
it names: `metric:capex@foo`.

**Deploy order.** The ORM maps these columns in the same PR. The V3 pipeline checks
`schema_readiness.migration_043_readiness` before it writes and degrades with a named reason
("migration 043 is not applied") rather than failing; `GET /company-research/schema-readiness`
reports it under `migration_043`.

### `web_fetch_attempts` as written by open-web W2 (no new migration)

W2 (`services/web_research/fetch.py`) writes one row per **physical** attempt; the table
from 042 is unchanged. Rows are written only while `V3_WEB_FETCH_ENABLED` is on (off →
refusal `web_fetch_disabled`, no row, so 042 need not exist).

| Column | W2 values |
|---|---|
| `origin` | `search` / `crawl` / `user` / `lead` for pages; `robots` / `tdm` for each robots.txt / TDMRep request (own rows, same run lineage) |
| `status` | `fetched` · `fetched_partial` (body cut at its class cap — **never** a complete document) · `discovered_not_retrievable` · `refused` · `failed` · `retried` (a physical attempt that was retried; the next row is the same logical fetch) · `negative_cached` |
| `policy_decision` | `allowed` · `denied` (URL shape, SSRF guard, domain denylist, redirect limit) · `budget_refused` · `negative_cached` |
| `robots_decision` | `allowed` · `disallowed` · `no_robots` (robots.txt answered 4xx) · `unavailable` (5xx/429/unreachable → fail closed) |
| `tdm_decision` | `tdm_not_reserved` · `tdm_reserved` · `tdm_unknown` (tdmrep.json unreachable) |
| `failure_code` | e.g. `http_403`, `http_404`, `captcha`, `login_wall`, `consent_wall`, `paywall_jsonld`, `robots_disallowed`, `robots_unavailable`, `tdm_reserved`, `unsupported_type`, `decompression_bomb`, `blocked_host`, `blocked_private_ip`, `blocked_scheme`, `denylisted_domain`, `dns_failure`, `redirect_limit`, `policy_file_redirect_limit`, `connect_error`, `fetch_timeout`, `transport_error` (any unexpected internal error — coded, never raised), `run_deadline` (a robots.txt/TDMRep request cut off by the run's own deadline), `budget:<limit>` (incl. `budget:max_pdfs`, `budget:max_per_domain`) |
| `mime_served` / `mime_sniffed` | the served media type and the type named by the magic bytes; the body is routed by the sniffed one |
| `redirect_chain_json` | `[{"url", "status"}…]`, a refused hop as `{"url", "refused": <code>}`. The **last** entry may carry `"meta"`: `etag`, `last_modified` (W3 revalidation), `rel_canonical`, `rel_canonical_honoured`, `rel_canonical_reason`, `charset`, `charset_source`, `js_required`, `mime_mismatch`, `tdm_signals`, `filename_hint`, `upgraded_from_http`, `crawl_delay`, `denylist_version` |

No string with NUL, another C0 control or a lone surrogate is ever written (PostgreSQL
rejects them and the flush would poison the caller's session): such a URL is stored as
`<unparseable-url>` and any other such string, in a column or in the chain/meta JSON,
has those characters replaced by U+FFFD. Every URL column holds the W0 stored form (credential-like query parameters, userinfo and
the fragment removed); `canonical_url` additionally drops tracking parameters and may be a
same-registrable-domain `rel=canonical`. Page text is never stored here.

## Migration 043 — report reconciliation: gap closure and temporal supersession

**Additive only**: four nullable columns, one self-referencing foreign key
(`ON DELETE SET NULL`) and three CHECKs every existing row satisfies. No backfill. Verified
`041 → 043 → 041 → 043` on PostgreSQL. `down_revision` is `042` (re-pointed from `041` when
the report-reconciliation branch was merged with the open-web line).

| Table | Columns | Why |
|---|---|---|
| `research_gaps` | `reconciliation_status`, `reconciliation_json` | The final reconciliation's verdict — `closed` / `partially_closed` / `superseded` / `still_open` — with the fields the gap is about and the findings, fact or document that addressed it. `ck_research_gaps_reconciled_closed_names_a_finding`: a gap is reconciled `closed` only when `closed_by_finding_id` is set (written through `ledger.close_gap`). |
| `research_findings` | `source_published_at`, `superseded_by_finding_id` | When the cited source was published (newest cited date, only when every cited item is dated), and the newer finding that replaced this one as current guidance. `ck_research_findings_not_superseded_by_itself`. |

`research_findings.claim_key` (041, previously never written) now carries the fields a
finding states from the closed vocabulary in `services/research_fields.py`, plus the project
it names: `metric:capex@foo`.

**Deploy order.** The ORM maps these columns in the same PR. The V3 pipeline checks
`schema_readiness.migration_043_readiness` before it writes and degrades with a named reason
("migration 043 is not applied") rather than failing; `GET /company-research/schema-readiness`
reports it under `migration_043`.

## Migration 044 — web documents in the Research Corpus (open-web W3)

Numbered **044** because 043 belongs to the report-reconciliation branch; `down_revision`
is **`043`** (re-pointed from `042` at the merge; the chain is `041 → 042 → 043 → 044`).
 **Additive only**: every new
column is nullable with no default and no backfill; no existing column is altered or
dropped. Downgrade drops exactly what upgrade added. Verified `042 → 044 → 042 → 044` on
PostgreSQL (`tests/test_web_w3_postgres.py`). Spec: `docs/open-web-research-spec.md` §12.2,
§26.3 (listed there as "043").

| Table | Added | Why |
|---|---|---|
| `research_documents` | `subject_scope` (`company` · `theme` · `industry` · `macro`) | A theme/industry document has no single company. NULL on every pre-W3 row ("not recorded", never "company"). Themes are subject ROWS, not a column: one document serves many themes. |
| `research_documents` | partial **unique** index `ix_research_documents_companyless_key` on `document_key WHERE company_id IS NULL` | `(company_id, document_key)` never deduplicates a company-less row (NULLs are distinct). Upgrade first checks for existing duplicate company-less keys and stops with a message rather than a bare constraint error. |
| `research_document_subjects` (new) | `research_document_id` (CASCADE), `company_id` (SET NULL), `legal_entity_id` (SET NULL), `relation` (`primary` · `mentioned` · `competitor` · `customer` · `supplier` · `theme`), `confidence` (`exact_identifier` · `domain` · `name_context` · `name_only`, or NULL for a run-assigned primary), `method`, `scope_key`, `evidence_chunk_id`, `theme_key` (set iff `relation='theme'`, CHECK), `created_at` | One article about three companies = one document, three rows. A brand mention carries `segment:<name>` / `brand:<name>`, never `group`. Unique index `ux_research_document_subjects_identity` on `(research_document_id, coalesce(company_id), coalesce(legal_entity_id), relation, coalesce(scope_key), coalesce(theme_key))`; writers insert `ON CONFLICT DO NOTHING`. Retrieval (`subject_company_ids`): a `primary` / `exact_identifier` / `domain` row admits the whole document, any weaker row only its `evidence_chunk_id`; such hits are `via_subject` with a `segment` or `mention` scope, never Group. |
| `research_document_versions` | `web_fetch_attempt_id` (FK `web_fetch_attempts`, SET NULL), `use_constraint`, `injection_suspect`, `simhash` (BIGINT, signed 64-bit), `origin_key`, `published_at_source` (`json_ld` · `meta` · `url` · `text`) | Spec list. |
| `research_document_versions` | `source_class`, `web_extractor_version` | **Beyond the spec list**: the §13.1 source class the retrieval filter reads (nothing else stores it), and `WEB_EXTRACTOR_VERSION` (web documents are stamped separately from `CURRENT_EXTRACTION_PIPELINE_VERSION`). |
| `research_leads` | `web_search_result_id` (FK SET NULL), `research_document_version_id` (FK SET NULL) | An `ev:x:` id resolves to the stored version of the bytes it was verified against. |

Indexes: `research_document_subjects(theme_key)`, `research_document_versions(web_fetch_attempt_id)`,
`research_leads(research_document_version_id)`, `research_document_subjects(research_document_id)`,
`(company_id)`, and the partial unique index above.

**Web version values** (written only by `services/web_research/ingest.py`, only while
`V3_WEB_CORPUS_INGEST_ENABLED` and `V3_CORPUS_ENABLED` are on): `transport =
open_web:<provider|direct|lead>`, `content_origin` / `origin_key` = the publisher's
registrable domain, `access_class` from the source class (`public_official` for
government/regulator/specialist hosts, `public_issuer` for a verified issuer domain, else
`public_web`), `source_tier` from the class table. The document is keyed by address
(title-only period policy), so two different articles can never merge under a
`<kind>:<period>` key. `ExtractedDocument.source_type = open_web`, shared by content hash.

**Deploy order.** The W3 ORM maps these columns, so every read of the four tables needs
044 in place: apply 044 **before** deploying the W3 code (decision U9), exactly as 041.

## Migration 045 — statement kind on research findings (ADR-088)

`down_revision` is **`044`**. **Additive only**: two nullable columns, no default, no
backfill; downgrade drops exactly what upgrade added. (Other closure branches may also
number a migration 045; whichever merges second is renumbered at the merge.)

| Table | Added | Why |
|---|---|---|
| `research_findings` | `statement_kind` VARCHAR(20), CHECK `ck_research_findings_statement_kind` (NULL or `actual` · `guidance` · `forecast` · `target` · `estimate` · `unknown`) | What the statement IS, declared by the investigator at extraction. NULL on every pre-045 row ("not recorded"). |
| `research_findings` | `statement_kind_basis` VARCHAR(120) | How the kind was reached: `model`, `not_declared`, `forward_cue`, or for the period invariant `reclassified_period_not_ended:<period>@<end>` / `withheld_period_not_ended:<period>@<end>`. Never statement text. |

A statement withheld by the invariant is stored with `verification_status = 'withdrawn'`
(every reader already excludes withdrawn rows) and its reason in `statement_kind_basis`;
the run's admin record lists it under `v3_research.statement_kinds`. A non-actual row
never enters a contradiction with a reported value and never answers a gap asking for a
reported money value.

**Deploy order.** The ORM maps both columns: apply 045 **before** deploying the code.
The V3 pipeline checks `schema_readiness.migration_045_readiness` and degrades with a
named reason; `GET /company-research/schema-readiness` reports it under `migration_045`.

## `research_job_id` — the five lineage columns, and who writes them (V3.17.9)

Five tables carry a `research_job_id` foreign key to `research_jobs.id`. Between them they
are the whole record of what one durable research job retrieved, computed and spent.

**Every one of them was NULL in production until V3.17.9**, for two stacked reasons: the
id that reached the pipeline was an `AgentRun` id (dropped by the V3.13.1 guard, correctly
— writing it aborts the transaction and takes the V2 report with it), and three of the
five writers never took the argument at all.

| Table | Written by | Note |
|---|---|---|
| `research_runs` | `pipeline/v3_pipeline.py` → `ledger.open_run` | the argument existed since V3.5; no caller passed it |
| `research_tool_calls` | `agent_tools/session.py` `_record` | wired since V3.13; the id was wrong |
| `research_leads` | `agent_tools/external.py` → `providers/leads.persist_lead` | the argument existed since V3.13; no caller passed it |
| `calculation_records` | `agent_tools/calculations.py` `_persist` | the column existed since migration 030; nothing wrote it |
| `research_run_consumption` | `company_research_service._record_consumption` | **the money record** — `escalation.cost` attributes by this column alone |

The id is threaded explicitly from `ctx.job.id` as its own parameter
(`process_company_research_by_id(..., durable_job_id=...)`) and validated once by
`jobs/lineage.resolve_durable_job_id`, which is **fail-closed**: an id naming no
`research_jobs` row is dropped rather than written. It is never derived from an AgentRun
id, a company id, a timestamp or "the most recent job". A run with no durable job — the V2
background path — stores NULL, honestly.

`research_run_consumption.estimated_cost_usd` stays **nullable, and NULL means "no price
book configured", never "free"**. `ResearchDecision.cost_usd_total` is derived from it and
inherits the same rule.

---

## ADR-086 — gap status and text-stated finding periods (no migration)

There are no schema changes. The new values live in existing columns:

| Table | Column | Meaning |
|---|---|---|
| `research_gaps` | `reconciliation_json.gap_status` | The report's gap status: `OPEN` / `PARTIALLY_CLOSED` / `CLOSED` / `SUPERSEDED` / `NONCOMPARABLE` / `EXTRACTION_FAILED`. `reconciliation_status` keeps its four CHECK-constrained values (`NONCOMPARABLE` is stored as `partially_closed`, `EXTRACTION_FAILED` as `still_open`). `reconciliation_json.superseded_by_finding_id` names the later balance that superseded an older-dated balance gap. |
| `research_findings` | `period_type` | `text_stated` when `period_key` was read from a web finding's own statement (ADR-080 framing) rather than inherited from its evidence. It is NULL otherwise. |

## Migration 047 — relationship evidence (V3.20 slice 2.1)

`entity_relationships` becomes the company relationship graph: parent, ultimate parent,
significant holder, supplier/customer (spec §3.2).

| Change | Why |
|---|---|
| `subject_entity_id`, `object_entity_id` nullable | One end may be unresolved: "Customer A, 14% of revenue" is a concentration fact; a GLEIF parent may not be in the entity master yet. |
| `counterparty_name_raw`, `counterparty_name_key` | Name the unresolved end. The key is casefolded and punctuation-trimmed (`vocabulary.counterparty_key`). |
| `evidence_ref`, `source_kind`, `extraction_method`, `evidence_excerpt`, `as_of` | Every V3.20 edge carries its citation. The writer refuses a `supplier_of`, `ultimate_parent_of` or `significant_holder_of` edge, or any unresolved edge, with neither `source_url` nor `evidence_ref`. |
| `disclosed_share_pct` (0–100), `share_basis` | The disclosed share and what it is a share of (`revenue`, `receivables`, `purchases`, `voting_rights`, `capital`, `backlog`). |
| `period` NOT NULL default `''` | Part of the identity: FY2024 and FY2025 shares for one customer are two rows. |

New canonical types: `ultimate_parent_of` (alias `ultimately_controlled_by`), `significant_holder_of` (alias `significantly_held_by`) and `supplier_of` (alias `customer_of`). One fact is never two rows.

Checks: no self-reference when both ends are set; at least one end resolved; an unresolved end has a name key; share within 0–100. `ix_entity_relationships_current` is rebuilt with `period`, and two partial unique indexes cover an unresolved object and an unresolved subject.

Downgrade deletes rows with an unresolved end, and any period-split duplicates (they cannot exist under 028), then restores 028 exactly. Checked on PostgreSQL: upgrade, constraint violations, downgrade, re-upgrade. **Apply 047 before deploying the code**, because the ORM maps the new columns.

## Migration 048 — relationship reporting exceptions (V3.20 slice 2.2)

New table `entity_relationship_exceptions`. It holds a registry's stated reason for NOT reporting a parent.

GLEIF Level 2 answers "who is the parent?" in one of three ways:
- a parent LEI record, stored as an `entity_relationships` edge;
- a **reporting exception** (`NATURAL_PERSONS`, `NON_CONSOLIDATING`, `NO_KNOWN_PERSON`, `NON_PUBLIC` and its successors), stored as a row here;
- nothing at all, stored as no row (unknown).

A reporting exception is a fact about the company, and it is not "independent". The report shows it with GLEIF's reason.

| Column | Meaning |
|---|---|
| `legal_entity_id` | The entity that has no reported parent (FK `legal_entities`, cascade). |
| `relationship_type` | The edge that was not reported: `parent_of` or `ultimate_parent_of`. |
| `category`, `reason` | GLEIF's own values, as published. |
| `source`, `source_url`, `as_of` | The GLEIF URL and the retrieval date. |
| `effective_from`, `effective_to` | Effective-dated. A row is closed, never deleted, when GLEIF later reports a parent. |

There is one current row per (entity, relationship type), enforced by the partial unique index `ix_entity_relationship_exceptions_current`.

Downgrade drops the table. Checked on PostgreSQL: upgrade, downgrade, re-upgrade.

## Migration 049 — passive / ETF ownership (V3.20 slices 3.1–3.2)

Three new tables, filled by the offline N-PORT ingest (`scripts/ingest_nport.py`). Nothing in a research request writes them. The source facts are in `docs/v3.20-passive-ownership-spike.md`.

| Table | Holds |
|---|---|
| `funds` | One row per EDGAR series (`series_id`, unique): name, series LEI, registrant CIK and name, net assets with their report date, and `is_etf` / `is_index` with `fund_type_source` (`ncen`) and `fund_type_as_of`. |
| `security_passive_ownership` | Per (`identifier_kind`, `identifier`, `period`, `source_kind`), unique: what US-registered funds held of one security in one data-set period. Since slice 3.5 also `source_kind = issuer_file`: the curated ETFs' sponsor files, `period` = the newest file date (`2026-11-13`), `top_funds_json` one entry per fund with its own `as_of`, `domicile` (US / UCITS), `sponsor` and `match_basis` (`cusip` / `isin` / `ticker_us_exchange`). |
| `fund_holdings_ingests` | One row per (`source_kind`, `period`), unique: the status (`running` / `complete` / `failed`), the counts written, the error, and the timings. It makes the ingest idempotent per quarter. Issuer files log one row per file: `source_kind = issuer_file:<sponsor>:<ticker>`, `period` = the file date (the run date when the file was refused), `error` = the adapter's fail-closed reason. |

Columns of `security_passive_ownership`:

| Column | Meaning |
|---|---|
| `identifier_kind`, `identifier` | The security's ISIN, else its CUSIP, else the issuer LEI (ADR-061: an LEI names the issuer, so an LEI-only row covers every security of that issuer). |
| `period` | The DERA data set's quarter, e.g. `2026Q3`. It is a FILING quarter; the holdings are as of `report_date_min`–`report_date_max`. |
| `source_kind` | `nport` (SEC data sets) or `issuer_file` (an issuer's own holdings file, D8, slices 3.5–3.6). |
| `fund_count`, `etf_count`, `etf_unknown_count`, `index_fund_count` | Distinct series holding it. `etf_unknown_count` counts funds with no N-CEN type: never shown as "not an ETF". |
| `shares_held`, `etf_shares_held` | Sum of `BALANCE` where `UNIT = 'NS'` only. |
| `non_share_holdings` | Holdings in another unit (principal amount, contracts): counted, never added. |
| `value_usd` | Sum of `CURRENCY_VALUE` for USD-reported holdings. |
| `top_funds_json` | Up to 20 funds `{series_id, name, sponsor, unit, is_etf, shares, value_usd, pct_of_fund, report_date}`; share holdings first. |
| `source_url` | The DERA data-set URL, cited on every row. |

`is_etf` is three-valued (true / false / null) because the N-CEN data sets omit filings in schema 3.1 (EDGAR 25.2). Raw holdings and the ZIPs are not stored.

Downgrade drops the three tables. Checked on PostgreSQL: upgrade, downgrade, re-upgrade; the ORM matches the migrated columns, nullability, indexes and unique constraints.

## Migration 050 — earnings results (V3.20 slice 4.1)

New table `earnings_results`: one row per company × fiscal quarter (`2026-Q3`, `fiscal_quarter` 1–4) or full fiscal year (`2026`, `fiscal_quarter` 0, CHECK 0–4), unique on (`company_id`, `fiscal_period_label`). The label is the filer's own fiscal calendar (ADR-091; the `ExtractedFact.period` form). Annual rows are the 10-K's own full year; they are what annual guidance is compared with (slice 4.3). The table is written during company research by `pipeline/earnings_step.py` from SEC XBRL (`sources/sec_actuals.py`).

| Columns | Meaning |
|---|---|
| `period_start`, `period_end` | The quarter's own dates. |
| `report_date`, `report_date_source`, `report_date_accession` | The 8-K Item 2.02 release between the quarter end and the periodic report; else the periodic report's filing date. The source column says which. |
| `actual_revenue`, `actual_eps` | As **first reported** in the quarter's own 10-Q / 10-K: what a consensus of the time was compared with. |
| `actual_revenue_latest`, `actual_eps_latest` | The newest filing's value for the same dates. A split or restatement makes them differ (Powell 2025-Q3 diluted EPS: 3.96 as filed, 1.32 after its 2026 split). |
| `revenue_basis` | `reported_quarter`, or `derived_fy_minus_9m`: the 10-K tags no three-month Q4, so Q4 = full year minus the Q3 10-Q's nine-month figure. **Q4 EPS is never derived**; it is stated only when the 10-K tags a three-month value. |
| `*_currency`, `*_concept`, `*_accession`, `*_source_url` | Where each figure came from: the us-gaap concept, and the EDGAR filing index URL. |
| `actuals_source`, `actuals_as_of` | `sec_xbrl`, and when the actuals were read. |
| `consensus_*`, `analyst_count_*`, `consensus_source`, `consensus_as_of`, `consensus_status` | Filled by slice 4.4 from `consensus_snapshots` (migration 051; third-party expectation data, ADR-097). NULL = not looked up, never zero. `consensus_as_of` must precede `report_date`. |
| `surprise_*` | Slice 4.4 (`pipeline/earnings_track_record.py`). Revenue: filed revenue as first reported − the latest snapshot with `is_pre_report` and `as_of` strictly before `report_date`. EPS: the provider's own surprise, stored as given on the provider's basis (`detail_json.surprise.eps_surprise`, with `eps_basis_difference` when the provider's reported EPS and the filed diluted EPS differ by more than one cent). `consensus_status`: `available` (≥ 3 analysts), `thin` (1–2 or not stated), `none` (covered, no dated pre-report estimate), `source_unavailable` (no provider data). |
| `guidance_*`, `vs_guidance` | Slice 4.3. |
| `detail_json` | `actuals`: strategy, notes (e.g. `q4_eps_not_tagged_as_a_quarter`), restated flags, periodic form and filing date. |

Re-running the actuals rewrites only the actual and report-date columns; consensus, guidance and surprise columns are never touched. FK `companies` cascade; index on `report_date`; CHECK `ck_earnings_results_fiscal_quarter`. Downgrade drops the table. Checked on PostgreSQL: upgrade, downgrade, re-upgrade; the ORM matches.

## Migration 051 — consensus snapshots + vendor call budget (V3.20 slice 4.2)

Two new tables (ADR-097). Written during company research by `pipeline/consensus_step.py` and by the operator job `scripts/snapshot_consensus.py`; the source is Alpha Vantage (`integrations/alpha_vantage.py`, private use only).

**`consensus_snapshots`** — what the provider said, on one date (`as_of`), about one company period. Unique on (`company_id`, `source`, `horizon`, `period_end`, `as_of`): one row per period per day; a same-day re-read updates it.

| Columns | Meaning |
|---|---|
| `horizon` | `fiscal_quarter` / `fiscal_year` (an `EARNINGS_ESTIMATES` row), or `reported_quarter` (the provider's own `EARNINGS` record of a reported quarter). |
| `period_end`, `as_of`, `symbol`, `source` | The period, the day it was read, the provider symbol, `alpha_vantage`. |
| `is_pre_report` | True when the period's results were not announced on `as_of` (the period had not ended, or the report date is later); False when they were; NULL when it cannot be told. **Only True is an expectation** (ADR-097 §2). The report date is the SEC one from `earnings_results` when known, else the provider's. |
| `eps_avg/high/low`, `eps_analyst_count`, `revenue_avg/high/low`, `revenue_analyst_count` | The estimate. NULL = not given, never zero. |
| `eps_avg_7d/30d/60d/90d_ago`, `eps_revisions_up_30d`, `eps_revisions_down_30d` | The provider's revision history as of `as_of`. |
| `vendor_reported_date`, `vendor_reported_eps`, `vendor_surprise`, `vendor_surprise_pct`, `vendor_report_time` | `reported_quarter` rows only (with `eps_avg` = the provider's estimate). **Provider EPS basis** (usually adjusted): never subtracted from the filed diluted EPS. |
| `source_url` | The request URL **without** the key. |
| `detail_json` | Strategy, `eps_basis: provider`, the report date used for `is_pre_report`. |

**`vendor_api_calls`** — calls per vendor per UTC day, unique on (`vendor`, `day`). The step takes its two calls with one conditional `UPDATE … WHERE calls + n <= 25` in its own short transaction, so concurrent runs share one budget and a long research run never holds the row lock.

FK `companies` cascade; index (`company_id`, `period_end`). Downgrade drops both tables. Checked on PostgreSQL: upgrade, downgrade, re-upgrade; the ORM matches.

## Migration 052 — discovery anti-convergence store (V3.20 slice 6.4)

One new table, `discovery_seen` (`app/models/discovery_seen.py`), written by the discovery
stage (`services/discovery/pipeline.py`, `_record_seen`) and by company research
(`v3_pipeline._mark_researched`); read by the novelty gate. A summary over research
history — the history itself is never deleted.

| Columns | Meaning |
|---|---|
| `issuer_key` | `EXCHANGE:TICKER`, unique. |
| `company_id` | The platform company when known (FK `companies`, `ON DELETE SET NULL`; indexed). |
| `first_seen_at`, `last_seen_at`, `times_seen` | Discovery sightings (a name evaluated against the requirements). `times_seen` is 0 for a row created by research alone. |
| `times_shortlisted`, `last_shortlisted_at` | Sightings that made the shortlist. |
| `last_researched_at`, `last_event_date` | When company research last ran, and the newest change-event date (slice 6.2) that research knew of. The gate re-admits a recently researched name only on a NEWER event. |
| `last_discovery_run_id`, `cell_json` | The last run that saw it, and its diversity cell `{layer, driver, regime}` (NULL outside the electricity vertical). |

Additive; downgrade drops the table.

## Migration 053 — comparable-set store (V3.20 slice 9.1)

One new table, `company_research_records` (`app/models/research_record.py`), written once
per completed company research run by `services/research_records.write_record`
(`V3_RESEARCH_RECORDS_ENABLED`, default on). Every value is **read from the run's own
report blocks**, so the memo, the report and the record cannot disagree; a missing block
is NULL, never zero. Rows are never updated and never deleted.

| Columns | Meaning |
|---|---|
| `company_id`, `research_run_id` | FK `companies` (cascade), FK `research_runs` (`SET NULL`, unique). |
| `as_of`, `record_version` | The run date and the record builder's version. |
| `ticker`, `exchange`, `sector`, `industry` | The company's labels at the time. |
| `layer` | Electricity primary layer (slice 5.2) when classified; NULL otherwise. Indexed. |
| `market_cap_usd`, `market_cap_as_of` | From the run's size check. |
| `enterprise_value`, `ev_currency`, `ev_to_ebit` | From the 8.1 block, only when computed. |
| `obscurity_score` | From the 6.3 block. |
| `rubric_json` | Slice 9.2: the report's `verdict` block (rubric + computed verdict), when `V3_RESEARCH_VERDICT_ENABLED`; NULL otherwise. No schema change. |
| `record_json` | `{record_version, report_version, size_fit, blocks{"section.block": …}, valuation?}` — the blocks verbatim; `valuation` (slice 8.6 wiring) = `{block_version, valuation_range, price_reference, relative_position, upside_downside_pct}` when the engine ran. |

Index (`company_id`, `as_of`). `comparable_set(layer)` returns the newest record per
company in one layer (window function). Checked on PostgreSQL: upgrade, downgrade,
re-upgrade; the comparable-set query runs.

## Migration 054 — six more monitoring signal kinds (V3.20 slice 9.4)

No new table. `ck_monitoring_signals_kind` (migration 038) is dropped and recreated wider:
`earnings_released`, `consensus_revision`, `passive_ownership_change`,
`relationship_change`, `competitor_capacity_announcement`, `change_event` join the six
V3.9 kinds. The vocabulary stays closed (`monitoring/detector.SIGNAL_KINDS`, a test pins
it to the migration). Downgrade restores the narrower constraint and **refuses** while any
signal of a new kind exists — signals are history and a downgrade never deletes them.
Checked on PostgreSQL 16: upgrade, refused downgrade with a new-kind row, downgrade,
re-upgrade.

## Migration 055 — private, hand-entered portfolios (V3.20 slice 12.1, ADR-100)

Two **private** tables (CLAUDE.md rule 10). No public table references them, and the
portfolio review (12.2) only reads public research records — it never writes a holding
into them. A test pins that no other table has a foreign key to either.

| Table | Columns | Rules |
|---|---|---|
| `user_portfolios` | `owner_key` (SHA-256 of the signed-in admin's lower-cased e-mail — never the address), `name`, `note`, timestamps | unique (`owner_key`, `name`) |
| `user_portfolio_positions` | FK `user_portfolios` (cascade; the API also deletes explicitly), FK `companies` (`SET NULL`; linked only when the ticker[+exchange] matches exactly one company), `ticker`, `exchange`, `entry_date`, `entry_price` + `entry_currency` (both or neither), `weight_pct` (0 < w ≤ 100, as typed — never computed), `note` | unique (`portfolio_id`, `ticker`, `exchange`, `entry_date`); CHECKs for price > 0, the weight range and price/currency pairing |

Entered by hand only: no broker import, credential or account link. Checked on PostgreSQL
16: upgrade, the CHECKs reject a price without currency and a weight of 150, the cascade
removes positions, downgrade, re-upgrade.

## Migration 056 — precedent transactions (V3.20 slice 8.3)

One public table: `precedent_transactions`. Deals are public facts, and no user data is stored.

| Column(s) | Rule |
|---|---|
| `acquirer_name`, `target_name`, `announced_date` | unique together |
| `target_company_id` | FK `companies`, `SET NULL` |
| `layer` | an electricity layer key (validated by the API) |
| `currency`, `enterprise_value` | EV > 0; `value_basis` is `enterprise_value` or `consideration` |
| `metric_key`, `metric_value`, `metric_period` | `metric_key` ∈ ebit/ebitda/revenue/capacity_mw |
| `source_url`, `source_title`, `source_excerpt`, `retrieved_at` | URL and retrieval time NOT NULL |
| `entry_method` | `extracted` or `curated` |
| `status` | `proposed`, `approved` or `rejected` |
| `reviewed_by`, `reviewed_at`, `review_note` | |

A CHECK requires an approved row to carry EV, metric > 0 and layer. Index (`layer`, `status`).

Checked on PostgreSQL 16:
- upgrade;
- the CHECK rejects an approved row without a metric;
- downgrade drops the table;
- re-upgrade.

## Migration 057 — grid capex plans (V3.20 slice 7.1)

Two public tables (published grid plans; no user data). Rules: [docs/v3.20-grid-plans.md](v3.20-grid-plans.md).

| Table | Columns | Rules |
|---|---|---|
| `grid_plan_ingests` | `source_key`, `plan_edition`, `status`, `source_url`, `file_sha256`, `rows_read`, `rows_written`, `detail_json`, `error`, `retrieved_at`, `finished_at` | status ∈ running/complete/failed; a failed ingest is kept |
| `grid_capex_plans` | FK `grid_plan_ingests` (`SET NULL`), `source_key`, `plan_name`, `plan_edition`, `record_kind` (project/investment/queue_summary), `external_id`, `parent_external_id`, `project_name`, `promoters_text`, `promoters_json`, `region`, `category`, `technology_tags_json`, `voltage_kv`, `description`, `capex_amount` + `capex_currency` + `capex_period`, `capacity_text`, `capacity_mw`, `commissioning_text`, `commissioning_year`, `status_text`, `status_class`, `source_url`, `source_title`, `retrieved_at`, `use_constraint`, `attribution` | unique (`source_key`, `plan_edition`, `record_kind`, `external_id`); CHECK capex amount > 0 with its currency, or neither; CHECK on `status_class`; index (`source_key`, `plan_edition`) |

Checked on PostgreSQL 16:
- upgrade;
- the capex-pair CHECK rejects an amount without a currency;
- downgrade drops both tables;
- re-upgrade.

## Migration 058 — research chunk translations (V3.20 slice 10.1)

One public table: English machine translations of held non-English chunks. The original
chunk is unchanged and stays the evidence. Rules: [docs/v3.20-translation.md](v3.20-translation.md).

| Table | Columns | Rules |
|---|---|---|
| `research_chunk_translations` | FK `research_document_chunks` (`CASCADE`), `chunk_id`, FK `research_document_versions` (`CASCADE`), FK `companies` (`SET NULL`), `source_language`, `target_language`, `status`, `reason`, `translated_text`, `original_sha256`, `provider`, `model`, `prompt_version`, `original_chars`, `translated_chars`, `prompt_tokens`, `completion_tokens`, `usage_estimated`, `created_at`, `updated_at` | unique (`chunk_row_id`, `target_language`); CHECK status ∈ translated/refused/failed; CHECK a translated row has text; index on the version. Refused and failed rows are kept. Only public access classes are translated. |

Checked on PostgreSQL 16:
- upgrade;
- downgrade drops the table;
- re-upgrade with all seven constraints.

## Migration 059 — EDINET filing index (V3.20 slice 11.2)

Two tables: EDINET filing METADATA by day (never content). EDINET lists filings by
day only, so the lookback window is indexed here and an issuer's listing is a query on
its EDINET code. Rules: [docs/v3.20-asia.md](v3.20-asia.md).

| Table | Columns | Rules |
|---|---|---|
| `edinet_index_days` | `day` (PK), `fetched_at`, `filings`, `final` | A day read on that same day in Japan is provisional (`final = false`) and is read again. A window day with no row is a hole in the listing. |
| `edinet_filings` | `doc_id` (PK, EDINET's id), `edinet_code`, `sec_code`, `filer_name`, `doc_type_code`, `ordinance_code`, `form_code`, `doc_description`, `period_start`, `period_end`, `submitted_at`, `parent_doc_id`, `withdrawal_status`, `pdf_flag`, `xbrl_flag`, `csv_flag`, `english_flag`, `index_day`, `created_at`, `updated_at` | Index on (`edinet_code`, `submitted_at`) and on `index_day`. A filing listed again is updated in place (for example, a withdrawal). |

Checked on PostgreSQL 16:
- upgrade;
- downgrade to 058 drops both tables;
- re-upgrade.

## Migration 060 — OpenDART corp-code list (V3.20 slice 11.3)

One table: the listed companies of OpenDART's corp-code list, the only map from a KRX
stock code to the eight-digit `corp_code` that OpenDART identifies a filer by. The list
is one 3.6 MB download, measured at 499 s from this project, so it is held here and
refreshed by `scripts/opendart_corp_codes_refresh.py`. Rules:
[docs/v3.20-asia.md](v3.20-asia.md).

| Table | Columns | Rules |
|---|---|---|
| `opendart_corp_codes` | `corp_code` (PK), `stock_code`, `name_ko`, `name_en`, `refreshed_at` | Index on `stock_code`. Listed companies only. A refresh replaces the held rows; it does not merge them, so a delisted company leaves. A run trusts the held list for `V3_OPENDART_CORP_CODES_MAX_AGE_DAYS` (30); after that it downloads the list again, and falls back to the stale rows if the download fails. |

Checked on PostgreSQL 16:
- upgrade;
- downgrade to 059 drops the table;
- re-upgrade.

## Migration 061 — TWSE material announcements (V3.20 slice 11.4)

One table: every material announcement (重大訊息) TWSE's open-data feed `t187ap04_L` was
read to state. The feed covers one announcement day, so rows are held as they are read,
by research runs and `scripts/twse_material_refresh.py`. Public exchange data about
listed companies; no user data. Rules: [docs/v3.20-asia.md](v3.20-asia.md), ADR-103.

| Table | Columns | Rules |
|---|---|---|
| `twse_material_announcements` | `ref` (PK, `<code>-<yyyymmdd>-<hhmmss>-<digest10>`), `company_code`, `company_name`, `announced_at`, `clause`, `fact_date`, `subject`, `body`, `content_sha256`, `fetched_at` | Index on (`company_code`, `announced_at`). Rows are never rewritten: a re-read of the same announcement adds nothing, a corrected one is a new row. `announced_at` is the feed's Taipei time stored in UTC. |

Checked on PostgreSQL 16:
- upgrade;
- downgrade to 060 drops the table;
- re-upgrade.

## Migration 062 — periodic-task state, two signal kinds, entry provenance (V3.21 slice 21.2, ADR-109)

Written on `down_revision = "061"`. **Integration:** it is re-pointed to `"062"` when
slice 21.3 (migration 063) lands. No user data beyond an e-mail hash.

| Change | Columns / constraint | Rules |
|---|---|---|
| new `source_poll_state` | `task_key` (text PK), `last_started_at`, `last_ok_at`, `last_error` (text), `etag`, `last_modified`, `detail_json` (JSONB), `updated_at` | One row per periodic task. The registry claims a UTC bucket with a guarded UPDATE on `last_started_at`, so a task runs once per bucket across restarts and processes. `last_error` holds an exception type, never a payload. `etag` / `last_modified` / `detail_json` are for later source pollers. |
| `monitoring_signals.kind` | `ck_monitoring_signals_kind` widened with `missing_information`, `catalyst_window` | 14 kinds, still closed (`detector.SIGNAL_KINDS`). |
| `watchlist_entries` | `added_by_hash` (text, NULL), `source` (text, NULL; `ck_watchlist_entries_source`: `manual` \| `discovery_candidate` \| `report` \| `auto_report`) | `added_by_hash` is the SHA-256 of the proxied admin e-mail (as for portfolios), never the address. NULL for rows from before 062. |
| `watchlists` | `ux_watchlists_team_name` unique on `name` WHERE `owner IS NULL` | One team list per name. The `(owner, name)` index does not hold for NULL owners on PostgreSQL. |

Downgrade drops the index, the two columns and the table, and restores the 12-kind CHECK.
It **refuses** while any signal of a new kind exists: signals are history.
Checked on PostgreSQL 16:
- upgrade;
- downgrade to 061;
- re-upgrade;
- a refused downgrade with a `missing_information` row;
- the team-name index and the source CHECK refusing bad rows;
- two concurrent sweeps enqueueing one job.

## Migration 063 — auto-report record on a discovery run (V3.21 slice 21.3, ADR-110)

Written on `down_revision = "062"`. No user data.

| Change | Columns | Rules |
|---|---|---|
| `discovery_runs` | `auto_report_json` (JSONB, NULL) | What the automatic report on the run's best eligible candidate did: `{state: queued \| skipped \| linked \| failed, reason, idempotency_key, candidate_id, ticker, exchange, rank, company_id, job_id, report_id, research_mode, note, at}`. The per-run idempotency record (`auto_report:{run_id}`); the daily cap counts the day's `queued` records. NULL for existing rows, ticker runs and with `V3_DISCOVERY_AUTO_REPORT_ENABLED` off. Errors carry an exception type, never a message. |

The candidate side needs no column: the candidate's existing analysis-job envelope
(`discovery_candidates.raw_signal_json.analysis_job`) gains `durable_job_id`,
`source: "auto_report"` and `research_mode`.

Downgrade drops the column; the research job it points at (`research_jobs`) is untouched.

## Migration 064 — research coverage index (V3.21 slice 21.7, ADR-114)

Written on `down_revision = "063"`. No user data; no page body; no claim.

| Change | Columns / constraint | Rules |
|---|---|---|
| new `research_coverage_pages` | `id` (uuid PK), `provider` (`edison` \| `redeye` \| `research_tree` \| `mwb_research`), `url` (text, `uq_research_coverage_pages_url`), `page_kind` (`ck_research_coverage_pages_page_kind`: `equity` \| `note`), `company_slug`, `name_key` (normalised, indexed), `title`, `lastmod`, `first_seen_at`, `last_seen_at`, `discovered_via` (`ck_research_coverage_pages_discovered_via`: `sitemap` \| `search`) | One row per research-provider page. Edison rows come from the weekly sitemap refresh (upsert by URL; never deleted; a page that leaves the sitemap keeps its old `last_seen_at`). Search rows come from at most one host-restricted search per company per 30 days. `name_key` is NULL for an Edison note (its slug is a headline). Index `ix_research_coverage_pages_provider_last_seen` on (`provider`, `last_seen_at`). |

The search throttle needs no new table: it is a `source_poll_state` row keyed
`research_coverage_search.<company id>` (`last_ok_at` = last executed search,
`last_started_at` = last attempt). The weekly refresh writes its counts to the
`research_coverage_refresh` row's `detail_json`.

Downgrade drops the table and its indexes; the next weekly refresh rebuilds the Edison
rows, so no research history is lost.

## Rules

- Every schema change requires an Alembic migration — no exceptions.
- Every migration must have a working `downgrade()`.
- Never delete research history (`agent_runs`, `agent_steps`, `reports`).
- Never store private portfolio data in public-facing tables.
- Store rejected companies — they prevent repeated analysis cost.

## Migration 065 — `security_daily_prices` (V3.22, ADR-124)

Shared end-of-day prices, PK (`ticker`, `exchange` normalised, `price_date`): `close`,
`adjusted_close` (restated in place), `currency` (quote unit, GBX on the LSE), `source`,
`source_url` (no credential), `retrieved_at`. No user reference.

## Migration 066 — `simulated_trades` (V3.22, ADR-124; private user data)

One simulated purchase per row with at most one sale: `owner_key` (SHA-256), `company_id`
and `origin_report_id` (`SET NULL`), `ticker`, `exchange`, `company_name`, `currency`,
`entry_*` and `exit_*` (date, traded close, source URL, retrieval time), `origin`,
`created_at`, `closed_at`. Partial unique index `ux_simulated_trades_open` (owner, ticker,
exchange) where `exit_date IS NULL`. Checks: exit complete or absent, not before entry,
prices positive. No percentage is stored. Downgrade drops what users entered.
