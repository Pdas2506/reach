"""GitHub REST API integration for reading repositories and analyzing pull requests."""

import io
import os
from pathlib import PurePosixPath
import re
from urllib.parse import urlparse
import zipfile

import httpx

from reach.analyzer import IGNORED_DIRS
from reach.config import get_max_file_bytes, get_max_repo_size_kb
from reach.git_diff import (
    classify_file_classes,
    classify_file_functions,
    parse_patch_hunks,
    validate_git_ref,
)
from reach.impact import compute_impact_report
from reach.languages import (
    AST_CAPABILITIES,
    analyze_source_for_file,
    detect_file_language,
    is_ast_supported_file,
    is_ast_supported_language,
)
from reach.remote_git import (
    analyze_remote_pull_request,
    analyze_remote_repository,
    list_remote_branches,
)
from reach.security import sanitize_relative_repo_path

GITHUB_API_BASE = "https://api.github.com"
ALLOWED_GITHUB_DOWNLOAD_HOSTS = {
    "github.com",
    "api.github.com",
    "codeload.github.com",
    "objects.githubusercontent.com",
    "raw.githubusercontent.com",
}
REPO_SLUG_PATTERN = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
OWNER_OR_REPO_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
VALID_PR_STATES = {"open", "closed", "all"}
MAX_REPO_PYTHON_FILES = 150
MAX_ARCHIVE_BYTES = 25 * 1024 * 1024
MAX_UNCOMPRESSED_ARCHIVE_BYTES = 25 * 1024 * 1024
MAX_REDIRECTS = 3


def parse_repo_slug(repo_slug):
    """Validate and split a GitHub 'owner/repo' string safely."""
    if not isinstance(repo_slug, str) or not repo_slug.strip():
        raise ValueError("GitHub repository must be in 'owner/repo' format.")

    cleaned = repo_slug.strip()
    if ".." in cleaned or not REPO_SLUG_PATTERN.match(cleaned):
        raise ValueError(
            f"Invalid GitHub repository '{repo_slug}'. Expected 'owner/repo'."
        )

    owner, repo = cleaned.split("/", 1)
    if not OWNER_OR_REPO_PATTERN.match(owner) or not OWNER_OR_REPO_PATTERN.match(repo):
        raise ValueError(
            f"Invalid GitHub repository '{repo_slug}'. Expected 'owner/repo'."
        )
    return owner, repo


def _parse_github_url_parts(raw_url):
    """Validate an HTTPS GitHub URL strictly against SSRF and userinfo smuggling."""
    cleaned = str(raw_url or "").strip()
    if not cleaned:
        raise ValueError("GitHub URL must be a non-empty string.")
    if any(ch.isspace() for ch in cleaned) or any(ord(ch) < 32 for ch in cleaned):
        raise ValueError("GitHub URL contains invalid characters.")

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https":
        raise ValueError("Only HTTPS GitHub URLs (https://github.com/...) are permitted.")
    if (parsed.hostname or "").lower() != "github.com":
        raise ValueError("Only github.com repository URLs are permitted.")
    if parsed.username or parsed.password or parsed.port is not None:
        raise ValueError("GitHub URL cannot include embedded credentials or custom ports.")
    if parsed.query or parsed.fragment or parsed.params:
        raise ValueError("GitHub URL cannot contain query parameters or fragments.")

    segments = [seg for seg in parsed.path.split("/") if seg]
    if any(seg in {".", ".."} for seg in segments):
        raise ValueError("GitHub URL contains disallowed path traversal segments.")
    return segments


def parse_github_repo_url(repo_input):
    """Parse either 'owner/repo' or 'https://github.com/owner/repo[...]' safely."""
    if not isinstance(repo_input, str) or not repo_input.strip():
        raise ValueError("Provide a public GitHub repository URL or 'owner/repo'.")

    cleaned = repo_input.strip()
    if "://" in cleaned or cleaned.startswith(("http:", "https:", "ssh:", "git:", "file:", "//")):
        segments = _parse_github_url_parts(cleaned)
        if len(segments) < 2:
            raise ValueError(
                "Invalid GitHub repository URL. Expected 'https://github.com/owner/repo'."
            )
        owner = segments[0]
        repo = segments[1][:-4] if segments[1].endswith(".git") else segments[1]
        if len(segments) > 2 and segments[2] not in {"tree", "commits", "blob", "releases"}:
            raise ValueError(
                "Invalid GitHub repository URL. Expected 'https://github.com/owner/repo'."
            )
        return parse_repo_slug(f"{owner}/{repo}")

    if ":" in cleaned or "@" in cleaned:
        raise ValueError(
            "Invalid GitHub repository format. Expected 'https://github.com/owner/repo' or 'owner/repo'."
        )

    trimmed = cleaned[:-4] if cleaned.endswith(".git") else cleaned.strip("/")
    return parse_repo_slug(trimmed)


def parse_github_pr_url(pr_url):
    """Parse 'https://github.com/owner/repo/pull/<number>' into (owner, repo, pr_number)."""
    segments = _parse_github_url_parts(pr_url)
    if len(segments) < 4 or segments[2] != "pull":
        raise ValueError(
            "Invalid GitHub Pull Request URL. Expected 'https://github.com/owner/repo/pull/123'."
        )
    owner, repo = parse_repo_slug(f"{segments[0]}/{segments[1]}")
    if not segments[3].isdigit():
        raise ValueError("Pull Request URL must include a numeric pull request ID.")
    pr_number = int(segments[3])
    if pr_number < 1:
        raise ValueError("Pull request number must be positive.")
    return owner, repo, pr_number
    return owner, repo


class GitHubClient:
    """Client for fetching pull request data and Python source files from GitHub."""

    def __init__(self, token=None, http_client=None):
        resolved_token = token
        if resolved_token is None:
            resolved_token = os.environ.get("GITHUB_TOKEN", "").strip() or None

        self._token = resolved_token
        self._owns_client = http_client is None
        if http_client is not None:
            self._client = http_client
        else:
            headers = {
                "Accept": "application/vnd.github+json",
                "User-Agent": "REACH-Impact-Analyzer",
            }
            if resolved_token:
                headers["Authorization"] = f"Bearer {resolved_token}"
            self._client = httpx.Client(
                base_url=GITHUB_API_BASE,
                headers=headers,
                timeout=15.0,
            )

    def close(self):
        """Close the underlying HTTP client if owned by this instance."""
        if self._owns_client:
            self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def _request(self, method, path, params=None, accept=None):
        """Perform a GitHub API request and map HTTP errors cleanly."""
        headers = {}
        if accept:
            headers["Accept"] = accept

        try:
            response = self._client.request(
                method,
                path,
                params=params,
                headers=headers or None,
            )
        except httpx.HTTPError as error:
            raise RuntimeError(
                f"Failed to contact GitHub API ({type(error).__name__})."
            )

        if response.status_code == 404:
            raise FileNotFoundError(f"GitHub resource not found: {path}")
        if response.status_code in (401, 403):
            raise PermissionError(
                "GitHub API access denied or rate limit exceeded. "
                "Configure GITHUB_TOKEN environment variable for authenticated access."
            )
        if response.status_code == 422:
            raise ValueError(f"GitHub rejected request for {path}.")
        if response.status_code >= 400:
            raise RuntimeError(
                f"GitHub API error ({response.status_code}) for {path}."
            )

        return response

    def list_pull_requests(self, repo_slug, state="open"):
        """Return pull requests for a GitHub repository (URL or owner/repo)."""
        owner, repo = parse_github_repo_url(repo_slug)
        if state not in VALID_PR_STATES:
            raise ValueError(
                f"Invalid PR state '{state}'. Must be one of: open, closed, all."
            )

        response = self._request(
            "GET",
            f"/repos/{owner}/{repo}/pulls",
            params={"state": state, "per_page": 25},
        )
        pulls = []
        for item in response.json():
            pulls.append({
                "number": item["number"],
                "title": item["title"],
                "state": item["state"],
                "author": item.get("user", {}).get("login", "unknown"),
                "base_ref": item["base"]["ref"],
                "head_ref": item["head"]["ref"],
                "html_url": item.get("html_url", ""),
            })
        return pulls

    def get_repository_info(self, repo_input):
        """Validate a public GitHub repository and load branches, commits, and language info."""
        owner, repo = parse_github_repo_url(repo_input)
        slug = f"{owner}/{repo}"
        warnings = []
        branches = []
        recent_commits = []
        default_branch = "main"
        description = ""
        primary_language = None
        languages = {}
        size_kb = 0
        is_private = False

        try:
            meta = self._request("GET", f"/repos/{owner}/{repo}").json()
            is_private = bool(meta.get("private"))
            if is_private:
                raise PermissionError(
                    "Repository is private or requires authorization. "
                    "REACH analyzes public GitHub repositories without visitor authentication."
                )

            size_kb = int(meta.get("size") or 0)
            max_kb = get_max_repo_size_kb()
            if size_kb > max_kb:
                raise ValueError(
                    f"Repository size ({size_kb // 1024} MB) exceeds the {max_kb // 1024} MB public analysis limit."
                )

            default_branch = meta.get("default_branch") or "main"
            description = (meta.get("description") or "")[:240]
            primary_language = meta.get("language")

            try:
                languages = self._request("GET", f"/repos/{owner}/{repo}/languages").json()
            except (RuntimeError, PermissionError, FileNotFoundError):
                languages = {}

            branches_resp = self._request(
                "GET", f"/repos/{owner}/{repo}/branches", params={"per_page": 50}
            ).json()
            branches = sorted(
                {item.get("name", "").strip() for item in branches_resp if item.get("name")}
            )

            try:
                commits_resp = self._request(
                    "GET", f"/repos/{owner}/{repo}/commits", params={"per_page": 15}
                ).json()
                for c in commits_resp:
                    sha = (c.get("sha") or "")[:7]
                    msg = ((c.get("commit") or {}).get("message") or "").splitlines()[0][:80]
                    if sha:
                        recent_commits.append({"sha": sha, "message": msg})
            except (RuntimeError, PermissionError, FileNotFoundError):
                recent_commits = []
        except PermissionError:
            if not self._owns_client:
                raise
            # Unauthenticated GitHub REST rate limit fallback using git ls-remote.
            branches = list_remote_branches(owner, repo)
            if branches:
                default_branch = "main" if "main" in branches else (
                    "master" if "master" in branches else branches[0]
                )
            warnings.append(
                "GitHub REST API rate limit reached; branch list loaded via remote Git ls-remote."
            )

        ast_langs = []
        file_only_langs = []
        if languages:
            for lang in languages:
                if is_ast_supported_language(lang):
                    ast_langs.append(lang)
                else:
                    file_only_langs.append(lang)
            if not ast_langs and file_only_langs:
                warnings.append(
                    f"Detected {', '.join(file_only_langs[:4])}; REACH will provide file-level diff "
                    "and language analysis (AST dependency graphing covers Python, JavaScript/JSX, TypeScript/TSX, and Java)."
                )
        elif primary_language and not is_ast_supported_language(primary_language):
            warnings.append(
                f"Primary language is {primary_language}; REACH will provide file-level diff and language analysis."
            )

        return {
            "repo": slug,
            "html_url": f"https://github.com/{slug}",
            "default_branch": default_branch,
            "description": description,
            "primary_language": primary_language,
            "languages": languages,
            "supported_languages": ast_langs or (
                [primary_language] if primary_language and is_ast_supported_language(primary_language) else []
            ),
            "language_capabilities": {
                lang: AST_CAPABILITIES[lang] if is_ast_supported_language(lang) else ["file_diff"]
                for lang in (languages or ({primary_language: 1} if primary_language else {}))
            },
            "size_kb": size_kb,
            "is_private": is_private,
            "python_detected": "Python" in (languages or {}) or primary_language == "Python",
            "branches": branches,
            "recent_commits": recent_commits,
            "warnings": warnings,
        }

    def _resolve_ref_via_api(self, owner, repo, ref):
        """Resolve a branch or short commit SHA via GitHub REST API when available."""
        safe_ref = validate_git_ref(ref)
        if "~" in safe_ref or "^" in safe_ref:
            # Resolve prefix (e.g. '7f4dcf8' in '7f4dcf8~1') if it looks like a short commit SHA.
            sep = "~" if "~" in safe_ref else "^"
            prefix, suffix = safe_ref.split(sep, 1)
            if 4 <= len(prefix) < 40 and all(c in "0123456789abcdefABCDEF" for c in prefix):
                try:
                    data = self._request("GET", f"/repos/{owner}/{repo}/commits/{prefix}").json()
                    full_sha = data.get("sha")
                    if full_sha:
                        return f"{full_sha}{sep}{suffix}"
                except (RuntimeError, PermissionError, FileNotFoundError):
                    return safe_ref
            return safe_ref

        if 4 <= len(safe_ref) < 40 and all(c in "0123456789abcdefABCDEF" for c in safe_ref):
            try:
                data = self._request("GET", f"/repos/{owner}/{repo}/commits/{safe_ref}").json()
                return data.get("sha") or safe_ref
            except (RuntimeError, PermissionError, FileNotFoundError):
                return safe_ref
        return safe_ref

    def analyze_repository_comparison(self, repo_input, base_ref, target_ref):
        """Validate a public GitHub repository and compare two branches/commits in isolation."""
        owner, repo = parse_github_repo_url(repo_input)
        safe_base = validate_git_ref(base_ref)
        safe_target = validate_git_ref(target_ref)

        # Preflight check size/visibility when API quota permits; fallback seamlessly if rate limited.
        try:
            meta = self._request("GET", f"/repos/{owner}/{repo}").json()
            if meta.get("private"):
                raise PermissionError(
                    "Repository is private or requires authorization. "
                    "REACH analyzes public GitHub repositories without visitor authentication."
                )
            size_kb = int(meta.get("size") or 0)
            max_kb = get_max_repo_size_kb()
            if size_kb > max_kb:
                raise ValueError(
                    f"Repository size ({size_kb // 1024} MB) exceeds the {max_kb // 1024} MB public analysis limit."
                )
        except PermissionError as error:
            if "private" in str(error).lower():
                raise
            # Rate limit hit; remote git clone will still verify public access safely.

        resolved_base = self._resolve_ref_via_api(owner, repo, safe_base)
        resolved_target = self._resolve_ref_via_api(owner, repo, safe_target)
        result = analyze_remote_repository(owner, repo, resolved_base, resolved_target)
        result["base_ref"] = safe_base
        result["target_ref"] = safe_target
        return result

    def _fetch_raw_file(self, owner, repo, file_path, ref):
        """Fetch raw file text from GitHub at a validated ref and relative path."""
        safe_ref = validate_git_ref(ref)
        safe_file_path = sanitize_relative_repo_path(file_path)

        if self._owns_client and not self._token:
            try:
                raw_resp = httpx.get(
                    f"https://raw.githubusercontent.com/{owner}/{repo}/{safe_ref}/{safe_file_path}",
                    headers={"User-Agent": "REACH-Impact-Analyzer"},
                    follow_redirects=False,
                    timeout=15.0,
                )
                if raw_resp.status_code == 200:
                    max_file_bytes = get_max_file_bytes()
                    if len(raw_resp.content) > max_file_bytes:
                        raise ValueError(
                            f"GitHub file '{safe_file_path}' exceeds maximum allowed size ({max_file_bytes} bytes)."
                        )
                    return raw_resp.text
            except httpx.HTTPError:
                pass

        response = self._request(
            "GET",
            f"/repos/{owner}/{repo}/contents/{safe_file_path}",
            params={"ref": safe_ref},
            accept="application/vnd.github.raw+json",
        )
        max_file_bytes = get_max_file_bytes()
        if len(response.content) > max_file_bytes:
            raise ValueError(
                f"GitHub file '{safe_file_path}' exceeds maximum allowed size ({max_file_bytes} bytes)."
            )
        return response.text

    def _list_repo_python_files(self, owner, repo, ref, must_include=None):
        """List .py files in a GitHub repo at ref, skipping ignored directories."""
        response = self._request(
            "GET",
            f"/repos/{owner}/{repo}/git/trees/{ref}",
            params={"recursive": "1"},
        )
        tree_data = response.json()
        extra_warnings = []

        if tree_data.get("truncated"):
            extra_warnings.append(
                "GitHub repository tree response was truncated; analysis covers available files only."
            )

        py_files = []
        for entry in tree_data.get("tree", []):
            if entry.get("type") != "blob":
                continue
            path = entry.get("path", "")
            if not path.endswith(".py"):
                continue
            parts = PurePosixPath(path).parts
            if any(part in IGNORED_DIRS for part in parts):
                continue
            py_files.append(path)

        py_files = sorted(set(py_files))
        if len(py_files) > MAX_REPO_PYTHON_FILES:
            required = [p for p in (must_include or []) if p in py_files]
            remaining = [p for p in py_files if p not in required]
            py_files = sorted(set(required + remaining[: max(0, MAX_REPO_PYTHON_FILES - len(required))]))
            extra_warnings.append(
                f"Repository exceeds {MAX_REPO_PYTHON_FILES} Python files; "
                f"static graph covers the first {MAX_REPO_PYTHON_FILES} files."
            )

        return py_files, extra_warnings

    def _safe_get_github_archive(self, url_or_path, use_api_client=False):
        """Fetch a GitHub archive URL while enforcing strict HTTPS redirect allowlisting."""
        current_target = url_or_path
        using_api_client = use_api_client

        for _ in range(MAX_REDIRECTS + 1):
            if using_api_client:
                resp = self._client.get(current_target, follow_redirects=False)
            else:
                parsed = urlparse(current_target)
                if (
                    parsed.scheme != "https"
                    or (parsed.hostname or "").lower() not in ALLOWED_GITHUB_DOWNLOAD_HOSTS
                ):
                    return None
                resp = httpx.get(
                    current_target,
                    headers={"User-Agent": "REACH-Impact-Analyzer"},
                    follow_redirects=False,
                    timeout=20.0,
                )

            if resp.status_code in (301, 302, 303, 307, 308):
                location = resp.headers.get("Location", "").strip()
                parsed_loc = urlparse(location)
                if (
                    parsed_loc.scheme != "https"
                    or (parsed_loc.hostname or "").lower() not in ALLOWED_GITHUB_DOWNLOAD_HOSTS
                ):
                    return None
                current_target = location
                # Drop API Authorization header when redirected to codeload/objects hosts.
                using_api_client = False
                continue

            return resp

        return None

    def _fetch_sources_from_zip_archive(self, owner, repo, ref, must_include=None):
        """Download repo snapshot as a zip archive with redirect and zip-bomb protections."""
        if not self._owns_client:
            return None, []

        safe_ref = validate_git_ref(ref)
        max_file_bytes = get_max_file_bytes()

        try:
            if self._token:
                resp = self._safe_get_github_archive(
                    f"/repos/{owner}/{repo}/zipball/{safe_ref}",
                    use_api_client=True,
                )
            else:
                resp = self._safe_get_github_archive(
                    f"https://codeload.github.com/{owner}/{repo}/zip/{safe_ref}",
                    use_api_client=False,
                )
            if resp is None or resp.status_code != 200 or len(resp.content) > MAX_ARCHIVE_BYTES:
                return None, []

            entries = {}
            total_uncompressed = 0
            with zipfile.ZipFile(io.BytesIO(resp.content)) as archive:
                for info in archive.infolist():
                    if info.is_dir() or info.file_size > max_file_bytes:
                        continue
                    # Skip symlinks inside zip archives (Unix mode 0o120000).
                    unix_mode = (info.external_attr >> 16) & 0o170000
                    if unix_mode == 0o120000:
                        continue
                    total_uncompressed += max(0, info.file_size)
                    if total_uncompressed > MAX_UNCOMPRESSED_ARCHIVE_BYTES:
                        return None, [
                            "GitHub repository archive exceeded uncompressed size limit; falling back to tree fetch."
                        ]
                    parts = PurePosixPath(info.filename).parts
                    if len(parts) < 2:
                        continue
                    raw_rel_path = "/".join(parts[1:])
                    try:
                        rel_path = sanitize_relative_repo_path(raw_rel_path)
                    except ValueError:
                        continue
                    if not rel_path.endswith(".py"):
                        continue
                    if any(part in IGNORED_DIRS for part in PurePosixPath(rel_path).parts):
                        continue
                    entries[rel_path] = info

                py_files = sorted(entries.keys())
                extra_warnings = []
                if len(py_files) > MAX_REPO_PYTHON_FILES:
                    required = [p for p in (must_include or []) if p in entries]
                    remaining = [p for p in py_files if p not in required]
                    py_files = sorted(
                        set(required + remaining[: max(0, MAX_REPO_PYTHON_FILES - len(required))])
                    )
                    extra_warnings.append(
                        f"Repository exceeds {MAX_REPO_PYTHON_FILES} Python files; "
                        f"static graph covers the first {MAX_REPO_PYTHON_FILES} files."
                    )

                sources = {}
                for rel_path in py_files:
                    sources[rel_path] = archive.read(entries[rel_path]).decode("utf-8", errors="replace")

                return sources, extra_warnings
        except (httpx.HTTPError, zipfile.BadZipFile, OSError):
            return None, []

    def analyze_pull_request(self, repo_slug, pr_number=None):
        """Fetch PR diff & source files from GitHub (including forks) and run REACH impact analysis."""
        if pr_number is None:
            owner, repo, pr_number = parse_github_pr_url(repo_slug)
        else:
            owner, repo = parse_github_repo_url(repo_slug)

        if not isinstance(pr_number, int) or pr_number < 1:
            raise ValueError("Pull request number must be a positive integer.")

        pr_data = self._request(
            "GET", f"/repos/{owner}/{repo}/pulls/{pr_number}"
        ).json()
        base_sha = validate_git_ref(pr_data["base"]["sha"])
        head_sha = validate_git_ref(pr_data["head"]["sha"])
        base_ref = pr_data["base"]["ref"]
        head_ref = pr_data["head"]["ref"]

        head_repo_full = ((pr_data.get("head") or {}).get("repo") or {}).get("full_name")
        is_fork = bool(head_repo_full and head_repo_full.lower() != f"{owner}/{repo}".lower())

        # In live production runs, use an isolated --no-checkout clone fetching refs/pull/<pr>/head
        # so fork PRs, deleted forks, and multi-file diffs resolve safely with zero code execution.
        if self._owns_client:
            pr_meta = {
                "number": pr_data["number"],
                "title": pr_data["title"],
                "state": pr_data["state"],
                "author": (pr_data.get("user") or {}).get("login", "unknown"),
                "base_ref": base_ref,
                "head_ref": head_ref,
                "base_sha": base_sha,
                "head_sha": head_sha,
                "html_url": pr_data.get("html_url", ""),
                "is_fork": is_fork,
            }
            try:
                return analyze_remote_pull_request(owner, repo, pr_meta)
            except ValueError as error:
                if "Unsupported repository language" in str(error):
                    raise
            except (PermissionError, FileNotFoundError):
                raise
            except RuntimeError:
                # Fall back to GitHub REST snapshot fetch if remote git clone fails transiently.
                pass

        head_owner, head_repo = (
            parse_repo_slug(head_repo_full) if is_fork else (owner, repo)
        )

        pr_files_data = self._request(
            "GET",
            f"/repos/{owner}/{repo}/pulls/{pr_number}/files",
            params={"per_page": 100},
        ).json()

        changed_entries = []
        for item in pr_files_data:
            raw_filename = item.get("filename", "")
            if not raw_filename:
                continue
            item = dict(item)
            item["filename"] = sanitize_relative_repo_path(raw_filename)
            if item.get("previous_filename"):
                item["previous_filename"] = sanitize_relative_repo_path(item["previous_filename"])
            changed_entries.append(item)

        changed_ast_paths = [
            item["filename"] for item in changed_entries
            if item.get("status") != "removed" and is_ast_supported_file(item["filename"])
        ]

        head_sources, extra_warnings = self._fetch_sources_from_zip_archive(
            head_owner, head_repo, head_sha, must_include=changed_ast_paths
        )
        all_repo_files = []
        if head_sources is None:
            tree_resp = self._request(
                "GET",
                f"/repos/{head_owner}/{head_repo}/git/trees/{head_sha}",
                params={"recursive": "1"},
            ).json()
            if tree_resp.get("truncated"):
                extra_warnings.append(
                    "GitHub repository tree response was truncated; analysis covers available files only."
                )
            for entry in tree_resp.get("tree", []):
                if entry.get("type") != "blob":
                    continue
                path = entry.get("path", "")
                if not path:
                    continue
                parts = PurePosixPath(path).parts
                if any(part in IGNORED_DIRS for part in parts):
                    continue
                all_repo_files.append(path)
            ast_repo_files = sorted(set(p for p in all_repo_files if is_ast_supported_file(p)))
            if len(ast_repo_files) > MAX_REPO_PYTHON_FILES:
                required = [p for p in changed_ast_paths if p in ast_repo_files]
                remaining = [p for p in ast_repo_files if p not in required]
                ast_repo_files = sorted(
                    set(required + remaining[: max(0, MAX_REPO_PYTHON_FILES - len(required))])
                )
                extra_warnings.append(
                    f"Repository exceeds {MAX_REPO_PYTHON_FILES} AST-supported source files; "
                    f"static graph covers the first {MAX_REPO_PYTHON_FILES} files."
                )
            head_sources = {
                file_path: self._fetch_raw_file(head_owner, head_repo, file_path, head_sha)
                for file_path in ast_repo_files
            }

        if is_fork:
            extra_warnings.append(
                f"Analyzed pull request originates from fork '{head_owner}/{head_repo}'."
            )

        repo_analyses = {}
        for file_path, source_code in head_sources.items():
            if is_ast_supported_file(file_path):
                analysis = analyze_source_for_file(file_path, source_code)
                analysis["file_path"] = file_path
                repo_analyses[file_path] = analysis

        changed_files = []
        changed_file_details = []
        added = []
        modified = []
        deleted = []
        added_classes = []
        modified_classes = []
        deleted_classes = []
        base_sources = {}

        for item in changed_entries:
            file_path = item["filename"]
            gh_status = item.get("status", "modified")
            status = "deleted" if gh_status == "removed" else (
                "added" if gh_status == "added" else "modified"
            )
            hunks = parse_patch_hunks(item.get("patch", ""))
            ast_supported = is_ast_supported_file(file_path)

            changed_files.append({
                "file_path": file_path,
                "status": status,
                "old_lines": hunks["old_lines"],
                "new_lines": hunks["new_lines"],
            })
            changed_file_details.append({
                "file_path": file_path,
                "status": status,
                "language": detect_file_language(file_path),
                "analysis_mode": "ast_and_graph" if ast_supported else "file_diff_only",
                "lines_added": len(hunks["new_lines"]),
                "lines_deleted": len(hunks["old_lines"]),
            })

            if not ast_supported:
                continue

            old_code = ""
            if status != "added":
                old_path = item.get("previous_filename") or file_path
                old_code = self._fetch_raw_file(owner, repo, old_path, base_sha)
                base_sources[old_path] = old_code

            new_code = ""
            if status != "deleted":
                new_code = head_sources.get(file_path) or self._fetch_raw_file(
                    head_owner, head_repo, file_path, head_sha
                )

            classified = classify_file_functions(
                old_code,
                new_code,
                hunks["old_lines"],
                hunks["new_lines"],
                file_path=file_path,
            )
            class_classified = classify_file_classes(
                old_code,
                new_code,
                hunks["old_lines"],
                hunks["new_lines"],
                file_path=file_path,
            )
            for name in classified["added"]:
                added.append(f"{file_path}::{name}")
            for name in classified["modified"]:
                modified.append(f"{file_path}::{name}")
            for name in classified["deleted"]:
                deleted.append(f"{file_path}::{name}")
            for name in class_classified["added"]:
                added_classes.append(f"{file_path}::{name}")
            for name in class_classified["modified"]:
                modified_classes.append(f"{file_path}::{name}")
            for name in class_classified["deleted"]:
                deleted_classes.append(f"{file_path}::{name}")

        base_analyses = {}
        if deleted or deleted_classes:
            try:
                base_ast_files = []
                base_tree = self._request(
                    "GET",
                    f"/repos/{owner}/{repo}/git/trees/{base_sha}",
                    params={"recursive": "1"},
                ).json()
                for entry in base_tree.get("tree", []):
                    if entry.get("type") == "blob" and is_ast_supported_file(entry.get("path", "")):
                        base_ast_files.append(entry["path"])
                for fp in sorted(set(base_ast_files))[:MAX_REPO_PYTHON_FILES]:
                    src = base_sources.get(fp) or self._fetch_raw_file(owner, repo, fp, base_sha)
                    base_analysis = analyze_source_for_file(fp, src)
                    base_analysis["file_path"] = fp
                    base_analyses[fp] = base_analysis
            except FileNotFoundError:
                for fp, src in base_sources.items():
                    if src and is_ast_supported_file(fp):
                        base_analysis = analyze_source_for_file(fp, src)
                        base_analysis["file_path"] = fp
                        base_analyses[fp] = base_analysis

        changes = {
            "changed_files": changed_files,
            "changed_file_details": changed_file_details,
            "added": sorted(added),
            "modified": sorted(modified),
            "deleted": sorted(deleted),
            "changed_classes": {
                "added": sorted(added_classes),
                "modified": sorted(modified_classes),
                "deleted": sorted(deleted_classes),
            },
        }
        report = compute_impact_report(
            repo_analyses,
            changes,
            extra_warnings=extra_warnings,
            base_analyses=base_analyses or None,
            base_ref=base_ref,
            repo_file_paths=all_repo_files or list(head_sources.keys()),
        )

        return {
            "repo": f"{owner}/{repo}",
            "pull_request": {
                "number": pr_data["number"],
                "title": pr_data["title"],
                "state": pr_data["state"],
                "author": pr_data.get("user", {}).get("login", "unknown"),
                "base_ref": base_ref,
                "head_ref": head_ref,
                "html_url": pr_data.get("html_url", ""),
            },
            "base_ref": base_ref,
            "target_ref": head_ref,
            **report,
        }
