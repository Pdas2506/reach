"""Hardened isolated remote Git operations for public GitHub repository analysis."""

from collections import Counter
from contextlib import contextmanager
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import tempfile
import threading
import time

from reach.config import (
    get_analysis_timeout_seconds,
    get_clone_depth,
    get_clone_timeout_seconds,
    get_max_clone_bytes,
    get_max_concurrent_analyses,
    get_max_file_bytes,
)
from reach.git_diff import (
    get_git_diff,
    list_python_files_at_ref,
    validate_git_ref,
)
from reach.impact import analyze_impact


class AnalysisBusyError(RuntimeError):
    """Raised when concurrent analysis slots are temporarily exhausted."""


_SEMAPHORE_LOCK = threading.Lock()
_SEMAPHORE_CAPACITY = None
_ANALYSIS_SEMAPHORE = None


def _get_analysis_semaphore():
    """Return a concurrency semaphore sized to REACH_MAX_CONCURRENT_ANALYSES."""
    global _SEMAPHORE_CAPACITY, _ANALYSIS_SEMAPHORE
    desired = get_max_concurrent_analyses()
    with _SEMAPHORE_LOCK:
        if _ANALYSIS_SEMAPHORE is None or _SEMAPHORE_CAPACITY != desired:
            _SEMAPHORE_CAPACITY = desired
            _ANALYSIS_SEMAPHORE = threading.BoundedSemaphore(desired)
        return _ANALYSIS_SEMAPHORE


@contextmanager
def acquire_analysis_slot(wait_timeout=1.5):
    """Acquire a bounded concurrency slot or fail fast with AnalysisBusyError."""
    sem = _get_analysis_semaphore()
    acquired = sem.acquire(timeout=wait_timeout)
    if not acquired:
        raise AnalysisBusyError(
            "Analysis capacity is currently busy with other requests. Please retry shortly."
        )
    try:
        yield
    finally:
        sem.release()


def _hardened_git_env():
    """Return non-interactive Git environment isolated from host Git config."""
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_ASKPASS"] = ""
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    return env


def _hardened_git_prefix(repo_dir=None):
    """Build Git CLI flags that neutralize hooks, submodules, symlinks, and unsafe protocols."""
    prefix = [
        "git",
        "-c", "protocol.allow=never",
        "-c", "protocol.https.allow=always",
        "-c", f"core.hooksPath={os.devnull}",
        "-c", "core.fsmonitor=false",
        "-c", "core.symlinks=false",
        "-c", "submodule.recurse=false",
        "-c", "filter.lfs.smudge=",
        "-c", "filter.lfs.process=",
        "-c", "transfer.fsckObjects=true",
    ]
    if repo_dir is not None:
        prefix.extend(["-C", str(repo_dir)])
    return prefix


def _handle_remove_readonly(func, path, _exc_info):
    """Clear read-only file flags on Windows Git packfiles during cleanup."""
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


def cleanup_temp_dir(path):
    """Remove a temporary directory cleanly across POSIX and Windows."""
    target = Path(path)
    if not target.exists():
        return
    try:
        shutil.rmtree(target, onexc=lambda f, p, e: _handle_remove_readonly(f, p, e))
    except TypeError:
        # Python < 3.12 compatibility fallback if invoked externally
        shutil.rmtree(target, onerror=_handle_remove_readonly)
    except OSError:
        shutil.rmtree(target, ignore_errors=True)


@contextmanager
def isolated_temp_dir(prefix="reach-remote-"):
    """Create a per-request isolated directory guaranteed to be cleaned up."""
    temp_path = Path(tempfile.mkdtemp(prefix=prefix)).resolve()
    try:
        yield temp_path
    finally:
        cleanup_temp_dir(temp_path)


def _dir_size_bytes(directory):
    """Measure total disk size in bytes under directory."""
    total = 0
    for root, _dirs, files in os.walk(directory):
        for filename in files:
            try:
                total += (Path(root) / filename).stat().st_size
            except OSError:
                continue
    return total


def _run_remote_git(args, repo_dir=None, timeout=None):
    """Run a hardened Git CLI command cleanly with bounded timeout."""
    effective_timeout = timeout if timeout is not None else get_clone_timeout_seconds()
    command = _hardened_git_prefix(repo_dir=repo_dir) + args
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=effective_timeout,
            env=_hardened_git_env(),
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            f"Remote Git operation timed out after {effective_timeout:.0f}s."
        )

    if result.returncode != 0:
        stderr = (result.stderr or "").strip()
        lowered = stderr.lower()
        if any(
            marker in lowered
            for marker in (
                "authentication failed",
                "could not read username",
                "terminal prompts disabled",
                "access denied",
                "http basic: access denied",
                "returned error: 403",
                "returned error: 401",
            )
        ):
            raise PermissionError(
                "Repository is private or requires authorization. "
                "REACH analyzes public GitHub repositories without visitor authentication."
            )
        if "repository" in lowered and "not found" in lowered:
            raise FileNotFoundError("GitHub repository was not found.")
        if "couldn't find remote ref" in lowered or "invalid refspec" in lowered:
            raise ValueError("One or more requested branches or revisions do not exist.")
        raise RuntimeError("Remote Git operation failed while fetching repository data.")

    return result.stdout


def canonical_github_git_url(owner, repo):
    """Construct the only allowed HTTPS clone URL for a validated GitHub slug."""
    return f"https://github.com/{owner}/{repo}.git"


def list_remote_branches(owner, repo):
    """List remote branch names using `git ls-remote --heads` without cloning blobs."""
    url = canonical_github_git_url(owner, repo)
    output = _run_remote_git(["ls-remote", "--heads", url], timeout=15.0)
    branches = []
    for line in output.splitlines():
        parts = line.split("\t", 1)
        if len(parts) == 2 and parts[1].startswith("refs/heads/"):
            branches.append(parts[1][len("refs/heads/"):])
    return sorted(set(branches))


def _resolve_commit_in_clone(repo_dir, ref):
    """Resolve a branch, origin/branch, or commit SHA inside an isolated clone."""
    safe_ref = validate_git_ref(ref)
    for candidate in (f"{safe_ref}^{{commit}}", f"origin/{safe_ref}^{{commit}}"):
        proc = subprocess.run(
            _hardened_git_prefix(repo_dir=repo_dir) + ["rev-parse", "--verify", "--quiet", candidate],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10.0,
            env=_hardened_git_env(),
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    return None


def _ensure_revision_available(repo_dir, url, ref, depth):
    """Ensure ref (branch or commit SHA) is fetched and resolved to a commit SHA."""
    resolved = _resolve_commit_in_clone(repo_dir, ref)
    if resolved:
        return resolved

    safe_ref = validate_git_ref(ref)
    # Try fetching branch or commit directly into FETCH_HEAD or remote tracking branch.
    for fetch_args in (
        ["fetch", "--depth", str(depth), url, safe_ref],
        ["fetch", "--depth", "1", url, safe_ref],
    ):
        proc = subprocess.run(
            _hardened_git_prefix(repo_dir=repo_dir) + fetch_args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=get_clone_timeout_seconds(),
            env=_hardened_git_env(),
        )
        if proc.returncode == 0:
            resolved = _resolve_commit_in_clone(repo_dir, safe_ref) or _resolve_commit_in_clone(
                repo_dir, "FETCH_HEAD"
            )
            if resolved:
                return resolved

    raise ValueError(
        f"Git revision '{safe_ref}' was not found or is outside shallow history bounds."
    )


def _enforce_python_repository(repo_dir, base_commit, target_commit, extra_warnings):
    """Ensure analyzed revisions contain Python files, or explain unsupported languages."""
    target_py = list_python_files_at_ref(repo_dir, target_commit)
    base_py = list_python_files_at_ref(repo_dir, base_commit)

    tree_output = _run_remote_git(
        ["ls-tree", "-r", "--name-only", target_commit, "--"],
        repo_dir=repo_dir,
        timeout=15.0,
    )
    all_files = [line.strip() for line in tree_output.splitlines() if line.strip()]
    ext_counts = Counter(
        PurePosixPath(path).suffix.lower() or "<no-ext>" for path in all_files
    )

    if not target_py and not base_py:
        top_exts = ", ".join(f"{ext} ({count})" for ext, count in ext_counts.most_common(4))
        detail = f" Found extensions: {top_exts}." if top_exts else ""
        raise ValueError(
            "Unsupported repository language: no Python (.py) files were found in the selected revisions."
            f"{detail} REACH currently performs static AST analysis on Python repositories."
        )

    non_py_diff = []
    try:
        diff_names = _run_remote_git(
            ["diff", "--name-only", base_commit, target_commit, "--"],
            repo_dir=repo_dir,
            timeout=15.0,
        )
        non_py_diff = [
            line.strip()
            for line in diff_names.splitlines()
            if line.strip() and not line.strip().endswith(".py")
        ]
    except RuntimeError:
        pass

    if non_py_diff:
        extra_warnings.append(
            f"{len(non_py_diff)} non-Python file(s) changed in this comparison were skipped; "
            "REACH analyzes Python (.py) files only."
        )


def _check_deadline(started_at):
    limit = get_analysis_timeout_seconds()
    if time.monotonic() - started_at > limit:
        raise RuntimeError(f"Analysis timed out after exceeding the {limit:.0f}s budget.")


def _clone_bare_no_checkout(url, repo_dir, depth):
    """Clone safely with zero working-tree checkout and size/blob limits."""
    max_blob_bytes = get_max_file_bytes()
    _run_remote_git(
        [
            "clone",
            "--no-checkout",
            "--no-tags",
            "--depth",
            str(depth),
            f"--filter=blob:limit={max_blob_bytes}",
            url,
            str(repo_dir),
        ],
        timeout=get_clone_timeout_seconds(),
    )
    clone_size = _dir_size_bytes(repo_dir)
    max_clone_bytes = get_max_clone_bytes()
    if clone_size > max_clone_bytes:
        raise ValueError(
            f"Cloned repository data ({clone_size // (1024 * 1024)} MB) exceeds the "
            f"{max_clone_bytes // (1024 * 1024)} MB safety limit."
        )


def analyze_remote_repository(owner, repo, base_ref, target_ref):
    """Clone a public GitHub repository into an isolated temp dir and analyze revisions."""
    safe_base = validate_git_ref(base_ref)
    safe_target = validate_git_ref(target_ref)
    started_at = time.monotonic()
    depth = get_clone_depth()
    url = canonical_github_git_url(owner, repo)

    with acquire_analysis_slot(), isolated_temp_dir(prefix="reach-repo-") as tmp_root:
        repo_dir = tmp_root / "repo"
        _clone_bare_no_checkout(url, repo_dir, depth=depth)
        _check_deadline(started_at)

        # Fetch target first (so relative refs like HEAD~1 work if target is a branch/SHA)
        target_commit = _ensure_revision_available(repo_dir, url, safe_target, depth=depth)
        base_commit = _resolve_commit_in_clone(repo_dir, safe_base)
        if base_commit is None and "~" not in safe_base and "^" not in safe_base:
            base_commit = _ensure_revision_available(repo_dir, url, safe_base, depth=depth)
        elif base_commit is None:
            # Handle relative ref like <branch>~1 by deepening once if shallow boundary hit.
            _run_remote_git(["fetch", "--deepen", str(depth), url], repo_dir=repo_dir)
            base_commit = _resolve_commit_in_clone(repo_dir, safe_base)
            if base_commit is None:
                raise ValueError(
                    f"Base revision '{safe_base}' could not be resolved within history limits."
                )

        # Verify diff works; if shallow grafts prevent diffing two branches, deepen once cleanly.
        try:
            get_git_diff(repo_dir, base_commit, target_commit)
        except RuntimeError:
            _run_remote_git(["fetch", "--deepen", str(depth), url], repo_dir=repo_dir)
            get_git_diff(repo_dir, base_commit, target_commit)

        _check_deadline(started_at)
        extra_warnings = []
        _enforce_python_repository(repo_dir, base_commit, target_commit, extra_warnings)
        _check_deadline(started_at)

        report = analyze_impact(str(repo_dir), base_commit, target_commit)
        if extra_warnings:
            report["warnings"] = list(dict.fromkeys(extra_warnings + report.get("warnings", [])))
        return {
            "repo": f"{owner}/{repo}",
            "base_ref": safe_base,
            "target_ref": safe_target,
            "base_commit": base_commit,
            "target_commit": target_commit,
            **report,
        }


def analyze_remote_pull_request(owner, repo, pr_metadata):
    """Clone a repository safely and analyze a GitHub PR (including fork PRs) via refs/pull."""
    pr_number = int(pr_metadata["number"])
    base_sha = validate_git_ref(pr_metadata["base_sha"])
    head_sha = validate_git_ref(pr_metadata["head_sha"])
    base_ref_label = pr_metadata["base_ref"]
    head_ref_label = pr_metadata["head_ref"]

    started_at = time.monotonic()
    depth = get_clone_depth()
    url = canonical_github_git_url(owner, repo)

    with acquire_analysis_slot(), isolated_temp_dir(prefix="reach-pr-") as tmp_root:
        repo_dir = tmp_root / "repo"
        _clone_bare_no_checkout(url, repo_dir, depth=depth)
        _check_deadline(started_at)

        # GitHub exposes every PR head (including cross-repo forks) at refs/pull/<pr>/head
        _run_remote_git(
            ["fetch", "--depth", str(depth), url, f"refs/pull/{pr_number}/head"],
            repo_dir=repo_dir,
        )
        pr_head_commit = _resolve_commit_in_clone(repo_dir, "FETCH_HEAD") or head_sha
        pr_base_commit = _ensure_revision_available(repo_dir, url, base_sha, depth=depth)

        # Prefer merge-base when available so unrelated main commits don't pollute PR impact.
        merge_base_proc = subprocess.run(
            _hardened_git_prefix(repo_dir=repo_dir)
            + ["merge-base", pr_base_commit, pr_head_commit],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10.0,
            env=_hardened_git_env(),
        )
        effective_base = (
            merge_base_proc.stdout.strip()
            if merge_base_proc.returncode == 0 and merge_base_proc.stdout.strip()
            else pr_base_commit
        )

        _check_deadline(started_at)
        extra_warnings = []
        if pr_metadata.get("is_fork"):
            extra_warnings.append(
                "Analyzed pull request originates from a fork; isolated ref refs/pull/"
                f"{pr_number}/head was inspected safely without code execution."
            )
        _enforce_python_repository(repo_dir, effective_base, pr_head_commit, extra_warnings)
        _check_deadline(started_at)

        report = analyze_impact(str(repo_dir), effective_base, pr_head_commit)
        if extra_warnings:
            report["warnings"] = list(dict.fromkeys(extra_warnings + report.get("warnings", [])))
        return {
            "repo": f"{owner}/{repo}",
            "pull_request": {
                "number": pr_metadata["number"],
                "title": pr_metadata["title"],
                "state": pr_metadata["state"],
                "author": pr_metadata["author"],
                "base_ref": base_ref_label,
                "head_ref": head_ref_label,
                "html_url": pr_metadata["html_url"],
            },
            "base_ref": f"{base_ref_label} ({effective_base[:7]})",
            "target_ref": f"{head_ref_label} ({pr_head_commit[:7]})",
            **report,
        }
