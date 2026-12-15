# SmartVault AI

## CIS3100 Final Project - Temple University

Author: Eric Hudson
Deadline: December 15, 2026

SmartVault AI is a containerized multimodal asset management
platform that asynchronously processes, analyzes, stores,
and retrieves digital media using Google Cloud AI.

## Architecture

### Local Environment

- FastAPI application processor
- Python background worker
- PostgreSQL 16 with pgvector
- Docker Compose orchestration
- Shared upload storage
- Isolated authentication testing

### Production Environment

- Google Cloud Run
- Google Cloud Storage
- Google Cloud Pub/Sub
- Google Cloud SQL
- Vertex AI and Gemini
- Google Artifact Registry
- Google Secret Manager
- Identity-Aware Proxy
- GitHub Actions
- Workload Identity Federation

## Implemented Features

### Media Processing

- Image tagging and analysis
- PDF summarization
- Audio transcription
- Video analysis and playback
- Asynchronous upload acknowledgment
- Pending, processing, done and failed asset states
- Structured AI metadata extraction

### Semantic Search

- 768-dimensional text embeddings
- 1408-dimensional multimodal embeddings
- PostgreSQL pgvector
- HNSW vector indexes
- Semantic search
- Cross-modal search

### Authentication and Security

- Email registration and verification
- Password hashing using Argon2id
- Password reset
- Google Authenticator TOTP
- Role-based access control
- Administrator approval and revocation
- CSRF protection
- Server-side sessions
- Owner-scoped media and search results
- Non-root container execution
- Cloud IAM and Secret Manager integration

### Reliability and DevOps

- Multi-stage Docker builds
- Docker Compose health checks
- Unsupported file validation
- Upload size enforcement
- AI retry and exponential backoff
- Pub/Sub duplicate-event protection
- Automated regression testing
- Automated deployment on main branch pushes

## Processing Workflow

1. An authenticated user uploads an asset.
2. The application validates the file and creates a pending record.
3. The application stores the media and returns HTTP 202.
4. The background worker processes the asset asynchronously.
5. Vertex AI generates structured metadata and embeddings.
6. PostgreSQL stores the results and updated asset status.
7. The dashboard displays processing results and search capabilities.

In production, Cloud Storage events and Pub/Sub trigger the
Cloud Run worker. Local development uses shared storage and
the local worker.

## Local Development

Requirements:

- Git
- Docker Desktop
- Docker Compose
- Python 3.12

Create a Python 3.12 test environment:

```powershell
py -3.12 -m venv .venv312
.\.venv312\Scripts\python.exe -m pip install -r tests/requirements.txt
```

Use .env.example as the configuration template.
Never commit real credentials or the local .env file.

Authentication regression tests require the following
local-only Docker Compose overlays:

- tools/auth-registration-test.compose.yml
- tools/auth-login-test.compose.yml

The registration overlay enables simulated email delivery.
The login overlay requires a generated TOTP encryption key.

These overlays must never be used for production.

## Testing

The repository contains unit, integration and end-to-end tests.

A previous local regression run recorded 187 passing tests.
Fresh Python 3.12 regression verification is part of the
final rubric audit.

GitHub Actions executes regression tests before deployment.

## Deployment

GitHub Actions builds and pushes application and worker images
to Artifact Registry following successful regression tests.

Pushes to main trigger Cloud Run deployment using
Workload Identity Federation.

Pull requests execute regression tests without deploying
to production.

## Live Application

https://app-processor-50427711247.us-central1.run.app

Production access is protected by Identity-Aware Proxy
and application authentication.

Authorized reviewers must use an approved Temple account
and complete the application authentication process.

Final reviewer access verification is pending.

## Repository

https://github.com/codefor4fun888/smart-asset-platform

## Rubric-to-Evidence Mapping

| Requirement | Points | Implementation | Verification |
|---|---:|---|---|
| Multi-stage builds | 10 | Both service Dockerfiles | Fresh image build evidence pending |
| Non-root execution | 5 | UID/GID 10001 | Source confirmed; historical runtime evidence |
| Docker Compose | 10 | docker-compose.yml and test overlays | Fresh isolated verification pending |
| Asynchronous processing | 10 | Application upload and worker processing | Historical evidence; timing capture pending |
| Cloud Run | 10 | Application and worker services | Reviewer access verification pending |
| Pub/Sub | 5 | ai-worker/cloud_worker.py | Configuration and event evidence pending |
| Native Vertex AI SDK | 10 | Gemini and embedding processors | Historical analysis evidence |
| JSON and Cloud SQL | 10 | Worker processing and database schema | Fresh schema evidence pending |
| Security and IAM | 10 | IAM, authentication and Secret Manager | Final security audit pending |
| CI/CD | 5 | .github/workflows/ci-cd.yml | Final successful deployment evidence pending |
| Error resilience | 10 | Validation, retries and failure handling | Fresh regression and production evidence pending |
| Dashboard | 5 | Application templates and frontend JavaScript | Historical UI evidence |
| Total | 100 | | |

## Planned Extra Credit

SmartVault Business is a proposed extension covering:

- Receipt extraction
- Expense categorization
- Business expense dashboard
- CSV export

These features are not currently implemented and are not
claimed as completed functionality.

## Current Status

Core application development through Phase 6 has been implemented.
Phase 7 focuses on verification, security auditing, documentation,
and final grading evidence.

See PROJECT_STATUS.md for the completion tracker.

## Resource Cleanup

Production resources must remain available until grading is complete.
After grading, preserve necessary evidence and data before removing
unneeded cloud resources to prevent ongoing charges.

## Production Verification

The December 14, 2026 audit confirmed:

- 187 passing automated regression tests.
- Successful GitHub Actions testing and Google Cloud deployment.
- Non-root application and worker containers.
- Authenticated Cloud Storage and Pub/Sub event processing.
- Successful PDF, image, audio and video analysis.
- Persistent JSON metadata and pgvector embeddings.
- Restricted database runtime permissions.
- Secret Manager integration and IAP access control.
- Live asynchronous upload: HTTP 202 in 570 milliseconds.
- Successful rejection of malformed MP4 content.

See PROJECT_STATUS.md for detailed verification results and
documented limitations.

