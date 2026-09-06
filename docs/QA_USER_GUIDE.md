# QA Oracle — User Guide (for QA engineers)

QA Oracle tells you **what to test** after a code change: which functions changed,
which functions are transitively affected, how risky each change is, and a
ready-to-paste test plan.

## Opening the dashboard

1. Start the backend (`uvicorn app.main:app`) and the frontend (`npm run dev` in
   `frontend/`, default `http://localhost:5174`).
2. Open the app. In the top bar click **QA Oracle** to switch from the historical
   dashboard to the QA Oracle views. Click **← CodeOracle histórico** to go back.

## Running an impact analysis

1. Enter the **Project ID** (from `GET /api/projects`) and the **Branch** and
   **Baseline** (default `main`).
2. The **Impact Analysis** tab loads automatically:
   - the table lists every impacted function, which function calls it
     ("Called by"), the hop **distance** from the change, and a **confidence**
     score (`0.85^distance`, decayed further for compatible/deprecated changes);
   - use the **distance** and **confidence** sliders to focus on the high-signal
     rows; **Reset filters** clears them;
   - click a row to see its details in the right-hand panel.

## Reviewing test recommendations

Open the **Test Recommendations** tab.

- Each row is a recommended test: a **type** (`direct` = changed function,
  `transitive` = caller, `regression` = reachable from a breaking change,
  `external` = touches an external API), a **confidence**, a **priority**
  (high ≥ 80%, medium ≥ 50%), and an **effort** estimate.
- **Sort by** confidence / type / effort. Adjust **Min confidence** and toggle
  **Regression** / **External** to change what the backend returns.
- Click a row to expand its **scenarios** — concrete things to check.

### Exporting to Jira / a ticket

- **Copy as Markdown** puts the whole plan on your clipboard — paste it into a
  Jira description or a PR comment.
- **Download Markdown** saves `test-plan-<branch>-<date>.md`.

## Comparing environments

Open the **Environment Comparison** tab, enter a **From env** and **To env**
(branch names such as `INT` and `PRE`).

- Two summary cards show the change/impact counts per environment.
- The **risk badge** — GREEN / YELLOW / RED — is based on the average confidence
  of the merged plan. Click it to see the breaking / deprecation / external-API
  counts.
- The merged table highlights recommendations that are **new** in the target
  environment or whose confidence **changed**.

## Closing the learning loop

When a branch turns out to be a bug fix, open the **Learning Loop** tab, tick
**This branch is a bug fix**, add a reason, and **Save**. QA Oracle then raises
the defect count for every function the branch changed, which boosts their
confidence in future analyses.

The backend also auto-detects bug-fix branches from commit-message keywords
(`fix`, `bug`, `hotfix`, `patch`, `repair`); the manual toggle overrides that.

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| `404 feature disabled` | The relevant `FEATURE_QA_ORACLE_*` flag is off — ask ops. |
| `404 branch ref not found` | The branch/baseline name is wrong, or the repo isn't fetched. |
| Empty impact table | The dependency graph has no call edges for that project yet — build a graph snapshot first (`POST /api/projects/{id}/commits/{sha}/graph`). |
| `500 git backend error` | The project's repo path is unreachable from the server. |
| Recommendations look thin | Lower **Min confidence**, or the change was implementation-only (identical signatures are not flagged). |
