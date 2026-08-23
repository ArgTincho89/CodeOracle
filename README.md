# CodeOracle

CodeOracle is a local-first software quality and dependency analysis tool for code repositories. It indexes a repo, builds a dependency graph, detects external libraries and API usage, estimates risk, and keeps a local history of repo changes.

## What this repo is for

This project is designed to be cloned from GitHub, installed on any machine, and used with multiple local repositories. Each project can be selected individually from a project registry and analyzed locally without sending source code to external services.

## Repository layout

- `backend/` — FastAPI backend for repository indexing, graph building, and risk analysis.
- `frontend/` — React + Vite dashboard UI.
- `docs/` — architecture and design notes.
- `data/` — local persistent app data for project metadata and SQLite storage.
- `docker-compose.yml` — optional local containerized start for the app.
- `start-dev.ps1` / `start-dev.sh` — one-command local startup scripts.

## Quick start

### 1) Clone

```bash
git clone https://github.com/<your-user>/CodeOracle.git
cd CodeOracle
```

### 2) Install backend dependencies

Windows PowerShell:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

macOS/Linux:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3) Install frontend dependencies

```bash
cd frontend
npm install
```

### 4) Start the app

Windows:

```powershell
cd ..
.\start-dev.ps1
```

macOS/Linux:

```bash
chmod +x start-dev.sh
./start-dev.sh
```

Then open:

- Frontend: http://localhost:5173
- Backend: http://localhost:8000/health

For the complete local pilot workflow, including safe repository roots, multi-project setup, profiles, history backfill, artifact interpretation, defects, SZZ candidates, and troubleshooting, see [`docs/PILOT_GUIDE.md`](docs/PILOT_GUIDE.md).

## Multi-project workflow

CodeOracle is designed to support several repositories at the same time:

- each repo is stored as a project entry
- a project has a local path, name, branch, and last analyzed state
- the user can switch between projects from the dashboard
- each project keeps its own analysis history and risk signals

This is the intended operating model for local tracking:

1. Add project
2. Select project from registry
3. Analyze repo
4. Store snapshot + graph + risk summary
5. Watch for subsequent changes
6. Compare new data against the last snapshot

## How per-project change tracking works

The intended tracking flow for each active project is:

1. The app records project metadata in local storage.
2. Periodically it checks whether the project repo has changed.
3. It reads the repo state and captures a commit snapshot.
4. It compares the new snapshot with the previous one.
5. It reindexes only the affected files and updates the dependency graph.
6. It recalculates risk signals and stores the new analysis result.
7. The user can then browse the project history and see which files changed and how risk evolved.

The architecture is designed so each project has its own timeline:

- `project_id`
- `repo_path`
- `branch`
- `current_commit`
- `last_analyzed_at`
- `snapshot_history`
- `risk_score`
- `file_diffs`

## Notes for real-world use

- This project is intentionally local-first and privacy-preserving.
- It does not require external telemetry or hosted analysis.
- The data is meant to stay on the machine where the repo is analyzed.
- To use it on a second machine, just clone the repo, install dependencies, and add the same or different project folders.

## Current status

This repository contains the core working foundation for the product described in the design docs:

- FastAPI backend with repository analysis endpoints
- React dashboard shell with project analysis flow
- repo indexing and graph extraction
- external dependency detection
- risk estimation logic
- local-first architecture with SQLite/local persistence in mind

## Roadmap

Planned next steps for a production-ready version:

- proper project registry and multi-project selection UI
- per-project snapshot history and diff tracking
- commit-aware change monitoring
- configurable polling and repo watchers
- richer risk scoring and historical trend analysis
