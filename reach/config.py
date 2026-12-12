"""Central runtime configuration for REACH local and public deployment modes."""

import os
from pathlib import Path

VALID_MODES = {"local", "public"}
DEMO_REPO_ALIAS = "demo://reach-demo"


class AnalysisTimeoutError(RuntimeError):
    """Raised when an analysis exceeds its configured runtime budget."""

DEFAULT_CORS_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]


def _parse_int_env(name, default, minimum=0):
    """Parse an integer environment variable safely with a lower bound."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(minimum, value)


def _parse_float_env(name, default, minimum=0.1):
    """Parse a float environment variable safely with a lower bound."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return max(minimum, value)


def _parse_bool_env(name, default=False):
    """Parse a boolean environment variable."""
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def get_reach_mode(override_mode=None):
    """Return runtime mode ('local' or 'public')."""
    raw = (override_mode if override_mode is not None else os.environ.get("REACH_MODE", "local"))
    cleaned = str(raw).strip().lower() or "local"
    if cleaned not in VALID_MODES:
        raise ValueError("REACH_MODE must be 'local' or 'public'.")
    return cleaned


def get_cors_origins(override_origins=None):
    """Return explicit CORS origins configured for this deployment."""
    if override_origins is not None:
        origins = [o.strip().rstrip("/") for o in override_origins if str(o).strip()]
    else:
        raw = os.environ.get("REACH_CORS_ORIGINS", "").strip()
        if raw:
            origins = [part.strip().rstrip("/") for part in raw.split(",") if part.strip()]
        else:
            origins = list(DEFAULT_CORS_ORIGINS)

    # Reject wildcard '*' in production configs to keep cross-origin access explicit.
    safe_origins = [origin for origin in origins if origin != "*"]
    return safe_origins or list(DEFAULT_CORS_ORIGINS)


def get_public_demo_repo(override_demo_repo=None):
    """Return resolved optional read-only demo repository path for public mode."""
    raw = (
        override_demo_repo
        if override_demo_repo is not None
        else os.environ.get("REACH_PUBLIC_DEMO_REPO", "")
    )
    cleaned = str(raw).strip()
    if not cleaned:
        return None
    resolved = Path(cleaned).resolve()
    if not resolved.exists() or not resolved.is_dir() or not (resolved / ".git").exists():
        return None
    return resolved


def get_max_file_bytes():
    """Maximum size in bytes of any single analyzed Python source file."""
    return _parse_int_env("REACH_MAX_FILE_BYTES", 1_048_576, minimum=1024)


def get_max_repo_python_files():
    """Maximum number of Python files analyzed in a single repository snapshot."""
    return _parse_int_env("REACH_MAX_REPO_FILES", 500, minimum=1)


def get_git_timeout_seconds():
    """Maximum runtime in seconds for any single Git CLI subprocess call."""
    return _parse_float_env("REACH_GIT_TIMEOUT_SECONDS", 20.0, minimum=1.0)


def get_max_git_output_bytes():
    """Maximum stdout size accepted from a single Git CLI subprocess call."""
    return _parse_int_env("REACH_MAX_GIT_OUTPUT_BYTES", 16 * 1024 * 1024, minimum=65_536)


def get_rate_limit_per_minute(mode="local", override_limit=None):
    """Return per-IP requests-per-minute limit (0 disables rate limiting)."""
    if override_limit is not None:
        return max(0, int(override_limit))
    default_limit = 60 if mode == "public" else 0
    return _parse_int_env("REACH_RATE_LIMIT_PER_MINUTE", default_limit, minimum=0)


def get_trust_proxy():
    """Whether X-Forwarded-For should be trusted when computing client IP."""
    return _parse_bool_env("REACH_TRUST_PROXY", default=False)


def get_serve_static():
    """Whether FastAPI should serve the built React bundle from frontend/dist."""
    return _parse_bool_env("REACH_SERVE_STATIC", default=False)


def get_max_repo_size_kb():
    """Maximum GitHub repository size in KB permitted for remote cloning."""
    return _parse_int_env("REACH_MAX_REPO_SIZE_KB", 150_000, minimum=1024)


def get_max_clone_bytes():
    """Maximum disk size in bytes permitted for an isolated temporary clone."""
    return _parse_int_env("REACH_MAX_CLONE_BYTES", 150 * 1024 * 1024, minimum=1_048_576)


def get_clone_timeout_seconds():
    """Maximum runtime in seconds for remote Git clone/fetch operations."""
    return _parse_float_env("REACH_CLONE_TIMEOUT_SECONDS", 45.0, minimum=2.0)


def get_analysis_timeout_seconds():
    """Maximum end-to-end runtime in seconds for a single remote impact analysis."""
    return _parse_float_env("REACH_ANALYSIS_TIMEOUT_SECONDS", 60.0, minimum=5.0)


def get_max_concurrent_analyses():
    """Maximum simultaneous remote repository analyses allowed per worker."""
    return _parse_int_env("REACH_MAX_CONCURRENT_ANALYSES", 4, minimum=1)


def get_clone_depth():
    """Default shallow commit depth for remote Git repository clones."""
    return _parse_int_env("REACH_REMOTE_CLONE_DEPTH", 50, minimum=2)
