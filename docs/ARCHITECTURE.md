# CodeOracle architecture

## Layers

1. Ingestion layer
   - repository scanning
   - parser integration for Python, JavaScript, TypeScript, and Java
   - AST and symbol extraction

2. Dependency graph layer
   - directed graph of files, functions, classes, and external services
   - node metadata: complexity, ownership, modified date, churn, coverage
   - temporal snapshots per commit

3. External boundary layer
   - API and SDK detection
   - OpenAPI and contract tracking
   - dependency version monitoring

4. Defect intelligence layer
   - defect records with cause classification
   - commit linkage using SZZ-inspired logic
   - historical issue learning

5. Predictive layer
   - feature extraction per commit
   - risk scoring for merge requests
   - independent internal vs external defect models

6. Visualization layer
   - local web dashboard
   - zoom by system/module/file
   - temporal slider and metric overlays
   - external boundary highlight

## Current scaffold

The repository now contains the initial application shell:

- `backend/app` with FastAPI entry points and service stubs
- `frontend/src` with a dashboard mockup based on the product vision
- `docker-compose.yml` for local orchestration

## Next planned implementation steps

- replace stubs with Tree-sitter parser modules
- persist graph snapshots in SQLite
- add external dependency detection service
- add ML feature extraction pipeline
- connect frontend graph to API endpoints
