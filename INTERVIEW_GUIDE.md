# REACH Engineering & Interview Guide

This guide explains how **REACH** works under the hood in plain English, connects every concept directly to the actual source files in this repository, and provides **30 technical interview questions and source-grounded answers** for project walkthroughs and engineering interviews.

---

## 1. Plain-English Architecture Walkthrough

Think of REACH as a **safe, read-only X-ray machine for Git changes**:

1. **You give REACH two points in Git history** (for example `main~1` and `main`, or a GitHub Pull Request URL).
2. **REACH inspects the repository safely without running it:**
   - In **`public` mode**, [reach/github_client.py](./reach/github_client.py) validates that the URL is strictly `https://github.com/owner/repo` (preventing Server-Side Request Forgery) and [reach/remote_git.py](./reach/remote_git.py) runs a hardened `git clone --no-checkout` into a per-request `TemporaryDirectory` with hooks, symlinks, and submodules turned off.
   - In **`local` mode**, [reach/security.py](./reach/security.py) verifies the folder sits inside `REACH_ALLOWED_ROOTS` and ignores symlinks pointing outside the repository.
3. **REACH checks which languages exist (`reach/languages/registry.py`):**
   - `detect_repository_languages()` inventories every tracked file at `target_ref`.
   - `Python`, `JavaScript`, `JSX`, `TypeScript`, `TSX`, and `Java` run through AST parsers (`ast_and_graph` tier).
   - Every other file (Markdown, YAML, JSON, SVG, WebP, C/C++, Go, Rust, binaries) still receives structured line/status reporting (`file_diff_only` tier) so valid repositories are never rejected.
4. **REACH parses functions, classes, imports, calls, routes, and tests (`reach/languages/`):**
   - Python uses Python's built-in `ast.parse()` ([reach/analyzer.py](./reach/analyzer.py)).
   - JS/JSX/TS/TSX and Java use Tree-sitter parsers ([treesitter_js_ts.py](./reach/languages/treesitter_js_ts.py) and [treesitter_java.py](./reach/languages/treesitter_java.py)) with explicit iterative stacks so deeply nested files never hit `RecursionError`.
   - Crucially, [reach/git_diff.py](./reach/git_diff.py) reads blobs straight out of Git's object database via one batched `git cat-file --batch` stream instead of spawning one `git show` process per file.
5. **REACH builds a dependency graph (`reach/graph.py`):**
   - Using **NetworkX** (`nx.DiGraph`), every function and class becomes a node (`file_path::symbol_name`), and every resolved call, class instantiation, inheritance (`extends`), or background job dispatch becomes a directed edge with human-readable evidence (such as `api.py line 6: calls calculate_tax(...)`).
   - It resolves `src/` layouts, `__init__.py` / `index.*` barrel re-exports, relative `./` / `../` JS/TS imports, and Java package/class imports.
6. **REACH walks backward from changed lines (`reach/impact.py`):**
   - First, `detect_changed_symbols()` matches Git diff hunk line numbers (`@@ -old +new @@`) against each symbol's `(start_line, end_line)` range to classify symbols as **added**, **modified**, or **deleted**.
   - Next, `nx.ancestors(graph, node_id)` walks *upstream* along graph edges to find every direct caller, indirect caller, web route, deduplicated background job, and statically connected test (`test_*`, Jest/Vitest `test()`/`it()`, JUnit `@Test`).
   - If symbols were **deleted**, `serialize_graph()` inspects `base_ref`'s graph to preserve historical deleted nodes and surviving callers cleanly.
7. **REACH formats safe reports & renders the dashboard (`reach/report.py`, `frontend/src/`):**
   - Control characters and raw HTML tags (`<script>`, `<img>`) are neutralized before Markdown generation and rendered via JSX without `dangerouslySetInnerHTML`.
   - FastAPI ([reach/api.py](./reach/api.py)) returns structured Pydantic schemas ([reach/schemas.py](./reach/schemas.py)) and, in single-container Docker production mode (`REACH_SERVE_STATIC=true`), serves the compiled React + Vite frontend (`frontend/dist/`) directly alongside the API.

---

## 2. Core Algorithms & Data Structures

| Problem | Algorithm / Structure Used | Where in Code | Why This Choice |
|---|---|---|---|
| Parsing source code safely | Python `ast.parse()` + iterative Tree-sitter stacks | `reach/analyzer.py`, `reach/languages/` | Zero code execution; handles syntax trees linearly without importing modules |
| Mapping diff lines to symbols | Overlap check: `start_line <= changed_line <= end_line` | `reach/git_diff.py` (`_classify_named_blocks`) | Distinguishes touching a function body vs untouched functions in the same file |
| Cross-file symbol resolution | Module alias table + two-pass barrel/package propagation | `reach/graph.py` (`module_names_for_path`, `_propagate_package_reexports`) | Handles `src/`, `__init__.py`, JS `index.*`, and Java package imports |
| Finding affected callers | Reverse ancestor traversal on `nx.DiGraph` (`graph.predecessors`, `nx.ancestors`) | `reach/graph.py` (`get_dependents`) | Separates direct callers (1 hop) from indirect callers (2+ hops) in $O(V + E)$ |
| Explaining why an item appears | Shortest path BFS (`nx.shortest_path`) + recorded edge evidence | `reach/graph.py`, `reach/impact.py` (`build_dependency_paths`) | Every reported symbol includes a concrete call chain or explicit import heuristic |
| Rate limiting in memory | Per-IP sliding-window `deque` guarded by `threading.Lock` | `reach/api.py` (`_SlidingWindowRateLimiter`) | Zero external Redis dependency for single-worker containers |
| Bounded concurrency | `threading.BoundedSemaphore` (`acquire(timeout=1.5)`) | `reach/remote_git.py` (`acquire_analysis_slot`) | Protects 512 MB RAM containers from concurrent clone spikes (`HTTP 503`) |

---

## 3. Security Model & Engineering Trade-Offs

- **Why `--no-checkout` instead of regular `git clone`?** A normal checkout writes untrusted symlinks and runs `.gitattributes` smudge/clean filters or post-checkout hooks on disk. `--no-checkout` combined with `core.hooksPath=os.devnull`, `core.symlinks=false`, `submodule.recurse=false`, `protocol.allow=never` + `protocol.https.allow=always`, and `git cat-file --batch` avoids materializing untrusted repo files in a working tree.
- **Why in-memory `deque` rate limiting instead of Redis?** Single-container free-tier deployment (`--workers 1`) avoids provisioning and paying for a separate Redis instance. Trade-off: scaling horizontally across multiple workers or replicas would require swapping `_SlidingWindowRateLimiter` and `acquire_analysis_slot` to a shared store.
- **Why static call graphs instead of runtime tracing?** Static analysis works in seconds on any arbitrary repository without installing dependencies, provisioning databases, or running untrusted code. Trade-off: dynamic patterns (`getattr`, runtime DI, `staticmethod(fn)` class attributes, and fixture injection) are missed or downgraded to `heuristic_import` warnings.
- **Why `REACH_MODE=public` vs `REACH_MODE=local`?** Allowing visitors on the public web to browse server paths is a host-disclosure vulnerability. Setting `REACH_MODE=public` disables `/repositories` (`[]`) and `/branches`/`/analyze` (`403`), scrubs server paths (`HOST_PATH_PATTERN`), and hides local controls in the React UI.

---

## 4. Real Bugs Discovered & Fixed During Development

Mentioning real bugs you caught and verified is one of the strongest signals in software engineering interviews:

1. **`git show` Per-File Subprocess Bottleneck:** Initially `detect_changed_symbols()` spawned two sequential `git show` subprocesses and four AST parses per changed file—taking **`7.67s`** on `Pdas2506/reach` (37 changed files). Switching to batched `git cat-file --batch` reads (`read_blobs_at_ref`) and reusing already-parsed `target_analyses` dropped changed-symbol detection to **`0.42s`** (**18x faster**).
2. **`src/` Layout & Package `__init__.py` Re-Exports (`itsdangerous`, `flask`, `httpx`):** Standard `module_name_from_path()` initially turned `src/flask/app.py` into `src.flask.app`, missing imports of `flask.app`, and `import httpx; httpx.create_ssl_context()` missed functions defined in `httpx/_config.py` and re-exported via `httpx/__init__.py`. Registering `src/` aliases and running `_propagate_package_reexports()` resolved `11` previously missing SSL tests in `encode/httpx` (`562` -> `1,815` graph edges).
3. **Config Files Falsely Matching Python `import` Names:** When `pytest.ini` changed in `Pdas2506/reach`, `module_names_for_path("pytest.ini")` produced `"pytest"`, causing every test file with `import pytest` to trigger a `heuristic_import` warning. Restricting `find_importing_files()` to `is_ast_supported_file()` eliminated the false positive.
4. **Java Class Import & Same-Package Resolution:** `import com.acme.TaxService;` originally treated `TaxService` as a single imported function name rather than a class exposing `computeTax()`. Treating Java class imports as module imports (`kind="import"`) and checking same-package `.java` files resolved cross-file Spring controller dependencies.
5. **Spurious `uvicorn --reload` Worker Restarts & Missing Client Timeouts:** Running `uvicorn --reload` without `--reload-dir reach` caused file edits or pytest runs to restart the server mid-request, while `reachClient.js` lacked `AbortController` timeouts. Scoping `--reload-dir reach`, enforcing cumulative server deadlines (`HTTP 504`), and adding `75s` client timeouts + a Cancel button fixed stalled analyses cleanly.

---

## 5. 30 Technical Interview Questions & Answers

### Architecture & System Design

**Q1. What problem does REACH solve that standard `git diff` does not?**  
`git diff` shows which lines changed in a file, but it does not tell you *which functions or classes* own those lines, *which other files or API routes* call those modified symbols downstream, or *which tests* actually reach them. REACH parses the codebase into a NetworkX call/inheritance graph (`reach/graph.py`) and combines it with `git diff` hunks (`reach/git_diff.py`) to compute transitive downstream impact and explainable call paths.

**Q2. Walk me through the end-to-end flow when a visitor submits a GitHub URL on the live site.**  
The React frontend (`frontend/src/App.jsx`) calls `GET /github/repo` via `reachClient.js` to validate metadata/branches and then submits `POST /github/analyze-repo`. In `reach/api.py`, `_SlidingWindowRateLimiter` checks per-IP limits, `parse_github_repo_url()` in `reach/github_client.py` enforces strict HTTPS `github.com` validation, and `analyze_remote_repository()` in `reach/remote_git.py` acquires a bounded semaphore slot, clones with `--no-checkout` into an isolated temp directory, parses AST blobs directly from Git objects via `git cat-file --batch`, builds the NetworkX graph, runs `compute_impact_report()`, cleans up the temp directory in `finally`, and returns JSON rendered into overview cards, SVG graph, and Markdown export.

**Q3. Why did you choose a modular single-container Docker architecture for production instead of hosting React and FastAPI separately?**  
In [Dockerfile](./Dockerfile), Stage 1 builds `frontend/dist` with `VITE_API_BASE_URL=""` on `node:20-alpine`, and Stage 2 copies it into `python:3.12-slim` where FastAPI mounts `StaticFiles(..., html=True)` when `REACH_SERVE_STATIC=true`. That eliminates CORS preflight complexity in production, runs under a single free-tier web service in `render.yaml`, and keeps deployment atomic so frontend and backend API schemas never drift.

**Q4. How do `REACH_MODE=local` and `REACH_MODE=public` differ?**  
In `local` mode, developers can analyze permitted directories configured via `REACH_ALLOWED_ROOTS` alongside public GitHub repos. In `public` mode (default in `Dockerfile` and `render.yaml`), `discover_git_repositories()` returns `[]`, `validate_repo_path()` rejects arbitrary local paths with `HTTP 403`, `_sanitize_error_detail()` scrubs host paths with `HOST_PATH_PATTERN`, and `App.jsx` hides local repository UI controls.

**Q5. Why didn't you include SQLite or another database in the deployed public runtime?**  
Each public analysis inspects immutable Git revisions ephemerally and discards temporary clones immediately on completion (`isolated_temp_dir`), so persistent storage wasn't needed for stateless multi-user GitHub analysis. Avoiding mutable state keeps every request isolated across concurrent users and prevents stale cached reports or cross-tenant leaks.

---

### Static Analysis, AST Parsing & Language Adapters

**Q6. Why use Python's `ast.parse()` and Tree-sitter instead of regexes or `importlib`?**  
Regexes break on multiline signatures, comments, nested blocks, and string literals (`test_extract_functions_ignores_fake_functions_in_comments`). Importing modules (`importlib`) executes module-level code and fails unless every third-party dependency is installed. `ast.parse()` and Tree-sitter produce exact syntax trees (`start_line`, `end_line`, imports, calls, decorators) in memory with zero code execution.

**Q7. How does REACH map `git diff` changes onto specific functions and classes?**  
`get_git_diff()` runs `git diff -U0 <base> <target>`, and `parse_diff_all_files()` extracts exact added (`new_lines`) and removed (`old_lines`) line numbers from `@@ -a,b +c,d @@` hunk headers. `detect_changed_symbols()` parses both revisions and checks whether any changed line falls inside `[start_line, end_line]` (`_lines_overlap_function`) to classify each function or class as `added`, `modified`, or `deleted`.

**Q8. Why convert Tree-sitter traversal from recursive `walk()` to an explicit stack?**  
Python has a default call-stack limit (`~1000` frames). Deeply nested expressions or minified JavaScript/TypeScript files can overflow Python's recursion limit and raise `RecursionError`. Switching `treesitter_js_ts.py` and `treesitter_java.py` to explicit `while stack:` loops makes AST extraction heap-bound and immune to `RecursionError`.

**Q9. How does REACH support JavaScript, JSX, TypeScript, TSX, and Java beyond just parsing syntax?**  
Each adapter in `reach/languages/` feeds the shared normalized schema (`empty_analysis()`) into `reach/graph.py`:
- **JS/JSX/TS/TSX** resolves `./` and `../` relative imports, `index.*` barrel re-exports, `require()`, React capitalized `<Component />` tags, TS `interface`/`type`/`enum` symbols, Express/Fastify routes (`app.get(...)`), and `test()`/`it()` blocks.
- **Java** extracts `package` namespaces, `src/main/java` / `src/test/java` module mappings, class/static/wildcard imports, same-package visibility, `extends`/`implements`, `new ClassName()` instantiations, Spring `@*Mapping` routes, and JUnit `@Test` methods.

**Q10. What happens if someone submits a repository with zero Python, JS, TS, or Java files (like Markdown, YAML, SVG, or WebP)?**  
`detect_repository_languages()` classifies every tracked file into `ast_and_graph` vs `file_diff_only`. Even if `supported_languages` is empty, `parse_diff_all_files()` parses both text diffs and `Binary files ... differ` headers so the API returns `HTTP 200` with `changed_files`, `changed_file_details` (language, status, `+lines/-lines`), `language_summary`, and a clear informational warning instead of failing.

**Q11. What are the known blind spots of REACH's static AST approach?**  
Static analysis without full type inference cannot resolve dynamic dispatch (`getattr`), runtime monkey-patching, dependency-injection containers, instance method calls on unannotated objects (`client.get(...)` when `client` type isn't statically bound), or class-body attribute bindings like `HMACAlgorithm.default_digest_method = staticmethod(_lazy_sha1)` (observed directly in `pallets/itsdangerous`).

**Q12. How does REACH avoid counting `test_helper` functions or pytest fixtures as affected production code?**  
`is_test_suite_node()` in `reach/impact.py` checks both `graph.nodes[node_id]["is_test"]` (set for multi-language tests like `@Test` and Jest `test()`) and path conventions (`tests/`, `test/`, `__tests__/`, `test_*.py`, `*.test.*`, `*.spec.*`, `*Test.java`). `split_application_and_test_functions()` places test-suite symbols into `affected_test_functions` rather than inflating `affected_application_functions`.

**Q13. Why did REACH previously report `pytest.ini` as imported by test files, and how did you fix it?**  
`module_names_for_path("pytest.ini")` returned `"pytest"`, which collided with `import pytest` inside test files. Adding `if not is_ast_supported_file(file_path): continue` inside `find_importing_files()` and `_matching_changed_imports()` ensures non-source config files never trigger false import heuristics.

---

### Dependency Graph & Git Analysis

**Q14. How do you model deleted functions and classes in the dependency graph if they no longer exist at `target_ref`?**  
In `reach/impact.py`, when `changes["deleted"]` or `changed_classes["deleted"]` is non-empty, REACH also parses `base_ref` (`analyze_multilang_repository_at_ref(repo_path, base_ref)`), builds `base_graph`, and merges any edges touching deleted symbols into the graph labeled with `historical: true` and `relationship_type="historical_*"` (`serialize_graph()`).

**Q15. How does REACH handle Python `src/` layouts and package `__init__.py` re-exports?**  
`module_names_for_path()` registers both `src.<pkg>.<mod>` and `<pkg>.<mod>` keys for files under `src/`. Then `_propagate_package_reexports()` runs two passes over `__init__.py` (and JS/TS `index.*` barrel files) so importing a re-exported symbol from `httpx` resolves cleanly back to its real definition in `httpx/_config.py`.

**Q16. How did you deduplicate background jobs like Celery `@shared_task` + FastAPI `BackgroundTasks.add_task()`?**  
Previously each decorator and `add_task(fn)` dispatch site emitted a separate entry, double-counting `send_receipt_email`. `find_affected_background_jobs()` aggregates entries by canonical `node_id` (`jobs.py::send_receipt_email`), storing `registration_mechanisms` (e.g., `@shared_task`) separately from `execution_contexts` (caller, dispatch mechanism, line number).

**Q17. How does REACH analyze GitHub Pull Requests originating from external forks?**  
GitHub exposes every PR head—even from deleted or external forks—on the upstream repository at `refs/pull/<pr_number>/head`. `analyze_remote_pull_request()` clones upstream with `--no-checkout`, fetches `refs/pull/{pr_number}/head`, computes `git merge-base <base_sha> <head_commit>` so unrelated `main` commits don't pollute the diff, and compares `merge_base` against `FETCH_HEAD`.

**Q18. How do you verify that REACH analyzes the exact selected Git revisions rather than dirty local working-tree files?**  
Whenever `target_ref` is provided (including `HEAD`), `analyze_impact()` calls `analyze_multilang_repository_at_ref()`, which reads blobs straight from Git object storage (`git cat-file --batch` using `{safe_ref}:{file_path}`) rather than opening files from disk.

**Q19. Why did replacing `git show` with `git cat-file --batch` produce an 18x speedup in `detect_changed_symbols()`?**  
Spawning `git.exe` on Windows incurs process creation + repository header overhead per invocation (~100–200ms). Calling `git show` twice per changed file meant 74 sequential subprocesses for 37 files (`7.67s`). Feeding all needed `{ref}:{path}` specs via stdin to a single `git cat-file --batch` invocation (`read_blobs_at_ref`) plus reusing cached `target_analyses` cut that phase to `0.42s`.

---

### Security, Reliability & Operations

**Q20. How does REACH prevent SSRF when accepting arbitrary GitHub URLs?**  
`parse_github_repo_url()` and `_parse_github_url_parts()` require `https` scheme, exact hostname `github.com`, no embedded username/password (`user:pass@`), no custom port, no query string/fragment, and no `..` traversal. Clones construct canonical `https://github.com/{owner}/{repo}.git` URLs from validated regex slugs, and archive fetches disable arbitrary redirects (`follow_redirects=False` against an explicit allowlist of GitHub download hosts, dropping `Authorization` across redirects).

**Q21. How do you prevent Git command and argument injection?**  
All Git commands invoke `subprocess.run()` with argument lists (never `shell=True`), insert `--` before paths where applicable, check every branch/commit/SHA against `validate_git_ref()` (rejecting leading `-`, leading/trailing `/`, `..`, `@{`, `//`, `.lock`, whitespace, and shell metacharacters), and validate file paths with `sanitize_relative_repo_path()`.

**Q22. How do you prevent ZIP bombs, huge repositories, or memory exhaustion on a 512 MB Render Free container?**  
1. Pre-clone REST metadata checks `REACH_MAX_REPO_SIZE_KB` (`100,000 KB` in `render.yaml`).
2. `git clone` passes `--depth=50`, `--no-tags`, and `--filter=blob:limit=<max_file_bytes>` (`1 MB`).
3. Post-clone `_dir_size_bytes()` enforces `REACH_MAX_CLONE_BYTES` (`100 MB`).
4. `REACH_MAX_REPO_FILES` (`500`) and `REACH_MAX_GIT_OUTPUT_BYTES` (`16 MB`) cap AST memory.
5. `acquire_analysis_slot()` caps concurrent clones (`2` on Render Free), returning `HTTP 503` + `Retry-After: 5` instead of OOM-crashing.
6. Archive fallback reads compressed zip streams chunk-by-chunk up to `25 MB` compressed / `25 MB` uncompressed (`tests/test_security.py::test_github_client_blocks_ssrf_redirects_and_zip_bombs`).

**Q23. How are temporary clone directories cleaned up on Windows and Linux, especially on errors or timeouts?**  
`isolated_temp_dir()` wraps execution in `try/finally` calling `cleanup_temp_dir()`. On Windows, Git marks packfiles read-only, which causes standard `shutil.rmtree` to fail with `PermissionError`; `_handle_remove_readonly()` clears `stat.S_IWRITE` with `os.chmod()` before unlinking. Verified in `test_remote_timeout_and_temp_dir_cleanup` and live Render runs.

**Q24. How do you prevent XSS when rendering untrusted repository symbol names or commit text in Markdown?**  
`reach/report.py` sanitizes inline text and code spans (`_sanitize_inline_text`, `_sanitize_code_span`) by stripping control characters and escaping/neutralizing `<` and `>` tags (`<script>`, `<img onerror=...>`). In React (`ReportPreview.jsx`), Markdown is parsed line-by-line into safe JSX nodes (`<h2>`, `<p>`, `<code>`)—never `dangerouslySetInnerHTML` and never clickable untrusted URLs (`tests/test_security.py::test_markdown_report_neutralizes_raw_html_tags`).

**Q25. How are end-to-end analysis timeouts enforced across backend and frontend?**  
On the backend, `remote_git.py` computes a monotonic `deadline = started_at + get_analysis_timeout_seconds()`, passes `remaining_timeout(deadline, ...)` into every Git subprocess, checks `check_deadline(deadline)` inside AST/diff loops, and maps `AnalysisTimeoutError` to `HTTP 504` in `reach/api.py`. On the frontend, `reachClient.js` attaches a `75s` `AbortController` timeout (`20s` for metadata) and `App.jsx` shows live elapsed seconds plus a **Cancel** button.

**Q26. What happens if unauthenticated GitHub REST API rate limits (`60 req/hr`) are hit in production?**  
Two built-in fallbacks activate automatically without failing repository comparison:
1. If `/repos/{owner}/{repo}/branches` hits `403`/`429`, `GitHubClient.get_repository_info()` falls back cleanly to `git ls-remote --heads` (`list_remote_branches()`) and attaches an informational warning (verified live on `sindresorhus/is`).
2. `POST /github/analyze-repo` performs branch/commit comparisons using `git clone --no-checkout`, bypassing REST rate limits entirely. (Only PR metadata lookup `/pulls` requires the REST API when no `GITHUB_TOKEN` is set.)

---

### Testing, CI & Frontend Engineering

**Q27. What kind of automated tests verify REACH, and why aren't mocks used everywhere?**  
REACH runs `114` pytest tests and `6` Vitest tests (`App.test.jsx`). Core AST, Tree-sitter, graph, diff, impact, security traversal, symlink escape, and API tests create real temporary Git repositories with real commits (`_init_git_repo`, `_commit_files`) rather than mocking Git diffs—and `test_public_analysis.py` tests bare Git clones locally and concurrency with `ThreadPoolExecutor`. Only external GitHub HTTP responses use `httpx.MockTransport` in offline unit tests, supplemented by live checks against `itsdangerous`, `httpx`, `flask`, `sindresorhus/is`, `monojitgoswami69`, and `Pdas2506/reach`.

**Q28. What did the GitHub Actions Docker CI failure (`48999471163`) teach you about CI scripting?**  
After the multi-stage Docker image built cleanly, the verification step used `python -c "..."` in YAML where checking `'<div id="root"></div>'` prematurely closed the outer Bash double quotes. Switching to a single-quoted heredoc (`python - <<'EOF' ... EOF`) resolved the shell quoting bug cleanly and verified `/health`, `/config`, `/repositories`, `/`, `/branches` (`403`), and `/analyze` (`403`) inside the running container.

**Q29. How does the interactive graph in `DependencyGraph.jsx` avoid overlapping nodes without heavy third-party graph libraries?**  
Instead of shipping D3 or Cytoscape, `computeLayout()` groups visible nodes into four semantic columns (`Static Tests`, `Affected Callers`, `Changed & Deleted Symbols`, `Unchanged Symbols`), computes deterministic $(x, y)$ SVG boxes, routes edges using cubic Bézier curves with index-based offsets (`buildEdgePath`), and supports zoom, drag-to-pan, fit-to-view, unchanged/deleted toggles, and clicking any node to inspect edge evidence.

**Q30. If you had two more weeks to evolve REACH, what would you prioritize next?**  
1. **Method-qualified symbol IDs (`file::Class.method`)** so two classes defining `__init__` or `save()` in the same file don't merge into one node (`BENCHMARKS.md` Section 6).
2. **Additional Tree-sitter adapters (Go, Rust, C/C++)** plugging cleanly into `reach/languages/registry.py`.
3. **Optional Redis-backed rate limiting & job queue** (`SSE` progress streaming) if scaling beyond a single Render worker.
