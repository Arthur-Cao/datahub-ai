# Installing DataHub AI on Windows

Two ways to run it. **A** needs only Docker and is enough to use the application. **B** is the development set-up
(Python, Node.js, all tests). Everything runs locally, listens on 127.0.0.1 only, and uses synthetic data; nothing
connects to Databricks or any paid service.

Tested on Windows 10 Pro (2 cores, 16 GB RAM) with the versions below.

## Prerequisites

| Tool | Needed for | Version used | Notes |
|---|---|---|---|
| Git | A, B | 2.55 | <https://git-scm.com/download/win> |
| Docker Desktop | A, B | 29.8 (Compose v5.6) | Uses WSL 2; **start it manually** before any `docker` command |
| Python | B | 3.14.4 | 3.12+ should work; tick "Add python.exe to PATH" |
| Node.js | B | 24.14 (npm 11) | LTS installer from <https://nodejs.org> |

Disk: ~2 GB for Docker images, ~1 GB for the Playwright browser (B, end-to-end tests only), ~90 MB for the optional
local embedding model.

## Configuration (A and B)

```powershell
git clone <repository-url> DataHubAI
cd DataHubAI
Copy-Item .env.example .env
notepad .env
```

Replace every `change-me…` value: `POSTGRES_PASSWORD`, `POSTGRES_API_PASSWORD` (at least 16 characters) and
`DEMO_USER_PASSWORD` (the password of all 50 synthetic users). `.env` is git-ignored; never commit it.

## A. Run the application with Docker only

```powershell
docker compose --profile app up -d --build --wait
start http://127.0.0.1:8080
```

The first run builds two images (several minutes), creates the database, loads the synthetic sample data (definitions,
50 users, sample change requests, ~10,000 behaviour events, recommendations, assistant index) and starts the app.
Sign in as e.g. `jill.rhodes` (Business User) or `linda.wolfe` (Data Governance Officer) with `DEMO_USER_PASSWORD`.

| Task | Command |
|---|---|
| Publish approved changes to the simulated Unity Catalog | `docker compose run --rm jobs publish-approved` |
| Any other CLI command | `docker compose run --rm jobs <command>` (e.g. `reconcile`, `rag index`) |
| Status | `docker compose --profile app ps` |
| Stop (keeps the data) | `docker compose --profile app down` |
| Delete all data (destructive) | `docker compose --profile app down -v` |

Re-running `up` is safe: sample data is loaded only into an empty database, so approved changes are kept.

## B. Development set-up

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
npm install

docker compose up -d --wait                                   # PostgreSQL only
.\.venv\Scripts\python -m scripts.metadata.init_mock_uc       # simulated Unity Catalog (local_data/)
.\.venv\Scripts\python -m datahub_ai db migrate
.\.venv\Scripts\python -m datahub_ai db create-api-role
.\.venv\Scripts\python -m datahub_ai sync --mode full
.\.venv\Scripts\python -m datahub_ai definitions import sample_data\data_dictionary.xlsx
.\.venv\Scripts\python -m datahub_ai users load sample_data\users.csv
.\.venv\Scripts\python -m datahub_ai hr load sample_data\hr_employees.csv
docker compose --profile mail up -d --wait                    # optional: e-mails to http://127.0.0.1:8025
.\.venv\Scripts\python -m datahub_ai change-requests load-sample sample_data\approval_requests.csv
.\.venv\Scripts\python -m datahub_ai activity load-sample sample_data\user_activity.csv
.\.venv\Scripts\python -m datahub_ai recommendations generate
.\.venv\Scripts\python -m datahub_ai rag index

npm run dev                                                   # API :3000 + UI http://127.0.0.1:5173
```

Tests — run the suites **one after another** (the Python and API suites both reset `datahub_test`):

```powershell
.\.venv\Scripts\python -m pytest        # ~16 min on the test laptop
npm run test:api                        # ~2.5 min
npm run test:web
npm run typecheck
npx playwright install chromium         # once (~1 GB unpacked in %LOCALAPPDATA%\ms-playwright)
npm run test:e2e                        # ~1.5 min including builds and data set-up
```

Optional real embedding model (free, offline after download): set `EMBEDDING_PROVIDER=local` in `.env`, then
`.\.venv\Scripts\python -m datahub_ai rag model download` and `... rag index` (re-embeds every chunk).

Optional local LLM summary (free, offline after download; ~1 GB model, ~3 GB RAM while loaded; ADR-038). Run Ollama in
Docker, bound to this machine only, and pull the model:

```powershell
docker run -d --name datahub-ollama -p 127.0.0.1:11434:11434 -v datahub-ollama-models:/root/.ollama ollama/ollama
docker exec datahub-ollama ollama pull qwen2.5:1.5b-instruct
```

Then set `LLM_PROVIDER=ollama` in `.env` and restart the API (dev: `OLLAMA_URL=http://127.0.0.1:11434`; the Docker `app`
service uses `http://host.docker.internal:11434` by default). A native Ollama install works the same way. On a CPU-only
laptop expect 10–25 s per summary; `npm run llm:eval -w api` measures it on your machine.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `error during connect` / `cannot find the file specified` from `docker` | Docker Desktop is not running. Start it and wait until it says "Engine running". |
| Every request takes ~2 s longer than expected | `localhost` tries IPv6 first. Use `127.0.0.1` (`POSTGRES_HOST=127.0.0.1`, open `http://127.0.0.1:...`). |
| `Bind for 127.0.0.1:5432 failed: port is already allocated` | Another PostgreSQL is running. Stop it, or set `POSTGRES_PORT` (and `APP_PORT` for 8080) in `.env`. |
| `docker compose build` from Git Bash: `additional privileges requested` | A lower-case drive path (`/c/...`) confuses Compose's bake builder. Run it from PowerShell (`C:\...`). |
| `Invalid or missing configuration: POSTGRES_API_PASSWORD` | `.env` is missing a value or it is shorter than 16 characters. Only variable names are printed, never values. |
| API returns 503 `INDEX_NOT_READY` on the assistant | The index was built with another embedding model than `EMBEDDING_PROVIDER`. Run `python -m datahub_ai rag index`. |
| `No module named ...` or a broken venv after moving the folder | Virtual environments contain absolute paths. Delete `.venv` and create it again. |
| Database tests are skipped | PostgreSQL is not reachable; they skip instead of failing. Start Docker Desktop and `docker compose up -d --wait`. |
| Sign-in says "Invalid username or password" for the right password | 5 failed attempts lock an account for 15 minutes; `python -m datahub_ai users set-password <user>` resets it. |
| `npm run test:e2e` cannot launch the browser | Run `npx playwright install chromium` once. |
| API refuses to start: `Invalid or missing configuration: OLLAMA_URL` | It must point to this machine (127.0.0.1, localhost or host.docker.internal). Remote LLM endpoints are not supported. |
| "Write a summary" says the local LLM service is not reachable | Ollama is not running or the model is not pulled: `docker start datahub-ollama`, `docker exec datahub-ollama ollama list`. |
