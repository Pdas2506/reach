"""Security helpers for restricting local repository access and path validation."""

import os
from pathlib import Path, PurePosixPath
import re

from reach.config import DEMO_REPO_ALIAS

CONTROL_CHARS_PATTERN = re.compile(r"[\x00-\x1f\x7f]")


def sanitize_relative_repo_path(file_path):
    """Validate that a repository file path is clean, relative, and traversal-free."""
    if not isinstance(file_path, str) or not file_path.strip():
        raise ValueError("Repository file path must be a non-empty string.")

    if CONTROL_CHARS_PATTERN.search(file_path):
        raise ValueError("Repository file path contains invalid control characters.")

    normalized = file_path.strip().replace("\\", "/")
    if normalized.startswith("/") or normalized.startswith("-"):
        raise ValueError(f"Unsafe repository file path: '{file_path}'.")

    # Reject Windows drive letters like C:foo.py or URL schemes.
    if ":" in normalized.split("/", 1)[0]:
        raise ValueError(f"Unsafe repository file path: '{file_path}'.")

    posix = PurePosixPath(normalized)
    if posix.is_absolute() or ".." in posix.parts:
        raise ValueError(f"Path traversal detected in repository file path: '{file_path}'.")

    cleaned = posix.as_posix()
    if cleaned in {"", "."}:
        raise ValueError("Repository file path cannot resolve to repository root.")

    return cleaned


def get_allowed_roots(override_roots=None):
    """Return resolved directories that REACH is permitted to analyze."""
    if override_roots is not None:
        return [Path(root).resolve() for root in override_roots]

    env_roots = os.environ.get("REACH_ALLOWED_ROOTS", "").strip()
    if env_roots:
        roots = [part.strip() for part in env_roots.split(os.pathsep) if part.strip()]
        if roots:
            return [Path(root).resolve() for root in roots]

    return [Path.cwd().resolve()]


def validate_repo_path(repo_path, allowed_roots, mode="local", public_demo_repo=None):
    """Verify repo_path is permitted in the active runtime mode and is a Git repo."""
    if not isinstance(repo_path, str) or not repo_path.strip():
        raise ValueError("Repository path must be a non-empty string.")

    cleaned = repo_path.strip()

    if mode == "public":
        if public_demo_repo is not None and cleaned in {DEMO_REPO_ALIAS, "reach-demo"}:
            return Path(public_demo_repo).resolve()
        raise PermissionError(
            "Local filesystem repository access is disabled in public demonstration mode. "
            "Use GitHub Pull Request analysis or the bundled demo repository."
        )

    resolved = Path(cleaned).resolve()

    if not any(resolved.is_relative_to(root) for root in allowed_roots):
        raise PermissionError(
            "Access denied: repository path is outside permitted directories."
        )

    if not resolved.exists():
        raise FileNotFoundError(f"Repository folder not found: {repo_path}")

    if not resolved.is_dir():
        raise ValueError(f"Repository path is not a directory: {repo_path}")

    if not (resolved / ".git").exists():
        raise ValueError(f"Path is not a Git repository (missing .git): {repo_path}")

    return resolved


def discover_git_repositories(allowed_roots, mode="local", public_demo_repo=None):
    """Find permitted Git repositories for local mode or return safe public alias."""
    if mode == "public":
        if public_demo_repo is not None:
            return [DEMO_REPO_ALIAS]
        return []

    repos = set()

    for root in allowed_roots:
        resolved_root = root.resolve()
        if not resolved_root.exists() or not resolved_root.is_dir():
            continue

        if (resolved_root / ".git").exists():
            repos.add(str(resolved_root))

        for child in resolved_root.iterdir():
            if child.is_symlink():
                resolved_child = child.resolve()
                if not resolved_child.is_relative_to(resolved_root):
                    continue
            else:
                resolved_child = child.resolve()
            if resolved_child.is_dir() and not child.name.startswith(".") and (resolved_child / ".git").exists():
                repos.add(str(resolved_child))

    return sorted(repos)
