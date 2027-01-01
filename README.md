# Meal Coach API

This Python API powers the [Meal Coach React frontend](https://github.com/cloud-demo-projects/demo-agentic-ai-frontend#readme). The FastAPI host stores journals in PostgreSQL and sends AI requests through Enterprise AI Gateway.

**[FastAPI setup](#local-fastapi-and-postgresql-preview) · [API reference](#api-reference) · [Technical design](#technical-design) · [Tests](#tests) · [Roadmap](#roadmap)**

> **Development demo** — Use an isolated database and synthetic data only. The profile picker allows access to other profiles. Keep this environment private.

## Local FastAPI and PostgreSQL preview

Start Docker Desktop with Linux containers and run these commands from the repository root.
The preview has **no authentication**. Keep it on loopback with synthetic profiles only.

### Run the complete stack in Docker

No host Python installation or AI gateway is required. Build once and rebuild after code changes.
The explicit `--load` makes the image available to Compose when Buildx uses a container builder.

```powershell
docker buildx build --load --tag meal-coach-api:local .
docker compose up -d --no-build api
docker compose ps -a
```

PostgreSQL runs [the local schema](database/meal-coach.sql) on first startup with
a fresh volume. Compose waits for PostgreSQL before starting the API. Existing volumes
keep their data and skip initialization. To create missing tables and indexes on an
existing local volume, run `docker compose exec -T postgres psql -U meal -d meal_coach -v ON_ERROR_STOP=1 -1 -f /docker-entrypoint-initdb.d/meal-coach.sql`.

In Azure, the infrastructure pipeline owns schema setup. Keep the local SQL identical
to `pipelines/scripts/meal-coach.sql` in `ai-platform-infrastructure`.
The API image only runs the application.

Once `api` is healthy, open [Swagger UI](http://127.0.0.1:7072/docs)
or run the read-only smoke test.

```powershell
.\tests\smoke-api.ps1
docker compose logs --tail 30 postgres api
```

The container uses `http://127.0.0.1:7072/api` on the host. It shares the existing
`meals` PostgreSQL volume with the Python setup below. A write through either API is
visible to both. To use the frontend's default port, stop the host Uvicorn process,
set `$env:MEAL_API_PORT = "7071"` and repeat the Compose startup command.
Pass `-BaseUrl http://127.0.0.1:7071` to the smoke test in that case.

Use `docker compose stop api` to stop only the containerized API. Leave PostgreSQL
running while the host API needs it.

Compose defaults to offline mode. For later gateway testing, set `MEAL_GATEWAY_URL` to
a URL reachable **from the container** and `MEAL_GATEWAY_KEY` to a virtual key before
repeating the Compose startup command. The Docker Desktop default is
`http://host.docker.internal:4000/v1`. A host gateway bound only to loopback may
require a shared Docker network. Model alias variables are the same for both setups.

### Test with Postman

1. Start the Docker stack above. In Postman Desktop, import
   [Meal API](postman/Meal-API.postman_collection.json).
2. Run **Health (read only)**. Both requests should return 200. Readiness queries PostgreSQL.
3. On a private test database, run **Journal (writes synthetic data)** in order.
   Registration generates a new email each run. The next request lists profiles to
   find the matching ID. The remaining requests save a meal, verify its history,
   read food patterns and save and verify a linked glucose reading.
   The records remain in the database. An `analysis_unavailable` meal is already saved.

The collection variable `baseUrl` defaults to `http://127.0.0.1:7072` for Docker.
For host Uvicorn use `http://127.0.0.1:7071`. Omit `/api` and the trailing slash.

#### Test the private dev AKS service

After Flux applies the platform's Meal API port-forward binding, run these
commands as the authorized developer. The first should return `yes`.

```powershell
kubectl --context aks-ai-labs-dev -n meal-api auth can-i create pods --subresource=portforward
kubectl --context aks-ai-labs-dev -n meal-api port-forward --address 127.0.0.1 service/meal-api 17072:8080
```

Keep the terminal open. Set the collection's `baseUrl` to `http://127.0.0.1:17072`.
Run **Health (read only)** first. **Journal** writes to shared dev PostgreSQL.
Keep this unauthenticated API on loopback. Press Ctrl+C to close the tunnel
and restore the local Docker URL before resuming local tests.

#### Test a virtual key in Postman Desktop

Import the updated collection. Retrieve the **customer** secret `litellm-meal-api-key`
from the gateway Key Vault and save its raw value under that name in your local
[Postman Vault](https://learning.postman.com/docs/use/postman-vault/manage-vault-secrets).
Restrict it to the loopback host. Do not paste credentials into shared collection
variables, URLs, request bodies or screenshots.

1. With the dev tunnel open, set `baseUrl` to `http://127.0.0.1:17072`.
2. Run **Register synthetic user** and **Find registered user** to set `userId`.
3. On **Suggest lunch**, enable the disabled `X-AI-Gateway-Key` header and send
   the request. Its value is `{{vault:litellm-meal-api-key}}` without a Bearer prefix.
   Expect HTTP 200 and `suggestion.meal`. This operation does not insert a meal.
4. Enable the same header on **Save lunch**. Check for `status: completed`
   and an analysis object. Uncheck the headers for offline testing.
   The collection skips **Suggest lunch** while its header is disabled.

The header is optional on meal logging, suggestions and photo analysis. It authorizes
the upstream AI call only. Profile access remains unauthenticated. The server sends
the key as a bearer token exclusively to its configured gateway. Omission uses
`AI_GATEWAY_API_KEY` if configured. A rejected header never retries with that key.
The dev overlay selects Qwen for both text operations and disables photo forwarding
with an empty `AI_PHOTO_MODEL`. Photos need a separately authorized vision model.

| Result | Meaning |
| --- | --- |
| 400 with a header error | Remove a duplicate, blank, unresolved or Bearer-prefixed header before retrying. |
| 200 with `analysis_unavailable` | Meal saved. Check history before retrying. `ai_auth` indicates rejected credentials or model access, `ai_rate_limit` indicates throttling. |
| 403 or 429 on an AI-only operation | Check key and model access or wait for rate limits to reset. |
| 503 on an AI-only operation | Check for missing credentials, a disabled model or an unavailable gateway. |

### Azure DevOps CI

Select the GitHub repository `BahriNipun/ai-meal-intelligence-coach` and choose
**Existing Azure Pipelines YAML file** with `/pipelines/meal-api-images.yml`.
PRs targeting `main` and relevant changes on `main` run validation, build and verification
without Azure credentials or a live gateway. The pipeline uses Ubuntu 24.04 hosted agents.

| Stage | Check |
| --- | --- |
| Validate | Test GitOps promotion, validate Compose and run the FastAPI tests with disposable PostgreSQL and a simulated gateway on Python 3.11. |
| Build | Build the API once and export its Docker image ID and archive as the `candidate` artifact. |
| Verify | Scan the archive with Trivy. High or Critical findings fail the job. Boot the exact image with a new PostgreSQL volume, check schema setup, check readiness and verify offline meal persistence. Record SHA-256 checksums. |
| Publish | After verification, successful non-PR runs on `main` automatically push the verified image to dev ACR. The job checks the archive again and publishes `dev-image-digests/images.env`. |
| Promote | Verify the digest and source commit, render the Meal API overlay with Kustomize and open an infrastructure PR on successful non-PR builds of `main`. |

Review [dev variables](environments/dev/variables.yml).
Authorize the pipeline for the `dev` environment and `sc-dev` service connection
with push access to `acrnipunailabsdev.azurecr.io/meal/meal-api`. Configure branch
control for `refs/heads/main` on those protected resources. Tags combine the Git
commit and build ID.

### GitOps promotion

Merge the Meal API Deployment and Service into `BahriNipun/ai-platform-infrastructure`
on `main` first. Set `GITOPS_GITHUB_TOKEN` as a secret Azure Pipelines variable
with **Contents** and **Pull requests** read/write access scoped to that repository.
Only the PR step receives the token. The pipeline reads the public platform repo anonymously.

Review the generated `promote/meal-api-<build ID>` PR and merge it for Flux to reconcile.
Promotion changes only the image in `gitops/applications/meal-api/deployment.yaml`.
The first release stays at zero replicas until shared PostgreSQL and runtime secrets
are ready. Enable one replica in a separate platform PR. Later promotions preserve scale.
An unchanged digest needs no PR. Retrying the same build reuses its branch or reports
the existing PR, including closed PRs. Verify the build ID before merging older proposals.

To run the container verification locally after building the image, use PowerShell 7
with Docker Desktop running. The script creates an isolated project with dynamic
loopback ports and removes its test containers, volume and temporary image tag on exit.

```powershell
$id = docker image inspect meal-coach-api:local --format '{{.Id}}'
pwsh -NoProfile -File pipelines/verify-image.ps1 -ImageId $id
```

### Run FastAPI on the host with Python 3.11

```powershell
python -m venv .venv/api
.\.venv\api\Scripts\python -m pip install -r requirements-api.txt
docker compose up -d --wait postgres
$env:DATABASE_URL = "postgresql+psycopg://meal:local-demo@127.0.0.1:55432/meal_coach"
.\.venv\api\Scripts\python -m uvicorn main:app --app-dir src --host 127.0.0.1 --port 7071 --no-access-log
```

Check [readiness](http://127.0.0.1:7071/health/ready) and [list profiles](http://127.0.0.1:7071/api/users).
The frontend can keep its existing `/api` paths. Run only one host on port 7071.
Open [Swagger UI](http://127.0.0.1:7071/docs) for request and response schemas.
The API limits POST requests to 8 MiB plus 64 KiB of multipart overhead.

Stop the API with Ctrl+C and run `docker compose stop postgres` to retain the local volume.

### Enterprise AI Gateway

Without a virtual key, meals save with `analysis_unavailable` and AI-only operations return 503.
For the host Python setup, start the gateway separately and set these variables in the Uvicorn shell **before startup**.
Use a gateway virtual key authorized for your selected aliases. Keep the master key out of the API.
The example uses PowerShell 7 and shows the default URL and model aliases.

```powershell
$env:AI_GATEWAY_BASE_URL = "http://127.0.0.1:4000/v1"
$env:AI_GATEWAY_API_KEY = Read-Host "Meal API virtual key" -MaskInput
$env:AI_MEAL_ANALYSIS_MODEL = "azure-chat"
$env:AI_MEAL_SUGGESTION_MODEL = "qwen"
$env:AI_PHOTO_MODEL = "azure-chat"
```

The gateway needs a reachable inference service for `qwen` and an Azure deployment for
`azure-chat`. Photos require a vision-capable deployment. The API requests non-streamed JSON
and validates the returned fields locally. There is no direct Azure fallback.

Each request produces a JSON log message with the route template, method, status,
duration and correlation ID. The API returns `X-Correlation-ID` and passes it to the
gateway with `X-Application-Name: meal-intelligence-coach`. Use opaque IDs only.
The readiness endpoint checks database access independently of AI availability.

## Features

- **Meal analysis** — Estimate calories, protein, carbs, fat, fibre and relative glycemic impact for a meal and its named foods. Review coaching and earlier meals by profile.
- **Photo preview** — Validate a still image, remove metadata and return an editable description and estimates. The preview creates no meal record.
- **Food patterns** — Track frequency and average estimated impact per ingredient, with separate totals for each profile.
- **Coaching** — Compare with previous meals, prioritizing the same meal type when there are at least two matching estimates. Generate a next step and save the review.
- **Glucose journal** — Accept mg/dL or mmol/L, normalize to mg/dL and store timestamps in UTC. Linking a reading to a meal is optional.
- **Meal suggestions** — Combine a free-text request with up to 30 recent meals and 20 frequent foods. Return the dish, portions, preparation and rationale without saving a meal.

AI scores and suggestions currently exclude measured glucose. The frontend displays linked readings separately.

## API reference

Paths below are relative to `http://localhost:7071/api`. Replace `{userId}` with the UUID returned in the profile list. Send JSON unless the endpoint specifies multipart form data.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/users` | List profiles with `limit` and `offset`, or use `?all=true` alone. |
| POST | `/users` | Create a profile with `email` and optional `displayName`. Fetch the list to find its ID. |
| POST | `/meals` | Save `userId`, `mealText` and optional `mealType`, then run analysis and coaching. |
| GET | `/users/{userId}/meals` | Read paginated history, newest first, including analysis and saved reviews. |
| POST | `/analyze_photo` | Send one multipart `file`, JPEG, PNG or WebP, up to 8 MiB and 25 megapixels. |
| GET | `/users/{userId}/food-patterns` | Return food names, meal counts, average impact and update times. |
| GET | `/users/{userId}/glucose-readings` | Page through measurements. Filter by `mealId` to view one meal. |
| POST | `/users/{userId}/glucose-readings` | Save `value`, `unit`, `recordedAt`, `context` and optional `mealId`. |
| POST | `/users/{userId}/meal-suggestions` | Send `request` with 1–500 characters. An empty journal is supported. |

Paged routes default to `limit=20&offset=0` and accept up to 100 records per page. Meal and glucose history include `hasMore`. Glucose timestamps require a timezone and cannot be in the future. Valid contexts are `fasting`, `pre-meal`, `post-meal` and `other`. Only before/after readings can link to a meal belonging to the same profile.

### Try a suggestion

After creating a synthetic profile in the UI, run the following in PowerShell. This requests a live model completion and may incur charges.

```powershell
$base = 'http://localhost:7071/api'
$profiles = Invoke-RestMethod -Uri "$base/users?all=true"
$demo = $profiles | Where-Object { $_.email -eq 'demo@example.com' }
if (-not $demo) { throw 'Create demo@example.com in the UI first.' }
$body = @{ request = 'Suggest a low-carb lunch rich in protein' } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$base/users/$($demo.id)/meal-suggestions" -ContentType 'application/json' -Body $body
```

## Technical design

```mermaid
sequenceDiagram
    participant UI as React app
    participant API as FastAPI
    participant DB as PostgreSQL
    participant AI as Enterprise AI Gateway
    UI->>API: POST /api/meals
    API->>DB: Save the meal first
    API->>AI: Request structured nutrition estimates
    AI-->>API: JSON response
    API->>API: Validate fields and named foods
    alt Valid analysis
        API->>DB: Save analysis and read recent meals
        API->>DB: Update ingredient totals
        API->>API: Compare with previous meals
        API->>DB: Save review snapshot
    else Analysis unavailable
        API-->>UI: Saved meal ID and analysis_unavailable
    end
    opt Analysis available
        API-->>UI: completed or processing_incomplete
    end
```

| Layer | Implementation |
| --- | --- |
| HTTP | [main.py](src/main.py) registers [native routes](src/api/routes.py) and [response schemas](src/api/schemas.py). |
| Orchestration | [journal.py](src/services/journal.py) coordinates persistence, history reconstruction, analysis and suggestion context. |
| Model integration | [gateway.py](src/ai/gateway.py) selects model aliases and [completions.py](src/ai/completions.py) handles model requests. [meal_prompt.py](src/ai/meal_prompt.py) defines text and image analysis instructions. |
| Validation | [Pydantic models](src/models/) validate estimates, requests and readings. [utils.py](src/helpers/utils.py) filters ingredient names against the submitted description. |
| Coaching | [pattern_engine.py](src/helpers/pattern_engine.py) summarizes scores. [insight_engine.py](src/helpers/insight_engine.py) compares prior meals and generates coaching. |
| Storage | [PostgreSQL repositories](src/database/postgres.py) use SQLAlchemy and psycopg. Meal descriptions, analyses, review snapshots, ingredient totals and manual glucose readings are stored separately. |

### Scores and historical data

New meal and food estimates use **1–3 low, 4–7 medium and 8–10 high**. The API returns `impactScore` and `glycemicImpact`. The existing `meal_analysis.glycemic_impact` text column stores the numeric score or a legacy label. Older labels contribute their band midpoints (2, 5.5, 9) to comparisons.

The food repository keeps new totals under versioned ingredient IDs. It converts earlier totals and weights both versions by count when reading them. The `insights` review snapshot retains calories, fibre, individual food estimates and coaching. Historical entries can lack these fields.

### Failure handling

A successful meal insert can outlive an AI or database failure. Inspect the response `status` before retrying.

| Status | Meaning |
| --- | --- |
| `completed` | The meal, analysis and review workflow finished. |
| `analysis_unavailable` | The meal was saved, but AI analysis failed or could not be validated. |
| `processing_incomplete` | The meal was saved and analysis was generated. Check `issue` for the failed follow-up step. |

All three statuses represent a saved meal. Reposting can create duplicates. If the response was lost, check history first. For startup failures, check `DATABASE_URL` and database readiness. For AI failures, check the gateway URL, virtual key permissions, model aliases and supported inputs.

## Tests

From the repository root, use the Python 3.11 environment described above.

```powershell
.\.venv\api\Scripts\python -m pip install -r requirements-api.txt pgserver==0.1.4
.\.venv\api\Scripts\python -m unittest discover -s tests -t . -v
```

The tests use disposable PostgreSQL instances and simulated gateway responses.
They exercise all nine routes, including failure handling, concurrent food updates,
photo processing, glucose validation and meal suggestions. No running stack or
cloud credentials are required.

## Roadmap

Proposed work, in priority order. These features are not included in the current MVP.

1. **Access and privacy** — Authenticate users, authorize each profile operation, enforce row-level policies, audit remaining identifiers in logs and support account deletion.
2. **Data corrections** — Edit and delete meals and readings, recompute affected food patterns and prevent duplicate submissions.
3. **Personalized requests** — Save dietary goals, preferences, allergies and exclusions. Allow opt-in use of relevant linked glucose observations with timing and uncertainty.
4. **Reliability** — Add live integration tests, evaluate scoring consistency and report uncertainty in estimates.
5. **Longer-term coaching** — Generate weekly summaries, collect feedback on suggestions and explore importing device readings.
