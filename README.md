# REACH – Intelligent Code Impact Analysis Tool

[![REACH CI](https://github.com/Pdas2506/reach/actions/workflows/ci.yml/badge.svg)](https://github.com/Pdas2506/reach/actions/workflows/ci.yml)
[![Release](https://img.shields.io/badge/release-v0.2.0-6366f1.svg)](https://github.com/Pdas2506/reach/releases/tag/v0.2.0)
[![Live App](https://img.shields.io/badge/live-Render%20Deployment-10b981.svg)](https://reach-impact-analyzer.onrender.com)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](./LICENSE)

**Live Application:** https://reach-impact-analyzer.onrender.com  
**Source Repository:** https://github.com/Pdas2506/reach

REACH is an explainable, multi-language static code impact analysis platform built with FastAPI, React, Python `ast`, Tree-sitter, NetworkX, and hardened Git CLI isolation. Visitors can submit any **public GitHub repository URL** (comparing branches or commit SHAs) or **GitHub pull request URL** (including fork PRs) directly in the browser—without executing a single line of untrusted repository code.

> **Render Free-Tier Cold Start Note:** REACH is hosted on Render's free web service tier (`plan: free` via [render.yaml](./render.yaml)). Because free instances spin down after **15 minutes of inactivity**, the first request after idle may take **30–50 seconds** to wake up before responding normally.

---

## Quick Start

### 1. Use the Live Web Application (Zero Install)
1. Open **https://reach-impact-analyzer.onrender.com**.
2. In **Repository Comparison**, paste any public GitHub URL (for example `https://github.com/Pdas2506/reach`, `https://github.com/pallets/itsdangerous`, `https://github.com/sindresorhus/is`, or `https://github.com/monojitgoswami69/monojitgoswami69`), pick base/target branches or commit SHAs, and click **Analyze Repository**.
3. Or switch to **Pull Request Analysis**, paste a PR URL (for example `https://github.com/encode/httpx/pull/3442`), and click **Analyze Pull Request**.

### 2. Run Locally (Development Mode)
Prerequisites: **Python 3.11+**, **Git**, and **Node.js 18+**.
```powershell
Copy-Item .env.example .env
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn reach.api:app --reload --reload-dir reach
```
In a second terminal:
```powershell
npm --prefix frontend install
npm --prefix frontend run dev
```
- **Dashboard:** `http://localhost:5173`
- **API & Swagger Docs:** `http://127.0.0.1:8000/docs`

### 3. Run the Production Docker Container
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

---

## Dashboard Screenshots

### Public Repository Comparison & Overview
![REACH Overview Dashboard](./docs/screenshots/overview.png)

### Interactive Dependency Graph (Added, Modified, Deleted & Class Nodes)
![REACH Interactive Dependency Graph](./docs/screenshots/impact-graph.png)

### Rendered Markdown Report & Copyable PR Comment
![REACH Review Report Export](./docs/screenshots/review-report.png)

---

## System Architecture

See [ARCHITECTURE.md](./ARCHITECTURE.md) for deployment mode separation, isolated clone flags, and full module inventory.

```mermaid
flowchart LR
    UI["React + Vite Dashboard<br/>(Repository Comparison & PR Analysis)"] -->|REST JSON| API["FastAPI Backend (reach/api.py)"]
    API --> CFG["Limits & Mode Guards<br/>(reach/config.py, reach/security.py)"]
    API --> GH["GitHub URL Validator & API<br/>(reach/github_client.py)"]
    API --> REMOTE["Isolated --no-checkout Clone<br/>(reach/remote_git.py)"]
    REMOTE --> AST["Modular Language Adapters<br/>(Python AST + Tree-sitter JS/TS/Java)<br/>(reach/languages/)"]
    AST --> GRAPH["NetworkX Call & Inheritance Graph<br/>(reach/graph.py)"]
    GRAPH --> IMPACT["Impact & Path Engine<br/>(reach/impact.py)"]
    IMPACT --> REPORT["Sanitized Markdown & PR Comment<br/>(reach/report.py)"]
    REPORT --> API
```

---

## Realistic Analysis Example (`encode/httpx` PR `#3442`)

When analyzing `https://github.com/encode/httpx/pull/3442` (`Fix verify=False, cert=... case.` modifying `httpx/_config.py::create_ssl_context`), REACH traces the static dependency graph across package re-exports (`httpx/__init__.py`) and outputs a structured review summary:

```markdown
### REACH Static Impact Review

**Changes:** 0 added, 1 modified, 0 deleted function(s) across 2 file(s).
**Languages:** Python (60, AST+Graph), Markdown (2, File Diff Only)
**Downstream Impact:** 1 application function(s), 0 route(s), 0 unique background job(s).

- **Static Test Reachability:** `tests/test_config.py::test_load_ssl_config` (plus 10 sibling SSL config tests)

**Key Dependency Paths:**
- `httpx/_transports/default.py::__init__` (`static_call`): Static call path: httpx/_transports/default.py::__init__ -> httpx/_config.py::create_ssl_context
- `tests/test_config.py::test_load_ssl_config` (`static_call`): Static call path: tests/test_config.py::test_load_ssl_config -> httpx/_config.py::create_ssl_context

_Note: Results reflect static AST call/import reachability only, not runtime execution or coverage._
```

---

## Supported Languages & Capabilities

| Language / Format | Analysis Tier | Extracted Signals & Dependencies |
|---|---|---|
| **Python** (`.py`) | `ast_and_graph` | Functions, classes, inheritance, imports (`src/`, `__init__.py` re-exports), calls, FastAPI/Flask routes, background jobs, `test_*` reachability |
| **JavaScript / JSX** (`.js`, `.mjs`, `.cjs`, `.jsx`) | `ast_and_graph` | Functions, classes, imports/re-exports/`require()`, calls, JSX `<Component />` tags, Express/Fastify routes, Jest/Vitest `test()`/`it()` |
| **TypeScript / TSX** (`.ts`, `.mts`, `.cts`, `.tsx`) | `ast_and_graph` | JS/JSX capabilities plus TS `interface` / `type` / `enum` extraction and TSX component resolution |
| **Java** (`.java`) | `ast_and_graph` | Classes/interfaces/enums/records, methods, packages & imports, calls/`new`, inheritance, Spring `@*Mapping` routes, JUnit `@Test` |
| **All Other Files** (`.md`, `.yml`, `.json`, `.svg`, `.webp`, C/C++/Go/Rust, binaries, etc.) | `file_diff_only` | Language/file-type inventory, status (`added`/`modified`/`deleted`), added/deleted line counts, universal diff reporting |

---

## Key Technical Engineering Decisions

1. **Pure Static Parsing (`ast.parse` + Tree-sitter) Over Importing Untrusted Code:** Public users submit arbitrary GitHub repositories. Executing `importlib`, `pip install`, or runtime test suites would create immediate remote-code-execution risk. REACH parses source blobs purely as text trees in memory.
2. **Hardened `--no-checkout` Git Clones & Batched `git cat-file --batch`:** Instead of checking out working trees (which risks `.gitattributes` smudge filters, hooks, or symlink escapes) or spawning O(N) `git show` subprocesses per changed file, REACH clones with `--no-checkout` and streams revision blobs through bounded `git cat-file --batch` calls—cutting changed-symbol detection on `Pdas2506/reach` (`main~1 -> main`, 37 files) from `7.67s` to `0.42s`.
3. **Explicit Edge Evidence & Separating Test Code from App Code:** REACH labels every dependency edge (`static_call`, `class_inheritance`, `class_instantiation`, `background_dispatch`, `heuristic_import`, or `historical_*`) and keeps test-suite fixtures/helpers separate from production application callers so metrics stay trustworthy.
4. **Honest Terminology (`Static Test Reachability`, Not Runtime Coverage):** REACH explicitly states when changed functions lack a static call path from tests without falsely claiming runtime code coverage.
5. **Dual Deployment Modes (`public` vs `local`) in One Codebase:** In `REACH_MODE=public`, host filesystem discovery returns `[]`, `/branches` and `/analyze` reject host paths with `HTTP 403`, and error strings redact host paths—preserving local desktop workflows strictly behind `REACH_MODE=local`.

---

## Verified Benchmarks & Live Render Validation

Full methodology, manual path audits, and observed limitations live in [BENCHMARKS.md](./BENCHMARKS.md).

### Offline / Local Benchmark Measurements (`ast.parse`, Zero Execution)

| Repository | `.py` Files | Functions | Classes | Graph Nodes | Graph Edges | AST Time (s) | Peak Memory (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `pallets/itsdangerous` (`7f4dcf8`) | 15 | 116 | 29 | 123 | 105 | 0.9174 | 1.363 |
| `encode/httpx` (`89599a9`, PR `#3442`) | 60 | 1,134 | 107 | 1,069 | 1,815 | 6.0289 | 4.972 |
| `pallets/flask` (`7203fea`) | 83 | 1,461 | 160 | 1,318 | 799 | 6.8751 | 7.868 |

### Live Render `v0.2.0` Production Verification (`https://reach-impact-analyzer.onrender.com`)

| Target | Mode | HTTP | Time (s) | Observed Result |
|---|---|---:|---:|---|
| `/health` & `/config` | Production Health | 200 | 0.48s | `mode: public`, `local_analysis_enabled: false`, security headers active |
| `Pdas2506/reach` (`main~1 -> main`) | Mixed (`Python` + `JSX` + `JS`) | 200 | 8.89s | `402` nodes, `579` edges, AST + `file_diff_only` |
| `pallets/itsdangerous` (`7f4dcf8~1 -> 7f4dcf8`) | Python + `RST` | 200 | 3.37s | `3` changed files, `2` affected app fn, `4` static tests |
| `sindresorhus/is` (`HEAD~5 -> HEAD`) | TypeScript | 200 | 4.57s | `38` changed fn, `6` affected app fn, `2` connected TS tests (`392` nodes / `332` edges) |
| `monojitgoswami69/monojitgoswami69` (`main~1 -> main`) | Docs/Assets Only | 200 | 4.32s | `45` changed files (`SVG`, `WebP`, `Markdown`, `YAML`) via universal file-level diff |
| `encode/httpx/pull/3442` | Pull Request | 200 | 16.33s | `2` changed files, `httpx/_transports/default.py::__init__`, `11` connected tests |

---

## Testing & Verification

```powershell
# Backend tests (114 passed)
.\.venv\Scripts\python.exe -m pytest -v

# Frontend tests (6 passed) and production build
npm --prefix frontend test -- --run
npm --prefix frontend run build
```

---

## Known Limitations & Environment Bounds

- **Static Analysis Scope:** Dynamic calls (`getattr`, runtime reflection, dependency injection containers, monkey-patching, class-body expressions like `staticmethod(fn)`), cross-language FFI boundaries, and dynamic imports are not resolved without type inference.
- **Static Test Reachability vs. Coverage:** Connected test symbols show static AST call reachability, not runtime test execution or line coverage.
- **Language Tiers:** AST + dependency graphs currently support Python, JavaScript, JSX, TypeScript, TSX, and Java; all other languages (C, C++, Go, Rust, config, docs, binaries) receive universal `file_diff_only` analysis.
- **Resource & History Caps:** Configured via [render.yaml](./render.yaml) (`2` concurrent analyses, `100 MB` clone/repo caps on Render Free's 512 MB RAM; `50` commit shallow depth with one bounded deepen; `60s` analysis deadline; `60 req/min` per-IP in-memory rate limit).
- **Render Cold Starts & Optional `GITHUB_TOKEN`:** Free-tier Render instances sleep after 15 minutes idle (`30–50s` cold start). Without `GITHUB_TOKEN`, unauthenticated GitHub REST calls share a 60 req/hr IP quota (branch listing automatically falls back to `git ls-remote`).

---

## Documentation & Portfolio Guides

- [ARCHITECTURE.md](./ARCHITECTURE.md) — System diagrams, `public` vs `local` mode isolation, and module inventory
- [BENCHMARKS.md](./BENCHMARKS.md) — Real-world benchmarks, manual dependency path validation, and bugs discovered/fixed
- [SECURITY.md](./SECURITY.md) — Threat model, SSRF/path/command-injection guards, and honest security bounds
- [INTERVIEW_GUIDE.md](./INTERVIEW_GUIDE.md) — Plain-English codebase walkthrough, design trade-offs, and 30 interview Q&As
- [DEMO_SCRIPT.md](./DEMO_SCRIPT.md) — 90-second live demonstration walkthrough

---

## License

Released under the [MIT License](./LICENSE).
