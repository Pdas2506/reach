# REACH – Intelligent Code Impact Analysis Tool

REACH is a public-ready static code impact analysis platform for Python repositories. Visitors can submit any **public GitHub repository URL** (comparing branches or commit SHAs) or **GitHub pull request URL** (including fork PRs) directly in the browser—or run in `local` mode during desktop development—without ever executing analyzed repository code.

---

## Features

- **Public GitHub Repository Comparison:** Paste any public `https://github.com/owner/repo` URL, inspect repository metadata & language support automatically, select base/target branches or commit SHAs, and run isolated impact analysis.
- **GitHub Pull Request Analysis (Including Fork PRs):** Paste a PR URL (`https://github.com/owner/repo/pull/123`) or browse open PRs; isolates fork revisions safely using `refs/pull/<pr>/head` and `merge-base`.
- **Optional Local Development Mode:** Supports analyzing local Git repositories inside `REACH_ALLOWED_ROOTS` when `REACH_MODE=local`, while hiding local filesystem controls completely in `REACH_MODE=public`.
- **Revision-Isolated AST Parsing:** Clones with `--no-checkout` into per-request temporary directories, reads `.py` blobs directly from Git objects (`git cat-file --batch`), never installs dependencies or executes target code, and cleans up after success or failure.
- **Function, Class & Historical Deletion Support:** Identifies added, modified, and deleted functions (`def` / `async def`) and classes, including historical base-revision nodes for deleted code.
- **Multi-File Dependency Graph:** Builds a NetworkX call & inheritance graph resolving same-file calls, absolute imports, relative imports, `src/` layouts, and `__init__.py` package re-exports (`static_call` vs. `heuristic_import`).
- **Routes, Background Jobs & Static Test Reachability:** Detects FastAPI/Flask route decorators (`@app.get`, `@router.post`, `@app.route`), deduplicates background jobs (`@shared_task`, `@task`, `add_task()`, `delay()`, `apply_async()`, `enqueue()`), separates application symbols from runnable tests, and flags changed functions with no detected static test connection.
- **Interactive Dashboard & Exportable Reports:** Dark-first React + Vite UI with zoom/pan/fit SVG graph, filterable symbols, dependency evidence, copyable PR comments, and sanitized Markdown downloads, plus an optional **Try Demo** button.

---

## Architecture

See [ARCHITECTURE.md](./ARCHITECTURE.md) for mode separation, isolated clone pipeline details, and module inventory.

```mermaid
flowchart LR
    UI["React + Vite Dashboard<br/>(Repository Comparison & PR Analysis)"] -->|REST JSON| API["FastAPI Backend (reach/api.py)"]
    API --> CFG["Limits & Mode Guards<br/>(reach/config.py, reach/security.py)"]
    API --> GH["GitHub URL Validator & API<br/>(reach/github_client.py)"]
    API --> REMOTE["Isolated --no-checkout Clone<br/>(reach/remote_git.py)"]
    REMOTE --> AST["Safe AST Analyzer (ast.parse)<br/>(reach/analyzer.py)"]
    AST --> GRAPH["NetworkX Graph<br/>(reach/graph.py)"]
    GRAPH --> IMPACT["Impact & Path Engine<br/>(reach/impact.py)"]
    IMPACT --> REPORT["Sanitized Markdown<br/>(reach/report.py)"]
    REPORT --> API
```

---

## Technology Stack

- **Backend:** Python 3.12+, FastAPI, Uvicorn, Pydantic v2
- **Static Analysis & Graph:** Python built-in `ast`, NetworkX
- **Version Control & API:** Hardened Git CLI (`--no-checkout`, non-interactive), `httpx`
- **Frontend:** React 19, Vite 6
- **Containerization & CI:** Multi-stage Docker (`node:20-alpine` + `python:3.12-slim`), GitHub Actions

---

## Supported Repositories & Public Usage

1. Open the REACH web dashboard.
2. **Repository Comparison (default in public mode):**
   - Enter a public GitHub URL (for example `https://github.com/pallets/itsdangerous`).
   - Branches, recent commits, repository size, and language compatibility load automatically.
   - Choose base and target branches or commit SHAs and click **Analyze Repository**.
3. **Pull Request Analysis:**
   - Switch to **Pull Request Analysis**, paste a PR URL (for example `https://github.com/encode/httpx/pull/3442`), or browse open PRs and click **Analyze Pull Request**.
4. **Try Demo:** Click **Try Demo** in the header at any time to run a genuine non-hardcoded analysis on the bundled read-only demo repository (`demo://reach-demo`) or reference Python target.

> **Language Support:** REACH initially analyzes **Python (`.py`)** repositories only. Repositories containing zero Python files return a clear `422 Unsupported repository language` explanation; mixed-language repositories analyze Python files and note skipped non-Python diffs.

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
Edit `.env` if needed (for example setting `REACH_ALLOWED_ROOTS` or `GITHUB_TOKEN`). Never commit `.env`.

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

### 4. Recreate the Local Demo Repository (Optional)
```powershell
.\.venv\Scripts\python.exe -m scripts.create_demo_repo
```

---

## Public Production & Free-Tier Deployment

The multi-stage [Dockerfile](./Dockerfile) builds the React bundle and serves it directly through FastAPI (`REACH_MODE=public`, `REACH_SERVE_STATIC=true`) as a non-root user (`reach`), binding automatically to `$PORT` (`8000` default) for platforms like **Render**, **Fly.io**, or **Google Cloud Run**.

```bash
docker build -t reach:latest .
docker run -p 8000:8000 \
  -e REACH_MODE=public \
  -e REACH_SERVE_STATIC=true \
  -e REACH_TRUST_PROXY=true \
  -e REACH_RATE_LIMIT_PER_MINUTE=60 \
  -e GITHUB_TOKEN="<optional_read_only_token>" \
  reach:latest
```

### Key Environment Variables & Resource Limits

| Variable | Public Default | Purpose |
|---|---|---|
| `REACH_MODE` | `public` (`local` dev) | Hides local FS UI and blocks arbitrary host paths (`403`) |
| `REACH_SERVE_STATIC` | `true` (Docker) | Serves built `frontend/dist` directly from FastAPI |
| `REACH_PUBLIC_DEMO_REPO` | `/app/demo-repo` | Masked read-only demo target (`demo://reach-demo`) |
| `REACH_RATE_LIMIT_PER_MINUTE` | `60` (`0` dev) | Per-IP sliding-window request rate limit (`429`) |
| `REACH_TRUST_PROXY` | `false` | Honor `X-Forwarded-For` behind reverse proxy HTTPS termination |
| `REACH_MAX_CONCURRENT_ANALYSES` | `4` | Max simultaneous remote analyses (`503` + `Retry-After`) |
| `REACH_MAX_REPO_SIZE_KB` | `150000` | Max GitHub repository metadata size (~150 MB) |
| `REACH_MAX_CLONE_BYTES` | `157286400` | Max isolated temp clone disk size (150 MB) |
| `REACH_CLONE_TIMEOUT_SECONDS` | `45` | Max runtime per remote Git clone/fetch |
| `REACH_ANALYSIS_TIMEOUT_SECONDS` | `60` | Total remote analysis timeout budget |
| `REACH_MAX_REPO_FILES` | `500` | Max `.py` files analyzed in one revision |
| `REACH_MAX_FILE_BYTES` | `1048576` | Max bytes per Python source file (1 MB) |
| `GITHUB_TOKEN` | unset | Optional server-side token raising GitHub REST rate limits (`60` -> `5,000` req/hr) |

---

## Real-World Benchmarks & Live Public Validation

Measured against public Python repositories (`ast.parse` only, zero code execution)—see [BENCHMARKS.md](./BENCHMARKS.md) for methodology, verified paths, and live public endpoint timings:

| Repository | `.py` Files | Functions | Classes | Graph Nodes | Graph Edges | AST Time (s) | Remote E2E Time (s) | Peak Memory (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `pallets/itsdangerous` (`7f4dcf8`) | 15 | 116 | 29 | 123 | 105 | 0.9174 | 3.34 | 1.363 |
| `encode/httpx` (`89599a9`, PR `#3442`) | 60 | 1,134 | 107 | 1,069 | 1,815 | 6.0289 | 6.33 (repo) / 7.96 (PR) | 4.972 |
| `pallets/flask` (`7203fea`) | 83 | 1,461 | 160 | 1,318 | 799 | 6.8751 | 6.18 | 7.868 |

---

## Dashboard Views

### Public Repository Comparison (Default Public Experience)
![REACH Overview Dashboard](./docs/screenshots/overview.png)

### Interactive Dependency Graph (Added, Modified, Deleted & Class Nodes)
![REACH Interactive Dependency Graph](./docs/screenshots/impact-graph.png)

### Rendered Impact Report & PR Comment Export
![REACH Review Report Export](./docs/screenshots/review-report.png)

---

## Testing Instructions

Run all backend, security, and public-analysis tests:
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

- Detailed threat model and isolation boundaries are documented in [SECURITY.md](./SECURITY.md).
- **Python Scope:** Only Python (`.py`) repositories are supported; non-Python repos return a clear `422` message.
- **Static AST Analysis Only:** Dynamic calls (`getattr`, runtime dependency injection, monkey-patching, class-body expressions like `staticmethod(fn)`) are not traced without type inference.
- **Static Test Reachability vs. Coverage:** Connected `test_*` functions indicate static AST call reachability, not runtime test execution or line coverage.
- **Shallow History Bounds:** Remote comparisons clone shallowly (`REACH_REMOTE_CLONE_DEPTH=50`) with one bounded deepen; very old historical commits without REST API resolution or shallow parents may require increasing `REACH_REMOTE_CLONE_DEPTH`.
- **Single-Worker Rate Limiting:** Built-in rate limiting and concurrency semaphores are in-memory (`--workers 1`).

---

## License

Released under the [MIT License](./LICENSE).
