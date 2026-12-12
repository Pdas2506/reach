# REACH – Intelligent Code Impact Analysis Tool

**Live Deployment:** https://reach-impact-analyzer.onrender.com  
**Status:** Live on Render Free Tier (Docker single-container deployment, CI verified on GitHub Actions)

REACH is a public-ready, multi-language static code impact analysis platform. Visitors can submit any **public GitHub repository URL** (comparing branches or commit SHAs) or **GitHub pull request URL** (including fork PRs) directly at https://reach-impact-analyzer.onrender.com—or run in `local` mode during desktop development—without ever executing analyzed repository code.

> **Render Free-Tier Cold Start Note:** Because REACH is hosted on Render's free web service tier, the container spins down after **15 minutes of inactivity**. The first request after idle may take **30–50 seconds** to wake up before responding normally.

---

## Features

- **Automatic Language Detection & Tiered Capabilities:** Scans target Git revisions to report detected languages, file counts, AST-supported languages (`Python`, `JavaScript`, `JSX`, `TypeScript`, `TSX`, `Java`), and file-diff-only formats (Markdown, YAML, JSON, SVG, WebP, C/C++/Go/Rust, etc.).
- **Public GitHub Repository Comparison:** Paste any public `https://github.com/owner/repo` URL (including documentation or asset-heavy repositories), inspect language compatibility and branches automatically, select base/target revisions, and run isolated impact analysis.
- **Universal File-Level Diff Reporting:** Every valid Git repository receives structured per-file diff results (`language`, `status`, analysis tier, line counts, and binary file support) even when no AST-supported files are present.
- **GitHub Pull Request Analysis (Including Fork PRs):** Paste a PR URL (`https://github.com/owner/repo/pull/123`) or browse open PRs; isolates fork revisions safely using `refs/pull/<pr>/head` and `merge-base`.
- **Modular AST Adapters (`ast` + Tree-sitter):** Parses Python (`ast.parse`) and JavaScript/JSX/TypeScript/TSX/Java (Tree-sitter) directly from Git objects (`git cat-file --batch`) with `--no-checkout`, never installing dependencies or executing target code.
- **Multi-Language Dependency Graph & Historical Deletions:** Builds a NetworkX call & class/type-inheritance graph resolving cross-file imports, barrel/package re-exports (`__init__.py`, `index.*`), Java packages, and historical base-revision deletions.
- **Routes, Background Jobs & Static Test Reachability:** Detects FastAPI/Flask, Express/Fastify, and Spring `@*Mapping` routes, deduplicates Python background jobs, separates application code from multi-language test suites (`test_*`, `test()`/`it()`, `@Test`), and surfaces changed symbols with no detected static test connection.
- **Interactive Dashboard & Exportable Reports:** Dark-first React + Vite UI with detected language badges, zoom/pan/fit SVG graph, filterable symbols, dependency evidence, copyable PR comments, and sanitized Markdown downloads.

---

## Architecture

See [ARCHITECTURE.md](./ARCHITECTURE.md) for mode separation, isolated clone pipeline details, and module inventory.

```mermaid
flowchart LR
    UI["React + Vite Dashboard<br/>(Repository Comparison & PR Analysis)"] -->|REST JSON| API["FastAPI Backend (reach/api.py)"]
    API --> CFG["Limits & Mode Guards<br/>(reach/config.py, reach/security.py)"]
    API --> GH["GitHub URL Validator & API<br/>(reach/github_client.py)"]
    API --> REMOTE["Isolated --no-checkout Clone<br/>(reach/remote_git.py)"]
    REMOTE --> AST["Modular Language Adapters<br/>(Python AST + Tree-sitter JS/TS/Java)<br/>(reach/languages/)"]
    AST --> GRAPH["NetworkX Graph<br/>(reach/graph.py)"]
    GRAPH --> IMPACT["Impact & Path Engine<br/>(reach/impact.py)"]
    IMPACT --> REPORT["Sanitized Markdown<br/>(reach/report.py)"]
    REPORT --> API
```

---

## Technology Stack

- **Backend:** Python 3.12+, FastAPI, Uvicorn, Pydantic v2
- **Static Analysis & Graph:** Python built-in `ast`, Tree-sitter (`tree-sitter`, `tree-sitter-javascript`, `tree-sitter-typescript`, `tree-sitter-java`), NetworkX
- **Version Control & API:** Hardened Git CLI (`--no-checkout`, non-interactive), `httpx`
- **Frontend:** React 19, Vite 6
- **Containerization & CI:** Multi-stage Docker (`node:20-alpine` + `python:3.12-slim`), GitHub Actions

---

## Supported Repositories & Language Capabilities

1. Open the live dashboard at **https://reach-impact-analyzer.onrender.com** (or run locally).
2. **Repository Comparison (default in public mode):**
   - Enter any public GitHub URL (for example `https://github.com/Pdas2506/reach`, `https://github.com/pallets/itsdangerous`, `https://github.com/sindresorhus/is`, or `https://github.com/monojitgoswami69/monojitgoswami69`).
   - Branches, recent commits, repository size, and detected language capabilities load automatically.
   - Choose base and target branches or commit SHAs and click **Analyze Repository**.
3. **Pull Request Analysis:**
   - Switch to **Pull Request Analysis**, paste a PR URL (for example `https://github.com/encode/httpx/pull/3442`), or browse open PRs and click **Analyze Pull Request**.

### Analysis Tiers by Language

| Language / Format | Analysis Tier | Extracted Signals & Dependencies |
|---|---|---|
| **Python** (`.py`) | `ast_and_graph` | Functions, classes, inheritance, imports (`src/`, `__init__.py` re-exports), calls, FastAPI/Flask routes, background jobs, `test_*` reachability |
| **JavaScript / JSX** (`.js`, `.mjs`, `.cjs`, `.jsx`) | `ast_and_graph` | Functions, classes, imports/re-exports/`require()`, calls, JSX `<Component />` references, Express/Fastify routes, Jest/Vitest `test()`/`it()` |
| **TypeScript / TSX** (`.ts`, `.mts`, `.cts`, `.tsx`) | `ast_and_graph` | Same as JS/JSX plus TS `interface` / `type` / `enum` extraction and TSX component resolution |
| **Java** (`.java`) | `ast_and_graph` | Classes/interfaces/enums/records, methods, packages & imports, calls/`new`, inheritance, Spring `@*Mapping` routes, JUnit `@Test` |
| **Other Files** (`.md`, `.yml`, `.json`, `.svg`, `.webp`, C/C++/Go/Rust, binaries, etc.) | `file_diff_only` | Language/type inventory, file status (`added`/`modified`/`deleted`), added/deleted line counts, and universal diff reporting |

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
uvicorn reach.api:app --reload --reload-dir reach
```
- Backend API: `http://127.0.0.1:8000`
- Swagger UI: `http://127.0.0.1:8000/docs`

### 3. Install & Run Frontend
```powershell
npm --prefix frontend install
npm --prefix frontend run dev
```
- Dashboard URL: `http://localhost:5173`

### 4. Create a Sample Local Git Repository (Optional, Local Dev Only)
```powershell
.\.venv\Scripts\python.exe -m scripts.create_demo_repo
```

---

## Public Production & Render Free-Tier Deployment

REACH deploys cleanly as a single container via [render.yaml](./render.yaml) (`plan: free`, `runtime: docker`) and [Dockerfile](./Dockerfile), which builds the React bundle (`VITE_API_BASE_URL=""`) and serves both the SPA and FastAPI backend (`REACH_MODE=public`, `REACH_SERVE_STATIC=true`, `REACH_TRUST_PROXY=true`) as a non-root user (`reach`) bound to `$PORT`.

- **Live URL:** https://reach-impact-analyzer.onrender.com (`/health` health check)
- **Render Free-Tier Behavior:** Services sleep after 15 minutes of inactivity (`30–50s` cold start on the next request) and run inside 512 MB RAM, so [render.yaml](./render.yaml) caps concurrent analyses at `2` and clone size at `100 MB`.
- **Optional GitHub Token:** Configuring a read-only public `GITHUB_TOKEN` in Render increases REST API quota from `60` to `5,000` req/hr (when exhausted, `/github/repo` falls back automatically to `git ls-remote`).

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

### Live Render Verification (`v0.2.0` — https://reach-impact-analyzer.onrender.com)

| Target | Mode | HTTP | Time (s) | Observed Result |
|---|---|---:|---:|---|
| `/health` & `/config` | Production Health | 200 | 0.48s | `mode: public`, `local_analysis_enabled: false`, security headers active |
| `Pdas2506/reach` (`main~1 -> main`) | Mixed (`Python` + `JSX` + `JS`) | 200 | 8.89s | `402` nodes, `579` edges, AST + `file_diff_only` |
| `pallets/itsdangerous` (`7f4dcf8~1 -> 7f4dcf8`) | Python + `RST` | 200 | 3.37s | `3` changed files, `2` affected app fn, `4` static tests |
| `sindresorhus/is` (`HEAD~5 -> HEAD`) | TypeScript | 200 | 4.57s | `38` changed fn, `6` affected app fn, `2` connected TS tests (`392` nodes / `332` edges) |
| `monojitgoswami69/monojitgoswami69` (`main~1 -> main`) | Docs/Assets Only | 200 | 4.32s | `45` changed files (`SVG`, `WebP`, `Markdown`, `YAML`) via universal file-level diff |
| `encode/httpx/pull/3442` | Pull Request | 200 | 16.33s | `2` changed files, `httpx/_transports/default.py::__init__`, `11` connected tests |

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
- **Language Coverage:** Full AST symbol & cross-file dependency graphs run on Python, JavaScript/JSX, TypeScript/TSX, and Java; all other languages, configs, docs, and binary assets receive universal file-level diff reporting (`file_diff_only`) until dedicated adapters are added.
- **Static AST Analysis Only:** Dynamic calls (`getattr`, runtime dependency injection, monkey-patching, class-body expressions like `staticmethod(fn)`), reflection, and cross-language FFI boundaries are not traced without type inference.
- **Static Test Reachability vs. Coverage:** Connected `test_*` functions indicate static AST call reachability, not runtime test execution or line coverage.
- **Shallow History Bounds:** Remote comparisons clone shallowly (`REACH_REMOTE_CLONE_DEPTH=50`) with one bounded deepen; very old historical commits without REST API resolution or shallow parents may require increasing `REACH_REMOTE_CLONE_DEPTH`.
- **Single-Worker Rate Limiting:** Built-in rate limiting and concurrency semaphores are in-memory (`--workers 1`).

---

## License

Released under the [MIT License](./LICENSE).
