"""Security and production-configuration regression tests for REACH."""

import io
import subprocess
import zipfile

from fastapi.testclient import TestClient
import httpx
import pytest

from reach.analyzer import find_python_files, parse_source, read_python_file
from reach.api import create_app
from reach.config import DEMO_REPO_ALIAS
from reach.git_diff import run_git_command, validate_git_ref
from reach.github_client import GitHubClient
from reach.report import generate_markdown_report
from reach.security import sanitize_relative_repo_path, validate_repo_path


def _init_sample_git_repo(repo_dir):
    """Create a small two-commit Python Git repository for API and security tests."""
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo_dir, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo_dir, check=True)

    (repo_dir / "app.py").write_text(
        "def compute(x):\n    return x + 1\n", encoding="utf-8"
    )
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo_dir, check=True, capture_output=True)

    (repo_dir / "app.py").write_text(
        "def compute(x):\n    return x + 2\n", encoding="utf-8"
    )
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True)
    subprocess.run(["git", "commit", "-m", "update"], cwd=repo_dir, check=True, capture_output=True)


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "../secret.py",
        "pkg/../../secret.py",
        "/etc/passwd",
        "C:\\Windows\\win.ini",
        "C:drive_relative.py",
        "-c=malicious.py",
        "bad\x00file.py",
    ],
)
def test_sanitize_relative_repo_path_blocks_traversal_and_flags(bad_path):
    with pytest.raises(ValueError):
        sanitize_relative_repo_path(bad_path)


def test_validate_repo_path_blocks_outside_allowed_roots(tmp_path):
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    _init_sample_git_repo(allowed / "repo")
    _init_sample_git_repo(outside / "secret_repo")

    with pytest.raises(PermissionError):
        validate_repo_path(str(outside / "secret_repo"), [allowed])

    with pytest.raises(PermissionError):
        validate_repo_path(str(allowed / ".." / "outside" / "secret_repo"), [allowed])


def test_find_python_files_ignores_symlink_escape(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    outside_secret = tmp_path / "secret.py"
    outside_secret.write_text("SECRET = 'x'\n", encoding="utf-8")
    (repo / "safe.py").write_text("def ok():\n    return 1\n", encoding="utf-8")

    link_path = repo / "escape.py"
    try:
        link_path.symlink_to(outside_secret)
    except OSError:
        # Windows hosts without Developer Mode forbid real symlinks; simulate resolved escape.
        link_path.write_text("SECRET = 'x'\n", encoding="utf-8")
        orig_resolve = type(link_path).resolve

        def fake_resolve(self, *args, **kwargs):
            if self.name == "escape.py":
                return outside_secret
            return orig_resolve(self, *args, **kwargs)

        monkeypatch.setattr(type(link_path), "resolve", fake_resolve)

    found = find_python_files(repo)
    assert found == ["safe.py"]


@pytest.mark.parametrize(
    "bad_ref",
    [
        "-uext::evil",
        "--upload-pack=evil",
        "main..feature",
        "HEAD@{1}",
        "main//topic",
        "branch.lock",
        "/refs/heads/main",
        "refs/heads/",
        "main;rm -rf",
        "a" * 300,
    ],
)
def test_validate_git_ref_blocks_argument_and_syntax_injection(bad_ref):
    with pytest.raises(ValueError):
        validate_git_ref(bad_ref)


def test_git_command_timeout_raises_clean_runtime_error(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()

    def fake_run(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="git", timeout=1)

    monkeypatch.setattr("reach.git_diff.subprocess.run", fake_run)
    with pytest.raises(RuntimeError, match="timed out"):
        run_git_command(repo, ["status"])


def test_file_size_limit_and_recursion_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("REACH_MAX_FILE_BYTES", "1024")
    big_file = tmp_path / "huge.py"
    big_file.write_text("x = 1\n" * 500, encoding="utf-8")

    with pytest.raises(ValueError, match="exceeds maximum allowed size"):
        read_python_file(big_file)

    with pytest.raises(ValueError, match="exceeds maximum allowed size"):
        parse_source("x = 1\n" * 500)

    monkeypatch.delenv("REACH_MAX_FILE_BYTES", raising=False)
    monkeypatch.setattr("reach.analyzer.ast.parse", lambda _src: (_ for _ in ()).throw(RecursionError()))
    with pytest.raises(ValueError, match="nesting depth"):
        parse_source("x = 1\n")


def test_max_repo_python_files_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("REACH_MAX_REPO_FILES", "2")
    for idx in range(3):
        (tmp_path / f"mod_{idx}.py").write_text("x = 1\n", encoding="utf-8")

    with pytest.raises(ValueError, match="safety limit"):
        find_python_files(tmp_path)


def test_public_mode_blocks_arbitrary_local_filesystem_and_exposes_headers(tmp_path):
    local_repo = tmp_path / "private_repo"
    _init_sample_git_repo(local_repo)

    app = create_app(allowed_roots=[tmp_path], mode="public")
    client = TestClient(app)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "service": "REACH", "version": "0.1.0"}
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["x-frame-options"] == "DENY"

    cfg = client.get("/config")
    assert cfg.status_code == 200
    assert cfg.json()["mode"] == "public"
    assert cfg.json()["local_analysis_enabled"] is False

    repos = client.get("/repositories")
    assert repos.status_code == 200
    assert repos.json()["repositories"] == []

    blocked_analyze = client.post(
        "/analyze",
        json={"repo_path": str(local_repo), "base_ref": "HEAD~1", "target_ref": "HEAD"},
    )
    assert blocked_analyze.status_code == 403
    assert str(tmp_path) not in blocked_analyze.json()["detail"]

    blocked_branches = client.get("/branches", params={"repo_path": str(local_repo)})
    assert blocked_branches.status_code == 403


def test_public_mode_demo_alias_never_leaks_host_path(tmp_path):
    demo_repo = tmp_path / "secret-container-path" / "reach-demo"
    _init_sample_git_repo(demo_repo)

    app = create_app(mode="public", public_demo_repo=demo_repo)
    client = TestClient(app)

    assert client.get("/config").json()["demo_repo_available"] is True
    assert client.get("/repositories").json()["repositories"] == [DEMO_REPO_ALIAS]

    resp = client.post(
        "/analyze",
        json={"repo_path": DEMO_REPO_ALIAS, "base_ref": "HEAD~1", "target_ref": "HEAD"},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["repo_path"] == DEMO_REPO_ALIAS
    assert payload["repo_name"] == "reach-demo"
    assert "secret-container-path" not in resp.text


def test_rate_limiter_enforces_429_with_retry_after(tmp_path):
    repo = tmp_path / "repo"
    _init_sample_git_repo(repo)

    app = create_app(allowed_roots=[tmp_path], rate_limit_per_minute=2)
    client = TestClient(app)

    assert client.get("/branches", params={"repo_path": str(repo)}).status_code == 200
    assert client.get("/branches", params={"repo_path": str(repo)}).status_code == 200
    limited = client.get("/branches", params={"repo_path": str(repo)})
    assert limited.status_code == 429
    assert int(limited.headers["retry-after"]) >= 1


def test_github_client_blocks_ssrf_redirects_and_zip_bombs(monkeypatch):
    def fake_http_get(url, **kwargs):
        return httpx.Response(
            status_code=302,
            headers={"Location": "http://169.254.169.254/latest/meta-data"},
        )

    monkeypatch.setattr("reach.github_client.httpx.get", fake_http_get)
    gh = GitHubClient()
    sources, warnings = gh._fetch_sources_from_zip_archive("owner", "repo", "abc123")
    assert sources is None
    assert warnings == []

    # Build a valid zip whose total uncompressed size exceeds patched limit
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("repo-main/a.py", "x = 1\n" * 2000)
        zf.writestr("repo-main/b.py", "y = 2\n" * 2000)
    zip_bytes = buf.getvalue()

    monkeypatch.setattr("reach.github_client.MAX_UNCOMPRESSED_ARCHIVE_BYTES", 500)
    monkeypatch.setattr(
        "reach.github_client.httpx.get",
        lambda url, **kwargs: httpx.Response(status_code=200, content=zip_bytes),
    )
    bomb_sources, bomb_warnings = gh._fetch_sources_from_zip_archive("owner", "repo", "abc123")
    assert bomb_sources is None
    assert any("uncompressed size limit" in w for w in bomb_warnings)
    gh.close()


def test_github_client_error_does_not_leak_token():
    dummy_token = "ghp_" + "TESTDUMMY000012345"

    def error_handler(request):
        raise httpx.ConnectError("connection refused", request=request)

    client = httpx.Client(transport=httpx.MockTransport(error_handler))
    gh = GitHubClient(token=dummy_token, http_client=client)
    with pytest.raises(RuntimeError) as exc_info:
        gh.list_pull_requests("octocat/hello-world")
    assert dummy_token not in str(exc_info.value)


def test_markdown_report_neutralizes_raw_html_tags():
    md = generate_markdown_report({
        "repo_path": "github://org/repo",
        "base_ref": "main",
        "target_ref": "head",
        "pull_request": {
            "number": 1,
            "title": "Fix <script>alert(1)</script> bug\n## Fake Header",
            "author": "attacker<img src=x>",
        },
        "changed_files": ["app.py"],
        "changed_functions": {"added": [], "modified": ["app.py::fn"], "deleted": []},
        "affected_functions": {"direct": [], "indirect": [], "all": []},
        "affected_files": [],
        "affected_routes": [
            {
                "method": "GET",
                "path": "/x<script>alert(1)</script>",
                "node_id": "app.py::fn",
                "line": 1,
            }
        ],
        "related_tests": [],
        "functions_without_static_test_connection": [],
        "dependency_paths": [],
        "warnings": [],
        "limitations": [],
    })
    assert "<script>" not in md
    assert "<img " not in md
    assert "\n## Fake Header" not in md
