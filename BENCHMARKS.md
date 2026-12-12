# REACH Benchmarks & Real-World Accuracy Validation

This document records actual performance measurements, manual dependency-path validations, bugs discovered during real-world testing, and known limitations of REACH across three public Python repositories of different sizes and complexity levels.

> **Safety Note:** All repositories were cloned into an isolated temporary benchmark directory and inspected strictly via static AST parsing (`ast.parse`) and Git CLI commands (`git ls-tree`, `git cat-file`, `git diff`, `git show`). Zero code from any external repository was imported or executed.

---

## 1. Benchmark Targets

| Size Tier | Repository | GitHub URL | Target Commit Hash (`target_ref`) | Base (`base_ref`) | Change Summary |
|---|---|---|---|---|---|
| Small | `pallets/itsdangerous` | https://github.com/pallets/itsdangerous | `7f4dcf83a07bb3d53f4e0e65ef1b43327b4cca90` | `7f4dcf8~1` | Access `hashlib.sha1` lazily (`_lazy_sha1`) |
| Medium | `encode/httpx` | https://github.com/encode/httpx | `89599a9541af14bcf906fc4ed58ccbdf403802ba` | `89599a9~1` | Fix `verify=False`, `cert=...` SSL context handling (PR #3442) |
| Larger | `pallets/flask` | https://github.com/pallets/flask | `7203feabf723edae0286ae5dc64fec8ac4c91735` | `7203fea~1` | Fix IPv6 server name parsing in `Flask.run` |

---

## 2. Methodology

1. Each repository was shallow-cloned (`git clone --depth 40`) into an isolated scratch folder outside the REACH repository.
2. Python file, function, and class totals at `target_ref` were counted using `reach.git_diff.analyze_repository_at_ref`.
3. `reach.impact.analyze_impact(repo_dir, base_ref, target_ref)` was timed with `time.perf_counter()` and profiled for peak traced Python memory allocation using `tracemalloc.get_traced_memory()`.
4. Representative dependency paths were manually verified by inspecting the target `.py` files on disk.

---

## 3. Measured Results

| Repository | `.py` Files | Functions | Classes | Graph Nodes | Graph Edges | Changed Symbols | Affected App Functions | Related Tests (Static) | Time (s) | Peak Memory (MB) |
|---|---:|---:|---:|---:|---:|---|---|---|---:|---:|
| `pallets/itsdangerous` | 15 | 116 | 29 | 123 | 105 | 1 fn added, 1 test fn modified, 3 classes modified | 2 | 4 | 0.9174 | 1.363 |
| `encode/httpx` | 60 | 1,134 | 107 | 1,069 | 1,815 | 1 fn modified (`create_ssl_context`) | 1 | 11 | 6.0289 | 4.972 |
| `pallets/flask` | 83 | 1,461 | 160 | 1,318 | 799 | 1 fn modified (`run`), 1 class modified (`Flask`) | 4 | 45 | 6.8751 | 7.868 |

---

## 4. Manual Dependency Path Validation

All representative paths below were manually checked against the cloned repository source code:

1. **`encode/httpx` (`httpx/_config.py::create_ssl_context`):**
   - `httpx/_transports/default.py::__init__ -> httpx/_config.py::create_ssl_context` — **Confirmed true positive** (`httpx/_transports/default.py` line 153 calls `create_ssl_context(verify=verify, cert=cert, trust_env=trust_env)` inside `HTTPTransport.__init__`).
   - `tests/test_config.py::test_load_ssl_config -> httpx/_config.py::create_ssl_context` (and 10 sibling tests in `tests/test_config.py`) — **Confirmed true positive** (`tests/test_config.py` imports `httpx` and calls `httpx.create_ssl_context()`, re-exported via `httpx/__init__.py`).
2. **`pallets/itsdangerous` (`src/itsdangerous/signer.py`):**
   - `src/itsdangerous/timed.py::TimestampSigner -> src/itsdangerous/signer.py::Signer` — **Confirmed true positive** (`TimestampSigner` inherits `Signer`).
   - `tests/test_itsdangerous/test_signer.py::test_algorithm -> src/itsdangerous/signer.py::HMACAlgorithm` and `test_secret_keys -> src/itsdangerous/signer.py::Signer` — **Confirmed true positive** via `src/` layout and `__init__.py` re-export resolution.
3. **`pallets/flask` (`src/flask/app.py::Flask` & `run`):**
   - `src/flask/globals.py::FlaskProxy -> src/flask/app.py::Flask` — **Confirmed true positive** (`src/flask/globals.py` line 22 defines `class FlaskProxy(ProxyMixin[Flask], Flask):` inside `if t.TYPE_CHECKING:`).
   - `tests/test_templating.py::test_custom_template_loader -> tests/test_templating.py::MyFlask -> src/flask/app.py::Flask` — **Confirmed true positive** (indirect dependency through subclassing `Flask`).

---

## 5. Bugs Discovered & Fixed During Real-World Validation

Running REACH against real Python packages exposed four genuine issues that were fixed and covered by regression tests:

1. **`src/` layout module resolution failure (`itsdangerous`, `flask`):**
   - **Symptom:** Initially, `related_tests` was `0` on both `pallets/itsdangerous` and `pallets/flask` because `module_name_from_path("src/flask/app.py")` returned `"src.flask.app"`, whereas callers import `"flask.app"` or `"flask"`.
   - **Fix:** Added `module_names_for_path` in `reach/graph.py` (used by `build_project_graph` and `reach/impact.py`) to register both `"src.<pkg>..."` and `"<pkg>..."` aliases.
2. **Package `__init__.py` re-exports not traced (`httpx`, `itsdangerous`, `flask`):**
   - **Symptom:** `tests/test_config.py` in `encode/httpx` uses `import httpx; httpx.create_ssl_context()`. Because `create_ssl_context` is defined in `httpx/_config.py` and re-exported in `httpx/__init__.py`, REACH initially missed all 11 SSL tests.
   - **Fix:** Added `_propagate_package_reexports` in `reach/graph.py` to trace `from ... import ...` re-exports inside `__init__.py` files. This increased `encode/httpx` graph edges from `562` to `1,815` and resolved all `11` SSL tests in `tests/test_config.py`.
3. **Test fixtures inside `tests/` counted as application functions (`flask`):**
   - **Symptom:** Fixtures and helper subclasses inside `tests/conftest.py`, `tests/test_cli.py`, and `tests/test_helpers.py` were counted in `affected_application_functions` because they were not named `test_*`.
   - **Fix:** Added `is_test_suite_node` in `reach/impact.py` so `affected_application_functions` excludes test-suite helpers/fixtures, while `related_tests` continues to list runnable `test_*` functions.
4. **GitHub API unauthenticated rate-limit exhaustion (`encode/httpx#3442`):**
   - **Symptom:** Fetching 60 individual `.py` files through `api.github.com/repos/.../contents/...` consumed `63` requests in a single analysis, hitting GitHub's 60 req/hr unauthenticated rate limit (`403 API rate limit exceeded`).
   - **Fix:** Updated `reach/github_client.py` to fetch repository snapshots in a single request via `codeload.github.com/.../zip/{sha}` (or authenticated `/zipball/{sha}`) and `raw.githubusercontent.com` when unauthenticated, with zip-size safety limits (`25 MB`, `150` `.py` files) and automatic fallback to `/contents/` when mocked.

---

## 6. Observed False Negatives, Unresolved Calls & Unsupported Patterns

Even after the fixes above, manual inspection identified real static-analysis limitations:

- **Class-body attribute expressions (`itsdangerous`):** `HMACAlgorithm` defines `default_digest_method = staticmethod(_lazy_sha1)` at class scope (not inside a `def`), so `_lazy_sha1` is not linked as a callee of `HMACAlgorithm` and appears in `unconnected_changed_functions` even though `HMACAlgorithm` itself is linked to tests.
- **Instance method dispatch without type inference (`flask`, `httpx`):** Calls on object instances like `app.run()` (when `app` is a `flask.Flask` instance or pytest fixture) or `client.get(...)` (`httpx.Client` -> `HTTPTransport`) cannot be resolved purely from name-based AST matching without type inference.
- **Same-file method name collisions (`itsdangerous`, `httpx`):** Multiple classes in one file defining `__init__` share `file_path::__init__` in the current node-naming scheme (`file_path::func_name`).
- **Tests invoking modified code via dynamic/parametrized helpers (`flask`):** `tests/test_basic.py::test_server_name_matching` exercises `Flask` behavior via pytest fixtures rather than calling `Flask.run()` directly, so `src/flask/app.py::run` itself had `0` direct test edges while `src/flask/app.py::Flask` matched `45` tests.
- **Examples and test apps inside repo root (`flask`):** `examples/tutorial/flaskr/__init__.py::create_app` is included in `affected_application_functions` because `examples/` is not excluded by `IGNORED_DIRS`.

---

## 7. GitHub Pull Request Verification Status

- **Live `api.github.com` PR call (`encode/httpx#3442`):** Blocked during this run by the IP-level unauthenticated `api.github.com` rate limit (`403`, `limit: 60, remaining: 0`) exhausted during the initial pre-fix 63-request attempt.
- **Verified components:**
  - Live `codeload.github.com/encode/httpx/zip/89599a9541af14bcf906fc4ed58ccbdf403802ba` snapshot download succeeded directly and extracted all `60` Python files with `0` warnings.
  - Offline GitHub PR integration tests (`tests/test_github.py` + `tests/test_api.py`) passed using `httpx.MockTransport` and an in-memory zip archive fixture.
  - Running REACH on the exact `encode/httpx#3442` commit (`89599a9~1 -> 89599a9`) produced a concise, accurate review comment listing `httpx/_transports/default.py::__init__`, all `11` SSL tests in `tests/test_config.py`, and exact static call paths.

---

## 8. Test Verification Summary After Fixes

- **Backend (`.\.venv\Scripts\python.exe -m pytest -v`):** `55` passed, `0` failed (`11.80s`)
- **Frontend (`npm --prefix frontend test`):** `3` passed, `0` failed (`3.52s`)
- **Frontend Build (`npm --prefix frontend run build`):** Built cleanly (`36` modules transformed, `856ms`)

---

## 9. Live Public-Platform Verification (`feature/public-repository-analysis`)

Measured end-to-end through `FastAPI` in `REACH_MODE=public` (`POST /github/analyze-repo` and `POST /github/analyze`, including hardened `--no-checkout` isolated cloning, AST parsing, impact analysis, and temp cleanup):

| Public Target | Endpoint | HTTP | Total Time (s) | Key Observed Result |
|---|---|---:|---:|---|
| `https://github.com/pallets/itsdangerous` (`7f4dcf8~1` -> `7f4dcf8`) | `/github/analyze-repo` | 200 | 3.34s | `2` changed fn, `3` changed classes, `2` app fn, `4` static tests |
| `https://github.com/encode/httpx` (`89599a9~1` -> `89599a9`) | `/github/analyze-repo` | 200 | 6.33s | `1` changed fn, `1` app fn, `11` static tests |
| `https://github.com/pallets/flask` (`7203fea~1` -> `7203fea`) | `/github/analyze-repo` | 200 | 6.18s | `1` changed fn, `1` changed class, `4` app fn, `45` static tests |
| `https://github.com/encode/httpx/pull/3442` | `/github/analyze` | 200 | 7.96s | `1` changed fn, `1` app fn, `11` static tests |

---

## 10. Multi-Language & Universal Diff Validation (`feature/public-repository-analysis`)

Verified live via FastAPI `TestClient` (`REACH_MODE=public`) after adding the modular `reach/languages/` adapters (Python `ast` + Tree-sitter JS/JSX/TS/TSX/Java + universal file-level diffs):

| Public Target | Revisions | HTTP | Detected Languages & Capabilities | Verified Output |
|---|---|---:|---|---|
| `https://github.com/monojitgoswami69/monojitgoswami69` | `main~1` -> `main` | 200 | `SVG` (20), `WebP` (2), `Markdown` (1), `YAML` (1) — all `file_diff_only` | `45` changed files (Markdown, SVG, WebP, PNG, JPG, GIF binaries) with per-file `+/-` stats and zero false AST errors |
| `https://github.com/sindresorhus/is` | `HEAD~5` -> `HEAD` | 200 | `TypeScript` (5 `ast_and_graph`), plus `Markdown`, `JSON`, `YAML`, `GIF`, `Text` | `7` changed files, `392` graph nodes / `332` edges, modified/added TS symbols (`isOneOf`, `createAssertNot`), affected `assertAll`/`isAll`, and `2` connected TS tests (`test_is_propertykey`, `test_is_type`) |
| `https://github.com/Pdas2506/reach` | `v0.1.0` -> `v0.1.1` | 200 | `Python` (22) & `JSX`/`JS` (14) `ast_and_graph`, plus config/docs | `2` non-AST config changes (`.github/workflows/ci.yml`, `pytest.ini`) reported via `file_diff_only` with `0` false import heuristics |
| `https://github.com/pallets/itsdangerous` | `7f4dcf8~1` -> `7f4dcf8` | 200 | `Python` (15 `ast_and_graph`), `RST` (12), `YAML` (7), etc. | Changed `_lazy_sha1` + `CHANGES.rst` (`RST`, `file_diff_only`), `2` affected app functions, `4` static tests |
