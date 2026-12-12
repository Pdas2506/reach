# REACH – Intelligent Code Impact Analysis Tool

REACH is a static code impact analysis tool for Python repositories. It inspects changes between Git commits/branches or GitHub Pull Requests using Python's `ast` module and NetworkX dependency graphs, explaining which functions, classes, files, web routes, background jobs, and tests may be affected—and why.

---

## Features

- **Local Git & GitHub Pull Request Analysis:** Compare local Git commits/branches (`HEAD~1` vs `HEAD`, branch names, or commit SHAs) or analyze public/authenticated GitHub Pull Requests via REST API.
- **Revision-Isolated AST Parsing:** Reads Python source trees directly from the selected Git revisions (`git cat-file --batch` / snapshot archives), never executing analyzed repository code and isolating historical comparisons from uncommitted local edits.
- **Function & Class Change Detection:** Identifies added, modified, and deleted functions (`def` / `async def`) and classes, including historical base-revision symbol nodes for deleted code.
- **Multi-File Dependency Graph:** Builds a NetworkX call & inheritance graph resolving same-file calls, absolute imports, relative imports, `src/` layouts, and `__init__.py` package re-exports.
- **Direct & Indirect Impact Analysis:** Separates application functions (`affected_application_functions`) from runnable `test_*` functions (`affected_test_functions`) while distinguishing test fixtures/helpers.
- **Web Routes & Deduplicated Background Jobs:** Detects FastAPI/Flask route decorators (`@app.get`, `@router.post`, `@app.route`) and deduplicated background/scheduled tasks (`@shared_task`, `@task`, `@scheduled_job`, `add_task`, `delay`, `apply_async`, `enqueue`) with registration and dispatch context.
- **Static Test Reachability & Gap Detection:** Lists `test_*` functions statically connected to changed code and highlights changed functions with no detected static test connection (explicitly avoiding misleading runtime coverage claims).
- **Explainable Paths & Interactive UI:** Dark-first React + Vite dashboard with zoom/pan/fit SVG graph, search & filtering, dependency evidence, copyable PR review comments, and downloadable sanitized Markdown reports.
- **Hardened Local & Public Modes:** Separate `local` and `public` runtime configurations with non-root container deployment, rate limiting, SSRF/zip-bomb protections, and no arbitrary host filesystem access in `public` mode.

---

## Architecture

See [ARCHITECTURE.md](./ARCHITECTURE.md) for detailed component diagrams, mode separation, and module responsibilities.

```mermaid
flowchart LR
    UI["React + Vite Dashboard<br/>(frontend/)"] -->|REST JSON| API["FastAPI Backend<br/>(reach/api.py)"]
    API --> SEC["Mode & Path Guards<br/>(reach/security.py, reach/config.py)"]
    API --> GIT["Bounded Git Diff & Tree<br/>(reach/git_diff.py)"]
    API --> GH["SSRF-Safe GitHub Client<br/>(reach/github_client.py)"]
    GIT --> AST["Safe AST Analyzer<br/>(reach/analyzer.py)"]
    GH --> AST
    AST --> GRAPH["NetworkX Graph<br/>(reach/graph.py)"]
    GRAPH --> IMPACT["Impact Engine<br/>(reach/impact.py)"]
    IMPACT --> REPORT["Sanitized Markdown<br/>(reach/report.py)"]
    REPORT --> API
```

---

## Technology Stack

- **Backend:** Python 3.12+, FastAPI, Uvicorn, Pydantic v2
- **Static Analysis & Graph:** Python built-in `ast`, NetworkX
- **Version Control & API:** Git CLI (`subprocess` without shell), `httpx`
- **Frontend:** React 19, Vite 6
- **Testing & CI:** Pytest, FastAPI `TestClient`, Vitest, React Testing Library, GitHub Actions

---

## Local Development Setup

### Prerequisites
- Python 3.11+ (tested on Python 3.12.10)
- Git
- Node.js 18+ (tested on Node 20+)

### 1. Configure Environment
```powershell
Copy-Item .env.example .env
```
Edit `.env` as needed (for example setting `REACH_ALLOWED_ROOTS` or an optional `GITHUB_TOKEN`). Never commit `.env`.

### 2. Install & Run Backend
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn reach.api:app --reload
```
- Backend API: `http://127.0.0.1:8000`
- Swagger UI: `http://127.0.0.1:8000/docs`

### 3. Install & Run Frontend
```powershell
npm --prefix frontend install
npm --prefix frontend run dev
```
- Dashboard URL: `http://localhost:5173`
- *(Custom backend port: set `VITE_API_BASE_URL` in `frontend/.env` using `frontend/.env.example`.)*

### 4. Recreate the Demo Repository (Optional)
Anyone cloning REACH can generate an isolated two-commit sample repository (`reach-demo/`, ignored by Git) to try **Run Demo Analysis** locally:
```powershell
.\.venv\Scripts\python.exe -m scripts.create_demo_repo
```
Pass `--target <path>` to place it elsewhere or `--force` to regenerate it.

---

## Public Demo & Container Deployment

REACH provides a production-ready multi-stage [Dockerfile](./Dockerfile) configured with `REACH_MODE=public`, `REACH_SERVE_STATIC=true`, non-root user execution, rate limiting, and built-in health checks.

```bash
docker build -t reach:latest .
docker run -p 8000:8000 \
  -e REACH_MODE=public \
  -e REACH_SERVE_STATIC=true \
  -e REACH_RATE_LIMIT_PER_MINUTE=60 \
  -e REACH_TRUST_PROXY=true \
  -e GITHUB_TOKEN="<optional_token>" \
  reach:latest
```

### Environment Variables

| Variable | Default (`local`) | Purpose |
|---|---|---|
| `REACH_MODE` | `local` | `local` enables permitted local Git analysis; `public` blocks arbitrary host filesystem paths (`403`) |
| `REACH_ALLOWED_ROOTS` | CWD | Permitted directory roots in `local` mode |
| `REACH_PUBLIC_DEMO_REPO` | unset | Optional read-only demo repo exposed strictly as `demo://reach-demo` in `public` mode |
| `REACH_CORS_ORIGINS` | `localhost:3000,5173` | Explicit CORS origin allowlist (wildcards ignored) |
| `REACH_RATE_LIMIT_PER_MINUTE` | `0` (`60` in `public`) | Per-IP sliding-window limit for analysis/GitHub endpoints |
| `REACH_TRUST_PROXY` | `false` | Trust `X-Forwarded-For` behind a reverse proxy |
| `REACH_SERVE_STATIC` | `false` | Serve built `frontend/dist` directly from FastAPI |
| `REACH_MAX_FILE_BYTES` | `1048576` | Max bytes per parsed Python file |
| `REACH_MAX_REPO_FILES` | `500` | Max Python files analyzed in a local revision tree |
| `REACH_GIT_TIMEOUT_SECONDS` | `20` | Timeout per Git CLI subprocess |
| `REACH_MAX_GIT_OUTPUT_BYTES` | `16777216` | Max stdout bytes accepted per Git subprocess |
| `GITHUB_TOKEN` | unset | Optional GitHub API token (recommended for higher rate limits) |

---

## Real-World Benchmarks

Measured on cloned public Python repositories (`ast.parse` only, zero code execution)—see [BENCHMARKS.md](./BENCHMARKS.md) for methodology, verified call paths, and accuracy findings:

| Repository | Python Files | Functions | Classes | Graph Nodes | Graph Edges | Time (s) | Peak Memory (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `pallets/itsdangerous` (`7f4dcf8`) | 15 | 116 | 29 | 123 | 105 | 0.9174 | 1.363 |
| `encode/httpx` (`89599a9`, PR #3442) | 60 | 1,134 | 107 | 1,069 | 1,815 | 6.0289 | 4.972 |
| `pallets/flask` (`7203fea`) | 83 | 1,461 | 160 | 1,318 | 799 | 6.8751 | 7.868 |

---

## Example Analysis Report

Generated by REACH using repository-relative paths only:

```markdown
# REACH Code Impact Analysis Report

- **Repository:** `reach-demo`
- **Comparison:** `HEAD~1` -> `HEAD`

## Summary
- **Changed files:** 2
- **Changed functions:** 3 (1 added, 1 modified, 1 deleted)
- **Changed classes:** 1 (0 added, 1 modified, 0 deleted)
- **Affected application functions:** 3
- **Affected web routes:** 1
- **Unique affected background jobs:** 1
- **Static test reachability (connected tests):** 2
- **Changed functions with no detected static test connection:** 1

## Affected Web Routes
- **POST `/checkout`** — `api.py::checkout_endpoint` (line 8)

## Affected Background Jobs
- **`jobs.py::send_receipt_email`** (registered via `@shared_task`, line 4; dispatched from `api.py::checkout_endpoint` via `add_task()`)

## Static Test Reachability & Gaps
### Statically Connected Tests
- `tests/test_api.py::test_checkout_endpoint`
- `tests/test_pricing.py::test_calculate_tax`
### Changed Functions With No Detected Static Test Connection
- `pricing.py::apply_loyalty_discount`

## Why Each Element Was Included
- **`api.py::checkout_endpoint`** (`static_call`): Static call path: api.py::checkout_endpoint -> services.py::build_invoice -> pricing.py::calculate_tax
- **`audit.py`** (`heuristic_import`): File-level import heuristic: 'audit.py' imports pricing.py.
```

---

## Dashboard Views

The React dashboard (`frontend/`) provides five interactive tabs once an analysis completes:
- **Overview:** Summary metrics, impacted routes, deduplicated background jobs, and recommended review actions.
- **Changed Symbols:** Filterable added, modified, and deleted functions and classes with downstream callers.
- **Impact Graph:** Interactive SVG graph supporting zoom, pan, fit-to-view, node selection, deleted historical nodes, class nodes, and dependency evidence.
- **Tests:** Statically connected `test_*` functions vs. changed functions with no detected static test connection.
- **Review Report:** Rendered Markdown preview, raw Markdown export, downloadable `.md` report, and one-click GitHub PR review comment copy.

### Overview & Target Revision Scope
![REACH Overview Dashboard](./docs/screenshots/overview.png)

### Interactive Dependency Graph (Added, Modified, Deleted & Class Nodes)
![REACH Interactive Dependency Graph](./docs/screenshots/impact-graph.png)

### Rendered Impact Report & PR Comment Export
![REACH Review Report Export](./docs/screenshots/review-report.png)

---

## Testing Instructions

Run the backend unit, integration, and security regression suite:
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

Run frontend unit tests and production build verification:
```powershell
npm --prefix frontend test
npm --prefix frontend run build
```

---

## Security & Known Limitations

- Security architecture, threat model, and reporting guidelines are documented in [SECURITY.md](./SECURITY.md).
- **Static AST Analysis Only:** Dynamic dispatch (`getattr`, runtime dependency injection, monkey-patching, class-body expressions like `staticmethod(fn)`) is not resolved without type inference.
- **Static Test Reachability vs. Coverage:** Connected `test_*` functions indicate static AST call reachability, not runtime test execution or branch coverage.
- **Same-File Method Name Collisions:** Node IDs currently use `file_path::symbol_name`, so identically named methods in two classes within one file share a node key.
- **No Persistent Storage Yet:** Reports are generated on demand as JSON/Markdown rather than persisted in SQLite.

---

## License

Released under the [MIT License](./LICENSE).
