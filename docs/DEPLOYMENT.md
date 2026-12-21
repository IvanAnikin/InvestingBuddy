# Deployment

## Status: single private-use production environment (`ib-stg-rg`), live

---

## Single-environment model

InvestingBuddy has **one** deployed environment. It is the private-use
production environment.

| Environment | Purpose | Resource Group | Status |
|---|---|---|---|
| Local | Development | Docker Compose | Available from Phase 1 |
| **Private-use production** (sole deployed environment) | Private, authenticated, human-reviewed internal research | `ib-stg-rg` | **Live** |

Canonical URLs:

| Surface | URL |
|---|---|
| Web | `https://ib-stg-web.azurewebsites.net` |
| API | `https://ib-stg-api.azurewebsites.net` |

**There is currently no separate staging deployment.** Changes are developed and
tested locally, validated through CI, and deliberately deployed to this single
private environment only when approved.

### Why the resource names still say `stg`

`ib-stg-rg`, `ib-stg-api`, `ib-stg-web`, `ib-stg-psql` and their siblings are
**historical resource names**, retained deliberately. Renaming or recreating
them would force a hostname change, a new GitHub OAuth App and callback URL, a
database migration and avoidable downtime — all for a cosmetic label. The names
carry no operational meaning: read `ib-stg-*` as "the one deployed
environment".

Likewise `APP_ENV=staging` on `ib-stg-api` is a **runtime compatibility value,
not a description of the deployment's role** — see
[APP_ENV semantics](#app_env-semantics--do-not-change-this-casually) below.

| Label | Value |
|---|---|
| Physical Azure resource names | `ib-stg-*` (legacy, retained) |
| `APP_ENV` runtime value | `staging` (legacy, load-bearing for security) |
| Operational deployment role | **PRIVATE-USE PRODUCTION** |

Restoring a separate staging environment would be a **deliberate infrastructure
decision** — new resource group, new database, new OAuth App, new CI targets and
an owner decision to pay for it. It is not a parameter change and must not be
done implicitly.

This environment is **private, authenticated, human-reviewed internal research
only**. It is not a public investment-advice product and has no public
publishing path.

---

## Local Development

### Prerequisites

- Docker Desktop (for PostgreSQL)
- Python 3.12+
- Node.js 22+

### Quick Start

```bash
# 1. Start PostgreSQL
docker compose up -d

# 2. Backend
cd apps/api
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000

# 3. Frontend
cd apps/web
npm install
npm run dev
```

- Backend: <http://localhost:8000>
- Swagger UI: <http://localhost:8000/api/docs>
- Health check: <http://localhost:8000/health>
- Frontend: <http://localhost:3000>

---

## Azure Infrastructure Plan

Full details: [`infra/azure/README.md`](../infra/azure/README.md)

### Region

`westeurope` (Netherlands) — lowest latency for EU users, GDPR compliant.

### Infrastructure Approach

Bicep — native Azure DSL, idempotent, GitHub Actions native, no state file.

### Naming Convention

`ib-{env}-{resource}` (e.g. `ib-stg-api`, `ib-stg-psql`, `ib-stg-kv`)

Storage Account exception: `ib{env}storage` (no hyphens)

---

## Azure Resources — Staging (`ib-stg-rg`)

### Phase A Core (Bicep written — ready to provision)

| Name | Type | SKU | Purpose | Status |
|---|---|---|---|---|
| `ib-stg-rg` | Resource Group | — | Container for all staging resources | **Provisioned** |
| `ib-stg-logs` | Log Analytics Workspace | PerGB2018 | Required by Application Insights | Bicep ready |
| `ib-stg-insights` | Application Insights | — | Monitoring and alerting | Bicep ready |
| `ib-stg-kv` | Key Vault | Standard | Secrets — DB password, app secrets | Bicep ready |
| `ib-stg-plan` | App Service Plan | **B1 Linux (shared)** | Compute for API + Web (cost-optimised) | Bicep ready |
| `ib-stg-api` | App Service (Python 3.12) | — | FastAPI backend | Bicep ready |
| `ib-stg-web` | App Service (Node 22) | — | Next.js frontend | Bicep ready |
| `ib-stg-psql` | PostgreSQL Flexible Server 16 | Standard_B1ms | Main database | Deployed (the name is `ib-stg-psql`, NOT `ib-stg-db`) |
| `ibstgstorage` | Storage Account (LRS) | Standard | Blob storage for documents | Bicep ready |

### Phase 7 (provisioned — local real-LLM dev)

| Name | Type | SKU | Status | Notes |
|---|---|---|---|---|
| `ib-stg-openai` | Azure OpenAI | S0 | **Provisioned** | Endpoint: `https://ib-stg-openai-d52d2.openai.azure.com/`; deployment: `gpt-4.1-mini` v2025-04-14 |

### Phase 4+ (provision when needed)

| Name | Type | Purpose |
|---|---|---|
| `ib-stg-search` | Azure AI Search | RAG / vector search |

---

## APP_ENV semantics — do not change this casually

`ib-stg-api` runs with `APP_ENV=staging`. That value is **load-bearing for
security**, not cosmetic.

At the accepted application commit `614f86f`, `app_env` has exactly three
consumers in the API:

| Location | Effect of `app_env` |
|---|---|
| `apps/api/app/main.py` | `if settings.app_env == "staging" and settings.staging_basic_auth:` → installs HTTP Basic Auth on **every route except `/health`** |
| `apps/api/app/api/v1/health.py` | Echoes the value as `environment` in the `/health` payload |
| `apps/api/app/core/config.py` | Declares the setting, default `"development"` |

Nothing else branches on it. Specifically, `app_env` does **not** affect CORS,
logging, debug behaviour, feature flags, source/connector behaviour, background
job behaviour, OAuth, or any safety control — each of those is driven by its own
independent setting (`DEBUG`, `REQUEST_LOGGING_ENABLED`, the `SOURCE_*` and
`LLM_*` flags, and so on).

**Therefore: setting `APP_ENV=production` on `ib-stg-api` would remove the API's
only application-level authentication.** `ib-stg-api` has no App Service access
restrictions (`Allow all`), so the Basic Auth gate is the sole control standing
between the public internet and the API. Flipping the label to obtain a nicer
string in `/health` would leave the backend fully open.

`APP_ENV` therefore stays `staging` and is documented here as a historical
runtime compatibility value. `/health` truthfully reports the runtime value of
`APP_ENV`; it is not a claim that a separate production deployment exists. The
deployment's operational role is recorded in this document, in
`infra/azure/README.md` and in `docs/SECURITY.md`.

Changing `APP_ENV` on this app is only safe **after** the backend enforces its
own authentication outside `staging`, or after equivalent network-level access
restrictions are in place. Neither is in scope today.

---

## Backup / rollback (single environment)

- PITR is enabled on `ib-stg-psql`: 7-day backup retention, geo-redundant backup
  disabled.
- **Rollback = redeploy a known accepted artifact.** Rebuild the ZIPs from the
  target commit in a detached worktree (`git worktree add --detach <dir> <sha>`)
  and `az webapp deploy` them to `ib-stg-api` / `ib-stg-web`. Confirm the
  rollback by polling `/health` (API) and `/api/version` (web) until both report
  the intended `commit_sha`.
- Restore the database **only** when a migration or data change requires it, via
  `az postgres flexible-server restore` to a new server followed by repointing
  `DATABASE_URL`. Never restore merely to prove the procedure works.

---

## Historical: the temporary `ib-prod-rg` environment (provisioned and removed 2026-08-29)

*Retained as a deployment record. These resources no longer exist — do not use
any instruction in this section.*

A separate production environment was provisioned on 2026-08-29 from accepted
commit `614f86f` and **removed the same day** when the owner decided
InvestingBuddy should run a single private environment rather than a
staging/production pair.

It consisted of `ib-prod-rg` containing `ib-prod-plan`, `ib-prod-api`,
`ib-prod-web`, `ib-prod-psql` (PostgreSQL 16, `northeurope`), `ib-prod-vault`,
`ibprodstorage01`, `ib-prod-insights` and `ib-prod-logs`. It reused the shared
`ib-stg-openai` and `ib-stg-docintel` inference accounts, which live in
`ib-stg-rg` and were unaffected by its removal.

Removal facts:

- The two environments shared **no mutable database state** — `ib-prod-psql` and
  `ib-stg-psql` are separate servers.
- `ib-prod-psql` held only deployment smoke-test output: 2 companies (PNDORA,
  CFR), 7 reports all in `draft`, 0 `report_review_events`, 590 rows total, all
  created within one 19-minute window. Nothing user-authored, nothing published.
- No GitHub OAuth App was ever registered for `ib-prod-web`, so no one ever
  logged into it.
- `ibprodstorage01` contained 0 blobs.
- A final logical snapshot was taken before deletion and stored outside the
  repository. It is a disposable rollback aid, not an authoritative dataset.
- `ib-prod-vault` had purge protection enabled, so the resource group is gone
  but the vault **name stays reserved in a soft-deleted state until its
  scheduled purge on 2026-11-27** and cannot be purged early. This is the one
  documented residue of the removed environment. Soft-deleted vaults incur no
  cost and expose nothing; `az keyvault list-deleted` shows it.

Its one durable lesson is recorded above under
[APP_ENV semantics](#app_env-semantics--do-not-change-this-casually): the
`ib-prod-api` deployment ran at `APP_ENV=production` with **no application-level
authentication**, protected only by App Service default-`Deny` access
restrictions. That asymmetry is why the surviving environment keeps
`APP_ENV=staging`.

---

## Canonical URLs (`ib-stg-rg` — the sole deployed environment)

> **Status: live.** These are the private-use production URLs. The `stg`
> hostnames are historical names, retained deliberately — see
> [Single-environment model](#single-environment-model).

| Service | URL |
|---|---|
| API | `https://ib-stg-api.azurewebsites.net` |
| API Health | `https://ib-stg-api.azurewebsites.net/health` |
| API Swagger | `https://ib-stg-api.azurewebsites.net/api/docs` |
| Web | `https://ib-stg-web.azurewebsites.net` |
| Admin | `https://ib-stg-web.azurewebsites.net/admin` |

**Security note:** the API is protected by server-to-server HTTP Basic Auth
(the `APP_ENV=staging` gate) and the web admin surface by GitHub OAuth plus the
`ADMIN_ALLOWED_EMAILS` allowlist. See [Security Limitations](#security-limitations)
below and `docs/SECURITY.md`.

---

## Provisioning (Phase A)

### Prerequisites

Before running Bicep:
1. Azure CLI activated: `source ~/.venvs/azure-cli/bin/activate`
2. Correct subscription confirmed: `az account show`
3. `ib-stg-rg` exists in `westeurope` ✓ (already provisioned)
4. Generate DB password: `export AZURE_STAGING_DB_PASSWORD=$(openssl rand -hex 16)`
5. (Optional) Create App Registration `ib-github-actions-stg` for OIDC — see OIDC Setup below

### Run Bicep Deployment

```bash
source ~/.venvs/azure-cli/bin/activate
az account show   # confirm correct subscription

export AZURE_STAGING_DB_PASSWORD=$(openssl rand -hex 16)

az deployment group create \
  --resource-group ib-stg-rg \
  --template-file infra/azure/main.bicep \
  --parameters infra/azure/parameters/staging.bicepparam \
  --parameters dbAdminPassword="$AZURE_STAGING_DB_PASSWORD" \
  --mode Incremental \
  --name "phase12-staging-$(date +%Y%m%d-%H%M%S)"

# Save the DB password in Key Vault immediately after provisioning
az keyvault secret set \
  --vault-name ib-stg-kv \
  --name db-password \
  --value "$AZURE_STAGING_DB_PASSWORD"
```

### Post-Provisioning: Populate Key Vault Secrets

After the Bicep deployment completes, populate these Key Vault secrets:

```bash
source ~/.venvs/azure-cli/bin/activate

# Database connection URL (async driver for psycopg3)
az keyvault secret set \
  --vault-name ib-stg-kv \
  --name database-url \
  --value "postgresql+psycopg://ibadmin:${AZURE_STAGING_DB_PASSWORD}@ib-stg-psql.postgres.database.azure.com:5432/investingbuddy?sslmode=require"

# Random secret key for the API
az keyvault secret set \
  --vault-name ib-stg-kv \
  --name secret-key \
  --value "$(openssl rand -hex 32)"

# Azure OpenAI API key (from ib-stg-openai resource)
az keyvault secret set \
  --vault-name ib-stg-kv \
  --name openai-api-key \
  --value "<get-from-azure-portal>"

# Staging Basic Auth (format: username:password)
az keyvault secret set \
  --vault-name ib-stg-kv \
  --name staging-basic-auth \
  --value "admin:<generate-password>"
```

---

## Running Migrations on Staging

**Since 2026-11-22 migrations run at container start.** The `ib-stg-api` startup command
is `bash startup.sh` (`apps/api/startup.sh`). It runs `alembic upgrade head` with a 180 s
timeout, then starts gunicorn.

- **Where the outcome shows:** `/health` → `migrations` (`state`: `ok`, `failed`, `skipped`
  or `unknown`, plus `revision` and `at`).
- **Deploy check:** the deploy workflow's last step requires `state=ok` at the
  repository's Alembic head.
  - `failed` fails the deploy.
  - `unknown` (the container was not started by `startup.sh`) only warns.
- **If a migration fails, the API still starts** on the old schema. Read the
  `[startup]` lines in the log stream, fix the migration, and redeploy.
- **Settings:**
  - `RUN_MIGRATIONS_ON_START=false` skips the step.
  - `MIGRATION_TIMEOUT_SECONDS` changes the 180 s timeout.
- **Why:** a release with a new column (V3.21, migration 063) served 500s until the
  migration was run by hand.

To switch an App Service to it:

```bash
az webapp config set -g ib-stg-rg -n ib-stg-api --startup-file "bash startup.sh"
```

The manual recipes below remain for first provisioning, for a downgrade, and for when
`RUN_MIGRATIONS_ON_START=false`.

> **Both recipes below were wrong until 2026-09-19, and a V3.17 activation failed on
> them.** Option 1 activated a virtualenv this deployment does not create; Option 2 named
> a database server that does not exist. Corrected and re-derived from the live resources
> — if you are following this from memory, re-read it.

### Option 1: Via Azure App Service SSH (recommended)

`ib-stg-api` runs with `WEBSITE_RUN_FROM_PACKAGE=0` and
`SCM_DO_BUILD_DURING_DEPLOYMENT=true`, so **Oryx builds the virtualenv at container start
and calls it `antenv`** — there is no `.venv` in `wwwroot`. The startup command relies on
App Service activating `antenv` for it; an interactive SSH shell does **not** inherit
that, so activate it explicitly.

```bash
# Open a remote shell on the deployed API container
az webapp ssh --resource-group ib-stg-rg --name ib-stg-api

# Inside the shell. NOTE (verified 2026-09-19 during the V3.17 activation): the running
# app is NOT served from /home/site/wwwroot. Oryx extracts it to a /tmp directory and the
# shell already opens there, so DO NOT cd anywhere -- confirm instead:
pwd                               # e.g. /tmp/8df15c4c400ed3a
ls -d antenv alembic.ini app      # all three must be here; if not, find the real root:
# find /tmp -maxdepth 2 -name alembic.ini -print 2>/dev/null

# Confirm which virtualenv this container actually has before trusting either name.
ls -d antenv .venv 2>/dev/null

source antenv/bin/activate        # NOT .venv — Oryx names it antenv
python -m alembic current         # what is applied right now
python -m alembic upgrade head
python -m alembic current         # confirm the new head
```

If `alembic` is not found after activating, use `python -m alembic` as above — it runs the
module from the environment rather than relying on a console script being on `PATH`.

### Option 2: Via local machine with DB firewall rule

The server is **`ib-stg-psql`**, not `ib-stg-db`. Note also that
`firewall-rule create` takes `--server-name` for the server and `--name` for the *rule*;
passing the server to `--name` creates a rule with that name against no server and fails.

```bash
# Add your IP to the DB firewall temporarily
YOUR_IP=$(curl -s https://api.ipify.org)
az postgres flexible-server firewall-rule create \
  --resource-group ib-stg-rg \
  --server-name ib-stg-psql \
  --rule-name local-dev \
  --start-ip-address "$YOUR_IP" \
  --end-ip-address "$YOUR_IP"

# Run migrations from local machine. Take DATABASE_URL from the app setting rather than
# retyping a password: it is already correct, and retyping it is how a wrong host or a
# missing sslmode gets introduced.
cd apps/api
source .venv/bin/activate         # the LOCAL venv — this one does exist
DATABASE_URL="$(az webapp config appsettings list -g ib-stg-rg -n ib-stg-api \
  --query "[?name=='DATABASE_URL'].value | [0]" -o tsv)" \
  alembic upgrade head

# Remove the temporary firewall rule — in a SEPARATE command, so a failed migration
# above cannot leave the database open to the internet.
az postgres flexible-server firewall-rule delete \
  --resource-group ib-stg-rg \
  --server-name ib-stg-psql \
  --rule-name local-dev --yes
```

### Verify, from outside the database

`GET /api/v1/research-decisions` answers **503 naming the missing migration** when 040 has
not been applied, and 200 once it has. That is a schema check that needs no database
access at all.

### Verify migrations applied

```bash
alembic history     # show all migrations
alembic current     # show current head
```

Expected result after Phase 12: migration `004` is the current head.

---

## CI/CD Workflows

### Active CI (all branches)

```
.github/workflows/
├── api-ci.yml       On push/PR to main (apps/api/**): ruff + pytest
└── web-ci.yml       On push/PR to main (apps/web/**): typecheck + lint + build
```

### Active Deployment (merge to main → staging)

```
.github/workflows/
├── deploy-api-staging.yml    API changes → deploy to ib-stg-api + health check
└── deploy-web-staging.yml    Web changes → deploy to ib-stg-web + smoke check
```

Both deployment workflows:
- Use App Service publish profile credentials (stored as GitHub secrets)
- Run a **SHA-verified** post-deploy smoke check that confirms the new build is
  serving — API via `/health` `commit_sha` (Phase 19.2.1), web via `/api/version`
  `commit_sha` + stale-homepage markers (Phase 22.3.1) — never a bare HTTP 200
- **Do not run Alembic migrations** — run manually after schema changes

### GitHub Actions Authentication (Publish Profile)

Publish profiles are downloaded from the Azure Portal App Service blade and stored as
GitHub repository secrets. They contain Kudu deployment credentials scoped to a single
App Service instance.

```yaml
- uses: azure/webapps-deploy@v3
  with:
    app-name: ib-stg-api
    publish-profile: ${{ secrets.AZURE_WEBAPP_PUBLISH_PROFILE_API }}
    package: deploy-api.zip
```

**To rotate:** Download a fresh publish profile from Azure Portal → App Service →
"Get publish profile", then update the GitHub secret via `gh secret set`.

**Future:** Switch to OIDC federated credentials once `ib-github-actions-stg` App
Registration is created (requires Entra ID Application Developer role — currently blocked).

---

## Staging Runtime Configuration (`ib-stg-api`)

### Gunicorn workers — 1 worker on B1 (intentional)

`ib-stg-api` runs a **single gunicorn worker** on the B1 App Service Plan. This is
a deliberate reliability trade-off, not an oversight:

- **B1 memory headroom** — B1 has ~1.75 GB RAM. The LangGraph / LangChain agent
  stack loads a large dependency graph at import time; a second worker roughly
  doubles resident memory and risks OOM restarts on B1.
- **Heavy startup** — cold boot already runs Oryx `pip install` + a slow
  first-import of the agent runtime. Multiple workers multiply cold-start cost.
- **Staging prioritises reliability over concurrency** — staging serves smoke
  tests and admin QA, not production traffic, so a single worker is sufficient.

**Do not raise this to `--workers 2` on B1.** Only move to 2+ workers **after**
scaling the plan to **B2 / S1 or higher**, where the extra memory headroom exists.
The startup command is intentionally pinned to `--workers 1` for the current stack.

> `infra/azure/modules/appservice.bicep` contradicted this for a long time —
> it declared `--workers 2` while the live app ran `--workers 1`. No workflow
> applies that bicep, so it sat as a trap for anyone running it by hand. It is
> now pinned to 1 and `tests/test_worker_timeout_invariant.py` keeps it there.

### Gunicorn `--timeout` is a heartbeat, not a request timeout

With an async `UvicornWorker`, `--timeout` does **not** bound a request — it
bounds how long the worker may go without reporting liveness. Because the worker
reports liveness *from the event loop*, any stretch of work that keeps the loop
from being scheduled for longer than `--timeout` gets the worker `SIGKILL`ed.

The deployed value is mirrored in code as
`app.core.config.DEPLOYED_GUNICORN_WORKER_TIMEOUT_SECONDS` and must stay **above**
`primary_document_ingestion_budget_seconds`. These drifted apart (120 vs 180),
which is what made the 2026-08/09 worker kills inevitable rather than unlucky.
`tests/test_worker_timeout_invariant.py` fails CI if they cross again, and also
asserts the bicep startup command matches the constant.

Changing the timeout means changing **all four** together:

1. `DEPLOYED_GUNICORN_WORKER_TIMEOUT_SECONDS` in `apps/api/app/core/config.py`
2. `appCommandLine` in `infra/azure/modules/appservice.bicep`
3. the live App Service startup command
4. this document

The live startup command is set with:

```bash
az webapp config set \
  --name ib-stg-api --resource-group ib-stg-rg \
  --startup-file "gunicorn app.main:app --workers 1 \
    --worker-class uvicorn.workers.UvicornWorker --bind 0.0.0.0:8000 --timeout 300"
```

This restarts the app, so run it when no analysis job is in flight.

### Document parsing must never run on the event loop

With **one** worker, anything that blocks the event loop blocks the entire API —
and if it blocks long enough, gunicorn kills the process.

`ib-stg-api` starts with `--timeout 120`. For an async `UvicornWorker` that is a
**heartbeat** timeout, not a request timeout: the worker must keep getting
scheduled to report liveness. Primary-document parsing (`pypdf`, `pdfplumber`,
the table validator) is pure-Python and CPU-bound, so calling it directly from an
`async def` starved that heartbeat. Gunicorn then logged
`[CRITICAL] WORKER TIMEOUT` and `SIGKILL`ed the only worker — destroying every
in-flight research run and returning **502** for every concurrent request.

This happened **six times between 2026-08-24 and 2026-09-02** (outages of 15–44s
each). It is not a rare edge case: `primary_document_ingestion_budget_seconds`
defaults to **180**, which is larger than the **120s** worker timeout, so a single
slow document was *permitted* to outlive the worker. One measured ingestion took
186s.

`live_fetchers._parse_off_loop` now runs every such parse in a worker thread via
`asyncio.to_thread`, keeping the loop free so the heartbeat is always made.

Two limits worth knowing:

- **The GIL still applies.** These parsers are pure Python, so the thread keeps
  consuming the core. This removes the *crash* and the API freeze; it does not
  make extraction cheaper. Reducing the work itself is the reuse/negative-cache
  path in `extracted_document_service`.
- **A Python thread cannot be cancelled.** The offload is deliberately *not*
  wrapped in `asyncio.wait_for` — a timeout would hand back control while the
  thread kept burning CPU invisibly, and would let a second parse start on top of
  the abandoned one. The aggregate ingestion budget still bounds how many
  documents are *started*.

**When adding any new CPU-bound work to a request or background-task path, route
it through `_parse_off_loop` (or `asyncio.to_thread`).** A direct call is a
latent worker kill. `tests/test_ingestion_event_loop_not_blocked.py` asserts the
parse runs off the loop thread and that the loop stays schedulable throughout.

### A killed job is reported dead immediately, not after 45 minutes

Job *execution* is process-local: the work runs in the API process that accepted
it, so a worker restart stops it. Detecting that used to rely on elapsed time
alone — a `running` job past its derived worst case, currently **45 minutes**.
A run killed two minutes in therefore kept reporting `running` for the rest of
the hour, which is how a dead job came to look like a slow one.

With `--workers 1` there is a faster certainty: if a job's `started_at` precedes
this process's boot time, the process that was running it no longer exists.
`research_job.is_orphaned` uses that, so an interrupted run is visible as soon as
the API is back (~20s) instead of 45 minutes later.

Notes:

- The rule **disables itself at 2+ workers** (`DEPLOYED_GUNICORN_WORKERS`), where
  the premise fails — gunicorn respawns workers individually, so a fresh worker's
  boot time says nothing about a peer's in-flight jobs. It falls back to elapsed
  time there.
- It also covers `pending` jobs, which the elapsed-time rule never considered at
  all; such a job previously blocked resubmission indefinitely.
- Status stays **derived, never stored** — consistent with the rest of
  `research_job`. The dead worker's last write is left exactly as it was, so the
  audit trail of what it was doing survives.
- Both rules live in the single `is_stale` predicate because it drives *both*
  what the reader is shown and whether a resubmit may start a fresh run. Splitting
  them would let the UI say "re-running is safe" while submit refused to start one.

### Async discovery runs on the single B1 worker (Phase 25.1)

A `free_real` market-discovery run executes the full company-analysis workflow
per ticker, so a multi-ticker run can take minutes. Under the single B1 worker
the old synchronous `POST /api/v1/market-discovery/runs` could exceed the
gateway/proxy timeout and return **`504`** even though the backend kept running
and eventually persisted the run/candidates.

Phase 25.1 makes run creation **asynchronous**: `POST /runs` creates the run row
and returns `201` immediately (`status="pending"`), then processes tickers with
FastAPI `BackgroundTasks`. The background worker opens its **own** DB session
(never the request session, which is closed once the response is sent) and
commits progress after every ticker; `/admin/discovery` polls `GET /runs/{run_id}`
until a terminal status.

Operational notes:
- `BackgroundTasks` run **in the same worker process** and are **not durable**
  across an App Service restart / recycle. If the process restarts mid-run the
  run can stick in `running`; a new worker will restart it only after the 30-min
  stale threshold, or an admin can start a fresh run. This is acceptable for the
  Phase 25.1 MVP — a durable queue (Azure Service Bus + Functions) is deferred.
- This is **not** a reason to raise `--workers`; the single worker still handles
  background tasks. Adding workers does not make the tasks durable.
- No new env var and no migration are required for Phase 25.1.

**W6a — Discovery on the durable worker (`V3_DISCOVERY_DURABLE_ENABLED`, default
`false`).** With this flag and `V3_DURABLE_JOBS_ENABLED` both `true`, new Discovery
runs (`POST /market-discovery/runs` and `/thesis-runs`) are enqueued as
`discovery_research` jobs and run by the durable worker, so a recycle does not
lose them. A retry resumes from the last committed ticker.
- **No migration.** The `research_jobs` table already exists.
- **Worker needed.** The jobs are run by the in-process worker
  (`V3_JOB_WORKER_IN_PROCESS=true`, the default) or by a separate worker
  process. With durable jobs on and no worker, runs stay `pending`.
- **One job at a time, both ways.** The worker runs one job at a time. A
  Discovery scan holds it for **15–45 minutes** (it runs the company-analysis
  workflow per ticker), and for that whole time no company-research or
  escalation job starts. A Discovery run queued behind a company-research job
  likewise waits for it (up to about 10 minutes). Either way the waiting run
  shows as `pending` / "Queued".
- **Retries resume.** A transient error (timeouts, connection resets, and
  database connection errors such as SQLAlchemy `OperationalError` /
  `InterfaceError`) retries the job, up to `V3_JOB_MAX_ATTEMPTS`, from the last
  committed ticker. A failed heartbeat write is retried; only a heartbeat the
  store refuses means the lease is lost.
- **A ticker that kills the process every time dead-letters the run.** If one
  ticker crashes the worker process (out of memory, say) on every attempt, the
  job is abandoned after `V3_JOB_MAX_ATTEMPTS` and the run becomes `failed`
  with "The research worker gave up after N attempts". Candidates written before
  that ticker are kept. The run does not skip the ticker and carry on.
- **Turning the flag off** only stops new runs being enqueued. The handler stays
  registered, so jobs already queued still finish.

**Activation checklist (before `V3_DISCOVERY_DURABLE_ENABLED=true`):**
1. `V3_DURABLE_JOBS_ENABLED=true` and a worker running (in-process by default).
2. Decide the queue contention above. Either run a separate worker for
   Discovery (`ResearchWorker(job_types=["discovery_research"])` supports this,
   but `python -m app.services.jobs.worker` has no job-type option yet, so it
   needs a small entry-point change, plus B1 memory or a second App Service), or
   give one job type priority (not implemented), or accept that a Discovery scan
   delays company research by up to 45 minutes. Do not turn the flag on without
   this decision.
3. Run the staging validation below.

**Staging validation plan (W6a):**

| # | Check | Pass when |
|---|---|---|
| A | Flag off: start a Discovery run | Runs as before; `job` is `null`; no `discovery_research` row in `research_jobs` |
| B | Flag on: start a Discovery run | `201`, `status: "pending"`, `job.job_status: "pending"`; one `research_jobs` row with key `discovery_research:{run_id}#1` |
| C | Reload the page and close the tab mid-run, then return | The same run is shown with live progress; it is not restarted |
| D | Restart the App Service mid-scan | After the lease lapses (about 2 minutes), the job is reclaimed (`attempt` 2) and the scan continues from the last ticker. No duplicate candidates (`SELECT ticker, count(*) … GROUP BY ticker HAVING count(*) > 1` is empty) |
| E | Run finishes | Run `completed`/`completed_with_warnings`; job `completed*` with `result_type=discovery_run`, `result_ref` = run id |
| F | Start a company research while a Discovery scan runs | The research waits as `pending` until the scan ends (documents the contention; time it) |
| G | Double-submit the same thesis twice | Two runs, each with its own job (one job per run) |
| H | Dead letter: force `V3_JOB_MAX_ATTEMPTS=1` and kill the process mid-scan | Within one sweep (≤5 minutes after worker start) the run is `failed` with "gave up after 1 attempts" |
| I | Turn the flag off with a job still queued | The queued job still runs to completion |

**W6b - Discovery uses live web search (`V3_DISCOVERY_WEB_SEARCH_ENABLED`, default
`false`).** No migration (uses 042/043). Needs `V3_DYNAMIC_DISCOVERY_ENABLED`,
`V3_WEB_SEARCH_ENABLED` with a provider (`V3_WEB_SEARCH_PROVIDER`, `TAVILY_API_KEY`),
`V3_WEB_FETCH_ENABLED`, and - to keep theme documents for `search_theme_corpus` -
`V3_WEB_CORPUS_INGEST_ENABLED` + `V3_CORPUS_ENABLED`. `V3_DISCOVERY_WEB_DEPTH`
(`standard` = 24 queries, `deep` = 48) picks the budget profile; the platform daily cap
`V3_WEB_SEARCH_MAX_QUERIES_PER_DAY` and `V3_RUN_MAX_WEB_SEARCHES` still bound it.
- **Rollback:** `V3_DISCOVERY_WEB_SEARCH_ENABLED=false` restores V3.19 behaviour exactly (no
  query, no fetch, no row, no response key).
- **Search unavailable:** the run still completes from the curated registry, held companies
  and model recall, every recall lead labelled `model_recall`, and the run carries
  `web_search_state=web_search_unavailable` with the banner text. Nothing is ever labelled
  `search` without an executed query row and a fetched page.
- **Durable resume:** with W6a on, a retried job re-enters the web stage and REUSES the
  queries the run already recorded (keyed by run id and request hash); the run's query
  ceiling carries across attempts, so a recycle cannot double-spend searches. The pages are
  fetched again (bounded by the budget).
- **Identity is official-only for search leads (review round 1, B1).** A search lead is
  admitted only after the listing is confirmed by the exchange's directory, an exchange or
  regulator page, or a `verified_issuer_sources` entry. A page's own text, or a domain that
  merely spells the company's name, never verifies it. On a venue with no directory
  (Frankfurt, Stockholm, HK, JSE ...) such a lead is `eligible_unverified(identity)` in
  "also surfaced" (codes `identity_unverified`, `no_official_directory`), never a candidate.
- **A3 is mention-local and not publishable-by-anyone (review round 1).** A theme term must
  sit in the mention's own sentence (the same clause when a paragraph names 3+ listed
  companies); a paragraph naming more than 5 listed companies is evidence about none; open
  press-release wires, user-content hosts and `.edu` pages never carry it; a company's own
  name is not a theme term. Extraction is bounded in work (cell 500 / row 2,500 / page 150k
  characters) and runs off the event loop.
- **Resume spends nothing twice.** The model expansion is persisted on the run
  (`universe_json.web_expansion`) before any search is paid for; a retry reloads it (or
  rebuilds it from the run's recorded expansion rows) and the model is not asked again. Every
  query row the run holds - orphans included - and every fetch an earlier attempt completed
  count against this attempt's ceilings.
- **No page-to-query path (PI-07):** the query set is built from the intent's closed
  vocabularies and the glossary only; the model expansion sees the same facts and may not name
  a company. Nothing the corpus holds (theme chunks included) is read by the planner, and a
  regression test pins that a stored page changes no later query.
- **Cost:** up to 24 (48 deep) provider calls and 40 (80) fetches per run, recorded as
  `cost_units` on the run's `web` summary and on the `discovery_screening` consumption row.
- **Staging check:** run a thesis whose answer is a small company the registry does not hold;
  confirm `discovery_mode=search`, `admission.state=admitted`, and that the query/result/fetch
  ids in `v3_web.sightings` resolve in `web_search_queries` / `web_search_results` /
  `web_fetch_attempts` (all carry the run id).

### US market cap from shares × price (V3.20 slice 1.5, ADR-106)

`V3_DISCOVERY_SHARES_X_PRICE_ENABLED` (default `true`) computes a US domestic filer's market cap for the size mandate as its
cover-page share count (latest 10-Q / 10-K, `data.sec.gov`) × the latest EODHD close. It needs `EODHD_API_KEY`, which is
already set on staging; without a key nothing changes. No migration. Each discovery candidate costs one more SEC read and
one EODHD `/eod` call. Rollback: set the flag to `false`, and the float floor is used alone, as before.

### Research coverage index (V3.21 slice 21.7, ADR-114)

`V3_RESEARCH_COVERAGE_ENABLED` (default `true`). **Migration 064** (`research_coverage_pages`; additive, reversible;
`down_revision` `063`). Network:
- weekly periodic task `research_coverage_refresh` (needs `V3_DURABLE_JOBS_ENABLED` and `V3_PERIODIC_TASKS_ENABLED`): one GET of
  `https://www.edisongroup.com/robots.txt` and, when it allows `/sitemap.xml`, one GET of the sitemap (≈ 1.1 MB; refused above
  8 MB; host pinned to `www.edisongroup.com` / `edisongroup.com`). Robots refusal, a network failure or a layout with no
  `/equity/` page leaves the table untouched and records `last_error`;
- first fill (or a check) by hand: `python scripts/refresh_research_coverage.py [--dry-run]`;
- with `V3_WEB_SEARCH_ENABLED`, at most one `include_domains` search per company per 30 days on `redeye.se`,
  `researchtree.co.uk`, `research-hub.de`, `mwb-research.com` (Redeye and Research Tree are never fetched in bulk). With
  search off or out of quota (staging today) the block says "not searched" / "search unavailable";
- with `V3_WEB_FETCH_ENABLED`, at most one Edison company page per run through the open-web fetcher (robots, TDM) into the
  corpus as a T5 document.

Rollback: set the flag to `false`; reports and the obscurity block are as before (the table may stay).

### Growth from SEC XBRL (V3.21, ADR-117)

`V3_DISCOVERY_SEC_REVENUE_GROWTH_ENABLED` (default `true`): when a thesis asks for growth and nothing else verified it, a US
listing's annual revenue pair is read from `data.sec.gov` companyconcept (at most three small reads per candidate, no key).
Rollback: set it to `false`, and growth stays `unknown` as before.

### Database connections (V3.21.12, ADR-122)

The API and Alembic set `tcp_user_timeout` (30 s), keepalives and `connect_timeout` (10 s) on psycopg connections, and the API checks a pooled connection before use. Override any of them in `DATABASE_URL`'s query string. Before this, a job could stay `pending` for about 16 minutes after a deploy (`v3_worker_loop_error type=OperationalError … Connection timed out`).

### Discovery recall and growth (V3.21.11, ADR-121)

- `V3_DISCOVERY_RECALL_FOLLOWUP_ENABLED` (default `true`): one more model-recall call for a query whose answer named 1–7 matching companies.
- Growth and the display of held names need no flag. No migration. Rollback: set the flag to `false`.

### LSE instrument list, coverage preference, report fixes (V3.21.10, ADR-120)

- **LSE listing checks** read the exchange's monthly instrument list, `https://docs.londonstockexchange.com/reports/instruments/Instrument%20list.xlsx` (about 9 MB, once per process per day, parsed with the standard library). The old per-ticker `api.londonstockexchange.com` no longer resolves.
  - The list has no market cap, so an LSE size is verified only on a page web search fetched.
- **Net debt for EV** now uses the newest 10-Q balance sheet when it was filed after the 10-K, and shows the debt due within a year. This uses the same companyfacts read as before.
- **Not in a report any more:**
  - market context about electricity, for a company the classifier reads as outside the electricity stack;
  - the "no lineage" note on an auto-report (it now carries its discovery lineage).
- **"Under-followed by analysts"** is read as a soft preference (`coverage`). It never excludes a candidate.

No new flag, no migration.

### Debt, entity link and newest-period growth (V3.21.9, ADR-118)

- `V3_ENTERPRISE_VALUE_SEC_DEBT_ENABLED` (default `true`): with no filed "total debt" fact, the EV block reads net-debt inputs from the SEC normaliser. Convertible notes count as debt when they are the only long-term debt tagged. It makes one companyfacts read per report, shared with the statements tool's one-hour cache.
- `V3_RESULTS_RELEASE_ENABLED` (default `true`, ADR-123): the core filings step also reads the newest earnings release (8-K Item 2.02, exhibit 99.1).
- `V3_HELD_READING_ENABLED` (default `true`, ADR-123): key passages of the held filings are read before the Council (at most eleven model calls, five minutes).
- `V3_LATEST_PERIOD_ENABLED` (default `true`, ADR-123): the newest-period block and trailing-twelve-month figures for SEC filers.
- `V3_GAP_ANSWERS_ENABLED` (default `true`, ADR-125): an open gap that the run's own findings answer is closed by naming the finding (at most five model calls, checked deterministically).
- `V3_DISCOVERY_SIZE_PREFILTER_ENABLED` (default `true`, ADR-127): under a hard size ceiling, a lead whose SEC public float proves it too large takes no verification slot.
- `V3_DISCOVERY_RECALL_FILING_ENABLED` (default `true`, ADR-128): with live search, a model-named company whose own 10-K or 20-F says it does what the thesis asks for may enter the shortlist.
- `V3_DISCOVERY_RECALL_SIC_ENABLED` (default `true`, ADR-129): failing such a statement, the SEC's industry code may classify that company — and (ADR-130) a registry or held US filer still unclassified after screening — in a segment with a code table.
- `MASSIVE_API_KEY` (optional secret, ADR-132): a Massive (formerly Polygon.io) key. Set, a US report's price chart uses Massive's split-adjusted daily closes when they reach further back than EODHD's (two years on the free "Stocks Basic" plan, individual use, 5 requests a minute). Unset, nothing changes. `MASSIVE_HISTORY_YEARS` (default `2`, 1–20) matches a paid plan's depth. The key goes only into the `Authorization` header.
- `V3_RESEARCH_ENTITY_LINK_ENABLED` (default `true`): links the researched company to the entity master (same rules as the operator backfill, this row only), before the SEC identity step.
- The growth check now prefers the newest 10-Q year-to-date pair over the annual pair. This needs no flag; `V3_DISCOVERY_SEC_REVENUE_GROWTH_ENABLED` still switches the whole check.

Rollback: set the two flags to `false`. No migration.

### Certification bodies (V3.21 slice 21.5, ADR-112)

`V3_CERTIFICATION_BODIES_ENABLED` (default `true`) gives every certificate in the real-asset block a verification state and
adds `competitive_position.qualification_evidence`. No migration, no key. Network: at most one GET of
`https://stl-liaison.org/web/03_Members.php` per API process per 30 days (a failed read is retried after a day; a changed
layout keeps the last good list or the bundled Issue 59 snapshot). With `V3_WEB_SEARCH_ENABLED`, at most 5 `include_domains`
searches per run on the bodies' own hosts plus one page read each; with web search off (staging today) only held documents
are checked and the block says so. Rollback: set the flag to `false`; reports are as before.

### Free-form segment discovery (V3.21.1, ADR-107 / ADR-108)

`V3_SEGMENT_EXPANSION_ENABLED` (default `true`) lets a thesis run with free-form segment terms make one bounded JSON call
to the research model (`segment_expansion/1`, sent only the sanitised terms) for synonyms. It is inert unless the research
provider is configured and enabled (`research_provider_for`); a failed call means terms only. Cost: at most one small
completion (≤400 output tokens) per segment run. No migration. Rollback: set the flag to `false` (terms only). The size
rule of ADR-108 (size words under a ceiling) has no flag; it is a corrective to the D1 mandate.

`V3_DISCOVERY_SEC_BUSINESS_EXPOSURE_ENABLED` (default `true`, V3.21.1b, ADR-115): during screening, a US SEC filer whose
own website gave no verified exposure statement has its latest 10-K / 10-K405 / 10-KT (or 20-F) primary document read
from EDGAR — `data.sec.gov` submissions, then the `www.sec.gov/Archives` document, first 3 MB, through the guarded fetcher
with the platform User-Agent — and its "Item 1. Business" section (20-F "Item 4") is checked for the segment terms as
`T1_primary_filing` evidence. At most two GETs per screened issuer, cached per CIK per UTC day; counted in the run's URL
fetch consumption. No secret and no migration. Rollback: set the flag to `false` (issuer pages and web evidence only).

### Entity master backfill (operator; prerequisite for every entity-based V3.20 step)

`V3_ENTITY_MASTER_ENABLED` alone links nothing. `backfill_entities_from_companies` (V3.2
slice 2.2) gives each `companies` row a legal entity, security and listing, but it is
called by nothing in `app/` by design. Until it runs, `companies.legal_entity_id` is NULL,
so relationships, GLEIF parents, Exhibit 21 / 13D-G, customer concentration, named
counterparties, earnings actuals and passive ownership all read `entity_unresolved`.

Measured 2026-11-21 after the V3.20 deploy: flag on, 121 companies, 0 legal entities.

The operator entry point is `python scripts/backfill_entity_master.py`.

- Run it with `--dry-run` first: the dry run does one pass and rolls it back.
- The real run makes passes of `--batch` 200 rows, at most `--max-batches` of them, and
  commits each one.
- It is resumable and idempotent.
- A row whose derived key belongs to a differently named entity is listed and left
  unlinked; it is never merged.
- Run it once after a deploy that adds companies, and before any N-PORT or
  issuer-holdings ingest. Their targets are the ISIN identifiers and the LEIs of linked
  entities, which research runs record once a company is linked.
- Companies created from manual-ticker discovery are new rows, so they need the backfill too. Run it before their first research run; otherwise the run reads `entity_unresolved`.
  After the backfill, the run's SEC identity step (ADR-105) stores the CIK and replaces a ticker-only name with the SEC registrant name. The run's outcome reports this under `relationships.sec_identity`.

### Japan EDINET filings (V3.20 slice 11.2 — V3 line, not deployed)

`EDINET_API_KEY` is a **credential**. It is the owner's free FSA key: set it as a Key
Vault reference, and never commit or log it. It is sent only as a request header. Without
it, the EDINET source makes no request. Deploying it also needs migration 059
(`edinet_filings`, `edinet_index_days`). After the deploy, the operator runs
`python scripts/edinet_index_backfill.py` once to index the lookback window. Research runs
read at most `V3_EDINET_INDEX_DAYS_PER_RUN` missing days each. See
[v3.20-asia.md](v3.20-asia.md).

### Korea OpenDART filings (V3.20 slice 11.3 — V3 line, not deployed)

`OPENDART_API_KEY` is a **credential**. It is the owner's free FSS key: set it as a Key
Vault reference, and never commit or log it.
- OpenDART accepts the key only as the `crtfc_key` query parameter. The code passes it
  to the transport as a parameter and never writes it into a stored URL.
- The `httpx` logger is capped at WARNING, and the log redaction filter scrubs
  `crtfc_key=` values.
- Without the key, the OpenDART source makes no request.

Deploying it also needs migration 060 (`opendart_corp_codes`). After the deploy, the
operator runs `python scripts/opendart_corp_codes_refresh.py` once. The download was
measured at about 7 KB/s (499 s), and the script allows 900 s. Refresh it monthly
(`V3_OPENDART_CORP_CODES_MAX_AGE_DAYS`, 30); otherwise a research run pays for the
download itself. `V3_OPENDART_FETCH_TIMEOUT_SECONDS` (240) is the deadline of each
OpenDART request; a quarterly report's original document measured 52–59 s.

`V3_OPENDART_STATEMENTS_ENABLED` (default on, slice 11.3b, ADR-101) adds each periodic
report's consolidated XBRL statements as facts. It costs one more request per report
(about 18 s measured), plus one for the fiscal year-end month on an interim report. No
migration is needed.

`V3_OPENDART_MAJOR_MATTERS_ENABLED` (default on, slice 11.3c, ADR-102) adds a Korean
issuer's major-matters decisions to the change-events block. Each run makes one listing
request plus one per decision type filed (at most 10). It reads held corp codes only, so
run the corp-code refresh first. No migration is needed.

### TWSE material announcements (V3.20 slice 11.4 — V3 line, not deployed)

`V3_TWSE_MATERIAL_INFO_ENABLED` (default on, ADR-103) reads TWSE's open-data feed of
material announcements (`t187ap04_L`); it also needs `V3_DIRECTORY_TWSE_ENABLED`. No key.
Deploying it needs migration 061 (`twse_material_announcements`). The feed states ONE
announcement day, so history exists only from the first read: schedule
`python scripts/twse_material_refresh.py` daily after 08:00 Asia/Taipei (it prints counts
only; `--dry-run` reports what is held). Until that is scheduled, only research runs on
Taiwanese companies read the feed, at most once an hour per process.

### Asian grid plans (V3.20 slice 11.5 — V3 line, not deployed)

Three more `scripts/ingest_grid_plans.py` sources (ADR-104), no migration and no key:
`occto_supply_plan` (`V3_GRID_PLANS_OCCTO_ENABLED`, default on) and `cea_tbcb_uc` /
`cea_rtm_uc` (`V3_GRID_PLANS_CEA_ENABLED`, default **off**: CEA requires prior permission
to reproduce, so keep it off on anything public). The CEA download links change each
month: pass the new report with `--file` and `--edition YYYY-MM`. OCCTO publishes once a
year (late March).

### Periodic tasks and the monitoring pass (V3.21 slice 21.2, ADR-109 — not yet deployed)

Needs migration **062** (`source_poll_state`, two more `monitoring_signals` kinds, and
`watchlist_entries.added_by_hash` / `source`).

| Flag | Default | Effect |
|---|---|---|
| `V3_PERIODIC_TASKS_ENABLED` | `true` | Master switch for the periodic-task registry on the durable worker's sweep (every 300 s). Inert unless `V3_DURABLE_JOBS_ENABLED`. |
| `V3_MONITORING_PASS_ENABLED` | `true` | The daily `monitoring_pass` task over the team Shortlist / Watchlist (≤ 200 companies × 25 signals; never starts research). |
| `V3_RESEARCH_COVERAGE_ENABLED` | `true` | The weekly `research_coverage_refresh` task (Edison sitemap), the report's `independent_research` block and the obscurity coverage component (V3.21.7, ADR-114). |
| `V3_MONITORING_ENABLED` | `false` in code | The pass writes signals only when this is on. |

**Staging step:** set `V3_MONITORING_ENABLED=true` on `ib-stg-api` (durable jobs are
already on there). No process, cron or key is added. To check it, look at
`source_poll_state`: `monitoring_pass` gets one `last_started_at` per UTC day, and
`last_ok_at` or `last_error` (an exception type only). A manual pass is
`POST /api/v1/monitoring/run` (admin only).

### Auto-report on the best candidate of each thesis run (V3.21 slice 21.3, ADR-110 — not yet deployed)

Needs migration **063** (`discovery_runs.auto_report_json`).

| Flag | Default | Effect |
|---|---|---|
| `V3_DISCOVERY_AUTO_REPORT_ENABLED` | `true` | A completed thesis run queues one durable `company_research` job for its best eligible candidate and adds the company to the team Shortlist. Off = nothing is queued or recorded. |
| `V3_AUTO_REPORT_MODE` | `standard` | Research depth of the queued job (`quick` \| `standard` \| `deep`). |
| `V3_AUTO_REPORT_MAX_PER_DAY` | `5` | At most this many auto-reports queued per UTC day, across all runs; further runs record `skipped` / `daily_cap`. |
| `V3_AUTO_REPORT_FRESH_DAYS` | `14` | A final report for the company newer than this is linked instead of re-researched. |

Needs `V3_DURABLE_JOBS_ENABLED` (on in staging). Without it each run records `skipped` /
`durable_jobs_off` and nothing is queued.

**Cost note.** Each queued auto-report is one full paid research run at the configured
depth: with the defaults, at most five `standard` runs a day without a click. Lower
`V3_AUTO_REPORT_MAX_PER_DAY` or set the flag off to reduce or stop the spend. A run can opt
out with `auto_report: false` on `POST /thesis-runs`. To check it, read the run's
`auto_report_json` (`GET /api/v1/market-discovery/runs/{id}`) or the "Automatic report"
line on the run detail.

### Live industry data: Ember, IRENA, EIA (V3.21 slice 21.4, ADR-111, not yet deployed)

No migration. The data goes into the existing macro store (migration 033). A WEEKLY periodic task, `industry_data_refresh`, does the fetching. A report reads the store only.

| Flag / setting | Default | Effect |
|---|---|---|
| `V3_INDUSTRY_DATA_EMBER_ENABLED` | `true` | Ember yearly electricity CSV (`files.ember-energy.org`, CC BY 4.0). One download a week: about 16 MB, capped at 30 MB, and a truncated file is refused. |
| `V3_INDUSTRY_DATA_IRENA_ENABLED` | `true` | IRENASTAT PxWeb (`pxweb.irena.org`, attribution required). Three small JSON requests a week. |
| `V3_INDUSTRY_DATA_EIA_ENABLED` | `true` | EIA API v2 (`api.eia.gov`, public domain). **Inert without `EIA_API_KEY`.** With a key, three small requests a week. |
| `EIA_API_KEY` | empty | Optional credential (free registration at eia.gov/opendata). Store it as a Key Vault reference. It is sent only as a query parameter. No stored or logged URL carries it, and the `httpx` logger is capped at WARNING. |
| `V3_INDUSTRY_DATA_REFRESH_ENABLED` | `true` | The weekly task's own switch. It also needs `V3_PERIODIC_TASKS_ENABLED` and `V3_DURABLE_JOBS_ENABLED`. |
| `V3_INDUSTRY_DATA_COUNTRIES` | 28 ISO-3 codes (OECD + key Asian markets) | The countries refreshed. A company outside the list gets an explicit "not in the refreshed countries" state. |

**Network and cost:** about 17 MB of egress and at most 9 HTTPS requests a week, to three pinned hosts. There is no paid API and no model call. Outbound hosts are `files.ember-energy.org`, `pxweb.irena.org` and `api.eia.gov`.

**Operator run:**

```
python scripts/ingest_industry_data.py --list
python scripts/ingest_industry_data.py --source ember --dry-run
```

To check a run, `source_poll_state.industry_data_refresh` gets one `last_started_at` per ISO week.

### Trade press by layer (V3.21 slice 21.6, ADR-113 — not yet deployed)

No migration (per-feed state is in `source_poll_state`, migration 062).

| Flag | Default | Effect |
|---|---|---|
| `V3_TRADE_PRESS_FEEDS_ENABLED` | `true` | The 6-hourly `trade_press_poll` periodic task (needs `V3_PERIODIC_TASKS_ENABLED` and `V3_DURABLE_JOBS_ENABLED`); the `trade_press` change-events input; the report's `trade_press_mentions` block; layer-routed `include_domains` for trade-press web queries. |
| `V3_PRESS_LEADS_ENABLED` | `true` | Press leads in Discovery: one bounded research-model JSON call per run (titles + summaries only); inert with a warning without a research provider. |

**Network:** nine outbound HTTPS feeds, each polled once every 6 hours with a conditional
GET (robots.txt checked first, host-pinned, at most 2 MB, 30 s): `www.utilitydive.com/feeds/news/`,
`www.energy-storage.news/feed/`, `www.pv-magazine.com/feed/`, `www.world-nuclear-news.org/rss`,
`www.datacenterdynamics.com/en/rss/`, `www.powerelectronicsnews.com/feed/`,
`www.offshorewind.biz/feed`, `www.power-eng.com/feed/`, `wysokienapiecie.pl/feed/`. No key.
To check it: `source_poll_state` has `trade_press_poll` (one `last_started_at` per 6-hour UTC
bucket) and one `trade_press_feed:<key>` row per feed (`etag`, `last_modified`, `last_ok_at`
or `last_error`, and the last poll's counts in `detail_json`). A manual run:
`python scripts/poll_trade_press.py [--dry-run] [--feed <key>]`.

### UK / ASX primary documents (non-US primary documents, 2026-09-28)

`V3_UK_NSM_DISCLOSURES_ENABLED=true` and `V3_ASX_ANNOUNCEMENTS_ENABLED=true` are set on
`ib-stg-api`. They let V3 research read an LSE issuer's regulated disclosures from the FCA
National Storage Mechanism and an ASX issuer's announcements from the ASX, into the corpus
([design](non-us-primary-documents.md), [acceptance](non-us-primary-documents-acceptance.md)).
Both also need the corpus, primary-document ingestion and citation-persistence flags, which
were already on.

- **Terms — private use only.** The FCA site terms restrict automated access without written
  consent; the ASX permits private and personal use. Before any public or commercial use,
  obtain FCA consent and ASX authority, or set both flags to `false`.
- Tuning (defaults, not set in production): `V3_DISCLOSURE_CORE_MAX_DOCUMENTS` (5),
  `V3_DISCLOSURE_LOOKBACK_DAYS` (560), `V3_DISCLOSURE_CORE_BUDGET_SECONDS` (300),
  `V3_DISCLOSURE_EXTRACTION_TIMEOUT_SECONDS` (150 — above the generic 60 s
  primary-document budget, and above the unread `primary_document_total_timeout_seconds`
  note in `config.py`).
- No migration. Hosts contacted: `api.data.fca.org.uk`, `data.fca.org.uk`, `api.gleif.org`,
  `docs.londonstockexchange.com` (since ADR-120; was `api.londonstockexchange.com`),
  `asx.api.markitdigital.com`, `www.asx.com.au`,
  `announcements.asx.com.au` — each through the guarded fetcher.

#### Extraction pipeline version 25 — note pages of long PDFs (Research Integrity Closure H4, ADR-094)

Version 25 reads an outline-less long PDF's note and statement pages beyond the first
40, within the supplemental cap. It also records the pages it skipped. Version 24 is
ADR-092 (H3a, the statement-line selector).

**Cost.** Production keeps no raw bytes. So `_read_by_an_older_pipeline` REFETCHES and
RE-EXTRACTS every held disclosure an older pipeline derived, of any kind and for any
issuer, on its company's next run, within `V3_DISCLOSURE_CORE_BUDGET_SECONDS`. Expect
the first run of each company after the deploy to spend that budget on refetching.
Only PDFs longer than the leading window read differently.

- No migration and no new setting. The heading scan uses pypdf (already a dependency)
  and at most a quarter of the remaining extraction time.
- No new host is contacted.
- Rolling back to 24 or 23 is safe. A document read at 25 is not re-read by an older
  pipeline, and older code ignores `pages_extracted` / `skipped_page_ranges`.

#### Extraction pipeline version 24 — statement-line selector (Research Integrity Closure H3a, ADR-092)

Version 24 changes which statement row is read as a total. A total line (current assets,
current liabilities, total assets, total liabilities, cash and cash equivalents) is read
only from a row whose whole label is that line. A balance-sheet section heading carries
its unlabelled subtotal when the section's own lines sum to it (with a held-for-sale
line, the later subtotal that includes it). A prose read that contradicts the Group's
primary statement table is set aside. A version-23 row may hold a component as a total
(Richemont: current assets 1 907, which is "Trade receivables and other current
assets"). Re-read cost and paths are the same as version 23: every held disclosure is
re-read once on its company's next run, within `V3_DISCLOSURE_CORE_BUDGET_SECONDS`; a
held document with table-derived facts is fully re-extracted on reuse.

- **Migration 046** (`extracted_facts.line_rank`, nullable SMALLINT + CHECK 0/1/2).
  Additive, no backfill. **Apply 046 before deploying this code**: the ORM maps the
  column, so every read of `extracted_facts` selects it. Facts written before 046 have
  `NULL` and never set another read aside. No new setting; no new host is contacted.
- Rolling back the code to 23 re-reads the documents read at 24. The reuse path
  compares versions with `==` (`load_reusable_documents`): a held document stamped 24
  does not match 23, so it is revalidated, and one with table-derived facts is fully
  re-extracted. The restamp compares with `!=`, so it is then stamped 23 again. After a
  rollback, a document's facts are therefore version 23's again on its next reuse,
  including the component-as-total reads this version removes. The `line_rank` column
  can stay: version-23 code does not map it and writes `NULL`. Downgrading 046 is not
  needed for a code rollback.
- A parallel batch that also bumps the version must take the next number (25) and keep
  this entry.
- **Addendum (2026-11-17, ADR-092):** "fully re-extracted on reuse" held only inside the
  24-hour reuse window. A document read at 23 and never reused again kept serving its
  component-as-total facts (live: Richemont 1,907 / 3,086 after the version-26 deploy).
  The statements view now withholds such a total (`read_before_line_selector`), and each
  run re-reads up to two such held documents of the company first
  (`financial_statements.stale_rereads`). No migration or setting.

#### Extraction pipeline version 23 — Appendix 5B / 4C items (Research Integrity Closure E2, ADR-087)

Version 23 adds the ASX quarterly cash flow report reader. A held Appendix 5B or 4C PDF
now yields Group cash at quarter end, the operating, investing and financing net cash,
and the issuer's own estimated quarters of funding. Version 22 is ADR-085 (PR #324). The
re-read cost and paths are the same as version 19 (below): every held disclosure is
re-read once on its company's next run, within `V3_DISCLOSURE_CORE_BUDGET_SECONDS`.

- No migration and no new setting.
- No new host is contacted. The reader works on the bytes the guarded fetcher already
  holds.
- Rolling back to 22 (or 21) is safe. The 5B facts stay in the database as validated
  facts with extraction method `asx_quarterly_cash_flow_report`. Older code still shows
  the cash and cash-flow facts and ignores the runway field, which it does not know.
  (Corrected by ADR-092's review: an older pipeline DOES re-read a document read at 23
  on its next reuse. `load_reusable_documents` matches versions with `==` and the
  restamp uses `!=`, so the document is revalidated and stamped with the older version.)

#### Extraction pipeline version 22 — inline XBRL in SEC filings (QA campaign 2026-11, ADR-085)

Version 22 adds the statements an SEC Archives filing body TAGS in inline XBRL
(`inline_xbrl_facts`) to the facts read from its text. The re-read cost is version 19's
(below) on the V2 reuse path. In addition, a held 10-K / 10-Q / 20-F / 40-F / 6-K
document stamped below 22 (version 21 is ADR-080's forward-date rule, which reads no
tags) is re-read once on its next encounter in the V3 filing bridge
(`ensure_filing_corpus_evidence` state A). That re-read is one SEC Archives fetch of the
held document inside the caller's existing filing-body budget; with the budget spent, it
waits for a later run. At most one such re-read happens per run. A re-read with a
definitive outcome (the document was re-derived, or fetched and cannot be read) is
recorded as an ingestion attempt (`discovery_strategy = ixbrl_reread_v22`) and never
repeated for that version; a transient failure (network, 5xx, 429, timeout) records
nothing and is retried on a later run. A report regeneration that reuses an SEC
Archives document stamped below 22 with no tagged fact re-extracts it from its own address (Case B) rather
than replaying excerpts. No migration and no new host. Rolling back to 21 is safe: version-22 rows keep
`inline_xbrl` facts that version-21 code reads as ordinary validated facts.

#### Extraction pipeline version 20 — table units (QA campaign 2026-11, ADR-064)

Version 20 changes how a reconstructed PDF table gets its unit. A unit printed among
the values ("€ 8 496 m", or "€m €m" under the years) is kept. Page prose lends a
table only a declared unit, never an inline amount's scale. A two-column page with a
narrow (3–10pt) gutter is read column by column when both sides are text columns. The re-read cost and paths
are the same as version 19 (below). A table whose only unit clue was an inline amount
in the page prose now has NO scale: its money facts stay excerpt-only rather than
being scaled by the wrong sentence. Rolling back to 19 is safe.

#### Extraction pipeline version 19 — the re-read cost (item 21)

Version 19 changes how already-extracted statement tables and prose are READ (bracketed
negatives, caption-decided signs, new statement lines — see
[non-us-primary-documents.md](non-us-primary-documents.md)). A version bump re-reads
every held document whose facts an older pipeline derived, on BOTH paths:

- **V3 disclosure acquisition** (`acquisition._read_by_an_older_pipeline`): each held NSM
  / ASX core document of a company is fetched and extracted again on that company's next
  research run. It is budgeted per run by `V3_DISCLOSURE_CORE_BUDGET_SECONDS` (300 s):
  once spent, the remaining documents are answered from the database (still at the old
  reading) and re-read on a later run. On B1, the first run per LSE / ASX company after
  deploy will typically spend the whole budget on re-reads (an 80-page annual report
  is ~60–150 s).
- **V2 reuse path** (`extracted_document_service.load_reusable_documents` →
  `_revalidate_document`): a reused document of ANY venue (EU / company-IR included) is
  re-derived from its stored excerpts, or re-extracted when its facts are table-derived,
  and its active facts superseded. This changes V2 inputs: the V2 snapshot's slots and
  vocabulary are unchanged, but a bracketed "(1,234)" that used to be no number is now
  −1,234, and loss / outflow captions set the sign, so a V2 report regenerated after the
  deploy can show figures the previous one omitted.

**Rollout plan (not automated in this slice):** run the research for the held LSE / ASX
companies in batches of two (the B1 private-use rule) right after deploy so each pays its
re-read once, outside interactive use; reports regenerated in that window are expected to
gain statement figures. Rolling back to version 18 is safe — rows stamped 19 are simply
re-read again by version 18.

### Deploy health-check hardening (Phase 19.2.1)

The API deploy previously could report a **false green**: Azure sometimes routed
the `/health` probe to the **old** container while the new one was still building
during async recycle, so the smoke check saw HTTP 200 from stale code.

The deploy workflow now verifies the **new** container is actually serving:

1. **Build marker** — the workflow writes `build_info.json` (commit SHA, build id,
   build time) into the deployment ZIP. `app/core/build_info.py` reads it at
   startup and `/health` exposes it as `commit_sha` / `build_id` (additive,
   backward-compatible fields — `status`, `environment`, `version` are unchanged).
   `build_info.json` carries only public build identifiers — **no secrets** — and
   is git-ignored (generated at deploy time only).
2. **SHA-matched, stable polling** — the smoke check polls `/health`, parses
   `commit_sha`, and requires **3 consecutive** responses matching the workflow's
   `github.sha` before passing. A single lucky hit on the old container no longer
   passes the gate. It times out (~9 min, tuned for B1 single-worker cold start)
   with a clear failure instead of a false success.

### Oryx / runtime failure detection

The real Phase 19.2 failure was a **transient Oryx virtualenv error**: `uvicorn`
was missing at container runtime (`antenv` failed to build). Re-running the same
deploy fixed it. The smoke check now scans the `/health` response for common
boot-failure signatures and fails clearly with remediation guidance:

- `ModuleNotFoundError` / `No module named 'uvicorn'`
- broken/missing `antenv`
- container exit/crash / generic "Application Error"

On detection it prints the signature, HTTP status, and served commit SHA (no
secrets, no app settings values) and advises **re-running the deploy** — which
clears the transient Oryx failure. It never silently passes because the old
container answered.

### Web deploy cache hardening (Phase 22.3.1)

`ib-stg-web` runs the Next.js standalone bundle with `WEBSITE_RUN_FROM_PACKAGE=1`
and `alwaysOn=false`. Under those settings the **statically prerendered homepage
`/` could keep serving the previous build** after a deploy until a manual
`az webapp restart` flushed it — while dynamic routes like `/admin` updated
immediately. Phase 22.3.1 mirrors the API's SHA-verified pattern for the web app:

1. **Build metadata baked into the bundle** — `deploy-web-staging.yml` injects
   `NEXT_PUBLIC_COMMIT_SHA` / `NEXT_PUBLIC_BUILD_ID` / `NEXT_PUBLIC_BUILD_TIME` /
   `NEXT_PUBLIC_APP_ENV` at build time. Next.js statically inlines `NEXT_PUBLIC_*`,
   so the values are available at runtime on App Service with **no** runtime app
   setting. These are public build identifiers only — **no secrets**.
2. **`/api/version` endpoint** — exposes `{ app, commit_sha, build_id, build_time,
   environment }` (`src/lib/build-info.ts`, `force-dynamic` + `no-store`), so the
   deployed web commit can be verified from the app itself.
3. **Stale-homepage prevention + detection** — `src/app/page.tsx` is
   `force-dynamic` so `/` always reflects the mounted bundle, and the root layout
   embeds `<meta name="x-ib-build-commit">` so a stale prerender is detectable.
4. **SHA-matched, stable polling** — the smoke check requires **3 consecutive**
   `/api/version` responses matching `github.sha`, then checks that `/` returns
   `200` with the dark-UI marker (`bg-[#060913]`) and embeds the current build
   commit. Since Phase 23 (Admin/Auth Hardening) `/admin` is auth-protected, so
   the check now asserts logged-out `/admin` **redirects `307` to `/login`**
   (proving the auth proxy is deployed — the pre-auth build served `200`),
   verifies build freshness via the public `/login` page's dark-UI marker, and
   asserts logged-out `/api/admin/proxy/*` returns `401`. A `403` "Site Disabled"
   is surfaced explicitly. It never false-greens on a stale worker.
5. **Best-effort post-deploy restart** — the workflow restarts `ib-stg-web` after
   deploy **only** when an optional `AZURE_CREDENTIALS` service principal is set
   (resource group `ib-stg-rg`, discovered via `az webapp list`). A true restart
   needs the Azure ARM API — Kudu / the publish profile **cannot** restart the
   site — so with only a publish profile the step is skipped cleanly and the
   smoke check remains the enforcement. Provision `AZURE_CREDENTIALS` (Website
   Contributor on `ib-stg-web`) once RBAC/OIDC is granted to automate it.

Manual flush if a stale homepage is ever reported:

```bash
az webapp restart --resource-group ib-stg-rg --name ib-stg-web
```

---

## Staging Logging & Telemetry (Phase 27.1D)

Before Phase 27.1D, staging validation relied only on observed HTTP status codes
and persisted run status because `httpLogs.fileSystem` was disabled,
`containerStream.log` was often empty (INFO app logs were dropped under gunicorn),
and Application Insights was not wired. Phase 27.1D makes staging validation
**evidence-based** by emitting safe, structured log events to stdout — which
Azure App Service captures in the container log stream.

### What is logged (safe, structured, one line per event)

| Event | Emitted by | Fields |
|---|---|---|
| `http_request` | `app.core.request_logging` middleware | `method`, `path` (path only — never the query string), `status`, `duration_ms`, `request_id`, `route_family` |
| `discovery_run_started` | `market_discovery_service.process_run` | `run_id`, `mode`, `provider`, `universe_size`, `max_universe`, `max_candidates`, `lookback_days`, and parsed `region`/`country`/`sector`/`theme` (thesis runs) |
| `discovery_candidate` | `market_discovery_service.process_run` | `run_id`, `ticker`, `exchange`, `company_name_source`, `profile_source`, `fundamentals_source`, `sec_eligible`, `reason`, `safety_valid`, `human_review_required` |
| `discovery_run_completed` | `market_discovery_service.process_run` | `run_id`, `status`, `processed_count`, `candidate_count`, `error_count`, `warning_count`, `duration_ms` |
| `discovery_run_failed` | `market_discovery_service.process_discovery_run_by_id` | `run_id`, `exception_type`, safe `error` message |
| `report_validation` | `final_report_generator.validate_final_report` | `report_id`, `schema_valid`, `safety_valid`, `research_complete`, `publication_ready`, `human_review_required`, `forbidden_terms_count`, `missing_required_sections_count` |

`/health` also exposes safe deploy metadata: `status`, `environment`, `version`,
`commit_sha`, `build_id`, `app`, `build_time` — all public build identifiers.

### What is NEVER logged

The `Authorization` / `Cookie` / `Set-Cookie` / `X-API-Key` headers, OAuth tokens,
the Basic-Auth value, API keys, `DATABASE_URL` / connection strings, request or
response **bodies**, query strings, and **raw final-report content**. Report
validation logs booleans and counts only. The redaction helper
(`app.core.log_redaction`) neutralises any value whose key name looks like a
credential before it can reach a log line, and the structured formatter
(`app.core.structured_logging`) redacts sensitive field names and collapses
newlines so one event is always one line (no log forging).

**Third-party request-URL logs.** Setting the root logger to `INFO` also surfaces
INFO logs from libraries such as `httpx`, which log the full request URL —
`GET https://eodhd.com/api/eod/AAPL.US?api_token=<key> ...` — embedding the EODHD
key in the query string. Two guards prevent that leak: `httpx` / `httpcore` /
`urllib3` are capped at `WARNING` (so those request lines never emit), and a
`RedactingFilter` on the stdout handler scrubs token-bearing query params and
Authorization/Cookie echoes out of **every** record — including anything a
third-party library emits at WARNING/ERROR. Verify with the no-secrets grep below
(look specifically for `api_token=` returning only `***REDACTED***`, never a key).

### Controlling verbosity

Two app settings (no code change needed):

- `LOG_LEVEL` — default `INFO` surfaces every event above; set `WARNING` to keep
  only 5xx `http_request` lines, `discovery_run_failed`, and errors.
- `REQUEST_LOGGING_ENABLED` — default `true`; set `false` to silence the
  per-request `http_request` line while keeping discovery/report events.

```bash
source ~/.venvs/azure-cli/bin/activate   # this Mac: ~/.venvs/azure-cli/bin/az

# Reduce verbosity later (example only — adjust to taste):
az webapp config appsettings set --resource-group ib-stg-rg --name ib-stg-api \
  --settings LOG_LEVEL=WARNING
# Restart to apply:
az webapp restart --resource-group ib-stg-rg --name ib-stg-api
```

### Enable App Service filesystem logs + retention (optional)

The structured events already reach the **container log stream** with no extra
config. To ALSO capture them to the App Service filesystem (with a retention cap)
so they survive in `/home/LogFiles`:

```bash
# Enable filesystem application logging at Information level, cap at 35 MB.
az webapp log config --resource-group ib-stg-rg --name ib-stg-api \
  --application-logging filesystem --level information

# HTTP request logs to the filesystem with a retention window (days).
az webapp log config --resource-group ib-stg-rg --name ib-stg-api \
  --web-server-logging filesystem
az webapp config appsettings set --resource-group ib-stg-rg --name ib-stg-api \
  --settings WEBSITE_HTTPLOGGING_RETENTION_DAYS=7
```

### Stream logs live

```bash
# Live tail of the container / application log stream.
az webapp log tail --resource-group ib-stg-rg --name ib-stg-api
```

### Query recent logs (download + grep by event name)

```bash
# Download the current LogFiles as a zip, then grep for a named event.
az webapp log download --resource-group ib-stg-rg --name ib-stg-api \
  --log-file ib-stg-api-logs.zip
unzip -o ib-stg-api-logs.zip -d ib-stg-api-logs
grep -R "discovery_run_completed" ib-stg-api-logs || true
```

### Validate a discovery run using logs

1. Start a run from the admin UI (or `POST /api/v1/market-discovery/thesis-runs`).
2. `az webapp log tail ...` and confirm, in order:
   `discovery_run_started run_id=<id> …` → one `discovery_candidate … ticker=<T> …`
   line per ticker → `discovery_run_completed run_id=<id> status=<terminal> …`.
3. Cross-check `processed_count` / `candidate_count` / `error_count` in the
   `discovery_run_completed` line against the run row (`GET /runs/{id}`).

### Verify NO secrets are logged

```bash
# Any hit here (other than a REDACTED marker) is a defect — investigate.
grep -RiE "Authorization: Bearer|Set-Cookie:|DATABASE_URL=|api_token=[A-Za-z0-9]" \
  ib-stg-api-logs || echo "OK — no secret values found in logs"
```

> Do not run appsettings-changing commands (`az webapp config appsettings set`,
> `az webapp log config`) on staging without explicit approval — they alter the
> running configuration. The commands above are the reference recipe.

---

## Bounded Primary-Document Ingestion (Phase 32A Slice 5)

> **PR open — pre-staging.** Implemented on branch `phase-32a-slice5`; NOT yet
> merged / deployed / staging-validated. Do **not** treat this section as a
> closed/validated deployment record until the merge SHA + deployed SHA + staging
> validation result are on file. All flags ship **default-OFF**; the master flag
> will be **flipped ON on staging for validation** (human-approved `az` change) as
> a later step.

- **New migration `013`** (`013_add_extracted_documents.py`) creates
  `extracted_documents` + `extracted_facts` (reversible, additive, backfill-free).
  Run it on staging with the standard recipe (`## Running Migrations on Staging`
  above); confirm `alembic current` shows `013`. The two tables stay **empty**
  unless `PRIMARY_DOCUMENT_INGESTION_ENABLED` is on, so applying the migration is
  safe even before the flag is flipped. **Rollback:** `alembic downgrade -1`
  drops both tables.
- **New dependency:** `pdfplumber>=0.11,<0.12` (table-aware PDF text/layout
  extraction) — added to `pyproject.toml` + `requirements.txt` alongside the
  existing `pypdf`. Pure-Python; transitively brings pdfminer.six + Pillow (Pillow
  gates the future OCR raster path via a pixel cap). No system binaries; **no OCR
  binary** (tesseract / pdf2image / pymupdf are intentionally NOT added); resolves
  on the Azure App Service Python 3.12 runtime. Confirm it is present in the
  deployed image before enabling ingestion. **Dev caveat:** on a local Python 3.14
  venv, install with `--only-binary=:all:` (cryptography has no 3.14 source-build
  path there).
- **What changed:** with `PRIMARY_DOCUMENT_INGESTION_ENABLED=true` (and
  `SOURCE_CONNECTOR_ENABLED=true`), the source-connector phase inside
  `maybe_run_council` deepens Phase 29B.2 extraction (HTML tables/sections →
  native-PDF text + table extraction → OCR NoOp seam) under an aggregate wall
  budget, feeds validated primary-document facts into the council evidence pack
  (a `primary_document` floor + cap that does NOT weaken the Slice-2
  `financial_floor=3` / news caps), and — when
  `REPORT_CITATION_PERSISTENCE_ENABLED` is ALSO on — persists + reuses extraction
  in the new tables. With the master flag **OFF** (default) behaviour is **exactly
  Phase 29B.2 / Slice 4** — no deep fetch, no persistence, no reuse.
- **OCR: a real Azure Document Intelligence adapter is CLOSED + STAGING-VALIDATED
  (Phase 32A Slice 5B.2, 2026-08-09) — see the dedicated section below for the
  full record.** `PRIMARY_DOCUMENT_OCR_ENABLED` is double-gated behind the
  master flag AND `get_ocr_provider()` also requires
  `AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT` to be set — with either condition
  unmet, the honest NoOp provider is used (returns an empty `ocr_unavailable`
  result, never fabricated text). See `docs/DECISIONS.md` ADR-016 for the full
  design. Scanned / JS-gated issuer PDFs still degrade honestly to
  metadata-only / gaps when OCR is off or unconfigured. **The Azure Document
  Intelligence resource is now provisioned on staging** — `ib-stg-docintel`
  (F0/free tier, `westeurope`, `ib-stg-rg`), via a standalone scoped Bicep
  deploy (not a full `main.bicep` apply, to avoid clobbering out-of-band app
  settings) — and `PRIMARY_DOCUMENT_OCR_ENABLED` is flipped **`true`** and
  kept on. **A real live OCR call itself has not yet been observed on
  staging**, for a documented structural reason (see the dedicated section
  below), not a defect.
- **New app settings (all safe non-secret defaults; master gate OFF):**

  | Setting | Default | Purpose |
  |---|---|---|
  | `PRIMARY_DOCUMENT_INGESTION_ENABLED` | `false` | Master gate. `false` → deep path never entered, byte-identical. |
  | `PRIMARY_DOCUMENT_OCR_ENABLED` | `false` | Optional OCR (NoOp seam only this slice); double-gated behind the master flag. |
  | `PRIMARY_DOCUMENT_MAX_DOWNLOAD_BYTES` | `8000000` | Hard byte ceiling per fetched document. |
  | `PRIMARY_DOCUMENT_MAX_PDF_PAGES` | `40` | Max leading PDF pages read. |
  | `PRIMARY_DOCUMENT_MAX_OCR_PAGES` | `5` | Max pages rastered + OCR'd. |
  | `PRIMARY_DOCUMENT_FETCH_TIMEOUT_SECONDS` | `15` | Per-document fetch timeout. |
  | `PRIMARY_DOCUMENT_EXTRACTION_TIMEOUT_SECONDS` | `20` | Per-document extraction timeout. |
  | `PRIMARY_DOCUMENT_TOTAL_TIMEOUT_SECONDS` | `45` | HARD per-document total (fetch + extract + parse). |
  | `PRIMARY_DOCUMENT_INGESTION_BUDGET_SECONDS` | `60` | AGGREGATE ingestion wall budget (stays under the ~230s gateway alongside the ~150s council). |
  | `PRIMARY_DOCUMENT_MAX_DOCS_PER_ISSUER` | `3` | Docs ingested per issuer per request. |
  | `PRIMARY_DOCUMENT_MAX_EXCERPTS_PER_DOCUMENT` | `8` | Excerpts per document. |
  | `PRIMARY_DOCUMENT_MAX_EXCERPT_CHARS` | `1200` | Chars per excerpt. |
  | `PRIMARY_DOCUMENT_MIN_EXTRACTION_CONFIDENCE` | `0.6` | Min confidence for a validated fact (else excerpt-only). |
  | `PRIMARY_DOCUMENT_MAX_IMAGE_PIXELS` | `40000000` | Pillow decompression-bomb guard for the OCR raster path. |
  | `PRIMARY_DOCUMENT_EVIDENCE_FLOOR` | `1` | Guaranteed primary-document facts in the pack (ON only with the master flag). |
  | `PRIMARY_DOCUMENT_EVIDENCE_CAP` | `6` | Hard cap on primary-document facts in the pack. |
  | `PRIMARY_DOCUMENT_REUSE_TTL_HOURS` | `24` | Freshness window for reusing a persisted extraction (both ingestion + citation-persistence flags on). |

  **Phase 32A Slice 5B.2 — real OCR settings (all inert unless BOTH `PRIMARY_DOCUMENT_OCR_ENABLED=true` AND the endpoint below is set):**

  | Setting | Default | Purpose |
  |---|---|---|
  | `AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT` | *(empty)* | The ONE fixed Azure DI resource endpoint the client calls — never a caller-supplied URL. Empty ⇒ `get_ocr_provider()` returns NoOp regardless of the flag. **Secret-adjacent — never hardcode; set as an App Service setting.** |
  | `AZURE_DOCUMENT_INTELLIGENCE_API_KEY` | *(empty)* | Optional fallback credential. Leave empty in any environment with a system-assigned managed identity (preferred: `DefaultAzureCredential`). **Never hardcode — Key Vault reference in staging/production.** |
  | `PRIMARY_DOCUMENT_OCR_TIMEOUT_SECONDS` | `20` | Hard cap for ONE OCR call (submit + poll); carved out of, never added on top of, the 45s per-document total. |
  | `PRIMARY_DOCUMENT_OCR_POLL_INTERVAL_SECONDS` | `1.0` | Poll interval for the Azure long-running-operation status check. |
  | `PRIMARY_DOCUMENT_MAX_OCR_DOCUMENTS_PER_RUN` | `2` | Cross-document OCR cap for one report-generation request. |
  | `PRIMARY_DOCUMENT_OCR_MAX_RETRIES` | `1` | Bounded retry count for a single transient (timeout/429/5xx) OCR failure. |
  | `PRIMARY_DOCUMENT_OCR_MIN_CONFIDENCE` | `0.4` | Below this, OCR output stays evidence-only internally — never promoted to extracted/a fact. |

  These are **tuning knobs, not secrets** — no real secret value is ever printed;
  all KEYS are in `.env.example` with default (empty/off) values, which is
  still the correct posture for any environment other than staging. **On
  staging (2026-08-09), a human has provisioned the resource
  (`ib-stg-docintel`) and explicitly approved enabling it**:
  `PRIMARY_DOCUMENT_OCR_ENABLED=true` and `AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT`
  are both set; `AZURE_DOCUMENT_INTELLIGENCE_API_KEY` carries the current
  key (API-key fallback — see the dedicated Slice 5B.2 section below for why
  managed identity could not be used this round).
  **Rollback:** set `PRIMARY_DOCUMENT_INGESTION_ENABLED=false` to return to the
  exact prior behaviour with no code change (the `013` tables can remain — they
  stay empty); set `PRIMARY_DOCUMENT_OCR_ENABLED=false` to return to the NoOp
  OCR seam independently, without touching ingestion.
- **Security controls (see `docs/SECURITY.md`).** No new public endpoint and no
  user-supplied-URL surface; every fetch routes through the allowlist-gated
  hardened layer with an opt-in resolved-IP / DNS-rebinding guard (before & after
  redirects), a %PDF magic-byte check, a decompression-bomb + page/byte cap, and
  the Pillow pixel cap. Extracted text is treated as untrusted, inert data. No JS /
  browser / paywall / auth bypass. Logging is counts / status only — the Phase
  27.1D "Verify NO secrets are logged" grep applies unchanged.

### Staging validation checklist (run AFTER merge + deploy; migration applied; flag flipped ON under the human gate)

Do not mark Slice 5 ✅ until these pass. `PRIMARY_DOCUMENT_INGESTION_ENABLED` ships
`false`; apply migration `013`, then flip the master flag `true` on staging only
after merge/deploy approval, then:

- **A. Deploy identity.** API serves the merged commit SHA (stable polls); DB head
  advances to `013`; `AUTH_TEST_MODE` absent.
- **B. Flag state.** Confirm the master flag is the only intended Slice-5 change;
  the knobs read their safe defaults (or intended staging overrides); OCR flag off.
- **C. OFF-state regression.** With the master flag off, a fresh report is
  byte-compatible with Slice 4 (no deep fetch, no new appendix counts, no rows in
  `extracted_documents` / `extracted_facts`).
- **D. Digital-text issuer.** For an issuer with a native (non-scanned) primary
  document, deep extraction yields validated, page/table-located facts + citations
  with disclosed provenance; the evidence-pack `primary_document` floor/cap holds
  and the Slice-2 financial floor is not weakened.
- **E. Scanned / JS-gated issuer (e.g. Richemont).** Degrades honestly to
  metadata-only / `extraction_failed`; no fabricated facts; no citation from a
  failed / metadata-only extraction; OCR NoOp yields `ocr_unavailable`.
- **F. Persistence + reuse.** With citation-persistence ALSO on, rows persist
  (deduped by `content_hash`); a report regeneration within the TTL reuses the
  stored extraction (no re-fetch); counts are stable / not inflated.
- **G. Report integrity.** `schema_valid=true`, `safety_valid=true`,
  `human_review_required=true`, `publication_ready=false`; extracted facts are
  `needs_human_review`; no recommendation / valuation.
- **H. Security.** No user-supplied-URL surface; response + log secret grep clean;
  logs carry counts / status only (no bytes / extracted text / URLs with secrets).


---

## Document Reachability + Secure Fetching (Phase 32A Slice 5B.1)

> **✅ CLOSED + STAGING-VALIDATED (2026-08-05).** Merge chain
> `1e26773` → `30a4737` → `0cffc87` (PR #78 + two corrective hotfixes, #79 and
> #80 — both triggered by real staging failures this validation caught, both
> resolved and re-validated). Migration `014` applied and verified. Full
> results, live SQL evidence and both hotfix root causes:
> `docs/development/closures/phase-32a-slice5b1.md`.

- **Why this exists.** Slice 5A was staging-validated as a *foundation* with an
  explicit efficacy caveat: **0 successful native extractions across 7 issuers**,
  `extracted_documents` / `extracted_facts` both 0/0. Slice 5B.1 fixes the four
  root causes — no SEC filing-BODY path for US issuers, `<a href>`-only discovery
  against JS-rendered IR pages, failures persisting nothing at all, and the four
  PDF-inaccessibility modes collapsing into one opaque status. It also closes the
  two ADR-014 security residuals (DNS-rebinding TOCTOU, synchronous DNS).
- **Migration `014`** (`014_add_document_ingestion_attempts.py`, additive,
  reversible, backfill-free): new `document_ingestion_attempts` table.
  **Head `013` → `014`.** The table stays empty unless
  `PRIMARY_DOCUMENT_INGESTION_ENABLED` **and**
  `REPORT_CITATION_PERSISTENCE_ENABLED` are both on, so applying the migration is
  safe ahead of any flag change. Apply it with the runbook in *Running Migrations
  on Staging* (human-approved), and confirm with `alembic current`.
- **No new master flag.** Everything rides the existing
  `PRIMARY_DOCUMENT_INGESTION_ENABLED` (already ON in staging). With it **off**,
  every path is byte-identical to today.
- **New app settings (all safe non-secret defaults):**

  | Setting | Default | Purpose |
  |---|---|---|
  | `PRIMARY_DOCUMENT_PIN_DNS_ENABLED` | `true` | Resolve-then-connect IP pinning (closes the ADR-014 rebinding TOCTOU). Kill-switch only — turning it off reverts to the weaker Slice 5A check-then-connect behaviour. |
  | `PRIMARY_DOCUMENT_MAX_DISCOVERY_CANDIDATES` | `12` | Cap on document candidates kept from ONE issuer page across all strategies. |
  | `PRIMARY_DOCUMENT_DISCOVERY_STRATEGIES` | `anchors,json_ld,next_data,embedded_json,next_flight` | Ordered, bounded, non-browser strategies. No crawler, no headless browser. `next_flight` reads a Next.js **App Router** streaming payload (`self.__next_f.push`), the successor to `__NEXT_DATA__`. |
  | `PRIMARY_DOCUMENT_SEC_BODY_ENABLED` | `true` | Official SEC filing-body retrieval (10-K / 20-F / 10-Q / 6-K / 8-K). Inert unless the master flag is on. |
  | `PRIMARY_DOCUMENT_SEC_MAX_BODIES` | `2` | Cap on SEC filing bodies fetched per issuer per request. |
  | `SEC_REQUEST_MIN_INTERVAL_MS` | `120` | Client-side SEC throttle. More conservative than SEC's published ~10 req/s ceiling. |
  | `OUTBOUND_CONTACT` | `research@investingbuddy.example` | ADR-081: the contact every outbound User-Agent declares (SEC, GLEIF, Stooq, news, open-web fetcher). Must be a SERVICE mailbox; a consumer-mail or local-identity address is refused and the default sent instead. Placeholder until a monitored mailbox is chosen (open-web spec U8). |

  **Rollback:** set `PRIMARY_DOCUMENT_INGESTION_ENABLED=false` to return to the
  exact prior behaviour with no code change (the `014` table can remain — it stays
  empty). To roll back only the pinning change, set
  `PRIMARY_DOCUMENT_PIN_DNS_ENABLED=false`.
- **Security controls (see `docs/SECURITY.md`).** Still no new public endpoint and
  no user-supplied-URL surface. The connection is now pinned to the validated
  address with `Host` + `sni_hostname` preserved (TLS and certificate hostname
  verification unchanged); the transport **fails closed** on an unpinned host and
  every redirect hop is re-validated and re-pinned. `status` / `failure_code` are
  closed vocabularies, so raw provider text, secrets, signed query strings,
  document bodies and OCR text can never reach the DB or the admin UI; only the
  HTTP status *class* is stored. No password is ever guessed, derived,
  brute-forced or stripped — the only password supplied is the empty one.

### Staging validation checklist (run AFTER merge + deploy + migration `014`)

**All items below PASSED on 2026-08-05.** See the closure report for exact
report IDs, SQL evidence, and the two corrective-hotfix root causes.

- **A. Deploy identity.** API serves the merged commit SHA (3 stable polls); DB
  head advances `013` → `014`; `AUTH_TEST_MODE` absent; unauthenticated → 401.
- **B. Flag state.** `PRIMARY_DOCUMENT_INGESTION_ENABLED` unchanged (ON);
  `PRIMARY_DOCUMENT_OCR_ENABLED` still OFF; the 6 new knobs read their defaults;
  confirm only the intended keys changed.
- **C. OFF-state regression.** With `PRIMARY_DOCUMENT_INGESTION_ENABLED=false`, a
  fresh report is byte-compatible with the Slice 5A OFF baseline: no discovery, no
  SEC body fetch, and **zero rows** in `document_ingestion_attempts`.
- **D. AAPL — SEC filing body (the Slice 5A gap).** A fresh AAPL / US /
  `free_real` / LLM-enabled analysis discovers and fetches an official SEC filing
  body, extracts it natively, and persists an `extracted_documents` row with
  page/section provenance. **SEC/XBRL remains authoritative** — the document
  supplements it; the Slice-2 `financial_floor=3` is not weakened.
- **E. European issuer — discovery.** For at least one of CFR / BRBY / KER / MC /
  RMS, the non-browser strategies surface a real document candidate that the
  `<a href>`-only scan did not. Where a document is genuinely inaccessible
  (Richemont's encrypted PDFs), it is classified **`encrypted`** — not a generic
  failure — with no password bypass and no fabricated value.
- **F. Attempt visibility (the core fix).** `document_ingestion_attempts` contains
  a row for **every** attempt including failures, with an honest status and a
  sanitized failure code. Verify no raw exception text, no signed query string, no
  IP address and no exact HTTP status code appears in any column.
- **G. Idempotency.** Re-running the same analysis updates attempt rows in place
  for the same `(company_id, agent_run_id, url_hash)` rather than accumulating; a
  new run creates new rows; `extracted_documents` dedup by `content_hash` holds.
- **H. Security proof.** A private/reserved target is rejected; a redirect to a
  private IP is rejected and its body never fetched; response + log secret grep
  clean; logs carry counts / status only. **Prove pinning actually engaged:** the
  `document_ingestion_attempts.pinned` column must be `true` for successful
  fetches. Then toggle `PRIMARY_DOCUMENT_PIN_DNS_ENABLED` OFF and ON and confirm
  the fetch success rate is identical — pinning rewrites the socket target, and no
  test exercises real TLS/SNI against `sec.gov` or an issuer CDN.
- **H2. SEC access preconditions.** Confirm `company_identity.cik` is populated for
  AAPL — a NULL CIK makes the whole SEC body path a silent no-op. Confirm SEC
  returns 200 (not 403) for `research_user_agent()` (contact from `OUTBOUND_CONTACT`, ADR-081), and that its contact
  mailbox is real per SEC fair-access policy.
- **I. Timing.** Discovery + fetch + extraction durations recorded; total analysis
  stays well under the ~230s gateway (no 502/504); SEC throttle observed.

---

## Real Azure Document Intelligence OCR (Phase 32A Slice 5B.2)

> **✅ CLOSED + STAGING-VALIDATED as a FOUNDATION (2026-08-09) — WITH AN
> EXPLICIT EFFICACY CAVEAT on live OCR invocation.** Merge chain `768da0c`
> (PR #81) → `3187298` (PR #82, hotfix) → `6947bcf` (PR #83, docs-only Bicep
> module) → `007d398` (PR #84, GDWN.LSE registry entry), all squash-merged to
> `main`, all auto-deployed (`31316185172`/`31322831431`/`31323164278`/
> `31325314368`, all success). `PRIMARY_DOCUMENT_OCR_ENABLED` flipped
> absent→`true` on staging and **KEPT ON**; `AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT`
> / `_API_KEY` are set — the Azure Document Intelligence resource
> (`ib-stg-docintel`, F0/free, `westeurope`) is now provisioned. **A real,
> live Azure OCR call itself has not yet been observed on staging** — see item
> F below for the honest, structural reason. No migration (Alembic head stays
> `014`). Full results, live evidence, both bug root causes, and the
> security-incident record: `docs/development/closures/phase-32a-slice5b2.md`.

**Scope note — this was NOT a fully-dormant PR.** Unlike a change gated
entirely behind a still-OFF flag, this PR's `council.py::_primary_facts()`
fix runs on the ALREADY-ON `PRIMARY_DOCUMENT_INGESTION_ENABLED` path (kept ON
on staging since Slice 5A). The moment this merges and deploys, a SEC/XBRL
fact that previously matched only `"company_ir_financial_fact"` will start
populating `primary_facts` for any US issuer whose SEC-sourced fact is
`confidence="high"` — concretely, AAPL's already-live `cash_and_equivalents`
fact. This is a genuine, immediate behavior change on a live path and must be
explicitly re-proven post-deploy (item C below), not assumed byte-identical.

### Staging validation checklist results (2026-08-09)

**Items A, B, C, G, H, I PASSED.** Item D was superseded by the actual
human-approved decision to flip the flag on (rather than probe it staying
off) and its own live proof folded into the resource-provisioning step below.
**Item E was NOT exercised live** — recorded honestly, per its own
instructions, as unit-test-only coverage. **Item F did NOT reach a real OCR
call** — the honest efficacy caveat this closure carries; everything AROUND
the OCR call (gating, connectivity, budget, retry) is proven live instead. See
the closure report for exact evidence.

- **A. Deploy identity.** API serves the merged commit SHA (3 stable polls);
  DB head stays `014` (no migration in this slice); `AUTH_TEST_MODE` absent;
  unauthenticated → 401.
- **B. Flag state.** `PRIMARY_DOCUMENT_INGESTION_ENABLED` unchanged (ON).
  `PRIMARY_DOCUMENT_OCR_ENABLED` and `AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT`
  were confirmed unset/OFF at PR #81's own deploy (item C re-proof ran with
  OCR still off, as designed); both were flipped ON as a SEPARATE,
  later, explicitly human-approved app-setting change once the resource
  (below) existed — never bundled into a code deploy.
- **C. `_primary_facts()` fix — re-proof on the live path (the scope-note
  item, run even though OCR itself stays off). PASSED (round 1, AAPL).**
  Fresh AAPL analysis confirmed: (i) 3 SEC/XBRL facts
  (`cash_and_equivalents`, `total_equity`, `total_liabilities`) now appear in
  `source_summary_json.llm_council.primary_facts`, previously invisible to
  that list, with values matching byte-for-byte elsewhere in the same
  report; (ii) idempotent — a second run showed 0 new
  `extracted_documents`/`extracted_facts` (DB-verified
  `documents_reused=2 facts_deduped=3`); (iii) `schema_valid`/`safety_valid`/
  `human_review_required`/`publication_ready`/`data_provenance`/`is_mock` all
  correct both runs; (iv) no duplicate evidence appeared as a side effect.
- **D. OCR flag off / unconfigured — byte-identical regression. SUPERSEDED
  by the actual human decision to provision + enable, not re-run as a
  standalone probe this round.** Before the resource existed, the deployed
  default (`PRIMARY_DOCUMENT_OCR_ENABLED=false`, endpoint unset) behaved
  identically to Slice 5B.1 — no code change in PR #81 touches this path
  when unconfigured. Once the resource was provisioned and the flag flipped
  ON (see item F), the double-gate itself (flag AND endpoint) was exercised
  live as part of rounds 2–3 below, rather than as a separate OFF-state
  probe.
- **E. Balance-sheet identity check — live proof (does not require OCR).
  NOT EXERCISED LIVE this round**, recorded honestly per its own
  instructions: no currently-extracted document carries `total_assets` /
  `total_liabilities` / `total_equity` together in one table. Remains
  unit-test-only coverage (`test_phase32a_slice5b2_balance_sheet.py`), the
  same honest status as the original pre-merge record. Opportunistic
  follow-up, not blocking.
- **F. Real OCR proof — resource NOW provisioned; gating/connectivity/budget
  mechanics proven live; a real OCR call itself STILL NOT OBSERVED, for a
  documented structural reason — do NOT mark this PASSED.** A human (1)
  provisioned `ib-stg-docintel` (F0/free, `westeurope`) via a standalone
  scoped Bicep deploy; (2) set `AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT` +
  `AZURE_DOCUMENT_INTELLIGENCE_API_KEY` (API-key fallback, not managed
  identity — the deploying identity lacks `roleAssignments/write`) as
  staging app settings, connectivity-verified blind before flipping
  anything; (3) explicitly approved flipping
  `PRIMARY_DOCUMENT_OCR_ENABLED=true`, which was then KEPT ON. Three full
  validation rounds across 13 real registered issuers (12 plus Goodwin
  PLC/GDWN.LSE, added specifically for this proof) exercised the flag/
  endpoint gate, the cross-document `OcrBudget` cap, the aggregate-deadline
  clamp, and the bounded-retry loop against the real resource's real
  connectivity check — all live-proven. Two genuine corruption bugs were
  found and fixed live along the way (large-PDF truncation misclassifying
  ASML as scanned; the same truncation producing a false CFR "encrypted"
  classification — see the closure report for full before/after evidence).
  **What did NOT happen: a real Azure Document Intelligence API call being
  actually invoked and returning OCR output was not observed.** This is
  structural, not a defect — 8 of the 13 issuers have zero discoverable
  documents (pre-existing JS-gated IR pages); ASML and CFR turned out to be
  genuinely native-extractable once the two bugs were fixed (an honest
  negative result); Goodwin PLC's genuinely-scanned document is correctly
  discovered but ranks too low among candidates to reach without widening
  `primary_document_max_docs_per_issuer` / the ingestion budget far enough
  to risk the shared ~230s Azure gateway ceiling — deliberately not
  attempted. Follow-up (non-blocking, Slice-5B.3-or-later): a more targeted
  registry URL/date-aware document selection, or an async ingestion path
  decoupled from the synchronous report-generation request. This is a known,
  intentional limitation (mirrors ADR-014's own deferral for the OCR seam
  itself) — record it as "not yet executable this round," not as a
  passed/failed check. The human provisioning step described above DID
  happen this round, and the bounded live discovery it enabled ran across
  all 13 registered issuers (not just the original 11) — the remaining gap
  is the structural per-request budget/ranking constraint on reaching
  Goodwin PLC's genuinely-scanned document, not an infra or credential
  blocker. See the closure report's "Exact remaining scope" for the two
  concrete non-blocking follow-ups that could reach a real OCR call
  (targeted registry URL/date-aware selection, or an async ingestion path
  decoupled from the synchronous report-generation request).
- **G. Cross-company isolation. PASSED.** AAPL / ASML / CFR / GDWN run across
  the three validation rounds; zero shared `content_hash` / citations
  crossed between any pair — confirmed live, same check pattern as Slice
  5B.1's proof.
- **H. Security proof. PASSED, WITH ONE DISCLOSED-AND-CONTAINED INCIDENT.**
  Fresh log/response secret grep clean of secrets, the Azure endpoint, and
  any credential across all three rounds; `azure` logger correctly capped at
  WARNING; unauthenticated → 401 held throughout; no `AUTH_TEST_MODE`; no new
  public route. **Incident:** a validation subagent's own diagnostic tool
  output briefly contained the real `AZURE_DOCUMENT_INTELLIGENCE_API_KEY`
  value once (never in application logs, never in a persisted staging
  artifact); disclosed immediately, contained same session (`key2`
  regenerated → app switched → `key1` invalidated, API restarted,
  connectivity reverified), zero further occurrence across the remaining two
  rounds. See `docs/SECURITY.md` and the closure report for the full record.
- **I. Idempotency. PASSED (native path).** Re-running the same AAPL analysis
  created 0 new `extracted_documents`/`extracted_facts` rows
  (`documents_reused=2 facts_deduped=3`, stable `content_hash`); the reuse
  lookup short-circuited re-fetch/re-extract exactly as in Slice 5B.1. OCR
  path idempotency was not separately exercised since no OCR call occurred
  live (see item F).
- **J. Timing.** No 502/504 across any of the three validation rounds; the
  budget/deadline-clamp mechanics (item F) were exercised live and held.

---

## LLM Council Reliability — Bounded Retry + Deterministic Chair Fallback (Phase 32A Slice 4)

> **PR open — pre-staging.** Not yet merged / deployed / staging-validated. Do
> **not** treat this section as a closed/validated deployment record until the
> merge SHA + deployed SHA + staging validation result are on file. The master
> flag ships **default-OFF** and will be **flipped ON on staging for validation**
> (human-approved `az` change) as a later step. Branch
> `phase-32a-slice4-council-reliability` (`5bbaaf4`).

- **No DB migration** (DB head stays `012`); **no new host, no new endpoint, no
  new secret.** No auth / publishing / SSRF change. Reliability affects council
  EXECUTION only: `publication_ready` stays `false`, `human_review_required`
  stays `true`, and failed agents still create no citations. With the master flag
  **off**, the council path is byte-for-byte identical to today (one attempt per
  agent, no retry, no fallback, null `committee_label` on chair failure).
- **New app settings (all safe non-secret defaults; master gate OFF):**

  | Setting | Default | Purpose |
  |---|---|---|
  | `LLM_COUNCIL_RETRY_ENABLED` | `false` | Master gate for the whole reliability bundle (transient-error retries + reserved critical budget + deterministic chair fallback). `false` → dark / byte-identical. |
  | `LLM_COUNCIL_MAX_RETRIES` | `2` | Extra attempts (beyond the first) for an OPTIONAL agent that failed transiently. |
  | `LLM_COUNCIL_CRITICAL_MAX_RETRIES` | `3` | Extra attempts for a CRITICAL agent (`financial_analyst`, `source_quality_critic`, `red_team`, `committee_chair`; + `valuation_guard` when the pack carries financial evidence). |
  | `LLM_COUNCIL_RETRY_BASE_BACKOFF_SECONDS` | `1.0` | Exponential-backoff base: `base * 2**(attempt-1)`, plus jitter in `[0, base)`. |
  | `LLM_COUNCIL_RETRY_MAX_BACKOFF_SECONDS` | `20.0` | Hard ceiling on a single computed backoff wait. |
  | `LLM_COUNCIL_RETRY_MAX_RETRY_AFTER_SECONDS` | `30.0` | Hard ceiling on an honored provider `retry-after`, so a hostile / large header can never blow the wall-time budget. |
  | `LLM_COUNCIL_TOTAL_BUDGET_SECONDS` | `150.0` | HARD total council wall-time cap — must stay well under the ~230s Azure gateway timeout because the single-company council runs INLINE in the request. |
  | `LLM_COUNCIL_CRITICAL_RESERVE_SECONDS` | `45.0` | Wall-time reserved out of the total budget for the two RESERVED agents (`red_team` + `committee_chair`) so earlier agents can't starve them. |

  These are **tuning knobs, not secrets** — no real secret value is ever printed.
  Leave `LLM_COUNCIL_RETRY_ENABLED=false` on staging until Slice 4 is validated.
  **Rollback:** set `LLM_COUNCIL_RETRY_ENABLED=false` to return to the exact prior
  behaviour with no code change.
- **Safe logging.** Retry events (`llm_agent_retry` / `llm_agent_retry_skipped` /
  `llm_committee_chair_fallback`) carry only ids / agent_name / attempt /
  error_type / duration_ms / backoff_ms / capped retry_after / counts — never
  prompts, completions, evidence, or credentials. The Phase 27.1D "Verify NO
  secrets are logged" grep applies unchanged.
- **Deliberately deferred (see `docs/DECISIONS.md` ADR-013):** concurrent council
  execution (would worsen Azure TPM 429s on the inline path) and per-agent
  evidence projection / prompt trimming (would risk evidence loss / reopen Slice
  2). Sequential execution + bounded retry + reserved budget is the Slice-4 lever.

### Staging validation checklist (run AFTER merge + deploy; flag flipped ON under the human gate)

Do not mark Slice 4 ✅ until these pass. `LLM_COUNCIL_RETRY_ENABLED` ships `false`;
flip it to `true` on staging only after merge/deploy approval, then:

- **A. Deploy identity.** API + Web serve the merged commit SHA (stable polls); DB head
  stays `012` (no migration); `AUTH_TEST_MODE` absent.
- **B. Flag state.** Confirm `LLM_COUNCIL_RETRY_ENABLED=true` is the only Slice-4 change;
  the 7 tuning knobs read their safe defaults (or intended staging overrides).
- **C. AAPL / US / free_real / LLM-enabled fresh run.** Evidence pack stays financially
  complete (Slice 2 unchanged); completed agents retained; transiently-failed agents
  retried; successful agents not re-run; council completion improves over the historical
  4/8 baseline **where provider capacity allows** (provider exhaustion is not a failure
  if D–F hold).
- **D. Committee Chair.** Either the LLM chair completes, **or** the deterministic fallback
  appears (`chair_fallback_used=true`, `committee_label="insufficient_data"`, no
  recommendation/valuation/price language, no citations).
- **E. Red Team.** Completes, or its absence is explicit in counts + warnings.
- **F. Report integrity.** `schema_valid=true`, `safety_valid=true`,
  `human_review_required=true`, `publication_ready=false`; report remains useful and
  visibly partial under partial failure; **no duplicate Source/Citation rows**; failed-agent
  placeholders create no citations.
- **G. CFR (metadata-only).** 8/8 path still functional where capacity permits;
  metadata-only references stay honest; no fabricated financial facts.
- **H. Logs.** Secret grep over the run's structured logs is clean (no prompts /
  completions / evidence / credentials / app-setting values); retry events carry only the
  safe scalar fields.
- **I. Idempotency.** Re-generating the final report yields stable counts and no duplicated
  agent outputs, Sources, or Citations.

## Internal Research Memo Builder (Phase 31 — FINAL phase)

> **Merged + deployed + staging-validated (`b89d5c5`, PR #69).** Full-stack deploy
> (API + Web both at `b89d5c5`, 3 stable polls each); DB head `011`; staging
> validation on file — see `docs/development/closures/phase-31.md`.

- **No DB migration** (DB head stays `011`); **no new host, no new endpoint, no
  new secret.** One new app setting `SOURCE_RESEARCH_MEMO_ENABLED` (default
  `false`; **kept ON on staging after validation**). When **off**, the final
  report is byte-identical to the prior behaviour; when **on**, the final report
  includes an internal `research_memo` section derived deterministically from data
  the system already holds (no new fetch/compute), internal-admin-only,
  `human_review_required=true` / `publication_ready=false`, no
  recommendation/valuation, no publish route. **Rollback:** set
  `SOURCE_RESEARCH_MEMO_ENABLED=false`.
- **Hotfix (`8cc21a6`, PR #70 — merged + deployed + staging-validated
  2026-07-30):** surfaces verified metadata-only primary-source references in the
  report/memo when no document text/facts are extracted. Full-stack deploy (Deploy
  API run `30521771452` + Deploy Web run `30521771446`, both success at
  `8cc21a6`); API `/health` + Web `/api/version` `commit_sha=8cc21a6` (3/3 stable).
  **No new app setting, no new host/endpoint/secret, no DB migration** (head stays
  `011`). Still no OCR / extraction added. See
  `docs/development/closures/phase-31-hotfix.md`.

## Language Detection + Machine-Translation Foundation (Phase 30A)

> **PR open — pre-staging.** Not yet merged / deployed / staging-validated. Do
> **not** treat this section as a closed/validated deployment record until the
> merge SHA + deployed SHA + staging validation result are on file.

- **No DB migration** (DB head stays `011`); **no new allowlisted host, no new
  endpoint, no new secret.** When `TRANSLATION_PROVIDER=llm`, translation reuses
  the **existing Azure OpenAI client** (the same one the LLM council already
  uses) — **no new model deployment, host, or secret** is introduced; logging is
  **text-free** (only counts + language codes, never the prompt / original /
  translated text).
- **New app settings (all OFF / conservative by default):**

  | Setting | Default | Meaning |
  |---|---|---|
  | `SOURCE_TRANSLATION_ENABLED` | `false` | Master gate for the language-detection + machine-translation foundation. `false` → completely dark (`translated_excerpts` empty `[]`, no `translated_evidence` report block); council pack + report body byte-identical. `true` → per non-English evidence excerpt, ONE bounded machine-assisted translation surfaced as `source_summary_json.llm_council.translated_excerpts` metadata + an optional `report_content["translated_evidence"]` block. **Bounded per-excerpt (never whole-document); original text + source URL preserved; machine-assisted, NOT an official translation; human review required.** |
  | `SOURCE_TRANSLATION_MAX_CHARS` | `400` | Hard char cap per translated excerpt (bounds both input and output). |
  | `SOURCE_TRANSLATION_MAX_EXCERPTS` | `3` | Max excerpts translated per company / source. |
  | `TRANSLATION_PROVIDER` | `fake` | Backend: `fake` (deterministic honest placeholder — the default, never fabricates fluent English) or `llm` (composes the existing Azure OpenAI client — no new host/secret; text-free logging). `llm` is only ever resolved when this is `llm` AND `SOURCE_TRANSLATION_ENABLED=true` AND an LLM client is available. |

  All four flag KEYS are already added to `.env.example` with default values —
  never a real secret. Leave `SOURCE_TRANSLATION_ENABLED=false` on staging until
  Phase 30A is validated. **Rollback:** set `SOURCE_TRANSLATION_ENABLED=false`
  (or `TRANSLATION_PROVIDER=fake`) to return to the exact prior behaviour with no
  code change.
- **Foundation only:** LLM-backed translation is OFF by default; Phase 30B
  (local-language evidence sources) will consume this layer. No auth change, no
  public publishing, no recommendation / valuation output, no publish route.

## Macro Reference Evidence Layer (Phase 29C.1)

> **PR open — pre-staging.** Not yet merged / deployed / staging-validated. Do
> **not** treat this section as a closed/validated deployment record until the
> merge SHA + deployed SHA + staging validation result are on file.

- **No DB migration** (DB head stays `011`); **no new allowlisted host, no new
  endpoint, no new secret** (the macro connectors are network-free and use **no
  API key** — FRED-style keys are deliberately not introduced).
- **New app settings (both OFF/conservative by default):**

  | Setting | Default | Meaning |
  |---|---|---|
  | `SOURCE_MACRO_ENABLED` | `false` | Master gate for the reference-only macro evidence layer. `false` → completely dark (no macro evidence, no macro gaps); discovery pack + report body byte-identical to Phase 29B. `true` → bounded T2 `macro_report` SOURCE REFERENCES + honest `data_not_sourced` gaps threaded into the discovery council (as `R#` run facts) and the optional company-report `industry_macro_context` block. **Reference-only — no live figures fetched.** |
  | `SOURCE_MACRO_MAX_ITEMS` | `3` | Hard cap on macro source references collected per theme/region. |

  Both flag KEYS are already added to `.env.example` with default values — never a
  real secret. Leave `SOURCE_MACRO_ENABLED=false` on staging until 29C.1 is
  validated. **Rollback:** set `SOURCE_MACRO_ENABLED=false` to return to exact
  Phase 29B behaviour with no code change.
- No auth change, no public publishing, no recommendation/valuation output, no
  publish route.

## Procurement / Tender Event-Trigger Reference Layer (Phase 29D.1)

> **PR open — pre-staging.** Not yet merged / deployed / staging-validated. Do
> **not** treat this section as a closed/validated deployment record until the
> merge SHA + deployed SHA + staging validation result are on file.

- **No DB migration** (DB head stays `011`); **no new allowlisted host, no new
  endpoint, no new secret** (the EU TED / USAspending event connectors are
  network-free and use **no API key**).
- **New app settings (both OFF/conservative by default), INDEPENDENT of the
  Phase 29C `SOURCE_MACRO_ENABLED` flag:**

  | Setting | Default | Meaning |
  |---|---|---|
  | `SOURCE_EVENT_ENABLED` | `false` | Master gate for the reference-only procurement/tender event-trigger layer. `false` → completely dark (no event evidence, no event gaps). `true` → per relevant theme, ONE bounded T2 procurement/tender SOURCE REFERENCE + an honest "live tenders/awards not fetched at report time" gap threaded into the discovery council (as `R#` run facts) and the optional company-report `industry_event_context` block. **Reference-only — no specific award/tender/contractor/amount/date fetched; WEAK signal, needs human review.** |
  | `SOURCE_EVENT_MAX_ITEMS` | `3` | Hard cap on event-trigger source references collected per theme/region. |

  Both flag KEYS are already added to `.env.example` with default values — never a
  real secret. Leave `SOURCE_EVENT_ENABLED=false` on staging until 29D.1 is
  validated. **Rollback:** set `SOURCE_EVENT_ENABLED=false` to return to the exact
  macro-only-layer behaviour with no code change.
- **Deliberate deferral:** live EU TED / USAspending tender/award FETCH is a Phase
  29D follow-up (reference-only this subphase). No auth change, no public
  publishing, no recommendation/valuation output, no publish route.

## Annual-Report Document Extraction + Primary-Fact Parsing (Phase 29B.2)

> **PR open — pre-staging.** Not yet merged / deployed / staging-validated. Do
> **not** treat this section as a closed/validated deployment record until the
> merge SHA + deployed SHA + staging validation result are on file.

- **No DB migration** — everything is code-defined; the DB head stays at `011`.
- **New dependency:** `pypdf>=4.0,<6` (pure-Python PDF text extraction, **no
  OCR**) — added to `pyproject.toml` + `requirements.txt`. Confirm it is present
  in the deployed image before enabling document extraction.
- **What changed:** with `SOURCE_DOCUMENT_EXTRACTION_ENABLED=true` **and**
  `SOURCE_CONNECTOR_ENABLED=true`, the `company_ir` connector fetches ONE
  discovered annual-report link, extracts bounded excerpts, and parses
  high-confidence primary facts into tiered `T1_primary_filing` evidence — so
  non-US councils reason from real primary text instead of metadata-only items. A
  deterministic **evidence budgeter** bounds the council pack to keep larger
  primary-source packs under the Azure OpenAI TPM ceiling. With the flag **OFF**
  (default) behaviour is **exactly Phase 29B.1** (metadata evidence + honest gaps,
  no document fetch).
- **New settings (all optional, default OFF / conservative):**

  | Setting | Default | Meaning |
  |---|---|---|
  | `SOURCE_DOCUMENT_EXTRACTION_ENABLED` | `false` | Master gate for fetching + extracting an issuer annual-report document (report-time + `evidence-preview`). `false` → exact Phase 29B.1 behaviour. |
  | `SOURCE_DOCUMENT_EXTRACTION_MAX_BYTES` | `5000000` | Hard byte ceiling for a fetched document. |
  | `SOURCE_DOCUMENT_EXTRACTION_TIMEOUT_SECONDS` | `15` | Per-document fetch timeout. |
  | `SOURCE_DOCUMENT_EXTRACTION_MAX_PAGES` | `20` | Max PDF pages read (no OCR). |
  | `SOURCE_DOCUMENT_EXTRACTION_MAX_EXCERPTS` | `8` | Max bounded excerpts kept. |
  | `SOURCE_DOCUMENT_EXTRACTION_MAX_CHARS_PER_EXCERPT` | `1200` | Per-excerpt char cap. |
  | `SOURCE_DOCUMENT_EXTRACTION_ALLOWED_CONTENT_TYPES` | `application/pdf,text/html,text/plain` | Content-types the fetcher accepts. |
  | `LLM_COUNCIL_EVIDENCE_MAX_ITEMS` | `20` | Deterministic evidence-budget item cap (keeps larger packs under Azure OpenAI TPM quota). |
  | `LLM_COUNCIL_EVIDENCE_MAX_CHARS` | `24000` | Evidence-budget total-char cap. |
  | `LLM_COUNCIL_EVIDENCE_MAX_CHARS_PER_ITEM` | `1200` | Evidence-budget per-item char cap. |

  All of these **flag KEYS are already added to `.env.example`** with empty /
  placeholder values — never a real secret.
- **Planned staging validation (run BEFORE marking closed):** with
  `SOURCE_CONNECTOR_ENABLED=true` + `SOURCE_DOCUMENT_EXTRACTION_ENABLED=true`,
  (A) `POST /evidence-preview`
  `{ticker:"CFR",exchange:"SW",include_document_text:true}` →
  `document_extraction_performed:true`, `company_ir_annual_report_excerpt` +
  `company_ir_financial_fact` (`T1_primary_filing`, `needs_human_review:true`)
  items **or an honest gap**, secret-free; (B) a scanned/encrypted PDF → **no
  excerpts + honest `document_not_extractable` gap** (no OCR); (C) a French URD →
  items flagged `requires_translation` (no fabricated translation); (D) a non-US
  `from-company` final report with the council on →
  `source_summary_json.llm_council.primary_documents` carries a **text-free**
  summary, `safety_valid=true`, `human_review_required=true`,
  `publication_ready=false`; (E) grep the container log — **zero**
  `api_token`/secret occurrences and **no raw document text**; (F) confirm larger
  packs trip the TPM quota less often (evidence budgeter active) — any remaining
  gpt-4.1-mini TPM agent failures are an environmental limit, **not** a 29B.2
  defect.
- **Rollback:** set `SOURCE_DOCUMENT_EXTRACTION_ENABLED=false` (or
  `SOURCE_CONNECTOR_ENABLED=false`) to return to exact Phase 29B.1 behaviour with
  no code change.
- No auth change, no public publishing, no recommendation output, no publish route.

## Non-US Company IR Evidence (Phase 29B.1)

- **No DB migration** — everything is code-defined; the DB head stays at `011`.
- **What changed:** for a **verified issuer** (code-defined `verified_issuer_sources`
  allowlist — Richemont/Swatch/LVMH/Hermès/Kering/Burberry/Pandora/Moncler +
  BAE/ASML/SAP/Nestlé), the `company_ir` connector now emits bounded
  **metadata-only** T1 company-source evidence (IR profile / annual-reports index
  / press index) at report time **with no network call**, so non-US full-analysis
  packs carry citeable company evidence beyond price/model (T5/T6). With
  `SOURCE_CONNECTOR_ENABLED=true`, `evidence-preview` additionally does a
  **bounded, SSRF-safe** live fetch of the issuer's own annual-reports / newsroom
  pages (HTTPS + allowlisted domains only) to extract real annual-report / press
  links.
- **New settings (all optional, conservative defaults):**

  | Setting | Default | Meaning |
  |---|---|---|
  | `SOURCE_CONNECTOR_MAX_BYTES` | `1000000` | Hard byte ceiling per fetched page (live preview path only). |
  | `SOURCE_CONNECTOR_ALLOWLIST_ONLY` | `true` | Fetch only allowlisted issuer domains (guard against config drift). |
  | `SOURCE_CONNECTOR_MAX_LINKS_PER_PAGE` | `25` | Hard cap on links extracted per fetched page. |

- **Staging validation plan (29B.1):** with `SOURCE_CONNECTOR_ENABLED=true`,
  (A) `POST /evidence-preview` `{ticker:"KER",exchange:"PA"}` → company-IR
  metadata items (`content_source_tier:T1_primary_company_source`,
  `data_quality:metadata_only`) + `source_not_eligible` (SEC) + scaffold +
  `translation_required` gaps, secret-free; (B) `{ticker:"BA",exchange:"LSE"}` →
  BAE Systems company-IR evidence, **no Boeing**, SEC not eligible; (C) a
  `from-company` non-US final report with the council on → pack `known_gaps`
  carry the company-IR + scaffold gaps, `safety_valid=true`,
  `human_review_required=true`, `publication_ready=false`; (D) grep the container
  log — **zero** `api_token`/secret occurrences; (E) the report readable view
  shows unavailable sections without `[object Object]` and the T1/T2 checklist
  item stays unchecked on T5/T6-only reports.
- No auth change, no public publishing, no recommendation output, no publish route.

## Filing & Regulator Connectors — Batch 1 (Phase 29B)

- **No DB migration** — everything is code-defined; the DB head stays at `011`.
- **New settings (all optional, conservative defaults):**

  | Setting | Default | Meaning |
  |---|---|---|
  | `SOURCE_CONNECTOR_ENABLED` | `false` | Gate for feeding connector evidence into the evidence pack + council, and for live fetch in `evidence-preview`. `false` → exact Phase 29A behaviour (gaps recorded, no connector evidence, **no report-time network calls**). |
  | `SOURCE_CONNECTOR_MAX_ITEMS_PER_SOURCE` | `5` | Hard per-connector evidence cap. |
  | `SOURCE_CONNECTOR_TIMEOUT_SECONDS` | `10` | Per-connector live-fetch timeout (preview path only). |

- **Connector statuses now include `scaffolded`** — SEDAR+, ASX, UK FCA NSM,
  Euronext, Deutsche Börse, Nordic have real connector classes that return honest
  gaps but perform **no live fetch** (never a fabricated filing). `sec_edgar` and
  `company_ir` are the live-evidence connectors this phase.
- **New endpoint** `POST /api/v1/sources/evidence-preview` — read-only,
  admin/internal, behind the same staging Basic Auth + admin proxy as every other
  `/api/v1/sources/*` route. The request is **identity-only (no URL field)**; the
  live path (flag on) reaches **fixed known hosts only** (SEC EDGAR + curated
  verified-issuer feeds) — there is no open proxy / SSRF surface. Unknown
  `source_id`s → `400`.
- **Staging validation plan:** with `SOURCE_CONNECTOR_ENABLED=true` (LLM councils
  already enabled on staging for demo), (A) `POST /evidence-preview` for a US
  issuer (`AAPL`) → `live_fetch_performed:true`, SEC `T2`/`T1` items +
  company-IR `T1_primary_company_source` items, secret-free; (B) a non-US issuer
  (`UHR.SW`, `BA.LSE`) → zero evidence + `source_not_eligible` + scaffold gaps,
  **no Boeing confusion** for `BA.LSE`; (C) a from-company `AAPL` final report with
  the council on → evidence pack `known_gaps` carry connector + scaffold gaps,
  `safety_valid=true`, `human_review_required=true`, `publication_ready=false`;
  (D) grep the container log — **zero** `api_token`/secret occurrences.
- No auth change, no public publishing, no recommendation output, no publish route.

## Source Registry + Connector Framework (Phase 29A)

- **No DB migration** — the source registry (`app/services/sources/`) is
  code-defined and in-memory; the DB head stays at `011`.
- **No new environment variables and no new secrets are required.** Connector
  health is derived from *existing* settings without exposing any value — e.g.
  the `eodhd` connector reports `configured` / `not_configured` from
  `EODHD_API_KEY`; it never returns the key.
- Two new **read-only, secret-free** endpoints are added to the existing sources
  router: `GET /api/v1/sources/registry` and `GET /api/v1/sources/health`. Both
  are behind the same staging Basic Auth + admin proxy as every other
  `/api/v1/*` route (already allowlisted under the `/api/v1/sources` prefix).
- **Deploy smoke check:** after deploy, `GET /api/v1/sources/registry` should
  return `summary.enabled >= 6` and `summary.planned >= 20`, and neither
  endpoint's body should contain `api_token`, `bearer`, `authorization`, or a
  connection string (a backend test — `test_registry_endpoint_returns_sources_and_no_secrets`
  — enforces this, and `assert_registry_safe()` is a runtime backstop).
- No auth change, no public publishing, no recommendation output. `/admin/sources`
  is a read-only admin page (no settings editing in 29A).

## LLM Analysis Council (Phase 28A)

The single-company LLM council is **OFF by default** and **fully deterministic**
without it — a plain deploy needs no LLM credentials and every report honestly
reports `llm_used: false`.

### Feature flag + provider settings (app settings)

| Setting | Default | Meaning |
|---|---|---|
| `LLM_COUNCIL_ENABLED` | `false` | Master switch. `false` → deterministic path only |
| `LLM_PROVIDER_COUNCIL` | `fake` | `fake` (offline, tests only) \| `azure_openai` \| `openai` |
| `LLM_MODEL` | *(empty)* | Model id (OpenAI) / informational (Azure) |
| `LLM_TEMPERATURE` | `0.1` | Low → stable council output |
| `LLM_MAX_OUTPUT_TOKENS` | `1200` | Per-agent output cap |
| `LLM_REQUEST_TIMEOUT_SECONDS` | `40` | Per-agent hard timeout |
| `LLM_COUNCIL_MAX_EVIDENCE_ITEMS` | `40` | Bounds evidence-pack size + cost |
| `LLM_COUNCIL_VERSION` | `v1` | Council contract version |
| `OPENAI_API_KEY` | *(empty)* | Only for `LLM_PROVIDER_COUNCIL=openai` |

The `azure_openai` council **reuses** the existing `AZURE_OPENAI_ENDPOINT` /
`AZURE_OPENAI_API_KEY` / `AZURE_OPENAI_API_VERSION` /
`AZURE_OPENAI_DEPLOYMENT_NAME` settings (Phase 7). No separate council
credentials. **Never** print, echo, or commit these values; store them in Key
Vault (`ib-stg-kv`). They are never exposed on `/health`.

### Enabling on staging (only with a securely-provided provider)

```bash
source ~/.venvs/azure-cli/bin/activate   # this Mac: ~/.venvs/azure-cli/bin/az

# Requires explicit approval — alters running config. Azure OpenAI creds must
# already exist in Key Vault / app settings (do NOT paste secrets on the CLI).
az webapp config appsettings set --resource-group ib-stg-rg --name ib-stg-api \
  --settings LLM_COUNCIL_ENABLED=true LLM_PROVIDER_COUNCIL=azure_openai
az webapp restart --resource-group ib-stg-rg --name ib-stg-api
```

### Validation from logs (safe events)

```bash
az webapp log tail --resource-group ib-stg-rg --name ib-stg-api
# Expect, for one final-report generation with the council enabled:
#   evidence_pack_built … evidence_item_count=<n>
#   llm_council_started provider=<p> model=<m> …
#   llm_agent_completed agent_name=<a> status=completed …   (x8, or agent_failed)
#   llm_council_completed agents_completed=<c> agents_failed=<f> …
```

Council events carry ids/provider/model/status/counts/duration **only** — never
prompts, completions, evidence excerpts, or credentials. The Phase 27.1D
"Verify NO secrets are logged" grep applies unchanged.

### Report expectations (enabled)

A generated final report should report `llm_used: true`, show provider/model
(no secrets) and the council sections, and keep `schema_valid=true`,
`safety_valid=true`, `human_review_required=true`, `publication_ready=false`.
Any forbidden rating/valuation language is quarantined by the council and, as a
backstop, would flip `safety_valid=false` without ever publishing.

---

## LLM Discovery Council (Phase 28B; async in Phase 28B.2)

The **run-level** discovery council reviews a whole discovery run's candidate set
and decides internal research **priority**. It is **OFF by default**, **manual
admin-triggered only** (never automatic), and needs **no DB migration** — the
review is stored under the run's existing `config_json` JSONB. A plain deploy is
unchanged.

**Phase 28B.2 — async execution.** The council now runs **asynchronously** (the
run-level analog of the Phase 25.1 async discovery-run pattern), so a large
candidate set under a low Azure OpenAI quota no longer rate-limits agents or
approaches the gateway timeout. `POST .../council-review` starts a background job
and returns immediately (`status=pending`); the agents run **sequentially** in a
FastAPI `BackgroundTask` on a **fresh DB session** with per-agent failure
isolation. Clients **poll** `GET .../council-review` until a terminal status
(`completed` / `completed_with_warnings` / `failed`); `/admin/discovery` polls
every 3 s and shows in-progress → completed. The value under
`config_json["discovery_council"]` is a **status envelope** wrapping the review;
a completed review stays readable after the flags are turned off. `BackgroundTasks`
are **process-local, not a durable queue** — an app restart mid-job surfaces as
stale/failed on the next poll (future work: Azure Queue / Celery / a durable
worker).

### Feature flag + settings (app settings)

| Setting | Default | Meaning |
|---|---|---|
| `LLM_DISCOVERY_COUNCIL_ENABLED` | `false` | Discovery-council switch. Requires `LLM_COUNCIL_ENABLED=true` as well |
| `LLM_DISCOVERY_COUNCIL_MAX_CANDIDATES` | `25` | Bounds candidates in the evidence pack (cost) |
| `LLM_DISCOVERY_COUNCIL_VERSION` | `v1` | Discovery-council contract version |
| `LLM_DISCOVERY_MAX_OUTPUT_TOKENS_BASE` | `1200` | Fixed part of the per-agent output budget |
| `LLM_DISCOVERY_MAX_OUTPUT_TOKENS_PER_CANDIDATE` | `200` | Extra output tokens per candidate in the pack |
| `LLM_DISCOVERY_MAX_OUTPUT_TOKENS_CAP` | `5000` | Hard ceiling on one agent's output budget |
| `LLM_DISCOVERY_COUNCIL_INITIAL_PASS_DELAY_SECONDS` | `1.5` | Pacing between initial-pass agents (rate-limit mitigation; `0.0` = off) |

Gated by **both** `LLM_COUNCIL_ENABLED` (the shared 28A client gate) **and**
`LLM_DISCOVERY_COUNCIL_ENABLED`. It **reuses** the Phase 28A provider settings
(`LLM_PROVIDER_COUNCIL` / `LLM_MODEL` / `LLM_TEMPERATURE` /
`LLM_REQUEST_TIMEOUT_SECONDS`) and the same provider credentials (Azure OpenAI
settings / `OPENAI_API_KEY`). No separate credentials.

It does **not** use `LLM_MAX_OUTPUT_TOKENS` (that flat value stays the single-
company council's). The discovery council's JSON contract carries one
`candidate_notes` entry **per candidate**, so its reply grows with the candidate
count; the per-agent output budget is therefore SCALED and computed once per run:

```
min(CAP, BASE + PER_CANDIDATE * candidate_count)
```

Sharing the flat 1200-token value truncated the reply mid-object on realistic
multi-candidate runs, which surfaced as a **permanent** `LLMJsonError` (malformed
JSON is never retried, and the one-shot repair reuses the same budget). The
prompt contract additionally caps each `rationale` at `<=150` chars, which lowers
the worst-case per-candidate cost. Both are cost/reliability controls only: they
never change what the council may output.

### Enabling on staging (only with a securely-provided provider)

```bash
source ~/.venvs/azure-cli/bin/activate   # this Mac: ~/.venvs/azure-cli/bin/az

# Requires explicit approval — alters running config. Enable BOTH flags; the
# provider creds must already exist in Key Vault / app settings.
az webapp config appsettings set --resource-group ib-stg-rg --name ib-stg-api \
  --settings LLM_COUNCIL_ENABLED=true LLM_DISCOVERY_COUNCIL_ENABLED=true \
             LLM_PROVIDER_COUNCIL=azure_openai
az webapp restart --resource-group ib-stg-rg --name ib-stg-api
```

### Triggering + validation

The council is **not** run automatically. Trigger it per run:

```bash
# Phase 28B.2 (async): POST STARTS a background job and returns immediately with
# status=pending. Poll GET for the result — it does NOT block until the agents
# finish.
#   POST /api/v1/market-discovery/runs/{run_id}/council-review   → 200 {status:"pending"}
#         (?force=true re-runs a completed review; a running job returns its status)
#   GET  /api/v1/market-discovery/runs/{run_id}/council-review   → poll until terminal
# When DISABLED and no prior review: POST returns 409 ("Discovery council is
# disabled.") with NO LLM call, and GET returns {status:"disabled"}. A completed
# review stays readable via GET even after the flags are turned off.
az webapp log tail --resource-group ib-stg-rg --name ib-stg-api
# Expect, for one enabled async council-review job:
#   discovery_council_job_queued status=pending run_id=<id>
#   discovery_council_job_started status=running run_id=<id>
#   discovery_council_evidence_built … evidence_item_count=<n> candidate_count=<c>
#   discovery_council_started provider=<p> model=<m> …
#   discovery_council_agent_completed agent_name=<a> status=completed …  (x8, or agent_failed)
#   discovery_council_completed run_quality=<q> agents_completed=<c> safety_valid=true
#   discovery_council_job_completed status=completed agents_completed=<c> duration_ms=<d>
# (A second POST while running logs discovery_council_job_duplicate and starts no job.)
```

Council + job events carry ids/status/provider/model/counts/duration **only** — never
prompts, completions, evidence excerpts, or credentials (the Phase 27.1D "Verify
NO secrets are logged" grep applies unchanged). A stored review keeps
`safety_valid=true`, `human_review_required=true`, `publication_ready=false`, and
only ever uses the internal actions `research_next` / `monitor_for_evidence` /
`insufficient_data` / `reject_for_now` — never a recommendation, price target,
fair value, or upside/downside. No public publish route is added.

---

## OIDC Setup (future — blocked on Entra permissions)

Once the Entra ID Application Developer role is granted, replace publish profiles with OIDC:

```bash
source ~/.venvs/azure-cli/bin/activate

# 1. Create App Registration
az ad app create --display-name "ib-github-actions-stg"

# 2. Note the App ID (clientId) and Object ID from output
APP_ID=$(az ad app list --display-name "ib-github-actions-stg" --query "[0].appId" -o tsv)
OBJECT_ID=$(az ad app list --display-name "ib-github-actions-stg" --query "[0].id" -o tsv)

# 3. Create a service principal for the app
az ad sp create --id $APP_ID

# 4. Get the service principal object ID (different from App Registration object ID)
SP_OBJECT_ID=$(az ad sp show --id $APP_ID --query "id" -o tsv)

# 5. Assign Contributor role on ib-stg-rg
SUBSCRIPTION_ID=$(az account show --query id -o tsv)
az role assignment create \
  --role "Contributor" \
  --assignee-object-id $SP_OBJECT_ID \
  --assignee-principal-type ServicePrincipal \
  --scope /subscriptions/$SUBSCRIPTION_ID/resourceGroups/ib-stg-rg

# 6. Add federated credential for main branch
az ad app federated-credential create \
  --id $OBJECT_ID \
  --parameters '{
    "name": "github-actions-main",
    "issuer": "https://token.actions.githubusercontent.com",
    "subject": "repo:IvanAnikin/InvestingBuddy:ref:refs/heads/main",
    "audiences": ["api://AzureADTokenExchange"]
  }'

echo "CLIENT_ID=$APP_ID"
echo "TENANT_ID=$(az account show --query tenantId -o tsv)"
echo "SUBSCRIPTION_ID=$SUBSCRIPTION_ID"
# Store these three values as GitHub repository secrets (Settings → Secrets → Actions)
# Never commit them to the repository.
```

Then re-run Bicep with `githubActionsPrincipalId=$SP_OBJECT_ID` to grant KV Secrets Officer role.

---

## Open-web extraction pool (open-web W3) — memory sizing on B1

Web HTML/PDF extraction runs in a spawned worker process (one per API or worker process
that ingests web documents, `V3_WEB_EXTRACTION_WORKERS=1`). Each worker is capped by
`RLIMIT_AS` = `V3_WEB_EXTRACTION_MEMORY_MB` (default 768 MB, enforced on Linux), a
per-task `RLIMIT_CPU`, and is retired after 25 tasks; its environment is scrubbed and it
runs in an empty temporary directory. On B1 (1.75 GB) keep one worker per process and
budget up to 768 MB per ingesting process while a document is parsed. Dark unless
`V3_WEB_CORPUS_INGEST_ENABLED=true`. The pool recycles its executor itself every 25 runs
and warms the replacement before the next document's timeout starts.

**Before enabling on App Service (Linux): run a smoke test.** `RLIMIT_AS` is enforced only
on Linux, and the development machines (macOS) never exercise it. With the flag still off,
call the extraction pool once from the deployed container with a normal HTML page and a
normal PDF and confirm they extract: an `RLIMIT_AS` too tight for lxml / pdfplumber /
trafilatura imports shows up as `extraction_crashed` on every document (warm-up fails),
which is the signal to raise `V3_WEB_EXTRACTION_MEMORY_MB`.

**Known residuals (hidden-text detection).** Only simple `.class` / `#id` selectors in
`<style>` blocks are resolved; compound or descendant selectors, `color:white` with no
stated background, and text hidden by an off-page transform are NOT removed from the
extracted text (they still raise the injection-taint score when they carry instruction
phrases). Pool workers inherit the parent's initial environment block at the OS level
(it remains readable through `/proc/self/environ`); the pool scrubs `os.environ`, it is
not a sandbox.

## Environment Variables

Copy `.env.example` to `.env`. The defaults work for local Docker development.

### Backend (`apps/api`)

| Variable | Required | Phase | Notes |
|---|---|---|---|
| `DATABASE_URL` | Yes | 1+ | PostgreSQL async connection string |
| `APP_ENV` | No | 1+ | `development` / `staging` / `production` |
| `SECRET_KEY` | Yes (prod) | 1+ | Random secret — never hardcode |
| `STAGING_BASIC_AUTH` | No | 12+ | Staging access control: `user:pass`. Key Vault ref in staging. |
| `AZURE_OPENAI_ENDPOINT` | No | 7+ | `https://ib-stg-openai-d52d2.openai.azure.com/` (local `.env` only) |
| `AZURE_OPENAI_API_KEY` | No | 7+ | Local `.env` only; Key Vault reference in staging/prod |
| `AZURE_OPENAI_API_VERSION` | No | 7+ | `2025-01-01-preview` (required for gpt-4.1-mini) |
| `AZURE_OPENAI_DEPLOYMENT_NAME` | No | 7+ | `gpt-4.1-mini` |
| `LLM_PROVIDER` | No | 7+ | `mock` (CI default); `azure_openai` (local real-LLM testing) |
| `AZURE_STORAGE_CONNECTION_STRING` | No | 3+ | Use Managed Identity in staging |
| `AZURE_STORAGE_CONTAINER_NAME` | No | 3+ | `investingbuddy-documents` |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | No | 12+ | Injected via App Service config |
| `LOG_LEVEL` | No | 27.1D | Root log level for the stdout handler (default `INFO` surfaces structured telemetry; `WARNING` reduces verbosity). See "Staging Logging & Telemetry". |
| `REQUEST_LOGGING_ENABLED` | No | 27.1D | Emit one `http_request` line per request (default `true`). Never logs headers/bodies/query strings/secrets. |
| `NEWS_PROVIDER_NAME` | No | 24.1 | Catalyst news provider selector: unset/`none` → offline `NullNewsProvider` (default, safe); `gdelt` → no-key GDELT adapter; any other name → env-key `ConfigurableWebNewsProvider` (needs the two below) |
| `NEWS_API_KEY` | No | 24.1 | Secret for env-key news providers — **never commit**; Key Vault reference in staging |
| `NEWS_API_BASE_URL` | No | 24.1 | Search endpoint for `ConfigurableWebNewsProvider` (also `NEWS_SEARCH_ENDPOINT`) |
| `NEWS_MAX_RESULTS` | No | 24.1 | Result cap per query (default 10) |
| `NEWS_LOOKBACK_DAYS` | No | 24.1 | Default news lookback window (default 90) |
| `NEWS_TIMEOUT_SECONDS` | No | 24.1 | Per-request timeout (default 8) |

> **Phase 24.1 news provider is optional and non-blocking.** With none of the `NEWS_*` vars set, catalyst discovery still runs (SEC filings + curated/discovered company press-release feeds) and the report shows an explicit "news provider not configured" warning — the deploy still passes and coverage may stay `limited`. No paid provider is required; no secret is committed.

> **Phase 24.1.1 — no-key news activation (recommended).** To add generic news/industry context on staging without any secret, set only `NEWS_PROVIDER_NAME=gdelt` (plus optional `NEWS_MAX_RESULTS`/`NEWS_LOOKBACK_DAYS`/`NEWS_TIMEOUT_SECONDS`) and restart the API. GDELT needs **no `NEWS_API_KEY`**. `NEWS_LOOKBACK_DAYS` scopes the news/press-release lookback (SEC filings stay at 90 days). Company-owned press-release feeds (Apple/Amazon curated URLs corrected in 24.1.1) contribute T1 events even with no news provider configured.

### Frontend (`apps/web`)

| Variable | Required | Phase | Notes |
|---|---|---|---|
| `NEXT_PUBLIC_API_BASE_URL` | No | 1+ | Defaults to `http://localhost:8000` |
| `BACKEND_API_BASE_URL` | Yes (staging) | 17+ | Server-only URL of the FastAPI backend the proxy calls |
| `BACKEND_BASIC_AUTH` | Yes (staging) | 17+ | `user:pass` matching `STAGING_BASIC_AUTH`; server-only, never `NEXT_PUBLIC_` |
| `AUTH_SECRET` | **Yes** | 23+ | Random string signing the admin session cookie. `openssl rand -base64 32`. Key Vault ref in staging. Never commit. |
| `AUTH_TRUST_HOST` | Yes (staging) | 23+ | `true` behind the App Service reverse proxy so OAuth redirect URIs resolve to the public host |
| `AUTH_URL` | No | 23+ | Optional explicit external origin, e.g. `https://ib-stg-web.azurewebsites.net` |
| `ADMIN_ALLOWED_EMAILS` | **Yes** | 23+ | Comma-separated allowlist of admin emails. Empty = nobody authorized. |
| `AUTH_GITHUB_ID` | Yes (staging) | 23+ | GitHub OAuth App client ID |
| `AUTH_GITHUB_SECRET` | Yes (staging) | 23+ | GitHub OAuth App client secret — Key Vault ref; never commit |
| `AUTH_TEST_MODE` | No | 23+ | `true` enables deterministic `/api/auth/dev-login` for **local/CI only** — MUST stay unset in staging/prod |

> **Phase 23 — Admin authentication.** `/admin/*` and `/api/admin/proxy/*` are
> protected by an authenticated, allowlisted admin session (httpOnly
> HMAC-signed cookie). `BACKEND_BASIC_AUTH` is now server-to-server defense only
> — the browser authenticates against the admin session before the proxy ever
> attaches it. Configure a GitHub OAuth App with callback
> `<AUTH_URL>/api/auth/callback/github`. Store `AUTH_SECRET` and
> `AUTH_GITHUB_SECRET` in Key Vault; never set `AUTH_TEST_MODE` in staging/prod.

**Staging web env checklist (Azure App Service `ib-stg-web` → Configuration):**
`AUTH_SECRET`, `AUTH_TRUST_HOST=true`, `AUTH_URL=https://ib-stg-web.azurewebsites.net`,
`ADMIN_ALLOWED_EMAILS=<comma-separated>`, `AUTH_GITHUB_ID`, `AUTH_GITHUB_SECRET`,
`BACKEND_API_BASE_URL`, `BACKEND_BASIC_AUTH`. Then **restart** `ib-stg-web`.
Verify: logged-out `/admin` → `/login`; logged-out `GET /api/admin/proxy/health`
→ 401; `/` and `/api/version` stay public.

### Sign-in flow tracing (stale / replayed OAuth callback)

**Resolved 2026-09-02** — kept because the trace is how the next sign-in
anomaly gets decided, and because the resolution is only legible against it.

Staging sign-in intermittently dead-ended on `/login?error=code_already_used`
(GitHub's `bad_verification_code`) after the app had been idle. The
instrumentation below captured the failure end to end. One authorization code
arrived three times:

```text
11:45:07  callback_received  flow=08d7fe3a  state_ok=true   had_session=false   ua=Chrome/151
11:45:07  token_exchange     ok=true                                            ← code spent, successfully
11:45:08  signed_in          allowed=true                                       ← 3xx + Set-Cookie session
                                                                                       + Set-Cookie state="" (clear)
11:45:10  callback_received  flow=none      state_ok=false  had_session=false   ua=Chrome/146   ← a different client
11:46:06  callback_received  flow=08d7fe3a  state_ok=true   had_session=false   ua=Chrome/151
11:46:07  token_exchange     ok=false  error=bad_verification_code
11:46:07  flow_failed        reason=code_already_used
```

The last arrival is the proof. Fifty-nine seconds after a **successful**
sign-in, the same browser returned still holding the `ib_oauth_state` cookie
that success had cleared (`state_ok=true`, same `flow`) and still without the
session cookie it had set (`had_session=false`). Both `Set-Cookie` headers ride
the *same* response, so neither taking effect means the browser discarded that
response wholesale rather than committing it — the navigation was cancelled
client-side, with Chrome's "Dangerous site" interstitial on screen. The server
had done everything right; the user was left signed out holding a URL whose
one-time code was already spent, and the retry re-exchanged it.

Note what the trace ruled *out*: `uptime_s` was 3244–3369 throughout, so the
container was warm and the `alwaysOn=false` cold start (34–167s, still true of
`ib-stg-web`) played no part in this incident. `purpose=-` on every line rules
out a browser prefetch. The 11:45:10 arrival came from a **different**
user-agent with no cookies at all — some client fetched the live callback URL
2.3s after the browser did; it failed the state check and got nothing, which is
what fail-closed state validation is for.

The fix (`src/lib/auth/oauth-transactions.ts`) never retries a spent code.
Exactly one request owns each code; a later arrival is answered from the
recorded outcome, and is answered *with a session* only when it presents the
matching state cookie — the proof of ownership the discarded-response browser
still has and an unrelated fetcher never does.

`src/lib/auth/log.ts` emits one `key=value` line per step so the next occurrence
is decidable rather than inferred. Pull the logs and read the trace:

```bash
az webapp log download -g ib-stg-rg -n ib-stg-web --log-file weblogs.zip
unzip -o -q weblogs.zip -d weblogs
# NOTE: no "^" anchor — App Service prefixes every line with an ISO timestamp,
# which you want to keep anyway (it orders the two arrivals of a replayed code).
grep -h "\[auth\]" weblogs/LogFiles/*_default_docker.log
```

A real trace from `ib-stg-web` looks like this:

```text
2026-09-01T19:30:36.63Z [auth] flow_start flow=9d1bac28 dest=/research/discover had_session=false proto=https arr=9eaf86f9-… purpose=- uptime_s=149 ua=curl/8.7.1
2026-09-01T19:30:36.98Z [auth] callback_received flow=none code_fp=dc0c6d6873e1 state_ok=false had_session=false flow_age_s=- dest=/ proto=https arr=4bc2b4f9-… purpose=- uptime_s=149 ua=curl/8.7.1
2026-09-01T19:30:36.98Z [auth] flow_failed reason=state_mismatch flow=none code_fp=dc0c6d6873e1 …
```

| Field | Reads as |
|---|---|
| `flow` | Correlates `flow_start` with its `callback_received`. |
| `code_fp` | Truncated SHA-256 of the authorization code. **Two `callback_received` lines with the same `code_fp` prove one code was submitted twice**; different values mean two separate flows. |
| `state_ok` | Whether the CSRF state matched. `false` ⇒ the state cookie expired (>10 min). |
| `had_session` | Whether a valid session cookie was already present — tells you if an earlier attempt had already succeeded. |
| `flow_age_s` | Seconds between clicking sign-in and the callback arriving. A large value means the user sat on a hung page or an interstitial. |
| `uptime_s` | Seconds since the Node process started. A low value ⇒ a cold container served the request. |
| `purpose` | `Sec-Purpose`/`Purpose` header — non-`-` means a browser **prefetched** rather than navigated, i.e. a phantom duplicate request. |
| `proto` | `x-forwarded-proto`. `http` would mean the request arrived over plaintext. |
| `ua` / `arr` | User agent (identifies scanners/prefetchers) and Azure's request correlation id. |

| `outcome` (on `signed_in`) | `fresh` = first exchange. `replayed` = answered from the transaction registry without touching GitHub. `session_already_present` = a spent code arrived alongside a session that had landed. |

Diagnosis from one trace:

- Two `callback_received` with the **same `code_fp`** → replay. Compare `purpose`
  (prefetch), `ua` (scanner), and `uptime_s` (cold start) to attribute it.
- `signed_in outcome=replayed` → the recovery path did its job; the user was
  signed in without the code being presented to GitHub twice.
- A repeat arrival whose `ua` differs from the `flow_start` line is a third
  party that picked the URL up, not the user. It must show `state_ok=false`.
- One `callback_received`, `state_ok=true`, code already spent, and no
  registry entry → the code was consumed by a request this process never saw
  (a restart, or a second instance). Expect a clean `oauth_callback_expired`.
- `had_session=true` on a failing arrival → an earlier attempt **did** succeed;
  the user is redirected on to their destination rather than shown an error.

**Secret discipline:** the authorization code, OAuth access token, client secret,
session token and user email are never written. The code appears only as
`code_fp`, which is not reversible. (Note: `next dev` locally prints full request
URLs including `?code=`; the production `standalone` server does not log
requests at all.)

---

## GitHub Actions Secrets Required

### Phase 12 (active — publish profile auth)

| Secret | Purpose | How to Get |
|---|---|---|
| `AZURE_WEBAPP_PUBLISH_PROFILE_API` | Kudu deploy credentials for `ib-stg-api` | Azure Portal → `ib-stg-api` → "Get publish profile" |
| `AZURE_WEBAPP_PUBLISH_PROFILE_WEB` | Kudu deploy credentials for `ib-stg-web` | Azure Portal → `ib-stg-web` → "Get publish profile" |

### Phase A — future OIDC (blocked on Entra permissions)

| Secret | Purpose | How to Get |
|---|---|---|
| `AZURE_CLIENT_ID` | OIDC App Registration client ID | See OIDC Setup above |
| `AZURE_TENANT_ID` | Azure AD tenant ID | `az account show --query tenantId -o tsv` |
| `AZURE_SUBSCRIPTION_ID` | Target subscription | `az account show --query id -o tsv` |
| `AZURE_STAGING_DB_PASSWORD` | DB admin password (provisioning Bicep only) | `openssl rand -hex 16` |

### Phase 4+ (when OpenAI/Search via CI — currently Key Vault managed)

| Secret | Purpose |
|---|---|
| (none currently) | Secrets are Key Vault refs in App Service config |

---

## Secrets Strategy

| Where | What |
|---|---|
| `.env` (local, gitignored) | Local development credentials |
| `.env.example` (committed) | Variable names with empty/example values |
| GitHub Actions Secrets | OIDC credentials + `AZURE_STAGING_DB_PASSWORD` (provisioning only) |
| Azure Key Vault (`ib-stg-kv`) | `database-url`, `secret-key`, `openai-api-key`, `staging-basic-auth` |
| App Service Configuration | Non-secret values direct; secrets as `@Microsoft.KeyVault()` references |

**Never commit:** `.env`, API keys, Azure credentials, database passwords, subscription IDs.

**Prefer managed identity** over connection-string secrets for all Azure service-to-service access.

---

## Staging Smoke Tests

After provisioning and running migrations, verify:

```bash
BASE=https://ib-stg-api.azurewebsites.net

# 1. API health
curl -u admin:<password> $BASE/health

# 2. Swagger docs reachable
curl -u admin:<password> -o /dev/null -w "%{http_code}" $BASE/api/docs

# 3. Create a test company
curl -u admin:<password> -X POST $BASE/api/v1/companies \
  -H "Content-Type: application/json" \
  -d '{"ticker":"TEST","exchange":"OSE","name":"Smoke Test AS"}'

# 4. Trigger analysis with mock provider (no Azure OpenAI needed)
curl -u admin:<password> -X POST $BASE/api/v1/workflows/company-analysis/run \
  -H "Content-Type: application/json" \
  -d '{"ticker":"TEST","exchange":"OSE","provider_name":"mock","use_llm":false}'

# 5. List reports
curl -u admin:<password> $BASE/api/v1/reports

# 6. Check frontend
curl -o /dev/null -w "%{http_code}" https://ib-stg-web.azurewebsites.net
curl -o /dev/null -w "%{http_code}" https://ib-stg-web.azurewebsites.net/admin

# 7. Verify the deployed web build (Phase 22.3.1) — commit_sha should match the
#    latest deployed GitHub SHA on main; build identifiers only, no secrets.
curl -s https://ib-stg-web.azurewebsites.net/api/version
```

### Phase 25 — Market Candidate Discovery smoke (internal only)

```bash
BASE=https://ib-stg-api.azurewebsites.net

# 1. Start a bounded discovery run (curated seed, free_real). Keep it small.
curl -u admin:<password> -X POST $BASE/api/v1/market-discovery/runs \
  -H "Content-Type: application/json" \
  -d '{"provider_name":"free_real","universe_source":"manual_tickers","tickers":["AAPL","MSFT","NVDA"],"lookback_days":90}'
# → returns run id + status (completed / completed_with_warnings) + counts

# 2. List runs and inspect the candidate queue
curl -u admin:<password> $BASE/api/v1/market-discovery/runs
curl -u admin:<password> "$BASE/api/v1/market-discovery/runs/<run_id>/candidates?sort=candidate_score"

# 3. Candidate detail + promote to full analysis
curl -u admin:<password> $BASE/api/v1/market-discovery/candidates/<candidate_id>
curl -u admin:<password> -X POST $BASE/api/v1/market-discovery/candidates/<candidate_id>/run-analysis
# → links analysis_report_id; open /admin/reports/<id> to verify validation metadata

# 4. Oversized universe must be rejected (422) — never an uncontrolled scan
curl -u admin:<password> -o /dev/null -w "%{http_code}" -X POST $BASE/api/v1/market-discovery/runs \
  -H "Content-Type: application/json" \
  -d '{"universe_source":"manual_tickers","tickers":["A","B","C","D","E","F","G","H","I","J","K","L","M","N","O","P"]}'
```

Browser smoke: open `https://ib-stg-web.azurewebsites.net/admin/discovery`, run a
curated-seed scan (5–7 tickers), confirm ranked candidates, no BUY/SELL/HOLD/WATCH
or price-target/fair-value text, every candidate human-review-required, and that
"Run Full Analysis" opens a report under `/admin/reports/<id>`.

---

## V3.18 — settings and the migration it needs

| Setting | Default | What it does |
|---|---|---|
| `V3_COMMODITY_SOURCES_ENABLED` | `false` | Registers `get_industry_series`: IMF monthly prices via FRED (T2) and USGS Mineral Commodity Summaries (T3), fetched on a miss into the macro store. Free public sources, fixed hosts, HTTPS only. |
| `V3_RESEARCH_MODE_DEFAULT` | `standard` | Depth when a job names none. A job may ask for `quick`, `standard` or `deep` (`research_mode` on `POST /company-research/jobs`). |
| `V3_RUN_MAX_WEB_SEARCHES` | `0` (mode preset) | Operator cap on paid searches per run; narrows every mode. |

**Migration 041 must be applied before V3.18 research runs.** Until it is, the pipeline
skips V3 with `error="schema_not_ready"` and names the missing columns; the V2 report is
untouched. Check from outside:
`GET /api/v1/company-research/schema-readiness` → `{"ready": true}`. Apply per the
Option 1 (App Service SSH) recipe in the migration section above
(`source antenv/bin/activate && python -m alembic upgrade head`).

## Open-web W1 — web search settings and migration 042

All dark by default. Nothing calls a search provider unless **both** the flag is on and a
provider is selected; `tavily` additionally needs a key (decision U1).

| Setting | Default | What it does |
|---|---|---|
| `V3_WEB_SEARCH_ENABLED` | `false` | Master switch for any web search call (`services/web_research/search.py`). Off → state `web_search_disabled`, no rows, no socket. |
| `V3_WEB_SEARCH_PROVIDER` | `none` | `none` / `fake` (only when `APP_ENV` is `development` or `test`; elsewhere `fake_not_allowed_in_env`) / `tavily`. Anything else — including `deepseek` — is reported unavailable (`unknown_provider`), never mapped to another vendor. |
| `V3_WEB_SEARCH_MAX_QUERIES_PER_DAY` | `300` | Platform cap on search calls per UTC day, counted from `web_search_queries.network_call_count` (failed calls count). `0` means none, not unbounded. |
| `TAVILY_API_KEY` | *(empty)* | **Credential.** Key Vault reference; never commit, never log. Empty with `provider=tavily` → `web_search_unavailable` (`no_key`), zero network calls. |
| `TAVILY_BASE_URL` | `https://api.tavily.com` | The adapter refuses any other host (`host_not_allowed`). |
| `V3_PRICE_VENDOR_RATES` | *(existing)* | Add `"tavily": {"usd_per_credit": <USD>}` together with the key. Without it Tavily credits are unpriced and run cost is **unknown** (never zero), which engages escalation's unknown-cost block. A Tavily call that returned no credit figure (no `usage`, unparseable 2xx, timeout) also makes the cost unknown; the flat `V3_PRICE_PER_THOUSAND_WEB_SEARCHES` is never used for Tavily. |

**Migration 042 must be applied before `V3_WEB_SEARCH_ENABLED=true`** (decision U9). With the
flag off the W1 code never touches the new tables; the admin audit endpoint
`GET /api/v1/admin/web-research/jobs/{id}` answers 503 naming 042 until it is applied. Apply
with the SSH runbook above (`source antenv/bin/activate && python -m alembic upgrade head`).

Live smoke (after U1 only; spends real credits):
`WEB_RESEARCH_LIVE=1 TAVILY_API_KEY=... python scripts/web-search-live-smoke.py [--persist]`.

## Open-web W2 — the open-web fetch policy

| Setting | Default | What it does |
|---|---|---|
| `V3_WEB_FETCH_ENABLED` | `false` | Master switch for fetching **non-allowlisted** hosts (`services/web_research/fetch.py`, its only consumer). Off → refusal `web_fetch_disabled`: no DNS, no socket, no `web_fetch_attempts` row. Allowlisted connector fetches are unaffected either way. |

Turning it on needs decision **U2** and migration **042** applied first. It does **not**
require touching `SOURCE_CONNECTOR_ALLOWLIST_ONLY` (leave it `true`): the open-web policy
replaces the allowlist for its own fetches only. New dependency: `charset-normalizer`
(already transitive; now pinned in `requirements.txt`). Rollback: set the flag to `false`.

## Open-web W7 — bounded follow-up research loop

`V3_WEB_FOLLOWUP_ENABLED` (default `false`; consumer: the Director loop wiring in
`services/pipeline/v3_pipeline.py` -> `services/web_research/followup.WebFollowup`). No migration.
Needs `V3_COMPANY_WEB_RESEARCH_ENABLED`, `V3_WEB_SEARCH_ENABLED` (+ provider) and
`V3_WEB_FETCH_ENABLED`; without them nothing is built. Cost: each web round is at most 6 searches /
12 fetches / 3 PDFs; STANDARD allows 2 web rounds plus one challenge wave of 3 searches. The follow-up
does not draw on the Investigator's `max_web_searches` counter (the W5 stage already plans it in full),
but a run-level ceiling (stage profile + follow-up allowance, read from the job's search/fetch rows)
bounds the total, `V3_RUN_MAX_WEB_SEARCHES` caps the SUM of stage and follow-up when set, and the daily
cap applies. A web round is clamped to the Director's remaining wall time. QUICK (one Director round) runs no web round.
Rollback: set the flag to `false` (the Director, loop and Red Team input are then byte-identical).

## Open-web W5 — company research uses live web search

`V3_COMPANY_WEB_RESEARCH_ENABLED` (default `false`; consumers: `services/web_research/stage.py`
and the external-tool registration). No migration. To switch it on, in this order:
`V3_WEB_SEARCH_ENABLED`, `V3_WEB_SEARCH_PROVIDER=tavily` + `TAVILY_API_KEY`,
`V3_WEB_FETCH_ENABLED`, `V3_CORPUS_ENABLED` + `V3_WEB_CORPUS_INGEST_ENABLED`, and
`V3_PRICE_VENDOR_RATES` with `"tavily": {"usd_per_credit": …}`; then the company flag.

**Two behaviour changes to know before deploying (decision U12).**

1. **`V3_DEEPSEEK_SEARCH_ENABLED` no longer registers `search_web`.** The Investigator's
   `search_web` queries the configured search provider and returns candidate URLs only.
   `fetch_public_source` (verify a named URL against a claim; needs no provider) stays
   registered under the legacy flag, so an environment that has it on loses only the
   DeepSeek-"search" rung. Discovery's DeepSeek recall paths are unchanged and stay labelled
   `model_recall`. With no search provider selected, a question that needs `search_web` is
   unassignable at plan time and the run says so.
2. **Per-mode web-search ceilings rise 4/12/30 → 6/16/36 (MAX 60) — only for a run that has
   the company web stage on.** With the flag off the budget recorded on the ledger run is the
   old one. `V3_RUN_MAX_WEB_SEARCHES` still narrows every mode.

**Cost and cap notes.** Searches are bounded per run by the mode profile
(`web_research.budget.PROFILES`: queries, fetches, PDFs, bytes, per-domain, wall time) and per
UTC day by `V3_WEB_SEARCH_MAX_QUERIES_PER_DAY` (failed calls count, cache serves do not). The
Investigator's `search_web` shares the mode ceiling: what the stage spent (network calls) is
subtracted. The platform's own fetcher is recorded (`url_fetch_calls`, `bytes_downloaded`) but
is not a priced vendor unit: with a price book configured the run cost stays known unless a
Tavily call returned no credit figure (then it is unknown, never zero).

**Runtime.** The stage runs inside the durable job between the official-source steps and
indexing, sequentially, and can hold the run's database transaction for up to the profile's
wall time (2 / 6 / 12 / 20 minutes) of network I/O; a worker lease/heartbeat is separate. Its
search provenance commits in its own short transaction on PostgreSQL (and falls back to the
run's transaction if that fails), so paid calls are recorded even if the stage later fails.
A failure is `web_stage_failed` and never fails the job. Rule G1 private tokens are not
populated for public company research and must be wired before personalised (V2) use.

## Security Limitations

### Current state (Phase 12)

- HTTP Basic Auth middleware is active when `STAGING_BASIC_AUTH` is set in Key Vault.
- This is a minimal control — not production-grade authentication.
- Staging URLs are internal-only. Do not share publicly.

### Planned (Phase 12+)

- [ ] Entra External ID (MSAL) authentication for admin users
- [ ] IP restriction on App Service access control settings
- [ ] Clerk JWT authentication on API routes (`/api/v1/admin/*`)
- [ ] Network isolation (VNet integration) for DB and Storage

**Until Entra auth is added:** Do not share staging URLs outside the development team.
**Staging is not public-safe.** Internal admin use only.

---

## Estimated Monthly Cost (Staging)

### Current estimate (Phase A, Option B — shared B1 plan)

| Resource | SKU | Est. USD/month |
|---|---|---|
| Shared App Service Plan (API + Web) | B1 | ~$14 |
| PostgreSQL Flexible | Standard_B1ms | ~$17 |
| Storage Account | LRS, minimal use | ~$1 |
| Key Vault | Standard | ~$1 |
| App Insights + Log Analytics | Pay-per-use | ~$5 |
| Azure OpenAI | S0, 10K TPM (already provisioned) | ~$5 (minimal use) |
| **Total (Phase A, shared B1)** | | **~$43/month** |

### Previous estimate (before cost optimisation)

| Resource | SKU | Est. USD/month |
|---|---|---|
| API App Service Plan | B2 (separate) | ~$60 |
| Web App Service Plan | B1 (separate) | ~$14 |
| Other resources | (same) | ~$29 |
| **Total** | | **~$103/month** |

**Saving: ~$60/month** by sharing one B1 plan instead of maintaining a B2 + B1.

### Why B1 is sufficient for early staging

Early staging is low-traffic — typically one to three internal users running manual tests.
A B1 plan (1 vCore, 1.75 GB RAM) runs both the FastAPI backend and Next.js frontend
comfortably at this scale. The API uses gunicorn with 2 workers (configurable via
`appCommandLine`); the frontend serves pre-built static pages from `.next/`.

### Scale-up path

When staging traffic grows or load testing is needed:

1. **B1 → B2 (same plan, more resources):** Edit `sku.name = 'B2'` in
   `infra/azure/modules/appservice.bicep` and redeploy Bicep. ~$60/month total.
2. **Split plans (API B2 + Web B1):** Revert to two separate plan resources if the
   API needs dedicated resources. ~$74/month total.
3. **P1v3 (premium, auto-scale):** For production-level load. ~$130+/month.

Azure AI Search (Phase 4) will add $50–250/month depending on token volume.

### Cleanup (stop billing)

```bash
source ~/.venvs/azure-cli/bin/activate

# Stop App Services to save compute costs (keeps resources, pauses compute billing)
# Note: the App Service Plan itself continues to bill even when apps are stopped.
# To stop plan billing, delete or scale to Free tier.
az webapp stop --resource-group ib-stg-rg --name ib-stg-api
az webapp stop --resource-group ib-stg-rg --name ib-stg-web

# Or delete all Phase A resources (keep ib-stg-openai which is Phase 7)
# WARNING: This deletes the database. Back up first.
# az group delete --name ib-stg-rg --yes --no-wait
```

---

## Azure CLI Local Setup

The Azure CLI is installed in a dedicated Python venv at `~/.venvs/azure-cli`.
Do **not** use Homebrew. Do **not** use the project's `apps/api/.venv`.

**Before every Azure task**, activate first:

```bash
source ~/.venvs/azure-cli/bin/activate
az version
az account show
```

Full setup details: [`infra/azure/README.md`](../infra/azure/README.md)

---

## Branch and Deployment Strategy

```
feature/*   → PR → CI (lint + test + build) → merge to main
main        → CI → deployment to the single private-use production environment
              (deploy-api-staging + deploy-web-staging — workflow names are
               historical, like the resource names)
```

There is no `release/*` production track: there is only one environment. Adding
one would require standing up a second environment first, which is a deliberate
infrastructure decision.

Never commit directly to `main` once deployment is active.

---

## Provisioning Status

### Phase 7 (complete)
- [x] `~/.venvs/azure-cli` venv created
- [x] `az login` completed and correct subscription confirmed
- [x] `ib-stg-rg` resource group created in `westeurope`
- [x] `ib-stg-openai` Azure OpenAI resource created (S0, `westeurope`)
- [x] `gpt-4.1-mini` v2025-04-14 deployment created (GlobalStandard, 10K TPM)
- [x] Local `.env` populated with endpoint, key, version, deployment name
- [x] 8/8 real Azure OpenAI integration tests pass

### Phase A — Core Staging (Bicep written; run checklist before `az deployment group create`)
- [x] `infra/azure/main.bicep` complete — calls all 5 modules
- [x] `infra/azure/modules/monitoring.bicep` — Log Analytics + App Insights
- [x] `infra/azure/modules/keyvault.bicep` — Key Vault Standard
- [x] `infra/azure/modules/storage.bicep` — StorageV2 LRS + container
- [x] `infra/azure/modules/postgres.bicep` — PostgreSQL 16 Flexible Server
- [x] `infra/azure/modules/appservice.bicep` — API B2 + Web B1
- [x] `deploy-api-staging.yml` — active (uncommented, health check included)
- [x] `deploy-web-staging.yml` — active (uncommented, smoke check included)
- [ ] App Registration `ib-github-actions-stg` created with federated credential
- [ ] GitHub Secrets set: `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`
- [ ] `az deployment group create` executed against `ib-stg-rg`
- [ ] Key Vault secrets populated (`database-url`, `secret-key`, `openai-api-key`, `staging-basic-auth`)
- [ ] `alembic upgrade head` run on staging DB
- [ ] Staging smoke tests pass

## V3.22 settings (ADR-124)

| Setting | App | Default | Meaning |
|---|---|---|---|
| `MEMBER_ALLOWED_EMAILS` | web | empty | Comma-separated verified GitHub primary e-mails with the member role. An address also in `ADMIN_ALLOWED_EMAILS` is an admin. Read on each request: removal takes effect at once (after the app restarts with the new setting). |
| `V3_SIMULATED_PORTFOLIO_ENABLED` | api | `true` | `/api/v1/me/simulated` and the simulate buttons |
| `V3_SIMULATED_PRICE_REFRESH_ENABLED` | api | `true` | Daily price refresh for open simulated trades (needs the durable worker and periodic tasks) |
| `V3_COMPETITOR_SET_ENABLED` | api | `false` | V3.23 (ADR-133): competitors from the 10-K "Competition" passage in the investor brief block |
| `V3_COMPETITOR_RECALL_ENABLED` | api | `false` | V3.23: model-recalled competitors, kept only when listed with the SEC under the subject's SIC group |
| `V3_RELATIVE_VALUATION_ENABLED` | api | `false` | V3.23: the relative-valuation table (TTM multiples from SEC + latest close). Set `MASSIVE_API_KEY` first: EODHD's free plan is about 20 calls a day |
| `V3_BRIEF_NARRATIVE_ENABLED` | api | `false` | V3.23: the five checked paragraphs of the investor brief |
| `V3_RELATIVE_VALUATION_PEER_PRICE_DAILY_CALLS` | api | `60` | V3.23: fresh peer-close reads per UTC day |
| `V3_SIMULATED_PRICE_DAILY_CALLS` | api | `12` | Its provider calls a day |
| `V3_SIMULATED_QUOTE_DAILY_CALLS` | api | `20` | Provider calls a day caused by users (15 per person), per process |

EODHD's free plan allows 20 calls a day and one year of history, shared with reports and
discovery; raise both caps on a paid plan. Migrations 065 and 066 run at container start.
