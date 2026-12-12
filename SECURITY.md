# Security Policy & Threat Model

REACH inspects third-party and local Python repositories. Because analyzed repositories may be untrusted (for example, external public GitHub Pull Requests), REACH is architected around strict non-execution, strict boundary validation, and explicit mode separation.

---

## 1. Core Security Guarantees

1. **Zero Untrusted Code Execution:**
   - REACH exclusively parses source files into syntax trees using Python's built-in `ast.parse()`.
   - Analyzed repository files are **never** imported, executed, evaluated (`eval`/`exec`/`compile(..., exec)`), or run via `pytest` or project build hooks.
2. **Local vs. Public Filesystem Isolation (`REACH_MODE`):**
   - **`local` mode:** Restricts Git access to explicitly permitted roots (`REACH_ALLOWED_ROOTS`, defaulting to the working directory) using resolved `Path.is_relative_to()` checks. Symlink escapes pointing outside repository roots are ignored during `.py` discovery (`find_python_files` and `discover_git_repositories`).
   - **`public` mode:** Disables arbitrary local filesystem browsing, branch listing, and repository analysis (`HTTP 403`). If a curated demo repository is explicitly configured via `REACH_PUBLIC_DEMO_REPO`, only the masked logical alias `demo://reach-demo` is accepted and returned—server host paths are never exposed in responses or error messages.
3. **Git Command & Reference Hardening (`reach/git_diff.py`):**
   - Never uses `shell=True`. Commands are passed as argument lists with `--` argument terminators after refs.
   - `validate_git_ref()` rejects leading `-` (Git flag injection), `..`, `@{`, `//`, `.lock` suffixes, control characters, and refs exceeding 256 characters.
   - `sanitize_relative_repo_path()` rejects absolute paths, drive letters (`C:`), `..` traversal, leading `-`, and control characters before building `git show` or GitHub file URLs.
   - Subprocesses run non-interactively (`GIT_TERMINAL_PROMPT=0`, `GIT_ASKPASS=""`, `-c protocol.ext.allow=never`) with bounded execution timeout (`REACH_GIT_TIMEOUT_SECONDS=20`) and bounded stdout size (`REACH_MAX_GIT_OUTPUT_BYTES=16 MB`).
4. **SSRF & Archive / Resource-Exhaustion Defenses (`reach/github_client.py`, `reach/analyzer.py`):**
   - Repository slugs must match `owner/repo` (`^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$`).
   - Redirects when fetching GitHub snapshot archives use `follow_redirects=False` with a strict HTTPS host allowlist (`github.com`, `api.github.com`, `codeload.github.com`, `objects.githubusercontent.com`, `raw.githubusercontent.com`). API `Authorization` headers are dropped before following redirects to download hosts.
   - Archive extraction enforces compressed size caps (`25 MB`), cumulative uncompressed size caps (`25 MB`) against zip bombs, per-file byte limits (`REACH_MAX_FILE_BYTES=1 MB`), zip symlink skipping (`0o120000`), repository Python file caps (`150` on GitHub, `REACH_MAX_REPO_FILES=500` locally), and `RecursionError` handling on deeply nested ASTs.
5. **Credential Hygiene & Error Sanitization:**
   - GitHub tokens (`GITHUB_TOKEN`) are read exclusively from environment variables, never hardcoded, never committed, and omitted from exception messages and API responses.
   - Public deployments sanitize filesystem paths from HTTP error responses (`_sanitize_error_detail`).
6. **API Abuse & Browser Protections (`reach/api.py`, `reach/report.py`, `frontend/`):**
   - Configurable CORS allowlist (`REACH_CORS_ORIGINS`, rejecting `*`).
   - Per-IP sliding-window rate limiter on analysis, branch, and GitHub endpoints (`REACH_RATE_LIMIT_PER_MINUTE=60` default in `public` mode), trusting `X-Forwarded-For` only when `REACH_TRUST_PROXY=true`.
   - Security response headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`).
   - Markdown output (`reach/report.py`) neutralizes raw HTML tags and strips control/newline characters in untrusted titles/routes; React's JSX Markdown preview escapes all rendered text without `dangerouslySetInnerHTML` or clickable untrusted links.

---

## 2. Deployment Security Checklist

Before exposing REACH on a public URL:

- Set `REACH_MODE=public`.
- Keep `REACH_ALLOWED_ROOTS` unset and leave `REACH_PUBLIC_DEMO_REPO` unset unless mounting a curated read-only demo repo.
- Set `REACH_CORS_ORIGINS` strictly to your deployed domain(s) (or empty/same-origin when `REACH_SERVE_STATIC=true`).
- Enable `REACH_TRUST_PROXY=true` only behind a reverse proxy (Fly.io, Render, Cloud Run, Nginx) that overwrites `X-Forwarded-For`, and keep `REACH_RATE_LIMIT_PER_MINUTE` enabled (single worker unless backed by a shared rate-limit store).
- Provide `GITHUB_TOKEN` only via platform secrets, scoped minimally (public-repo read-only or fine-grained read access if needed).

---

## 3. Reporting a Vulnerability

If you discover a security vulnerability in REACH:

1. **Do not** open a public GitHub issue with exploit details.
2. Share a minimal proof-of-concept privately with the repository maintainer via GitHub Private Vulnerability Reporting (Security Advisories) or direct contact.
3. Include affected module/endpoint, reproduction steps, and potential impact so a fix and regression test can be released promptly.
