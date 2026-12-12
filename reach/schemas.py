"""Pydantic request and response schemas for the REACH FastAPI backend."""

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from reach.git_diff import validate_git_ref
from reach.github_client import (
    parse_github_pr_url,
    parse_github_repo_url,
)


class HealthResponse(BaseModel):
    """Response model for the GET /health endpoint."""

    status: str = Field(..., examples=["ok"])
    service: str = Field(..., examples=["REACH"])
    version: str = Field(..., examples=["0.1.0"])


class RuntimeConfigResponse(BaseModel):
    """Publicly safe runtime mode and capability flags for the UI."""

    mode: str = Field(default="local", examples=["local"])
    local_analysis_enabled: bool = Field(default=True)
    demo_repo_available: bool = Field(default=False)
    max_repo_files: int = Field(default=500)
    max_file_bytes: int = Field(default=1_048_576)
    rate_limit_per_minute: int = Field(default=0)
    demo_target: dict | None = Field(default=None)


class AnalyzeRequest(BaseModel):
    """Request body for running impact analysis on a local Git repository."""

    repo_path: str = Field(
        ...,
        description="Local path to a permitted Git repository containing Python code.",
        examples=["/repos/python-service"],
    )
    base_ref: str = Field(
        default="HEAD~1",
        description="Base Git commit, tag, or branch to compare from.",
        examples=["HEAD~1"],
    )
    target_ref: str | None = Field(
        default="HEAD",
        description="Target Git commit or branch to compare to (or null for working tree).",
        examples=["HEAD"],
    )

    @field_validator("repo_path")
    @classmethod
    def check_repo_path_not_blank(cls, value):
        if not value.strip():
            raise ValueError("repo_path cannot be empty or whitespace.")
        return value.strip()

    @field_validator("base_ref")
    @classmethod
    def check_base_ref(cls, value):
        return validate_git_ref(value)

    @field_validator("target_ref")
    @classmethod
    def check_target_ref(cls, value):
        if value is None:
            return None
        return validate_git_ref(value)


class ChangedFunctionsSchema(BaseModel):
    """Functions added, modified, or deleted in the Git diff."""

    added: list[str]
    modified: list[str]
    deleted: list[str]


class AffectedFunctionsSchema(BaseModel):
    """Functions impacted directly or indirectly via static call relationships."""

    direct: list[str]
    indirect: list[str]
    all: list[str]


class RouteImpactSchema(BaseModel):
    """Web route handler connected to changed or affected functions."""

    file_path: str
    function: str
    node_id: str
    method: str
    path: str
    line: int


class BackgroundJobExecutionContextSchema(BaseModel):
    """Where a background job function is dispatched or scheduled."""

    caller: str
    mechanism: str
    file_path: str
    line: int


class BackgroundJobImpactSchema(BaseModel):
    """Unique background job or scheduled task connected to changed code."""

    file_path: str
    function: str
    node_id: str
    kind: str
    line: int
    registration_mechanisms: list[str] = Field(default_factory=list)
    execution_contexts: list[BackgroundJobExecutionContextSchema] = Field(default_factory=list)


class SummaryCountsSchema(BaseModel):
    """Explicitly separated summary metrics for application vs test symbols."""

    changed_files: int = 0
    changed_functions: int = 0
    changed_classes: int = 0
    affected_application_functions: int = 0
    affected_test_functions: int = 0
    total_affected_symbols: int = 0
    affected_routes: int = 0
    unique_background_jobs: int = 0
    functions_without_static_test_connection: int = 0


class DependencyPathSchema(BaseModel):
    """Explanation path showing why an element appears in the impact report."""

    target: str
    category: str
    relationship_kind: str
    path: list[str]
    reason: str


class GraphNodeSchema(BaseModel):
    """A single function or class node in the serialized dependency graph."""

    id: str
    file_path: str
    name: str
    role: str
    symbol_type: str = "function"
    status: str = "normal"
    historical: bool = False


class GraphEdgeSchema(BaseModel):
    """A directed edge from caller/child (source) to callee/base (target)."""

    source: str
    target: str


class GraphEdgeDetailSchema(BaseModel):
    """Rich edge metadata specifying relationship type and AST/Git evidence."""

    source: str
    target: str
    relationship_type: str = "static_call"
    evidence: str = ""
    historical: bool = False


class GraphSchema(BaseModel):
    """Serialized dependency graph for visualization in the frontend."""

    nodes: list[GraphNodeSchema]
    edges: list[GraphEdgeSchema]
    edge_details: list[GraphEdgeDetailSchema] = Field(default_factory=list)


class RepositoriesResponse(BaseModel):
    """List of permitted local Git repositories discovered by REACH."""

    repositories: list[str]


class CommitInfoSchema(BaseModel):
    """Short Git commit hash and subject line."""

    sha: str
    message: str


class BranchesResponse(BaseModel):
    """Local branches and recent commits for a Git repository."""

    repo_path: str
    branches: list[str]
    recent_commits: list[CommitInfoSchema]


class PullRequestSummarySchema(BaseModel):
    """Metadata summary for a GitHub Pull Request."""

    number: int
    title: str
    state: str
    author: str
    base_ref: str
    head_ref: str
    html_url: str = ""


class GitHubPullRequestsResponse(BaseModel):
    """List of pull requests returned for a GitHub repository."""

    repo: str
    pull_requests: list[PullRequestSummarySchema]


class ChangedFileDetailSchema(BaseModel):
    """Per-file change metadata including detected language and analysis depth."""

    file_path: str
    status: str
    language: str
    analysis_mode: str
    lines_added: int = 0
    lines_deleted: int = 0


class LanguageEntrySchema(BaseModel):
    """Language/file-type statistics and capabilities detected at target revision."""

    language: str
    file_count: int
    analysis_mode: str
    capabilities: list[str] = Field(default_factory=list)


class LanguageSummarySchema(BaseModel):
    """Repository-wide language detection and capability summary."""

    total_files: int = 0
    file_counts_by_language: dict[str, int] = Field(default_factory=dict)
    detected_languages: list[LanguageEntrySchema] = Field(default_factory=list)
    supported_languages: list[str] = Field(default_factory=list)
    unsupported_languages: list[str] = Field(default_factory=list)
    language_capabilities: dict[str, list[str]] = Field(default_factory=dict)


class GitHubRepoInfoResponse(BaseModel):
    """Validated public GitHub repository metadata, branches, and recent commits."""

    repo: str
    html_url: str
    default_branch: str
    description: str = ""
    primary_language: str | None = None
    languages: dict[str, int] = Field(default_factory=dict)
    supported_languages: list[str] = Field(default_factory=list)
    language_capabilities: dict[str, list[str]] = Field(default_factory=dict)
    size_kb: int = 0
    is_private: bool = False
    python_detected: bool = True
    branches: list[str] = Field(default_factory=list)
    recent_commits: list[CommitInfoSchema] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class GitHubRepoAnalyzeRequest(BaseModel):
    """Request body for comparing branches or commits on a public GitHub repository."""

    repo: str = Field(
        ...,
        description="Public GitHub repository URL or 'owner/repo' slug.",
        examples=["https://github.com/pallets/itsdangerous"],
    )
    base_ref: str = Field(
        default="HEAD~1",
        description="Base branch, tag, or commit SHA.",
        examples=["7f4dcf8~1"],
    )
    target_ref: str = Field(
        default="HEAD",
        description="Target branch, tag, or commit SHA.",
        examples=["7f4dcf8"],
    )

    @field_validator("repo")
    @classmethod
    def check_repo_url(cls, value):
        owner, repo_name = parse_github_repo_url(value)
        return f"{owner}/{repo_name}"

    @field_validator("base_ref")
    @classmethod
    def check_base_ref(cls, value):
        return validate_git_ref(value)

    @field_validator("target_ref")
    @classmethod
    def check_target_ref(cls, value):
        return validate_git_ref(value)


class GitHubAnalyzeRequest(BaseModel):
    """Request body for analyzing a GitHub Pull Request via URL or repo + number."""

    pr_url: str | None = Field(
        default=None,
        description="Full GitHub Pull Request URL (https://github.com/owner/repo/pull/123).",
        examples=["https://github.com/encode/httpx/pull/3442"],
    )
    repo: str | None = Field(
        default=None,
        description="GitHub repository URL or 'owner/repo' format.",
        examples=["octocat/hello-world"],
    )
    pr_number: int | None = Field(
        default=None,
        ge=1,
        description="Pull request number to analyze.",
        examples=[1],
    )

    @model_validator(mode="after")
    def validate_pr_target(self):
        if self.pr_url and self.pr_url.strip():
            owner, repo_name, parsed_pr_number = parse_github_pr_url(self.pr_url.strip())
            self.repo = f"{owner}/{repo_name}"
            self.pr_number = parsed_pr_number
            self.pr_url = f"https://github.com/{owner}/{repo_name}/pull/{parsed_pr_number}"
            return self

        if not self.repo or not self.repo.strip():
            raise ValueError(
                "Provide a valid GitHub Pull Request URL or repository + PR number."
            )
        owner, repo_name = parse_github_repo_url(self.repo.strip())
        self.repo = f"{owner}/{repo_name}"
        if self.pr_number is None or self.pr_number < 1:
            raise ValueError("Pull request number must be a positive integer.")
        return self


class AnalyzeResponse(BaseModel):
    """Structured code impact analysis response returned by POST /analyze."""

    repo_path: str
    repo_name: str = ""
    base_ref: str
    target_ref: str | None
    pull_request: PullRequestSummarySchema | None = None
    changed_files: list[str]
    changed_file_details: list[ChangedFileDetailSchema] = Field(default_factory=list)
    language_summary: LanguageSummarySchema = Field(default_factory=LanguageSummarySchema)
    changed_functions: ChangedFunctionsSchema
    changed_classes: ChangedFunctionsSchema = Field(
        default_factory=lambda: ChangedFunctionsSchema(added=[], modified=[], deleted=[])
    )
    affected_functions: AffectedFunctionsSchema
    affected_application_functions: AffectedFunctionsSchema = Field(
        default_factory=lambda: AffectedFunctionsSchema(direct=[], indirect=[], all=[])
    )
    affected_test_functions: AffectedFunctionsSchema = Field(
        default_factory=lambda: AffectedFunctionsSchema(direct=[], indirect=[], all=[])
    )
    summary_counts: SummaryCountsSchema = Field(default_factory=SummaryCountsSchema)
    affected_files: list[str]
    importing_files: list[str]
    affected_routes: list[RouteImpactSchema]
    affected_background_jobs: list[BackgroundJobImpactSchema] = Field(default_factory=list)
    related_tests: list[str]
    functions_without_static_test_connection: list[str]
    dependency_paths: list[DependencyPathSchema]
    graph: GraphSchema
    recommended_actions: list[str] = Field(default_factory=list)
    warnings: list[str]
    limitations: list[str]
    report_markdown: str = ""
    review_comment: str = ""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "repo_path": "/repos/billing-service",
                "base_ref": "HEAD~1",
                "target_ref": "HEAD",
                "changed_files": ["billing.py"],
                "changed_functions": {
                    "added": ["billing.py::apply_discount"],
                    "modified": ["billing.py::calculate_tax"],
                    "deleted": [],
                },
                "affected_functions": {
                    "direct": ["api.py::checkout_route", "tests/test_billing.py::test_calculate_tax"],
                    "indirect": [],
                    "all": ["api.py::checkout_route", "tests/test_billing.py::test_calculate_tax"],
                },
                "affected_files": ["api.py", "tests/test_billing.py"],
                "importing_files": ["api.py", "tests/test_billing.py"],
                "affected_routes": [
                    {
                        "file_path": "api.py",
                        "function": "checkout_route",
                        "node_id": "api.py::checkout_route",
                        "method": "POST",
                        "path": "/checkout",
                        "line": 4,
                    }
                ],
                "related_tests": ["tests/test_billing.py::test_calculate_tax"],
                "functions_without_static_test_connection": ["billing.py::apply_discount"],
                "dependency_paths": [
                    {
                        "target": "api.py::checkout_route",
                        "category": "affected_function",
                        "relationship_kind": "static_call",
                        "path": ["api.py::checkout_route", "billing.py::calculate_tax"],
                        "reason": "Static call path: api.py::checkout_route -> billing.py::calculate_tax",
                    }
                ],
                "warnings": [
                    "1 changed function(s) have no detected static connection from any test function."
                ],
                "limitations": [
                    "Related tests reflect static call reachability from test_* functions, not proven runtime test execution or code coverage."
                ],
            }
        }
    )
