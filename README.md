# SmartVault AI

CIS3100 â€” Containerization Technologies and Application Development, Temple University, Fall 2026
Author: Eric Bernard Hudson | Instructor: Justin Y. Shi | Deadline: December 15, 2026

SmartVault AI is a containerized multimodal asset management service. It accepts authenticated media uploads, processes them asynchronously, stores structured AI metadata and vector embeddings, and supports semantic and image similarity search. SmartVault Business extends the media pipeline with receipt extraction, expense reporting and CSV export.

- Repository: https://github.com/codefor4fun888/smart-asset-platform
- Live application: https://app-processor-50427711247.us-central1.run.app
- Verified application baseline: `ad92c921de87ec3d85fd42d2da73f1bd2c98d718` (`v1.1.0-business-verified`). Subsequent documentation-only commits may have different hashes.
- Verification date: December 15, 2026. See [PROJECT_STATUS.md](PROJECT_STATUS.md) for evidence and limitations.

## Reviewer access

1. Open the live URL in a browser. If Google prompts for an account, select the authorized Temple account. The instructor's `shi@temple.edu` identity has been granted IAP access.
2. At the SmartVault login page, register with your own Temple email if you do not already have an application account. Verify the email using the token delivered to your inbox, then sign in and enroll an authenticator using the displayed setup instructions.
3. Use the dashboard to upload a supported image, PDF, WAV or MP4, observe its processing status, and try text or image search. Open SmartVault Business to inspect expenses or export CSV. A new account initially has no assets because records are isolated by owner. Administrator privileges are not required for these media features.

IAP and SmartVault authentication are separate layers. The developer verified access in an Incognito browser with an authorized account; actual instructor sign-in has not been independently verified. Do not share passwords, verification tokens or authenticator secrets. The Cloud Console is not needed for ordinary application use.

## Architecture

```mermaid
flowchart LR
  U[Authenticated user] --> A[FastAPI app processor]
  A --> D[(PostgreSQL / pgvector)]
  A --> S[Upload storage]
  S --> E[Pub/Sub in cloud / local polling]
  E --> W[AI worker]
  W --> D
  W --> V[Vertex AI in cloud / simulated local analysis]
  D --> A
  A --> B[Asset search and Business dashboard]
```

Local mode uses Docker Compose, shared upload storage and PostgreSQL 16 with pgvector. Cloud mode uses two Cloud Run services, Cloud Storage, authenticated Pub/Sub push, Cloud SQL, Vertex AI, Artifact Registry, Secret Manager, IAP and GitHub Actions with Workload Identity Federation.

## Local setup (Windows PowerShell)

Prerequisites: Git, Docker Desktop with Compose v2, Python 3.12 and a free loopback port. Use a separate test project and a fresh volume; do not point this configuration at production. Run from the repository root.

```powershell
py -3.12 -m venv .venv312
.\.venv312\Scripts\python.exe -m pip install -r tests/requirements.txt
$env:ENV_MODE = 'local'
$env:POSTGRES_DB = 'smartvault'
$env:POSTGRES_USER = 'asset_app'
$env:POSTGRES_PASSWORD = .\.venv312\Scripts\python.exe -c "import secrets; print(secrets.token_hex(24))"
$env:AUTH_TOTP_ENCRYPTION_KEY = .\.venv312\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
$env:APP_PORT = '8011'
$env:TEST_BASE_URL = 'http://127.0.0.1:8011'
docker compose -p smartvault-review -f docker-compose.yml -f tools/auth-registration-test.compose.yml -f tools/auth-login-test.compose.yml up -d --build --wait --wait-timeout 180

docker compose -p smartvault-review ps
```

Open http://127.0.0.1:8011. Register a synthetic Temple-domain account. The local registration overlay simulates email and the UI inserts the verification token automatically; re-enter the registration password as instructed. Sign in and complete TOTP enrollment. Local simulation is intentionally not equivalent to real SMTP or Vertex AI inference. Never enable simulation overlays in production.

The example `.env.example` is a template with an empty password field. The commands above supply required settings through the current PowerShell environment. Keep the generated database password and TOTP encryption key securely for the lifetime of the test volume; do not regenerate them against an existing database or commit them. Use a different project name and unused port if the proposed review project already exists.

### Database initialization and future changes

Compose mounts `database/init.sql` as `01-init.sql` and `database/migrations/002_auth_gateway.sql` as `02-auth.sql` under `/docker-entrypoint-initdb.d/`. PostgreSQL executes them in order when initializing a new data volume. The first creates the asset schema and vector indexes; the second adds authentication tables and asset ownership. The database health check verifies the assets table and pgvector extension. Both application services wait for database health before startup; the application and worker have separate health checks. Named volumes preserve database data and share local uploads, a bridge network connects services, and the application port is bound to localhost. Restart policies are `unless-stopped`.

Initialization scripts do not rerun on every HTTP request or on an existing volume. For an existing database, inspect the applied schema, back up data, test the migration in an isolated database, and apply the appropriate reviewed SQL once as the schema owner before deploying dependent application code. Migration 002 is transactional and is not intended to be rerun blindly. Its rollback file, `002_auth_gateway_rollback.sql`, must be reviewed for data-loss implications before use. The CI/CD workflow deploys images; it does not automatically execute production schema migrations. Future database changes require an explicit migration and rollback plan.

### First administrator and RBAC

In a new isolated local environment, register a user, verify their email and complete TOTP enrollment. An authorized operator then runs (replace the email with the registered test account):

```powershell
docker compose -p smartvault-review exec app-processor python bootstrap_admin.py --email reviewer-test@temple.edu --confirm-first-admin
```

`bootstrap_admin.py` calls `initialize_first_admin()` in `auth_admin.py`. It is a trusted operator CLI, not an HTTP endpoint. It requires verified email and enabled TOTP, refuses initialization if an administrator already exists, and serializes role changes through a PostgreSQL advisory lock. Subsequent users request administrator access (`user` to `pending_admin`); an administrator approves or revokes eligible accounts. The server checks the current database role and prevents self-modification. A regular user receives HTTP 403 from `/admin/users`.

The December 15 local demonstration successfully initialized the first administrator, approved a second account, revoked it, and confirmed 403 after revocation. A separate local TOTP recovery was needed before bootstrap; it did not assign administrator privileges or modify production.

### Tests and shutdown

```powershell
.\.venv312\Scripts\python.exe -m pytest
# Stop only this isolated project; preserve its data volumes.
docker compose -p smartvault-review -f docker-compose.yml -f tools/auth-registration-test.compose.yml -f tools/auth-login-test.compose.yml down
```

The release regression log records 269 passing tests on Python 3.12.10. The suite includes unit, integration and end-to-end tests. Test overlays are local-only. Do not use `down --volumes` unless intentionally deleting a disposable test database and its uploads.

## Professor's grading rubric and verification

The following table maps the 100-point final project rubric to implementation and evidence. It is not a claim of an instructor-awarded grade. Evidence logs under `evidence/phase7` and `evidence/phase8`, plus final screenshots, are supplied separately when excluded from Git.

| Requirement | Points | Implementation and verification |
|---|---:|---|
| Multi-stage Docker builds | 10 | Both service Dockerfiles use a Python 3.12 builder and runtime with `/opt/venv`. Local tagged image content sizes: app 76.5 MB, worker 71.1 MB. Exact running-image provenance not established. |
| Non-root execution | 5 | Both Dockerfiles set `USER appuser`; local `id` confirms UID/GID 10001 for both running services. |
| Docker Compose | 10 | `docker-compose.yml`, initialization SQL and test overlays; all three audit containers healthy. |
| Asynchronous processing | 10 | `app-processor/main.py`, `ai-worker/main.py`, `cloud_worker.py`; earlier live HTTP 202 in 570 ms, pending then completion. AI inference occurs separately from the upload response. |
| Cloud Run | 10 | App revision `app-processor-00011-48s` and worker revision `ai-worker-00012-2fn` healthy, 100% traffic each at final inspection. Instructor IAP grant configured; actual instructor login not tested. |
| Pub/Sub | 5 | `cloud_worker.py`; authenticated push subscription `asset-worker-sub`, exponential backoff 10â€“600 seconds, acknowledgment deadline 600 seconds. Monitoring shows HTTP 204 acknowledgments. Duplicate handling tested automatically, not by live replay. |
| Native Vertex AI SDK | 10 | `gemini_processor.py`, `embedding_processor.py`, `search_api.py`; `google.genai` Vertex AI client, Hydrogen runtime configuration, successful PNG/PDF/WAV/MP4 analysis and search. |
| JSON and Cloud SQL | 10 | `database/init.sql`, worker persistence; pgvector 0.8.7, JSONB, vector(768), vector(1408), both HNSW cosine indexes; 20 completed production assets contained metadata and both embeddings. |
| IAM and secrets | 10 | Separate upload, pipeline, Pub/Sub and deployment identities; no keys listed for these accounts; three Secret Manager secrets; application authentication, CSRF, Argon2id, encrypted TOTP, ownership checks. Release history Gitleaks: no findings across 22 commits. |
| CI/CD | 5 | `.github/workflows/ci-cd.yml`: PR tests and main-branch tests/deployment using WIF and commit-tagged images. Main workflow #17 for PR #11 succeeded in 3m05s. |
| Error resilience | 10 | `test_api.py` verifies HTTP 400/401/413/415; local browser demonstrates 400 and RBAC 403, frontend blocks oversized files; simulated provider 429 retry/503 handling covered by unit tests. |
| Dashboard | 5 | Bootstrap 5 templates and custom CSS/JS; pending, processing, completed and failed counters, search and media previews. Exact image match returned similarity 1.000 in production. |
| **Total** | **100** | |

## SmartVault Business â€” additional personal service

Implemented in `ai-worker/receipt_processor.py`, `ai-worker/gemini_processor.py`, `app-processor/expense_api.py`, `templates/index.html` and `static/business.js`/`business.css`. It extracts receipt data from JPEG, PNG and PDF, normalizes monetary fields, categorizes expenses, and validates subtotal + tax + tip + fees - discount against the total. Flagged receipts are excluded from spending totals. Currency totals remain separate, routes enforce owner isolation, and CSV values are protected against formula injection.

Production sample: $21.45 subtotal + $1.77 tax + $3.00 tip + $0.00 fees - $0.00 discount = $26.22. Two included records totaled $52.44; two older flagged records were excluded. CSV export showed all four rows and their review flags. The included records are duplicate uploads of a synthetic receipt, not real spending. Automatic receipt deduplication is not implemented. Local synthetic test receipts totaled $178.59, and the two-user Business smoke test verified owner-specific lists, totals, categories and export, anonymous rejection and rejection after logout.

The instructor described up to 20 extra-credit points for an additional personal service; the exact standalone Canvas criteria and awarded points remain unconfirmed.

## Deployment and operations

Pull requests run regression tests. Pushes to main run tests, build and push both images to Artifact Registry, authenticate using Workload Identity Federation, update the Cloud Run services and report ready revisions and traffic. The worker image update preserves existing environment variables. The live worker has `ENV_MODE=cloud`, `GEMINI_MODEL=gemini-4-hydrogen`, Gemini location `global`, and embedding location `us-central1`. The application and worker use Secret Manager references instead of committed secret values.

For a failed application deployment, inspect workflow logs and Cloud Run revision health; an authorized operator can route traffic back to a previously verified revision if database compatibility permits. Do not roll back a schema automatically. Keep the verified tag and backup branch (`backup/business-verified`) for recovery.

## Limitations and honest verification scope

- Production had 23 assets at the final audit: 20 completed and 3 historical failures; all completed records contained both embeddings. Earlier intermittent Gemini HTTP 403 errors and a prior MP4 processing failure were observed. The Hydrogen migration succeeded in the demonstrated media cases; a definitive root cause of all historical failures was not established.
- Local audit containers were healthy but their running image IDs differed from currently tagged images; exact local image-to-release provenance was not established. No fresh rebuild is claimed for the final screenshots.
- Actual instructor login, live duplicate Pub/Sub replay and deliberate production 429 triggering were not performed. The final HTTP 413/415 evidence is automated integration testing, not a captured production response.
- Cloud SQL automated backups are disabled and instance SSL policy permits unencrypted connections; the services have managed Cloud SQL integration. The two workloads share a restricted database runtime user. A default Compute Engine identity retains a legacy Editor role; full least-privilege compliance is not claimed.
- Pub/Sub exactly-once delivery and dead lettering are disabled. Application locking and state checks provide duplicate-processing safeguards.
- Earlier receipt metadata is not automatically reprocessed, and duplicate uploads count separately. The Starlette dependency warning did not cause regression failures.

## Submission and cleanup

Provide the public repository, clean source ZIP, live URL and required original AI dialogue records/links; attach the rubric-aligned report and supporting evidence as allowed by Canvas. Confirm the exact Canvas requirements before uploading. Do not include actual `.env` files, passwords, tokens, authenticator QR codes, private keys, local database data or unreviewed screenshots. The final report is a separate deliverable, not a replacement for original AI conversations.

Keep production available until the instructor finishes grading. Then preserve necessary data and evidence, remove unnecessary Cloud Run, Cloud SQL, Storage, Pub/Sub and other billable resources, and verify billing. Budget alerts are not spending caps.
