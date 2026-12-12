# REACH Architecture

REACH (**Intelligent Code Impact Analysis Tool**) is designed as a modular static-analysis pipeline supporting both **public multi-user GitHub repository/PR analysis** and **local development analysis** without ever importing, installing, or executing target repository code.

---

## 1. High-Level System Architecture

```mermaid
flowchart LR
    UI["React + Vite Dashboard<br/>(frontend/src)"] -->|REST JSON| API["FastAPI Backend<br/>(reach/api.py)"]
    API --> CFG["Runtime Config & Limits<br/>(reach/config.py)"]
    API --> SEC["Mode & Path Guards<br/>(reach/security.py)"]
    API --> GH["GitHub URL & API Client<br/>(reach/github_client.py)"]
    API --> REMOTE["Hardened Remote Git Runner<br/>(reach/remote_git.py)"]
    API --> GIT["Local Git Diff & Tree<br/>(reach/git_diff.py)"]
    GH --> REMOTE
    REMOTE --> GIT
    GIT --> AST["Modular Language Adapters<br/>(reach/languages/)"]
    GH --> AST
    AST --> GRAPH["NetworkX Call & Class Graph<br/>(reach/graph.py)"]
    GRAPH --> IMPACT["Impact & Path Engine<br/>(reach/impact.py)"]
    IMPACT --> REPORT["Sanitized Markdown & PR Comment<br/>(reach/report.py)"]
    REPORT --> API
```

---

## 2. Deployment Modes (`public` vs `local`)

REACH separates internet-facing multi-user hosting (`REACH_MODE=public`) from desktop development (`REACH_MODE=local`):

```mermaid
flowchart TD
    REQ["Incoming Request"] --> RL["Per-IP Rate Limiter + Concurrency Semaphore"]
    RL --> MODE{"REACH_MODE"}
    MODE -->|public| PUB["Hide local filesystem UI & block local paths (403)<br/>Allow https://github.com/owner/repo & PR URLs<br/>Clone --no-checkout into per-request temp dir<br/>Optional demo://reach-demo via REACH_PUBLIC_DEMO_REPO"]
    MODE -->|local| LOCAL["Permit REACH_ALLOWED_ROOTS local Git repos<br/>Also enable GitHub Repository Comparison & PR mode"]
```

- **Public Multi-User Mode (`REACH_MODE=public`):**
  - Default frontend experience shows **Repository Comparison** (GitHub repo URL + branches/commits) and **Pull Request Analysis** (GitHub PR URL or PR selector, supporting fork PRs).
  - All local filesystem selectors and paths are hidden in the UI and blocked server-side (`HTTP 403`).
  - Every remote analysis clones into an isolated per-request `TemporaryDirectory` using `--no-checkout`, disabled hooks/filters/submodules/symlinks, blob size caps, directory size caps, analysis deadlines, and guaranteed `try/finally` cleanup—so concurrent users never share state or temporary files.
  - Single-container deployment (`REACH_SERVE_STATIC=true`) serves the built React bundle directly alongside FastAPI on `$PORT`.
- **Local Development Mode (`REACH_MODE=local`, default):**
  - Permits analyzing local Git repositories inside `REACH_ALLOWED_ROOTS` alongside public GitHub repository and PR workflows.

---

## 3. Isolated Remote Git & Revision Analysis Pipeline

1. **URL Validation & Metadata Discovery (`reach/github_client.py`, `/github/repo`):**
   - `parse_github_repo_url` and `parse_github_pr_url` strictly accept `https://github.com/...` URLs (no custom ports, embedded credentials, query smuggling, or non-GitHub hosts).
   - Inspects public accessibility, repository size (`REACH_MAX_REPO_SIZE_KB`), primary language, branches, and recent commits (falling back to `git ls-remote --heads` if unauthenticated REST rate limits are hit).
2. **Hardened Isolated Clone (`reach/remote_git.py`):**
   - Acquires a bounded concurrency slot (`REACH_MAX_CONCURRENT_ANALYSES=4`, returning `503` if exhausted).
   - Runs `git clone --no-checkout --no-tags --depth=... --filter=blob:limit=<max_file_bytes>` from canonical `https://github.com/{owner}/{repo}.git` with `GIT_TERMINAL_PROMPT=0`, `GIT_CONFIG_GLOBAL=os.devnull`, `protocol.allow=never` + `protocol.https.allow=always`, `core.hooksPath=os.devnull`, `core.symlinks=false`, `submodule.recurse=false`, and `transfer.fsckObjects=true`.
   - For **fork Pull Requests**, fetches `refs/pull/{pr_number}/head` directly from upstream and resolves `git merge-base` against `base_sha`.
   - Checks disk size (`REACH_MAX_CLONE_BYTES`) and inventories all files at `target_ref` (`detect_repository_languages`) to classify AST-supported languages (`Python`, `JavaScript`, `JSX`, `TypeScript`, `TSX`, `Java`) alongside `file_diff_only` formats.
3. **Modular Language Parsing, Graph & Explainability (`reach/languages/`, `reach/graph.py`, `reach/impact.py`):**
   - Reads AST-supported blobs directly via `git cat-file --batch` (zero working-tree execution) and parses diff hunks for all changed files (including binaries).
   - Routes each file through `analyze_source_for_file()` (`ast.parse` for Python; Tree-sitter adapters for JS/JSX, TS/TSX, and Java).
   - Builds the directed NetworkX call & class-inheritance graph (`src/` layouts, relative JS/TS imports, barrel/package re-exports, Java package imports, historical base-revision deletions), traces upstream callers, separates application symbols from runnable tests, detects framework routes and background jobs, and generates explainable paths + sanitized Markdown.

---

## 4. Module Inventory

| Module | Responsibility |
|---|---|
| `reach/config.py` | Runtime mode (`local`/`public`), resource bounds, concurrency limits, timeouts, CORS, static serving |
| `reach/security.py` | Local allowed-root isolation, `public` mode blocks, symlink & relative path traversal guards |
| `reach/github_client.py` | Strict GitHub URL parsers, metadata/branch discovery, fork-aware PR analysis, SSRF/zip guards |
| `reach/remote_git.py` | Hardened `--no-checkout` isolated cloning, concurrency semaphore, fork `refs/pull` fetch, language validation, temp cleanup |
| `reach/analyzer.py` | Safe Python AST parsing (`ast.parse` only), symbol/call/route/job extraction, file & repo caps |
| `reach/languages/` | Multi-language registry (`registry.py`), shared validation (`base.py`), Python AST wrapper, and Tree-sitter JS/JSX/TS/TSX & Java adapters |
| `reach/graph.py` | NetworkX dependency graph builder, import & `src/`/`__init__.py` resolution |
| `reach/git_diff.py` | Bounded Git subprocess wrapper, hunk parsing, revision-isolated `cat-file --batch` AST analysis |
| `reach/impact.py` | Upstream caller traversal, test/app separation, historical deleted symbols, explainable paths |
| `reach/report.py` | Sanitized Markdown report and PR review comment formatter |
| `reach/schemas.py` | Pydantic v2 request/response schemas and OpenAPI validation |
| `reach/api.py` | FastAPI endpoints (`/health`, `/config`, `/github/*`, `/analyze`, etc.), security headers, rate limiter, SPA static mount |
| `scripts/create_demo_repo.py` | Reproducible two-commit sample Python repository builder (`reach-demo`) |
| `frontend/src/` | React 19 + Vite dashboard (Repository Comparison, Pull Request Analysis, local dev mode, interactive graph & reports) |
