# CodeOracle pilot guide

This guide is the shortest reliable path for running a local CodeOracle pilot against one or more Git repositories. It describes the implemented API and dashboard behavior, including the boundaries that matter when interpreting results.

## Quick path

1. Install Python, Node.js, Git, and optionally Docker Desktop.
2. Put pilot repositories below an allowed root, or configure an explicit root before starting the backend.
3. Start CodeOracle and verify `http://localhost:8000/health`.
4. Register each repository with `POST /api/projects`.
5. Backfill history with `POST /api/projects/history/ingest?project_id=...`.
6. Create a `DEV`, `INT`, or `PRE` profile if the pilot needs a named profile.
7. Sync `HEAD`, run analysis artifacts for the resulting commit, and inspect the dashboard or API responses.

The dashboard's **Analyze project** button uses the current project's `HEAD`, the default profile, and the built-in `dependency-manifest` scanner. Named profiles and defect/SZZ workflows currently use the API directly.

## Installation

### Native startup

From the repository root:

Windows PowerShell:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
cd ..\frontend
npm install
cd ..
.\start-dev.ps1
```

macOS/Linux:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cd ../frontend
npm install
cd ..
./start-dev.sh
```

Open `http://localhost:5173`. The backend is `http://localhost:8000`; its health endpoint is `GET /health`.

### Docker startup

```bash
docker compose up
```

The compose file mounts the CodeOracle checkout at `/workspace`, exposes ports `8000` and `5173`, and allows repositories only below `/workspace/data/repos`. A repository elsewhere on the host is invisible to the containers unless it is explicitly mounted into the compose service and registered using its container path. Docker cannot access arbitrary host paths just because they exist on the host.

## Safe repository roots

Repository registration resolves the path and verifies that it is a Git repository. The `CODEORACLE_ALLOWED_REPOSITORY_ROOTS` allowlist is **opt-in**: when it is unset (the local-first default) any existing Git repo path is accepted; set it only when you want to restrict which paths the backend may point `git` at (e.g. a shared deployment). It is `os.pathsep`-separated and read at startup — restart the backend after changing it.

The checked-in `.env.example` contains:

```text
CODEORACLE_CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
CODEORACLE_ALLOWED_REPOSITORY_ROOTS=./data/repos
```

For native PowerShell, configure the root before starting the backend. Use a semicolon-separated list on Windows because the value is split using the platform path separator:

```powershell
$env:CODEORACLE_ALLOWED_REPOSITORY_ROOTS = "C:\pilot\repos;C:\Users\marti\OneDrive\Escritorio\Martin\IA\CodeOracle\data\repos"
```

On macOS/Linux:

```bash
export CODEORACLE_ALLOWED_REPOSITORY_ROOTS="$HOME/pilot/repos:$PWD/data/repos"
```

The current startup scripts do not load `.env` automatically. `CODEORACLE_BACKEND_URL`, `CODEORACLE_FRONTEND_URL`, `CODEORACLE_ENV`, and `CODEORACLE_DATA_DIR` appear in `.env.example` as project configuration examples, but the current backend `Settings` implementation only consumes `CODEORACLE_CORS_ORIGINS` and `CODEORACLE_ALLOWED_REPOSITORY_ROOTS`. The SQLite database remains under `data/codeoracle.db` by default.

## Register projects

Use the API when registering multiple projects because it accepts an explicit name. The response contains the `project_id` used by all later calls.

```powershell
$body = @{ name = "Orders"; repo_path = "C:\pilot\repos\orders" } | ConvertTo-Json
$orders = curl.exe -sS -X POST http://localhost:8000/api/projects `
  -H "Content-Type: application/json" -d $body | ConvertFrom-Json
$orders.project.project_id

$body = @{ name = "Payments"; repo_path = "C:\pilot\repos\payments" } | ConvertTo-Json
curl.exe -sS -X POST http://localhost:8000/api/projects `
  -H "Content-Type: application/json" -d $body
curl.exe -sS http://localhost:8000/api/projects
```

The same repository path updates its existing registry entry instead of creating a duplicate. The dashboard's **Guardar proyecto** button currently submits the fixed name `My project`; use the API for stable pilot names.

## Backfill history

Historical commits must be persisted before commit-scoped graph, analysis, features, risk, scanner, defect, or SZZ operations.

```powershell
$projectId = $orders.project.project_id
curl.exe -sS -X POST "http://localhost:8000/api/projects/history/ingest?project_id=$projectId&max_commits=200"
curl.exe -sS "http://localhost:8000/api/projects/history?project_id=$projectId&limit=200"
```

`max_commits` is capped at 500 by the API. For a larger history, use incremental sync in batches. Record a commit `sha` from the history response. The returned `commits_analyzed` count is persisted history, not a prediction or an artifact-completeness count.

## Select DEV, INT, or PRE

Profiles are project-scoped. Valid profile names are uppercase letters, digits, `_`, and `-`; the domain must be `DEV`, `INT`, or `PRE`. Create one profile per pilot context:

```powershell
$profile = @{
  name = "INT"
  domain = "INT"
  analysis_depth = "standard"
  scanner_selection = @{ "dependency-manifest" = "enabled" }
  analyzer_selection = @{ tree_sitter = "v1" }
  failure_policy = "partial"
  retention_policy = "retain"
  non_interactive = $true
} | ConvertTo-Json -Depth 5
curl.exe -sS -X POST "http://localhost:8000/api/projects/$projectId/analysis-profiles" `
  -H "Content-Type: application/json" -d $profile
curl.exe -sS "http://localhost:8000/api/projects/$projectId/analysis-profiles"
```

Repeat with `DEV` and `PRE` as needed. Pass `profile_name=INT` to analysis, features, risk, and scanner calls. Different profile configuration hashes produce separately persisted artifacts.

## Run current analysis

The dashboard runs this sequence for the selected project:

1. `POST /api/projects/history/sync?project_id=...&ref=HEAD&batch_size=50`
2. Poll `GET /api/projects/history/sync/status?project_id=...&ref=HEAD` until the state is `completed`.
3. Run analysis and graph for the returned `target_head`.
4. Run features, risk, and `dependency-manifest` scanner for that commit.

For a named profile, run the equivalent API calls explicitly:

```powershell
$sync = curl.exe -sS -X POST "http://localhost:8000/api/projects/history/sync?project_id=$projectId&ref=HEAD&batch_size=50" | ConvertFrom-Json
$sha = $sync.target_head

$analysis = @{ profile_name = "INT"; configuration = @{} } | ConvertTo-Json
curl.exe -sS -X POST "http://localhost:8000/api/projects/$projectId/commits/$sha/analysis" `
  -H "Content-Type: application/json" -d $analysis
curl.exe -sS -X POST "http://localhost:8000/api/projects/$projectId/commits/$sha/graph" `
  -H "Content-Type: application/json" -d '{"configuration":{}}'
curl.exe -sS -X POST "http://localhost:8000/api/projects/$projectId/commits/$sha/features?profile_name=INT"
curl.exe -sS -X POST "http://localhost:8000/api/projects/$projectId/commits/$sha/risk?profile_name=INT"
curl.exe -sS -X POST "http://localhost:8000/api/projects/$projectId/commits/$sha/scanner-runs" `
  -H "Content-Type: application/json" -d '{"tool_name":"dependency-manifest","profile_name":"INT","configuration":{}}'
```

All artifact calls are commit-scoped. `GET` versions retrieve persisted results; they do not create missing artifacts.

## Read results

Select the project and commit in the dashboard. Read the artifact status and completeness before interpreting values.

| Result | API endpoint | What to inspect |
|---|---|---|
| Commit and changed files | `GET /api/projects/{id}/commits/{sha}` | commit summary, parents, file status, additions, deletions, binary flag |
| Graph | `GET /api/projects/{id}/commits/{sha}/graph` | nodes, edges, `status`, `completeness`, and pagination fields |
| Analysis | `GET /api/projects/{id}/commits/{sha}/analysis` | parsed/failed files, `status`, `completeness`, and `files_has_more` |
| Features | `GET /api/projects/{id}/commits/{sha}/features` | values plus lineage and availability reasons |
| Risk | `GET /api/projects/{id}/commits/{sha}/risk` | ordinal score, category, dimensions, `data_completeness`, confidence, and `cold_start` |
| Scanner | `GET /api/projects/{id}/commits/{sha}/scanner-runs` | run status, tool, stderr/error, and normalized findings |

The graph is a persisted snapshot of files, functions, classes, and external nodes. The dashboard additionally groups and limits displayed modules. Use the API pagination fields for complete results. Compare two persisted snapshots with `GET /api/projects/{id}/commits/compare?base_sha=...&target_sha=...`.

Risk is an explainable baseline ordinal indicator (`score_kind: ordinal_baseline`), not a probability of failure. Treat `confidence` and `data_completeness` as evidence quality, not calibrated probability. A cold start is expected when there is no prior feature history and no confirmed defect evidence.

## Register a confirmed defect

Fixing commits must already exist in the project's persisted history. Include affected paths so later risk and feature calculations can associate the defect with changed files.

```powershell
$defect = @{
  title = "Orders can be created twice"
  description = "Duplicate submission is accepted by the create-order path."
  status = "open"
  severity = "high"
  categories = @("regression")
  environments = @("INT")
  source = "confirmed"
  confidence = 1.0
  fixing_commits = @($sha)
  affected_paths = @("src/orders.py")
  labels = @(@{ name = "confirmed"; source = "manual"; confirmed = $true })
} | ConvertTo-Json -Depth 6
$created = curl.exe -sS -X POST "http://localhost:8000/api/projects/$projectId/defects" `
  -H "Content-Type: application/json" -d $defect | ConvertFrom-Json
$created.id
curl.exe -sS "http://localhost:8000/api/projects/$projectId/defects"
```

Use `PATCH /api/projects/{id}/defects/{defect_id}` to correct severity, root cause, paths, or commit links. Keep `source` as `manual` or `confirmed` for the record to contribute to baseline risk evidence.

## Generate conservative SZZ candidates

Generate candidates after registering a defect with at least one fixing commit:

```powershell
$defectId = $created.id
curl.exe -sS -X POST "http://localhost:8000/api/projects/$projectId/defects/$defectId/candidates"
curl.exe -sS "http://localhost:8000/api/projects/$projectId/defects/$defectId/candidates"
```

The implemented algorithm is `szz-conservative-v1`. It examines deleted lines in a single-parent, non-revert fixing commit and uses `git blame` on the parent. Review `introducing_commit_sha`, path and line evidence, `status`, `confidence`, and `provenance` manually. `probable` candidates use confidence `0.85` when unambiguous; multiple blamed commits become `ambiguous` with confidence `0.5`. Skips are returned in `diagnostics` for binary, unsupported, add-only, rename/copy, revert, missing, or non-single-parent cases.

SZZ output is candidate evidence, not ground truth. Do not automatically label an introducing commit as the root cause.

## Incremental sync

After pulling or checking out new commits, run sync again:

```powershell
curl.exe -sS -X POST "http://localhost:8000/api/projects/history/sync?project_id=$projectId&ref=HEAD&batch_size=50"
curl.exe -sS "http://localhost:8000/api/projects/history/sync/status?project_id=$projectId&ref=HEAD"
```

Fast-forward sync processes only commits after the previously tracked ref and is idempotent. Re-run analysis artifacts for the new `target_head`; old commit snapshots remain scoped to their original SHA.

## Troubleshooting states

| State or symptom | Meaning | Action |
|---|---|---|
| `queued` / `running` | Sync or scanner work has started. | Poll the corresponding status/list endpoint. |
| `partial` | A sync batch or artifact has incomplete coverage. | Inspect `processed_commits`, file errors, or artifact completeness; retry with the same scope. |
| `failed` | Processing stopped with an error. | Read `error`/`stderr`, fix the repository or configuration, then retry. |
| `failed` with `rewind or force-push` | The tracked ref moved backwards or diverged. | Preserve the existing history, inspect the ref and project path, then use a new ref/project if the rewrite is intentional. |
| Graph/analysis/risk unavailable | The commit is not persisted or its prerequisite artifact is missing. | Ingest/sync first, then run graph and analysis before features and risk. |
| Scanner `unsupported` | The requested tool is not registered. | Use `dependency-manifest`; no other scanner adapter is currently built in. |
| Registration rejects the path | The path is missing, not Git, or outside allowed roots. | Use a Git repository below the configured root and restart the backend after changing environment variables. |
| Docker cannot see a repository | The host path is not in a container volume. | Place it under `data/repos` or add an explicit compose mount and use the container path. |

Do not delete the SQLite database to recover from a normal partial or failed run. First inspect the status response and retry. A ref rewind is intentionally non-destructive: the prior records remain available.

## Current limitations

- Risk is a heuristic, ordinal baseline score, not a probability or SLA.
- SZZ results are conservative candidate evidence and require human confirmation.
- There is no hosted telemetry, remote analysis service, or automatic upload; data is local to the configured SQLite/registry storage.
- Tree-sitter analysis currently covers Python, JavaScript, JSX, TypeScript, TSX, and Java. Other file types are not structurally parsed.
- External dependency detection currently scans Python, JavaScript, TypeScript, TSX, and Java using library hints and simple HTTP/API patterns; it is not a complete dependency or security scanner.
- The only built-in scanner tool is `dependency-manifest`, which reports detected external dependencies and `requirements.txt`, `package.json`, and `pyproject.toml` manifests.
- The dashboard is a local shell: profile selection, defect registration, SZZ review, and some pagination are API workflows.
- Docker cannot access arbitrary host paths unless they are mounted into the container.

## Validation commands

Run backend tests from `backend` with the virtual environment active:

```powershell
cd backend
python -m pytest
```

Build the frontend from `frontend`:

```powershell
cd frontend
npm run build
```

For a running pilot, also verify:

```powershell
curl.exe -sS http://localhost:8000/health
curl.exe -sS http://localhost:8000/api/projects
```

## Pilot observation checklist

- [ ] Record OS, Python, Node.js, Git, Docker (if used), and CodeOracle revision.
- [ ] Record native versus Docker startup and the configured repository root(s).
- [ ] Register at least two repositories and confirm project isolation.
- [ ] Record total Git commits, persisted commits, sync batch size, and elapsed backfill time per project.
- [ ] Run one `DEV`, one `INT`, or one `PRE` profile scenario and record configuration hashes.
- [ ] For a selected commit, record graph/analysis completeness and parsed versus failed files.
- [ ] Record feature availability reasons, risk score/category, cold-start flag, completeness, and confidence.
- [ ] Record scanner status, tool name/version, finding count, and any stderr/error.
- [ ] Register at least one confirmed defect with fixing commit and affected path.
- [ ] Generate SZZ candidates and record probable, ambiguous, and skipped counts; manually sample the evidence.
- [ ] Add a commit, run incremental sync, and confirm only new history is processed.
- [ ] Exercise a retry after a partial/failed artifact and record recovery time.
- [ ] If safe in a disposable clone, observe a ref rewind and confirm history is retained.

Useful pilot metrics are backfill throughput (commits/minute), analysis throughput (files/minute), artifact completeness, failure and retry rate, scanner finding review rate, SZZ candidate confirmation rate, and time from new `HEAD` to usable results.
