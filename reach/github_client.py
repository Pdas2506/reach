"""GitHub REST API integration for reading repositories and analyzing pull requests."""

import io
import os
from pathlib import PurePosixPath
import re
from urllib.parse import urlparse
import zipfile

import httpx

from reach.analyzer import IGNORED_DIRS, analyze_code
from reach.config import get_max_file_bytes
from reach.git_diff import (
    classify_file_classes,
    classify_file_functions,
    parse_patch_hunks,
    validate_git_ref,
)
from reach.impact import compute_impact_report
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
        """Return pull requests for a GitHub repository."""
        owner, repo = parse_repo_slug(repo_slug)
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

    def analyze_pull_request(self, repo_slug, pr_number):
        """Fetch PR diff & source files from GitHub and run REACH impact analysis."""
        owner, repo = parse_repo_slug(repo_slug)
        if not isinstance(pr_number, int) or pr_number < 1:
            raise ValueError("Pull request number must be a positive integer.")

        pr_data = self._request(
            "GET", f"/repos/{owner}/{repo}/pulls/{pr_number}"
        ).json()
        base_sha = validate_git_ref(pr_data["base"]["sha"])
        head_sha = validate_git_ref(pr_data["head"]["sha"])
        base_ref = pr_data["base"]["ref"]
        head_ref = pr_data["head"]["ref"]

        pr_files_data = self._request(
            "GET",
            f"/repos/{owner}/{repo}/pulls/{pr_number}/files",
            params={"per_page": 100},
        ).json()

        changed_py_entries = []
        for item in pr_files_data:
            raw_filename = item.get("filename", "")
            if not raw_filename.endswith(".py"):
                continue
            item = dict(item)
            item["filename"] = sanitize_relative_repo_path(raw_filename)
            if item.get("previous_filename"):
                item["previous_filename"] = sanitize_relative_repo_path(item["previous_filename"])
            changed_py_entries.append(item)

        changed_py_paths = [
            item["filename"] for item in changed_py_entries
            if item.get("status") != "removed"
        ]

        head_sources, extra_warnings = self._fetch_sources_from_zip_archive(
            owner, repo, head_sha, must_include=changed_py_paths
        )
        if head_sources is None:
            repo_py_files, extra_warnings = self._list_repo_python_files(
                owner, repo, head_sha, must_include=changed_py_paths
            )
            head_sources = {
                file_path: self._fetch_raw_file(owner, repo, file_path, head_sha)
                for file_path in repo_py_files
            }

        repo_analyses = {}
        for file_path, source_code in head_sources.items():
            analysis = analyze_code(source_code)
            analysis["file_path"] = file_path
            repo_analyses[file_path] = analysis

        changed_files = []
        added = []
        modified = []
        deleted = []
        added_classes = []
        modified_classes = []
        deleted_classes = []
        base_sources = {}

        for item in changed_py_entries:
            file_path = item["filename"]
            gh_status = item.get("status", "modified")
            status = "deleted" if gh_status == "removed" else (
                "added" if gh_status == "added" else "modified"
            )
            hunks = parse_patch_hunks(item.get("patch", ""))

            changed_files.append({
                "file_path": file_path,
                "status": status,
                "old_lines": hunks["old_lines"],
                "new_lines": hunks["new_lines"],
            })

            old_code = ""
            if status != "added":
                old_path = item.get("previous_filename") or file_path
                old_code = self._fetch_raw_file(owner, repo, old_path, base_sha)
                base_sources[old_path] = old_code

            new_code = ""
            if status != "deleted":
                new_code = head_sources.get(file_path) or self._fetch_raw_file(
                    owner, repo, file_path, head_sha
                )

            classified = classify_file_functions(
                old_code,
                new_code,
                hunks["old_lines"],
                hunks["new_lines"],
            )
            class_classified = classify_file_classes(
                old_code,
                new_code,
                hunks["old_lines"],
                hunks["new_lines"],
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
                base_py_files, _ = self._list_repo_python_files(
                    owner, repo, base_sha, must_include=list(base_sources.keys())
                )
                for fp in base_py_files:
                    src = base_sources.get(fp) or self._fetch_raw_file(owner, repo, fp, base_sha)
                    base_analysis = analyze_code(src)
                    base_analysis["file_path"] = fp
                    base_analyses[fp] = base_analysis
            except FileNotFoundError:
                for fp, src in base_sources.items():
                    if src:
                        base_analysis = analyze_code(src)
                        base_analysis["file_path"] = fp
                        base_analyses[fp] = base_analysis

        changes = {
            "changed_files": changed_files,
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
