"""FastAPI backend application exposing REACH's code impact analysis API."""

from collections import defaultdict, deque
import logging
from pathlib import Path
import re
import threading
import time

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from reach.config import (
    AnalysisTimeoutError,
    DEMO_REPO_ALIAS,
    get_analysis_timeout_seconds,
    get_cors_origins,
    get_max_file_bytes,
    get_max_repo_python_files,
    get_public_demo_repo,
    get_rate_limit_per_minute,
    get_reach_mode,
    get_serve_static,
    get_trust_proxy,
)
from reach.git_diff import list_branches, list_recent_commits
from reach.github_client import GitHubClient, parse_github_repo_url
from reach.impact import analyze_impact
from reach.remote_git import AnalysisBusyError
from reach.report import generate_markdown_report, generate_review_comment
from reach.schemas import (
    AnalyzeRequest,
    AnalyzeResponse,
    BranchesResponse,
    GitHubAnalyzeRequest,
    GitHubPullRequestsResponse,
    GitHubRepoAnalyzeRequest,
    GitHubRepoInfoResponse,
    HealthResponse,
    RepositoriesResponse,
    RuntimeConfigResponse,
)
from reach.security import (
    discover_git_repositories,
    get_allowed_roots,
    validate_repo_path,
)

API_VERSION = "0.1.0"
HOST_PATH_PATTERN = re.compile(r"([A-Za-z]:\\[^\s]+|/(?:home|Users|app|tmp|var|etc)/[^\s]+)")


class _SlidingWindowRateLimiter:
    """Thread-safe in-memory per-IP rate limiter for public demonstration deployments."""

    def __init__(self, max_requests_per_minute):
        self.max_requests = max(0, int(max_requests_per_minute))
        self._hits = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, client_key):
        if self.max_requests <= 0:
            return
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            bucket = self._hits[client_key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                retry_after = max(1, int(60 - (now - bucket[0])))
                raise HTTPException(
                    status_code=429,
                    detail="Rate limit exceeded. Please wait before submitting more analysis requests.",
                    headers={"Retry-After": str(retry_after)},
                )
            bucket.append(now)


def _client_ip(request: Request, trust_proxy: bool):
    """Extract client IP address safely without blindly trusting spoofable headers."""
    if trust_proxy:
        forwarded_for = request.headers.get("x-forwarded-for", "")
        if forwarded_for:
            return forwarded_for.split(",")[0].strip() or "unknown"
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _sanitize_error_detail(message, redact_paths=False):
    """Strip host filesystem paths from public-facing HTTP error messages."""
    text = str(message)
    if not redact_paths:
        return text
    return HOST_PATH_PATTERN.sub("[redacted-path]", text)


logger = logging.getLogger("uvicorn.error")


def _run_with_http_errors(action, redact_paths=False):
    """Run a backend action and translate domain errors into HTTP responses."""
    try:
        return action()
    except AnalysisTimeoutError as error:
        logger.warning("REACH request timed out: %s", error)
        raise HTTPException(
            status_code=504,
            detail=_sanitize_error_detail(error, redact_paths=redact_paths),
        )
    except AnalysisBusyError as error:
        logger.warning("REACH request rejected (capacity busy): %s", error)
        raise HTTPException(
            status_code=503,
            detail=str(error),
            headers={"Retry-After": "5"},
        )
    except PermissionError as error:
        raise HTTPException(
            status_code=403,
            detail=_sanitize_error_detail(error, redact_paths=redact_paths),
        )
    except FileNotFoundError as error:
        detail = (
            "Requested repository or resource was not found."
            if redact_paths and "GitHub" not in str(error)
            else _sanitize_error_detail(error, redact_paths=redact_paths)
        )
        raise HTTPException(status_code=404, detail=detail)
    except ValueError as error:
        detail = _sanitize_error_detail(error, redact_paths=redact_paths)
        status = 422 if "Unsupported repository language" in detail else 400
        raise HTTPException(status_code=status, detail=detail)
    except RuntimeError as error:
        logger.warning("REACH runtime error: %s", _sanitize_error_detail(error, redact_paths=True))
        raise HTTPException(
            status_code=400,
            detail=_sanitize_error_detail(error, redact_paths=redact_paths),
        )
    except HTTPException:
        raise
    except Exception:
        logger.exception("Unhandled error during REACH API request")
        raise HTTPException(
            status_code=500,
            detail="Unexpected internal error during impact analysis.",
        )


def _derive_repo_name(repo_path):
    """Derive a clean repository name without exposing local directory paths."""
    if repo_path.startswith("github://"):
        return repo_path[len("github://"):]
    if repo_path.startswith("demo://"):
        return repo_path[len("demo://"):]
    return Path(repo_path).name or repo_path


def _build_analyze_response(repo_path, base_ref, target_ref, report, pull_request=None):
    """Build a consistent AnalyzeResponse schema from an impact report dict."""
    repo_name = _derive_repo_name(repo_path)
    markdown_input = {
        "repo_path": repo_path,
        "repo_name": repo_name,
        "base_ref": base_ref,
        "target_ref": target_ref,
        "pull_request": pull_request,
        **report,
    }
    return AnalyzeResponse(
        repo_path=repo_path,
        repo_name=repo_name,
        base_ref=base_ref,
        target_ref=target_ref,
        pull_request=pull_request,
        changed_files=report["changed_files"],
        changed_file_details=report.get("changed_file_details", []),
        language_summary=report.get("language_summary", {}),
        changed_functions=report["changed_functions"],
        changed_classes=report.get(
            "changed_classes",
            {"added": [], "modified": [], "deleted": []},
        ),
        affected_functions=report["affected_functions"],
        affected_application_functions=report.get(
            "affected_application_functions",
            report["affected_functions"],
        ),
        affected_test_functions=report.get(
            "affected_test_functions",
            {"direct": [], "indirect": [], "all": []},
        ),
        summary_counts=report.get("summary_counts", {}),
        affected_files=report["affected_files"],
        importing_files=report["importing_files"],
        affected_routes=report["affected_routes"],
        affected_background_jobs=report.get("affected_background_jobs", []),
        related_tests=report["related_tests"],
        functions_without_static_test_connection=report["untested_changed_functions"],
        dependency_paths=report["dependency_paths"],
        graph=report["graph"],
        recommended_actions=report.get("recommended_actions", []),
        warnings=report["warnings"],
        limitations=report["limitations"],
        report_markdown=generate_markdown_report(markdown_input),
        review_comment=generate_review_comment(markdown_input),
    )


def create_app(
    allowed_roots=None,
    github_client_factory=None,
    mode=None,
    cors_origins=None,
    rate_limit_per_minute=None,
    public_demo_repo=None,
    serve_static=None,
):
    """Create and configure the REACH FastAPI application."""
    active_mode = get_reach_mode(mode)
    is_public = active_mode == "public"
    active_demo_repo = (
        Path(public_demo_repo).resolve()
        if public_demo_repo is not None
        else get_public_demo_repo()
    )
    active_cors_origins = get_cors_origins(cors_origins)
    active_rate_limit = get_rate_limit_per_minute(
        mode=active_mode,
        override_limit=rate_limit_per_minute,
    )
    trust_proxy = get_trust_proxy()
    rate_limiter = _SlidingWindowRateLimiter(active_rate_limit)
    should_serve_static = get_serve_static() if serve_static is None else bool(serve_static)

    app = FastAPI(
        title="REACH – Intelligent Code Impact Analysis API",
        description=(
            "Static Python code impact analysis backend powered by AST parsing, "
            "NetworkX dependency graphs, and Git diffs."
        ),
        version=API_VERSION,
        docs_url="/docs",
        redoc_url="/redoc",
    )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=active_cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    app.state.mode = active_mode
    app.state.allowed_roots = allowed_roots
    app.state.public_demo_repo = active_demo_repo
    app.state.github_client_factory = github_client_factory or GitHubClient

    def enforce_rate_limit(request: Request):
        rate_limiter.check(_client_ip(request, trust_proxy=trust_proxy))

    @app.get("/health", response_model=HealthResponse, tags=["System"])
    def health_check():
        """Verify that the REACH backend service is running."""
        return HealthResponse(
            status="ok",
            service="REACH",
            version=API_VERSION,
        )

    @app.get("/config", response_model=RuntimeConfigResponse, tags=["System"])
    def runtime_config():
        """Return safe deployment mode and capability flags for the frontend."""
        return RuntimeConfigResponse(
            mode=active_mode,
            local_analysis_enabled=not is_public,
            demo_repo_available=active_demo_repo is not None,
            max_repo_files=get_max_repo_python_files(),
            max_file_bytes=get_max_file_bytes(),
            rate_limit_per_minute=active_rate_limit,
            demo_target=None,
        )

    @app.get("/repositories", response_model=RepositoriesResponse, tags=["Repositories"])
    def get_repositories():
        """List permitted repositories available for analysis."""
        permitted_roots = [] if is_public else get_allowed_roots(app.state.allowed_roots)
        repos = discover_git_repositories(
            permitted_roots,
            mode=active_mode,
            public_demo_repo=active_demo_repo,
        )
        return RepositoriesResponse(repositories=repos)

    @app.get("/branches", response_model=BranchesResponse, tags=["Repositories"])
    def get_repository_branches(
        repo_path: str = Query(..., description="Path to a permitted local Git repository."),
        _rate_limit: None = Depends(enforce_rate_limit),
    ):
        """List local Git branches and recent commits for a repository."""
        permitted_roots = [] if is_public else get_allowed_roots(app.state.allowed_roots)

        def load_branches():
            validated_repo = validate_repo_path(
                repo_path,
                permitted_roots,
                mode=active_mode,
                public_demo_repo=active_demo_repo,
            )
            branches = list_branches(str(validated_repo))
            commits = list_recent_commits(str(validated_repo), limit=10)
            return BranchesResponse(
                repo_path=DEMO_REPO_ALIAS if is_public else str(validated_repo),
                branches=branches,
                recent_commits=commits,
            )

        return _run_with_http_errors(load_branches, redact_paths=is_public)

    @app.post("/analyze", response_model=AnalyzeResponse, tags=["Impact Analysis"])
    def analyze_repository_changes(
        request: AnalyzeRequest,
        _rate_limit: None = Depends(enforce_rate_limit),
    ):
        """Analyze code impact between base_ref and target_ref in a local Git repo."""
        permitted_roots = [] if is_public else get_allowed_roots(app.state.allowed_roots)

        def run_analysis():
            validated_repo = validate_repo_path(
                request.repo_path,
                permitted_roots,
                mode=active_mode,
                public_demo_repo=active_demo_repo,
            )
            report = analyze_impact(
                str(validated_repo),
                request.base_ref,
                request.target_ref,
                deadline=time.monotonic() + get_analysis_timeout_seconds(),
            )
            return _build_analyze_response(
                repo_path=DEMO_REPO_ALIAS if is_public else str(validated_repo),
                base_ref=request.base_ref,
                target_ref=request.target_ref,
                report=report,
            )

        return _run_with_http_errors(run_analysis, redact_paths=is_public)

    @app.get(
        "/github/repo",
        response_model=GitHubRepoInfoResponse,
        tags=["GitHub"],
    )
    def inspect_github_repository(
        repo: str = Query(..., description="Public GitHub repository URL or 'owner/repo'."),
        _rate_limit: None = Depends(enforce_rate_limit),
    ):
        """Validate a public GitHub repository and load branches, commits, and metadata."""
        def load_repo_info():
            with app.state.github_client_factory() as gh:
                info = gh.get_repository_info(repo)
            return GitHubRepoInfoResponse(**info)

        return _run_with_http_errors(load_repo_info, redact_paths=is_public)

    @app.post(
        "/github/analyze-repo",
        response_model=AnalyzeResponse,
        tags=["GitHub"],
    )
    def analyze_public_github_repository(
        request: GitHubRepoAnalyzeRequest,
        _rate_limit: None = Depends(enforce_rate_limit),
    ):
        """Compare base_ref and target_ref on a public GitHub repository in isolation."""
        def run_repo_analysis():
            with app.state.github_client_factory() as gh:
                report = gh.analyze_repository_comparison(
                    request.repo, request.base_ref, request.target_ref
                )

            return _build_analyze_response(
                repo_path=f"github://{report['repo']}",
                base_ref=report["base_ref"],
                target_ref=report["target_ref"],
                report=report,
            )

        return _run_with_http_errors(run_repo_analysis, redact_paths=is_public)

    @app.get(
        "/github/pulls",
        response_model=GitHubPullRequestsResponse,
        tags=["GitHub"],
    )
    def list_github_pull_requests(
        repo: str = Query(..., description="GitHub repository URL or 'owner/repo' format."),
        state: str = Query(default="open", description="PR state: open, closed, or all."),
        _rate_limit: None = Depends(enforce_rate_limit),
    ):
        """List pull requests for a GitHub repository."""
        def fetch_prs():
            owner, repo_name = parse_github_repo_url(repo)
            slug = f"{owner}/{repo_name}"
            with app.state.github_client_factory() as gh:
                pulls = gh.list_pull_requests(slug, state=state)
            return GitHubPullRequestsResponse(repo=slug, pull_requests=pulls)

        return _run_with_http_errors(fetch_prs, redact_paths=is_public)

    @app.post("/github/analyze", response_model=AnalyzeResponse, tags=["GitHub"])
    def analyze_github_pull_request(
        request: GitHubAnalyzeRequest,
        _rate_limit: None = Depends(enforce_rate_limit),
    ):
        """Analyze code impact of a GitHub Pull Request using REACH's static engine."""
        def run_pr_analysis():
            with app.state.github_client_factory() as gh:
                report = gh.analyze_pull_request(
                    request.pr_url or request.repo,
                    None if request.pr_url else request.pr_number,
                )

            return _build_analyze_response(
                repo_path=f"github://{report['repo']}",
                base_ref=report["base_ref"],
                target_ref=report["target_ref"],
                report=report,
                pull_request=report["pull_request"],
            )

        return _run_with_http_errors(run_pr_analysis, redact_paths=is_public)

    dist_dir = Path(__file__).resolve().parent.parent / "frontend" / "dist"
    if should_serve_static and dist_dir.is_dir() and (dist_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=str(dist_dir), html=True), name="frontend-static")

    return app


app = create_app()
