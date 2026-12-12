# Security Policy & Threat Model

REACH accepts public GitHub repository URLs and pull request URLs from untrusted internet users. Every stage of ingestion, parsing, and rendering enforces strict isolation and resource bounds.

---

## 1. Core Security Boundaries

1. **Zero Code or Dependency Execution:**
   - Analyzed repositories are parsed strictly via static AST parsers (`ast.parse()` for Python and in-memory Tree-sitter grammars for JS/JSX/TS/TSX/Java); unsupported formats are summarized solely via Git diff headers without parsing untrusted file payloads as code.
   - Repository modules are **never** imported (`importlib`), executed (`exec`/`eval`), installed (`pip install`, `npm install`, `mvn`), or run via test runners (`pytest`, `vitest`).
2. **Strict GitHub URL Allowlisting & SSRF Prevention (`reach/github_client.py`):**
   - `parse_github_repo_url()` and `parse_github_pr_url()` permit only canonical `https://github.com/owner/repo` / `/pull/<id>` inputs.
   - Rejects non-HTTPS schemes (`http://`, `file://`, `ssh://`, `git://`, `javascript:`), non-`github.com` hostnames (`127.0.0.1`, `169.254.169.254`, internal hosts), custom ports, embedded credentials (`user:pass@`), query strings, fragments, and `..` segments.
   - Git clone commands construct canonical `https://github.com/{owner}/{repo}.git` URLs exclusively from validated slugs.
   - Archive fallback fetches disable open redirects (`follow_redirects=False`) with an explicit HTTPS allowlist (`github.com`, `api.github.com`, `codeload.github.com`, `objects.githubusercontent.com`, `raw.githubusercontent.com`) and drop `Authorization` headers across redirects.
3. **Hardened Remote Git Isolation (`reach/remote_git.py`):**
   - Uses `--no-checkout --no-tags --filter=blob:limit=...` so untrusted files, `.gitattributes` smudge filters, and symlinks are never materialized onto disk.
   - Explicitly overrides Git configuration per command: `GIT_TERMINAL_PROMPT=0`, `GIT_ASKPASS=""`, `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=os.devnull`, `-c protocol.allow=never`, `-c protocol.https.allow=always`, `-c core.hooksPath=os.devnull`, `-c core.fsmonitor=false`, `-c core.symlinks=false`, `-c submodule.recurse=false`, `-c filter.lfs.smudge=`, `-c filter.lfs.process=`, and `-c transfer.fsckObjects=true`.
   - Every analysis runs in a dedicated `TemporaryDirectory` (`isolated_temp_dir`) cleaned up deterministically in `try/finally` (including clearing Windows read-only packfile attributes) on both success and failure—preventing cross-user data leakage or disk exhaustion.
4. **Public-Mode Host Filesystem Isolation (`reach/security.py`, `reach/api.py`):**
   - When `REACH_MODE=public`, local filesystem discovery returns `[]` (or masked `demo://reach-demo` when `REACH_PUBLIC_DEMO_REPO` is mounted), arbitrary `/analyze` and `/branches` paths return `HTTP 403`, and host paths are scrubbed from error responses (`_sanitize_error_detail`).
   - In `local` mode, `validate_repo_path()` enforces `REACH_ALLOWED_ROOTS` and `find_python_files()` ignores symlink escapes pointing outside repository boundaries.
5. **Resource, Concurrency, and Abuse Limits (`reach/config.py`, `reach/api.py`):**
   - `REACH_MAX_REPO_SIZE_KB` (`150000` KB) & `REACH_MAX_CLONE_BYTES` (`150 MB`) bound downloaded repository sizes.
   - `REACH_MAX_REPO_FILES` (`500` files) & `REACH_MAX_FILE_BYTES` (`1 MB`) + `ast.parse` `RecursionError` catching bound memory and CPU consumption.
   - `REACH_CLONE_TIMEOUT_SECONDS` (`45s`), `REACH_ANALYSIS_TIMEOUT_SECONDS` (`60s`), and `REACH_GIT_TIMEOUT_SECONDS` (`20s`) bound worst-case latency.
   - `REACH_MAX_CONCURRENT_ANALYSES` (`4` bounded semaphore slots) prevents concurrent users from exhausting container memory (`HTTP 503` + `Retry-After: 5`).
   - Per-IP sliding-window rate limiter (`REACH_RATE_LIMIT_PER_MINUTE=60` in `public` mode) guards against abusive bursts, trusting `X-Forwarded-For` only when `REACH_TRUST_PROXY=true`.
6. **Credential Hygiene & XSS/Markdown Defenses:**
   - Visitor GitHub tokens are **never** requested or accepted. Any optional server-side `GITHUB_TOKEN` comes solely from environment variables and is omitted from exceptions and responses.
   - `reach/report.py` strips control/newline characters and neutralizes raw HTML tags (`<script>`, `<img>`, etc.); React renders Markdown strictly through JSX without `dangerouslySetInnerHTML` or clickable untrusted links.
   - Responses include `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, and `Permissions-Policy`.

---

## 2. Known Security Limitations (Honest Assessment)

- **In-Memory Rate Limiter & Semaphore:** Concurrency slots and per-IP rate limits live in process memory, requiring single-worker deployment (`--workers 1`) unless backed by an external Redis store across replicas.
- **No Linux Container/cgroup Sandboxing Per Git Child:** Git runs as the unprivileged non-root container user with strict config flags, `--no-checkout`, timeouts, and size checks rather than per-subprocess `seccomp`/`rlimit` namespaces; hosting platforms provide the outer container sandbox.
- **Public-Only GitHub API Limits Without Token:** Unauthenticated servers share GitHub's 60 req/hr IP quota for REST metadata (while `git clone` and `git ls-remote` continue working without REST API quota); configure a minimal read-only `GITHUB_TOKEN` on hosted servers for reliable branch/PR metadata loading.

---

## 3. Reporting a Vulnerability

Please report security issues privately via GitHub Security Advisories rather than opening a public issue with exploit details.
