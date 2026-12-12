"""Automated API tests for the REACH FastAPI backend."""

import subprocess
from fastapi.testclient import TestClient

from reach.api import create_app
from tests.test_github import _make_mock_github_client


def _run_git(repo_dir, args):
    subprocess.run(
        ["git", "-C", str(repo_dir)] + args,
        check=True,
        capture_output=True,
        text=True,
    )


def _create_sample_git_repo(repo_dir):
    _run_git(repo_dir, ["init"])
    _run_git(repo_dir, ["config", "user.name", "Test User"])
    _run_git(repo_dir, ["config", "user.email", "test@example.com"])

    (repo_dir / "billing.py").write_text(
        "def calculate_tax(price):\n"
        "    return price * 0.1\n"
        "\n"
        "def legacy_fee():\n"
        "    return 5\n",
        encoding="utf-8",
    )
    (repo_dir / "api.py").write_text(
        "from billing import calculate_tax\n"
        "\n"
        "@app.post('/checkout')\n"
        "def checkout_route(price):\n"
        "    return price + calculate_tax(price)\n",
        encoding="utf-8",
    )
    (repo_dir / "notes.py").write_text(
        "import billing\n"
        "\n"
        "def label():\n"
        "    return 'billing-notes'\n",
        encoding="utf-8",
    )
    tests_dir = repo_dir / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_billing.py").write_text(
        "from billing import calculate_tax\n"
        "\n"
        "def test_calculate_tax():\n"
        "    assert calculate_tax(100) == 10\n",
        encoding="utf-8",
    )

    _run_git(repo_dir, ["add", "."])
    _run_git(repo_dir, ["commit", "-m", "Initial commit"])

    (repo_dir / "billing.py").write_text(
        "def calculate_tax(price):\n"
        "    return price * 0.2\n"
        "\n"
        "def apply_discount(price):\n"
        "    return price * 0.9\n",
        encoding="utf-8",
    )
    _run_git(repo_dir, ["add", "."])
    _run_git(repo_dir, ["commit", "-m", "Modify tax, remove legacy_fee, add discount"])


def test_health_endpoint():
    client = TestClient(create_app())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "REACH",
        "version": "0.1.0",
    }


def test_swagger_docs_and_openapi_schema():
    client = TestClient(create_app())

    docs_response = client.get("/docs")
    schema_response = client.get("/openapi.json")

    assert docs_response.status_code == 200
    assert "SwaggerUIBundle" in docs_response.text
    assert schema_response.status_code == 200
    paths = schema_response.json()["paths"]
    assert "/health" in paths
    assert "/analyze" in paths


def test_analyze_endpoint_with_real_git_repo(tmp_path):
    repo_dir = tmp_path / "sample_repo"
    repo_dir.mkdir()
    _create_sample_git_repo(repo_dir)

    client = TestClient(create_app(allowed_roots=[tmp_path]))
    response = client.post(
        "/analyze",
        json={
            "repo_path": str(repo_dir),
            "base_ref": "HEAD~1",
            "target_ref": "HEAD",
        },
    )

    assert response.status_code == 200
    data = response.json()

    assert data["changed_files"] == ["billing.py"]
    assert data["changed_functions"] == {
        "added": ["billing.py::apply_discount"],
        "modified": ["billing.py::calculate_tax"],
        "deleted": ["billing.py::legacy_fee"],
    }
    assert data["affected_functions"]["direct"] == [
        "api.py::checkout_route",
        "tests/test_billing.py::test_calculate_tax",
    ]
    assert data["affected_files"] == ["api.py", "notes.py", "tests/test_billing.py"]
    assert data["affected_routes"] == [
        {
            "file_path": "api.py",
            "function": "checkout_route",
            "node_id": "api.py::checkout_route",
            "method": "POST",
            "path": "/checkout",
            "line": 4,
        }
    ]
    assert data["related_tests"] == ["tests/test_billing.py::test_calculate_tax"]
    assert data["functions_without_static_test_connection"] == [
        "billing.py::apply_discount"
    ]

    kinds = {item["target"]: item["relationship_kind"] for item in data["dependency_paths"]}
    assert kinds["api.py::checkout_route"] == "static_call"
    assert kinds["tests/test_billing.py::test_calculate_tax"] == "static_call"
    assert kinds["notes.py"] == "heuristic_import"
    assert len(data["warnings"]) >= 1
    assert len(data["limitations"]) >= 1

    roles = {node["id"]: node["role"] for node in data["graph"]["nodes"]}
    assert roles["billing.py::calculate_tax"] == "changed"
    assert roles["billing.py::apply_discount"] == "changed"
    assert roles["api.py::checkout_route"] == "affected"
    assert roles["tests/test_billing.py::test_calculate_tax"] == "related_test"
    assert roles["notes.py::label"] == "normal"
    assert {"source": "api.py::checkout_route", "target": "billing.py::calculate_tax"} in data["graph"]["edges"]
    assert "# REACH Code Impact Analysis Report" in data["report_markdown"]
    assert "## Why Each Element Was Included" in data["report_markdown"]
    assert "POST `/checkout`" in data["report_markdown"]


def test_analyze_endpoint_with_empty_diff(tmp_path):
    repo_dir = tmp_path / "empty_diff_repo"
    repo_dir.mkdir()
    _create_sample_git_repo(repo_dir)

    client = TestClient(create_app(allowed_roots=[tmp_path]))
    response = client.post(
        "/analyze",
        json={
            "repo_path": str(repo_dir),
            "base_ref": "HEAD",
            "target_ref": "HEAD",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["changed_files"] == []
    assert data["changed_functions"] == {"added": [], "modified": [], "deleted": []}
    assert data["affected_functions"] == {"direct": [], "indirect": [], "all": []}
    assert data["dependency_paths"] == []
    assert any("No Python file changes" in w for w in data["warnings"])


def test_analyze_endpoint_rejects_invalid_git_ref(tmp_path):
    repo_dir = tmp_path / "bad_ref_repo"
    repo_dir.mkdir()
    _create_sample_git_repo(repo_dir)

    client = TestClient(create_app(allowed_roots=[tmp_path]))

    missing_ref_resp = client.post(
        "/analyze",
        json={
            "repo_path": str(repo_dir),
            "base_ref": "nonexistent-branch",
            "target_ref": "HEAD",
        },
    )
    assert missing_ref_resp.status_code == 400
    assert "Git command failed" in missing_ref_resp.json()["detail"]

    flag_injection_resp = client.post(
        "/analyze",
        json={
            "repo_path": str(repo_dir),
            "base_ref": "--exec=calc.exe",
            "target_ref": "HEAD",
        },
    )
    assert flag_injection_resp.status_code == 422


def test_analyze_endpoint_rejects_path_outside_allowed_roots(tmp_path):
    allowed_dir = tmp_path / "allowed"
    allowed_dir.mkdir()
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()

    client = TestClient(create_app(allowed_roots=[allowed_dir]))
    response = client.post(
        "/analyze",
        json={"repo_path": str(outside_dir), "base_ref": "HEAD~1", "target_ref": "HEAD"},
    )

    assert response.status_code == 403
    assert "outside permitted directories" in response.json()["detail"]


def test_analyze_endpoint_returns_404_for_missing_repo(tmp_path):
    client = TestClient(create_app(allowed_roots=[tmp_path]))
    response = client.post(
        "/analyze",
        json={
            "repo_path": str(tmp_path / "does_not_exist"),
            "base_ref": "HEAD~1",
            "target_ref": "HEAD",
        },
    )

    assert response.status_code == 404


def test_analyze_endpoint_returns_400_for_non_git_directory(tmp_path):
    plain_dir = tmp_path / "not_a_git_repo"
    plain_dir.mkdir()

    client = TestClient(create_app(allowed_roots=[tmp_path]))
    response = client.post(
        "/analyze",
        json={"repo_path": str(plain_dir), "base_ref": "HEAD~1", "target_ref": "HEAD"},
    )

    assert response.status_code == 400
    assert "not a Git repository" in response.json()["detail"]


def test_analyze_endpoint_returns_400_for_python_syntax_error(tmp_path):
    repo_dir = tmp_path / "syntax_err_repo"
    repo_dir.mkdir()
    _run_git(repo_dir, ["init"])
    _run_git(repo_dir, ["config", "user.name", "Test User"])
    _run_git(repo_dir, ["config", "user.email", "test@example.com"])

    (repo_dir / "broken.py").write_text("def ok():\n    return 1\n", encoding="utf-8")
    _run_git(repo_dir, ["add", "."])
    _run_git(repo_dir, ["commit", "-m", "Valid commit"])

    (repo_dir / "broken.py").write_text("def broken(:\n", encoding="utf-8")
    _run_git(repo_dir, ["add", "."])
    _run_git(repo_dir, ["commit", "-m", "Broken syntax commit"])

    client = TestClient(create_app(allowed_roots=[tmp_path]))
    response = client.post(
        "/analyze",
        json={"repo_path": str(repo_dir), "base_ref": "HEAD~1", "target_ref": "HEAD"},
    )

    assert response.status_code == 400
    assert "Invalid Python syntax" in response.json()["detail"]


def test_analyze_endpoint_rejects_blank_repo_path(tmp_path):
    client = TestClient(create_app(allowed_roots=[tmp_path]))
    response = client.post(
        "/analyze",
        json={"repo_path": "   ", "base_ref": "HEAD~1", "target_ref": "HEAD"},
    )

    assert response.status_code == 422


def test_repositories_and_branches_endpoints(tmp_path):
    repo_dir = tmp_path / "repo_one"
    repo_dir.mkdir()
    _create_sample_git_repo(repo_dir)
    _run_git(repo_dir, ["branch", "feature/tax-update"])

    client = TestClient(create_app(allowed_roots=[tmp_path]))

    repos_resp = client.get("/repositories")
    assert repos_resp.status_code == 200
    assert repos_resp.json()["repositories"] == [str(repo_dir.resolve())]

    branches_resp = client.get("/branches", params={"repo_path": str(repo_dir)})
    assert branches_resp.status_code == 200
    body = branches_resp.json()
    assert "feature/tax-update" in body["branches"]
    assert len(body["recent_commits"]) == 2
    assert body["recent_commits"][0]["message"] == "Modify tax, remove legacy_fee, add discount"


def test_branches_endpoint_enforces_security_and_errors(tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    client = TestClient(create_app(allowed_roots=[allowed]))

    forbidden_resp = client.get("/branches", params={"repo_path": str(outside)})
    assert forbidden_resp.status_code == 403

    missing_resp = client.get("/branches", params={"repo_path": str(allowed / "missing")})
    assert missing_resp.status_code == 404


def test_github_pulls_and_analyze_endpoints():
    app = create_app(github_client_factory=_make_mock_github_client)
    client = TestClient(app)

    pulls_resp = client.get("/github/pulls", params={"repo": "octocat/billing-app"})
    assert pulls_resp.status_code == 200
    assert pulls_resp.json()["pull_requests"][0]["number"] == 7

    analyze_resp = client.post(
        "/github/analyze",
        json={"repo": "octocat/billing-app", "pr_number": 7},
    )
    assert analyze_resp.status_code == 200
    data = analyze_resp.json()
    assert data["repo_path"] == "github://octocat/billing-app"
    assert data["pull_request"]["title"] == "Update tax rate and add discount"
    assert data["changed_functions"]["modified"] == ["billing.py::calculate_tax"]
    assert data["affected_routes"][0]["path"] == "/checkout"
    assert data["functions_without_static_test_connection"] == [
        "billing.py::apply_discount"
    ]
    assert "#7 — Update tax rate and add discount" in data["report_markdown"]


def test_github_endpoints_reject_invalid_repo_slug():
    app = create_app(github_client_factory=_make_mock_github_client)
    client = TestClient(app)

    bad_pulls = client.get("/github/pulls", params={"repo": "https://evil.com/a/b"})
    assert bad_pulls.status_code == 400

    bad_analyze = client.post(
        "/github/analyze",
        json={"repo": "not-a-valid-slug", "pr_number": 1},
    )
    assert bad_analyze.status_code == 422
