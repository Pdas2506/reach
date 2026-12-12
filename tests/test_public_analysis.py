"""Comprehensive tests for REACH public GitHub repository and PR analysis."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import tempfile
import threading
import time

from fastapi.testclient import TestClient
import httpx
import pytest

from reach.api import create_app
from reach.github_client import (
    GitHubClient,
    parse_github_pr_url,
    parse_github_repo_url,
)
from reach.remote_git import (
    AnalysisBusyError,
    acquire_analysis_slot,
    analyze_remote_pull_request,
    analyze_remote_repository,
    isolated_temp_dir,
)


def _create_bare_github_like_repo(root_dir, name, files_by_commit, branch_name="feature/change", with_pr_ref=False):
    """Create a bare Git repo simulating GitHub branches, commits, and refs/pull/<n>/head."""
    work_dir = root_dir / f"{name}_work"
    bare_dir = root_dir / f"{name}.git"
    work_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=work_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=work_dir, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=work_dir, check=True)

    for rel_path, content in files_by_commit[0].items():
        fp = work_dir / rel_path
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=work_dir, check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=work_dir, check=True, capture_output=True)
    base_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=work_dir, text=True
    ).strip()

    subprocess.run(["git", "checkout", "-b", branch_name], cwd=work_dir, check=True, capture_output=True)
    for rel_path, content in files_by_commit[1].items():
        fp = work_dir / rel_path
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=work_dir, check=True)
    subprocess.run(["git", "commit", "-m", "feature update"], cwd=work_dir, check=True, capture_output=True)
    head_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=work_dir, text=True
    ).strip()

    subprocess.run(
        ["git", "clone", "--bare", str(work_dir), str(bare_dir)],
        check=True,
        capture_output=True,
    )
    if with_pr_ref:
        subprocess.run(
            ["git", "-C", str(bare_dir), "update-ref", "refs/pull/42/head", head_sha],
            check=True,
            capture_output=True,
        )
    return bare_dir, base_sha, head_sha


@pytest.mark.parametrize(
    "raw_input,expected",
    [
        ("pallets/itsdangerous", ("pallets", "itsdangerous")),
        ("https://github.com/pallets/itsdangerous", ("pallets", "itsdangerous")),
        ("https://github.com/pallets/itsdangerous.git", ("pallets", "itsdangerous")),
        ("https://github.com/encode/httpx/tree/master", ("encode", "httpx")),
    ],
)
def test_parse_github_repo_url_accepts_valid_formats(raw_input, expected):
    assert parse_github_repo_url(raw_input) == expected


@pytest.mark.parametrize(
    "bad_input",
    [
        "",
        "http://github.com/owner/repo",
        "https://gitlab.com/owner/repo",
        "https://127.0.0.1/owner/repo",
        "https://169.254.169.254/latest/meta-data",
        "file:///etc/passwd",
        "https://user:pass@github.com/owner/repo",
        "https://github.com:8443/owner/repo",
        "https://github.com/owner/repo?token=secret",
        "https://github.com/owner/repo#frag",
        "https://github.com/owner/../etc/passwd",
        "git@github.com:owner/repo.git",
    ],
)
def test_parse_github_repo_url_blocks_ssrf_and_malicious_urls(bad_input):
    with pytest.raises(ValueError):
        parse_github_repo_url(bad_input)


def test_parse_github_pr_url_valid_and_invalid():
    assert parse_github_pr_url("https://github.com/encode/httpx/pull/3442") == (
        "encode",
        "httpx",
        3442,
    )
    assert parse_github_pr_url("https://github.com/encode/httpx/pull/3442/files") == (
        "encode",
        "httpx",
        3442,
    )
    for bad in (
        "https://github.com/encode/httpx/issues/3442",
        "https://evil.com/encode/httpx/pull/3442",
        "https://github.com/encode/httpx/pull/notanumber",
        "http://github.com/encode/httpx/pull/1",
    ):
        with pytest.raises(ValueError):
            parse_github_pr_url(bad)


def test_remote_branch_commit_empty_diff_and_unsupported_language(tmp_path, monkeypatch):
    py_bare, base_sha, head_sha = _create_bare_github_like_repo(
        tmp_path,
        "pyapp",
        [
            {
                "core.py": "def calc(x):\n    return x * 2\n",
                "api.py": "from core import calc\n\ndef endpoint():\n    return calc(5)\n",
                "tests/test_api.py": "from api import endpoint\n\ndef test_ep():\n    assert endpoint() == 10\n",
            },
            {
                "core.py": "def calc(x):\n    return x * 3\n",
            },
        ],
    )
    js_bare, _, _ = _create_bare_github_like_repo(
        tmp_path,
        "jsapp",
        [
            {"index.js": "export const run = () => 1;\n"},
            {"index.js": "export const run = () => 2;\n"},
        ],
    )

    def fake_canonical(owner, repo):
        if repo == "pyapp":
            return str(py_bare)
        if repo == "jsapp":
            return str(js_bare)
        raise FileNotFoundError("Unknown")

    monkeypatch.setattr("reach.remote_git.canonical_github_git_url", fake_canonical)
    monkeypatch.setattr(
        "reach.remote_git._hardened_git_prefix",
        lambda repo_dir=None: ["git"] + (["-C", str(repo_dir)] if repo_dir else []),
    )

    # Branch comparison
    branch_report = analyze_remote_repository("demo", "pyapp", "main", "feature/change")
    assert branch_report["changed_functions"]["modified"] == ["core.py::calc"]
    assert "api.py::endpoint" in branch_report["affected_application_functions"]["all"]
    assert "tests/test_api.py::test_ep" in branch_report["related_tests"]

    # Commit comparison
    commit_report = analyze_remote_repository("demo", "pyapp", base_sha, head_sha)
    assert commit_report["changed_functions"]["modified"] == ["core.py::calc"]

    # Empty diff
    empty_report = analyze_remote_repository("demo", "pyapp", "main", "main")
    assert empty_report["changed_files"] == []
    assert any("No file changes" in w for w in empty_report["warnings"])

    # JavaScript repository is now analyzed via Tree-sitter AST + dependency graph
    js_report = analyze_remote_repository("demo", "jsapp", "main", "feature/change")
    assert js_report["changed_files"] == ["index.js"]
    assert js_report["changed_functions"]["modified"] == ["index.js::run"]
    assert "JavaScript" in js_report["language_summary"]["supported_languages"]


def test_remote_fork_pr_analysis_and_mocked_fork_pr(tmp_path, monkeypatch):
    bare_dir, base_sha, head_sha = _create_bare_github_like_repo(
        tmp_path,
        "forkdemo",
        [
            {"tax.py": "def rate():\n    return 0.1\n"},
            {"tax.py": "def rate():\n    return 0.2\n"},
        ],
        branch_name="contributor-patch",
        with_pr_ref=True,
    )

    monkeypatch.setattr("reach.remote_git.canonical_github_git_url", lambda o, r: str(bare_dir))
    monkeypatch.setattr(
        "reach.remote_git._hardened_git_prefix",
        lambda repo_dir=None: ["git"] + (["-C", str(repo_dir)] if repo_dir else []),
    )

    pr_report = analyze_remote_pull_request(
        "upstream",
        "forkdemo",
        {
            "number": 42,
            "title": "Fork tax fix",
            "state": "open",
            "author": "contributor",
            "base_ref": "main",
            "head_ref": "contributor-patch",
            "base_sha": base_sha,
            "head_sha": head_sha,
            "html_url": "https://github.com/upstream/forkdemo/pull/42",
            "is_fork": True,
        },
    )
    assert pr_report["changed_functions"]["modified"] == ["tax.py::rate"]
    assert any("originates from a fork" in w for w in pr_report["warnings"])

    # Also test offline API fork PR path using MockTransport
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/upstream/app/pulls/9":
            return httpx.Response(
                200,
                json={
                    "number": 9,
                    "title": "Fork PR",
                    "state": "open",
                    "user": {"login": "fork_author"},
                    "base": {"ref": "main", "sha": "base123"},
                    "head": {
                        "ref": "patch-1",
                        "sha": "head456",
                        "repo": {"full_name": "fork_author/app"},
                    },
                    "html_url": "https://github.com/upstream/app/pull/9",
                },
            )
        if path == "/repos/upstream/app/pulls/9/files":
            return httpx.Response(
                200,
                json=[
                    {
                        "filename": "svc.py",
                        "status": "modified",
                        "patch": "@@ -1,2 +1,2 @@\n def ping():\n-    return 1\n+    return 2\n",
                    }
                ],
            )
        if path == "/repos/fork_author/app/git/trees/head456":
            return httpx.Response(200, json={"truncated": False, "tree": [{"type": "blob", "path": "svc.py"}]})
        if path == "/repos/fork_author/app/contents/svc.py":
            return httpx.Response(200, text="def ping():\n    return 2\n")
        if path == "/repos/upstream/app/contents/svc.py":
            return httpx.Response(200, text="def ping():\n    return 1\n")
        return httpx.Response(404)

    gh = GitHubClient(
        http_client=httpx.Client(
            base_url="https://api.github.com",
            transport=httpx.MockTransport(handler),
        )
    )
    res = gh.analyze_pull_request("https://github.com/upstream/app/pull/9")
    assert res["changed_functions"]["modified"] == ["svc.py::ping"]
    assert any("fork 'fork_author/app'" in w for w in res["warnings"])


def test_github_api_errors_private_nonexistent_and_large_repo(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/org/missing":
            return httpx.Response(404)
        if path == "/repos/org/secret":
            return httpx.Response(200, json={"private": True, "size": 100})
        if path == "/repos/org/huge":
            return httpx.Response(200, json={"private": False, "size": 999_999})
        return httpx.Response(404)

    app = create_app(
        mode="public",
        github_client_factory=lambda: GitHubClient(
            http_client=httpx.Client(
                base_url="https://api.github.com",
                transport=httpx.MockTransport(handler),
            )
        ),
    )
    client = TestClient(app)

    assert client.get("/github/repo", params={"repo": "https://github.com/org/missing"}).status_code == 404
    assert client.get("/github/repo", params={"repo": "https://github.com/org/secret"}).status_code == 403
    huge = client.get("/github/repo", params={"repo": "https://github.com/org/huge"})
    assert huge.status_code == 400
    assert "limit" in huge.json()["detail"].lower()

    bad_url = client.post(
        "/github/analyze-repo",
        json={"repo": "http://127.0.0.1/evil/repo", "base_ref": "HEAD~1", "target_ref": "HEAD"},
    )
    assert bad_url.status_code == 422


def test_remote_timeout_and_temp_dir_cleanup(tmp_path, monkeypatch):
    before = set(Path(tempfile.gettempdir()).glob("reach-test-clean-*"))

    with pytest.raises(RuntimeError):
        with isolated_temp_dir(prefix="reach-test-clean-") as td:
            (td / "marker.txt").write_text("temp", encoding="utf-8")
            raise RuntimeError("boom")

    after = set(Path(tempfile.gettempdir()).glob("reach-test-clean-*"))
    assert before == after

    monkeypatch.setenv("REACH_ANALYSIS_TIMEOUT_SECONDS", "5")
    monkeypatch.setenv("REACH_CLONE_TIMEOUT_SECONDS", "2")

    def slow_run(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="git", timeout=2)

    monkeypatch.setattr("reach.remote_git.subprocess.run", slow_run)
    with pytest.raises(RuntimeError, match="timed out"):
        analyze_remote_repository("demo", "slow", "main", "HEAD")


def test_concurrent_users_remain_isolated_and_semaphore_enforces_limit(tmp_path, monkeypatch):
    repo_a, _, _ = _create_bare_github_like_repo(
        tmp_path,
        "alpha",
        [
            {"alpha_mod.py": "def fn_alpha():\n    return 1\n"},
            {"alpha_mod.py": "def fn_alpha():\n    return 2\n"},
        ],
    )
    repo_b, _, _ = _create_bare_github_like_repo(
        tmp_path,
        "beta",
        [
            {"beta_mod.py": "def fn_beta():\n    return 1\n"},
            {"beta_mod.py": "def fn_beta():\n    return 2\n"},
        ],
    )

    monkeypatch.setattr(
        "reach.remote_git.canonical_github_git_url",
        lambda owner, repo: str(repo_a if repo == "alpha" else repo_b),
    )
    monkeypatch.setattr(
        "reach.remote_git._hardened_git_prefix",
        lambda repo_dir=None: ["git"] + (["-C", str(repo_dir)] if repo_dir else []),
    )

    def _mock_factory():
        # Bypass live GitHub REST API preflight and use local bare repos cleanly.
        return GitHubClient(
            http_client=httpx.Client(
                base_url="https://api.github.com",
                transport=httpx.MockTransport(
                    lambda req: httpx.Response(200, json={"private": False, "size": 50})
                ),
            )
        )

    app = create_app(mode="public", github_client_factory=_mock_factory, rate_limit_per_minute=0)
    client = TestClient(app)

    def run_for(name):
        return client.post(
            "/github/analyze-repo",
            json={
                "repo": f"https://github.com/org/{name}",
                "base_ref": "main",
                "target_ref": "feature/change",
            },
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_a = pool.submit(run_for, "alpha")
        fut_b = pool.submit(run_for, "beta")
        res_a = fut_a.result()
        res_b = fut_b.result()

    assert res_a.status_code == 200
    assert res_b.status_code == 200
    assert res_a.json()["repo_name"] == "org/alpha"
    assert res_a.json()["changed_functions"]["modified"] == ["alpha_mod.py::fn_alpha"]
    assert res_b.json()["repo_name"] == "org/beta"
    assert res_b.json()["changed_functions"]["modified"] == ["beta_mod.py::fn_beta"]

    # Verify concurrency semaphore raises AnalysisBusyError when capacity exhausted
    monkeypatch.setenv("REACH_MAX_CONCURRENT_ANALYSES", "1")
    with acquire_analysis_slot(wait_timeout=0.5):
        with pytest.raises(AnalysisBusyError):
            with acquire_analysis_slot(wait_timeout=0.05):
                pass


def test_api_returns_504_on_analysis_timeout_and_detect_changed_respects_deadline(tmp_path):
    from reach.config import AnalysisTimeoutError
    from reach.git_diff import detect_changed_symbols

    class FakeTimedOutGitHubClient:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def analyze_repository_comparison(self, repo, base_ref, target_ref):
            raise AnalysisTimeoutError("Analysis timed out after exceeding the 60s budget.")

    app = create_app(
        mode="public",
        github_client_factory=FakeTimedOutGitHubClient,
        rate_limit_per_minute=0,
    )
    client = TestClient(app)
    resp = client.post(
        "/github/analyze-repo",
        json={"repo": "https://github.com/org/slow", "base_ref": "main~1", "target_ref": "main"},
    )
    assert resp.status_code == 504
    assert "timed out" in resp.json()["detail"].lower()

    # Passing an already-expired deadline must fail fast without hanging
    with pytest.raises(AnalysisTimeoutError):
        detect_changed_symbols(str(tmp_path), "HEAD~1", "HEAD", deadline=0.0)
