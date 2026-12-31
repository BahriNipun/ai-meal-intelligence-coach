# Meal Coach API

This Python API powers the [Meal Coach React frontend](https://github.com/cloud-demo-projects/demo-agentic-ai-frontend#readme). The FastAPI host stores journals in PostgreSQL and sends AI requests through Enterprise AI Gateway. The legacy Azure Functions host uses Supabase and Azure OpenAI.

**[FastAPI setup](#local-fastapi-and-postgresql-preview) · [Legacy Functions](#legacy-functions-setup) · [API reference](#api-reference) · [Technical design](#technical-design) · [Tests](#tests) · [Roadmap](#roadmap)**

> **Development demo** — Use an isolated database and synthetic data only. The profile picker allows access to other profiles. The legacy Supabase SQL disables row-level security on several tables. Function keys do not establish profile ownership. Keep this environment private.

## Local FastAPI and PostgreSQL preview

FastAPI runs alongside the Azure Functions and Supabase setup described below.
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

### Azure DevOps CI

Select the GitHub repository `BahriNipun/ai-meal-intelligence-coach` and choose
**Existing Azure Pipelines YAML file** with `/pipelines/meal-api-images.yml`.
PRs targeting `main` and relevant changes on `main` run validation, build and verification
without Azure credentials or a live gateway. The pipeline uses Ubuntu 24.04 hosted agents.

| Stage | Check |
| --- | --- |
| Validate | Validate Compose and run the Functions and FastAPI suites in separate Python 3.11 environments. |
| Build | Build the API once and export its Docker image ID and archive as the `candidate` artifact. |
| Verify | Scan the archive with Trivy. High or Critical findings fail the job. Boot the exact image with a new PostgreSQL volume, check schema setup, check readiness and verify offline meal persistence. Record SHA-256 checksums. |
| Publish | After verification, successful non-PR runs on `main` automatically push the verified image to dev ACR. The job checks the archive again and publishes `dev-image-digests/images.env`. |

Review [dev variables](environments/dev/variables.yml).
Authorize the pipeline for the `dev` environment and `sc-dev` service connection
with push access to `acrnipunailabsdev.azurecr.io/meal/meal-api`. Configure branch
control for `refs/heads/main` on those protected resources. Tags combine the Git
commit and build ID. No stage edits GitOps manifests or deploys to AKS.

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
The FastAPI host ignores Functions settings and direct Azure credentials.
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

Run the PostgreSQL integration test separately. It starts a disposable local server,
loads the local SQL schema and exercises the HTTP API with synthetic data and mocked AI.

```powershell
.\.venv\api\Scripts\python -m pip install pgserver==0.1.4
.\.venv\api\Scripts\python tests/test_postgres_api.py
```

## Features

- **Meal analysis** — Estimate calories, protein, carbs, fat, fibre and relative glycemic impact for a meal and its named foods. Review coaching and earlier meals by profile.
- **Photo preview** — Validate a still image, remove metadata and return an editable description and estimates. The preview creates no meal record.
- **Food patterns** — Track frequency and average estimated impact per ingredient, with separate totals for each profile.
- **Coaching** — Compare with previous meals, prioritizing the same meal type when there are at least two matching estimates. Generate a next step and save the review.
- **Glucose journal** — Accept mg/dL or mmol/L, normalize to mg/dL and store timestamps in UTC. Linking a reading to a meal is optional.
- **Meal suggestions** — Combine a free-text request with up to 30 recent meals and 20 frequent foods. Return the dish, portions, preparation and rationale without saving a meal.

AI scores and suggestions currently exclude measured glucose. The frontend displays linked readings separately.

## Legacy Functions setup

### 1. Prepare the development environment

Use Python 3.11, Azure Functions Core Tools 4, a Supabase development project and an Azure OpenAI deployment that accepts chat completions with JSON output. Photo analysis also requires image input on that deployment. The example uses PowerShell and Azurite for local Functions storage.

```powershell
git clone https://github.com/cloud-demo-projects/demo-ai-meal-intelligence-coach.git
Set-Location demo-ai-meal-intelligence-coach/src
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

On macOS or Linux, use `python3.11 -m venv .venv` and `source .venv/bin/activate` instead. Run all remaining Python and Functions commands from **`src/`**, which contains [host.json](src/host.json) and [function_app.py](src/function_app.py).

### 2. Initialize the database

Open the SQL editor in a fresh Supabase development project. Review and run [src/database/suprabase.sql](src/database/suprabase.sql). The filename is spelled `suprabase.sql` in this repository. It creates the tables and indexes used by the API.

The script is a development bootstrap. Review its final `disable row level security` statements before running it. Do not apply it to a shared or production database. Existing table definitions are left unchanged.

### 3. Configure local settings

Create `src/local.settings.json` if it does not exist. Replace the placeholders with settings from your own projects. Keep the file out of Git and leave existing credentials intact when updating an installation.

```json
{
  "IsEncrypted": false,
  "Values": {
    "FUNCTIONS_WORKER_RUNTIME": "python",
    "AzureWebJobsStorage": "UseDevelopmentStorage=true",
    "SUPABASE_URL": "https://YOUR_PROJECT.supabase.co",
    "SUPABASE_KEY": "YOUR_SERVER_SIDE_SUPABASE_KEY",
    "AZURE_OPENAI_ENDPOINT": "https://YOUR_RESOURCE.openai.azure.com/",
    "AZURE_OPENAI_API_KEY": "YOUR_AZURE_OPENAI_KEY",
    "AZURE_OPENAI_API_VERSION": "YOUR_SUPPORTED_API_VERSION",
    "AZURE_OPENAI_DEPLOYMENT": "YOUR_DEPLOYMENT_NAME"
  }
}
```

Use the Azure deployment name configured on your resource. The database client and Azure client are initialized when Functions loads the application. Missing settings can prevent route discovery, even for requests that do not use AI.

### 4. Start and verify the API

With `UseDevelopmentStorage=true`, start Azurite in a separate terminal, for example with `npx --yes azurite --location .azurite` from a temporary directory. Alternatively, supply your own development storage connection string.

Start the Functions host in the activated Python terminal.

```powershell
func start
```

In another terminal, confirm the profile endpoint returns HTTP 200 and a JSON array. An empty array is expected for a fresh database.

```powershell
(Invoke-WebRequest -Uri 'http://localhost:7071/api/users?limit=1').Content
```

Then [start the React frontend](https://github.com/cloud-demo-projects/demo-agentic-ai-frontend#run-locally) on port 3000. Its development proxy forwards `/api` to port 7071.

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

All three statuses represent a saved meal. Reposting can create duplicates. If the response was lost, check history first. For startup failures, confirm the working directory, active virtual environment, local settings and storage configuration. For AI failures, check the deployment name, API version and supported inputs.

## Tests

Run the legacy Functions suite from `src/` in the activated environment.

```powershell
python -m unittest discover -s tests -v
```

The tests use mocked cloud clients. They cover profile handling, meal persistence, coaching, historical scores, photos, glucose validation and meal suggestions. The HTTP check and suggestion example above exercise live dependencies separately.

## Roadmap

Proposed work, in priority order. These features are not included in the current MVP.

1. **Access and privacy** — Authenticate users, authorize each profile operation, enforce row-level policies, audit remaining identifiers in logs and support account deletion.
2. **Data corrections** — Edit and delete meals and readings, recompute affected food patterns and prevent duplicate submissions.
3. **Personalized requests** — Save dietary goals, preferences, allergies and exclusions. Allow opt-in use of relevant linked glucose observations with timing and uncertainty.
4. **Reliability** — Add live integration tests, evaluate scoring consistency and report uncertainty in estimates.
5. **Longer-term coaching** — Generate weekly summaries, collect feedback on suggestions and explore importing device readings.
