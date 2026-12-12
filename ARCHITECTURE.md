# REACH Architecture

REACH (**Intelligent Code Impact Analysis Tool**) is designed as a modular static-analysis pipeline that computes revision-isolated dependency impact without ever importing or executing target repository code.

---

## 1. High-Level System Architecture

```mermaid
flowchart LR
    UI["React + Vite Dashboard<br/>(frontend/src)"] -->|REST JSON| API["FastAPI Backend<br/>(reach/api.py)"]
    API --> CFG["Runtime Config<br/>(reach/config.py)"]
    API --> SEC["Path & Mode Guards<br/>(reach/security.py)"]
    API --> GIT["Git Diff & Revision Tree<br/>(reach/git_diff.py)"]
    API --> GH["GitHub PR Client<br/>(reach/github_client.py)"]
    GIT --> AST["AST Source Analyzer<br/>(reach/analyzer.py)"]
    GH --> AST
    AST --> GRAPH["NetworkX Call & Class Graph<br/>(reach/graph.py)"]
    GRAPH --> IMPACT["Impact & Path Engine<br/>(reach/impact.py)"]
    IMPACT --> REPORT["Markdown & PR Comment<br/>(reach/report.py)"]
    REPORT --> API
```

---

## 2. Deployment Modes (`local` vs `public`)

REACH separates developer desktop analysis from internet-exposed portfolio hosting through `REACH_MODE`:

```mermaid
flowchart TD
    REQ["Incoming Request (/repositories, /branches, /analyze, /github/*)"] --> RL["Per-IP Sliding-Window Rate Limiter"]
    RL --> MODE{"REACH_MODE"}
    MODE -->|local| LOCAL["Validate path inside REACH_ALLOWED_ROOTS<br/>Run bounded non-interactive Git CLI<br/>Serve local & GitHub PR modes"]
    MODE -->|public| PUB["Block arbitrary host filesystem paths (403)<br/>Allow optional demo://reach-demo alias only<br/>Redact host paths from error responses"]
```

- **Local Development Mode (`REACH_MODE=local`, default):**
  - Discovers Git repositories inside `REACH_ALLOWED_ROOTS` (defaulting to current working directory).
  - Supports comparing branches, tags, commit SHAs (`HEAD~1` vs `HEAD`), or working tree against a base commit.
  - Designed for interactive developer laptops with Vite dev server (`localhost:5173`) + Uvicorn (`127.0.0.1:8000`).
- **Public Demonstration Mode (`REACH_MODE=public`):**
  - Blocks all arbitrary local path enumeration and `/analyze` or `/branches` access (`HTTP 403`).
  - Optionally exposes a single pre-mounted read-only repository exclusively under the masked logical alias `demo://reach-demo` (`REACH_PUBLIC_DEMO_REPO`), never revealing server directory paths.
  - Enables per-IP rate limiting (`REACH_RATE_LIMIT_PER_MINUTE=60` default), strict host-path redaction in errors, and single-container static serving (`REACH_SERVE_STATIC=true`) from `frontend/dist`.

---

## 3. Revision-Isolated Analysis Pipeline

To prevent local uncommitted edits from polluting historical comparisons (`HEAD~1` vs `HEAD`), REACH reads Python blobs straight from the selected Git revisions:

1. **Diff Extraction (`reach/git_diff.py`):**
   - Validates refs (`validate_git_ref`) and runs `git diff -U0 <base_ref> <target_ref> --` with non-interactive flags (`GIT_TERMINAL_PROMPT=0`), `-c protocol.ext.allow=never`, and bounded subprocess timeout/output size.
   - Maps modified line hunks (`@@ -old +new @@`) onto AST function (`def`/`async def`) and `class` line ranges at `base_ref` and `target_ref`.
2. **AST Parsing (`reach/analyzer.py`):**
   - Reads `.py` blobs (`git cat-file --batch` for local commits or verified zipball/contents for GitHub PRs).
   - Parses via `ast.parse()` with file-byte (`REACH_MAX_FILE_BYTES`), file-count (`REACH_MAX_REPO_FILES`), and `RecursionError` limits.
   - Extracts functions, classes, class inheritance, module/relative imports, calls, HTTP route decorators, and background task decorators/dispatch calls (`@shared_task`, `@task`, `@scheduled_job`, `add_task`, `delay`, `apply_async`, `enqueue`).
3. **Graph Construction (`reach/graph.py`):**
   - Builds a directed `networkx.DiGraph` whose edges point from caller -> callee (`static_call`) or subclass -> base class (`class_inheritance`).
   - Resolves `src/` layouts (`src/pkg/...` -> `pkg...`), relative imports (`from .foo import bar`), and `__init__.py` package re-exports (`_propagate_package_reexports`).
   - Merges `base_ref` historical symbols cleanly for deleted functions and classes (`deleted` status) so callers of removed code still appear in the impact graph.
4. **Downstream Impact & Explainability (`reach/impact.py`):**
   - Walks reversed edges (`get_dependents`) to compute 1-hop (`direct`) and multi-hop (`indirect`) callers.
   - Separates application functions (`affected_application_functions`) from runnable tests (`affected_test_functions`) while distinguishing test fixtures/helpers inside `tests/`.
   - Identifies statically reachable routes, deduplicated background jobs (tracking both registration mechanisms and caller execution contexts), changed functions with no detected static test connection, and human-readable `dependency_paths`.
5. **Export & UI (`reach/report.py`, `frontend/src`):**
   - Produces sanitized Markdown reports and GitHub PR review comments using repository-relative paths only.
   - Displays summary cards, searchable symbol lists, interactive zoom/pan SVG dependency graph, test reachability breakdown, and copy/download Markdown views in the React dashboard.

---

## 4. Module Inventory

| Module | Responsibility |
|---|---|
| `reach/config.py` | Centralized environment configuration (`local` / `public` mode, limits, CORS, timeouts, static serving) |
| `reach/security.py` | Permitted root checks, `public` mode filesystem isolation, symlink escape & traversal path validation |
| `reach/analyzer.py` | Safe AST parsing (`ast.parse` only), symbol/call/route/job extraction, file & repo size guards |
| `reach/graph.py` | NetworkX dependency graph builder, import & `src/`/`__init__.py` resolution |
| `reach/git_diff.py` | Bounded Git subprocess wrapper, hunk parsing, revision-isolated `cat-file --batch` AST analysis |
| `reach/impact.py` | Upstream caller traversal, test/app separation, historical deleted symbols, explainable dependency paths |
| `reach/github_client.py` | GitHub PR API client, SSRF-safe archive download (`codeload`/`zipball`), zip-bomb guards |
| `reach/report.py` | Sanitized Markdown report and PR review comment formatter |
| `reach/schemas.py` | Pydantic v2 request/response schemas and OpenAPI validation |
| `reach/api.py` | FastAPI app factory, security headers, CORS, sliding-window rate limiter, SPA static mount |
| `frontend/src/` | React 19 + Vite dashboard (`AnalysisForm`, `OverviewTab`, `ChangedSymbolsTab`, `DependencyGraph`, `TestsTab`, `ReportPreview`) |
