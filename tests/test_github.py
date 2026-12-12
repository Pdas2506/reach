"""Unit tests for GitHub REST API integration (offline via httpx.MockTransport)."""

import io
import zipfile

import httpx
import pytest

from reach.github_client import GitHubClient, parse_repo_slug


def _make_mock_github_client():
    base_files = {
        "billing.py": (
            "def calculate_tax(price):\n"
            "    return price * 0.1\n\n"
            "def old_fee():\n"
            "    return 5\n"
        ),
    }
    head_files = {
        "billing.py": (
            "def calculate_tax(price):\n"
            "    return price * 0.2\n\n"
            "def apply_discount(price):\n"
            "    return price * 0.9\n"
        ),
        "api.py": (
            "from billing import calculate_tax\n\n"
            "@app.post('/checkout')\n"
            "def checkout_route(price):\n"
            "    return price + calculate_tax(price)\n"
        ),
        "tests/test_billing.py": (
            "from billing import calculate_tax\n\n"
            "def test_calculate_tax():\n"
            "    assert calculate_tax(100) == 20\n"
        ),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        ref = request.url.params.get("ref")

        if path == "/repos/octocat/billing-app/pulls":
            return httpx.Response(
                200,
                json=[
                    {
                        "number": 7,
                        "title": "Update tax rate and add discount",
                        "state": "open",
                        "user": {"login": "octocat"},
                        "base": {"ref": "main", "sha": "base123"},
                        "head": {"ref": "feature/tax", "sha": "head456"},
                        "html_url": "https://github.com/octocat/billing-app/pull/7",
                    }
                ],
            )

        if path == "/repos/octocat/billing-app/pulls/7":
            return httpx.Response(
                200,
                json={
                    "number": 7,
                    "title": "Update tax rate and add discount",
                    "state": "open",
                    "user": {"login": "octocat"},
                    "base": {"ref": "main", "sha": "base123"},
                    "head": {"ref": "feature/tax", "sha": "head456"},
                    "html_url": "https://github.com/octocat/billing-app/pull/7",
                },
            )

        if path == "/repos/octocat/billing-app/pulls/7/files":
            return httpx.Response(
                200,
                json=[
                    {
                        "filename": "billing.py",
                        "status": "modified",
                        "patch": (
                            "@@ -2,4 +2,4 @@ def calculate_tax(price):\n"
                            "-    return price * 0.1\n"
                            "+    return price * 0.2\n"
                            "-def old_fee():\n"
                            "-    return 5\n"
                            "+def apply_discount(price):\n"
                            "+    return price * 0.9\n"
                        ),
                    }
                ],
            )

        if path == "/repos/octocat/billing-app/git/trees/head456":
            return httpx.Response(
                200,
                json={
                    "truncated": False,
                    "tree": [
                        {"type": "blob", "path": "billing.py"},
                        {"type": "blob", "path": "api.py"},
                        {"type": "blob", "path": "tests/test_billing.py"},
                        {"type": "blob", "path": ".venv/ignored.py"},
                        {"type": "blob", "path": "README.md"},
                    ],
                },
            )

        prefix = "/repos/octocat/billing-app/contents/"
        if path.startswith(prefix):
            file_path = path[len(prefix):]
            source_map = base_files if ref == "base123" else head_files
            if file_path in source_map:
                return httpx.Response(200, text=source_map[file_path])
            return httpx.Response(404, json={"message": "Not Found"})

        return httpx.Response(404, json={"message": "Not Found"})

    http_client = httpx.Client(
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
    )
    return GitHubClient(http_client=http_client)


def test_parse_repo_slug_accepts_valid_and_rejects_unsafe():
    assert parse_repo_slug("octocat/hello-world") == ("octocat", "hello-world")

    with pytest.raises(ValueError):
        parse_repo_slug("https://evil.com/octocat/repo")

    with pytest.raises(ValueError):
        parse_repo_slug("../etc/passwd")


def test_list_pull_requests_returns_clean_summaries():
    with _make_mock_github_client() as gh:
        pulls = gh.list_pull_requests("octocat/billing-app")

    assert pulls == [
        {
            "number": 7,
            "title": "Update tax rate and add discount",
            "state": "open",
            "author": "octocat",
            "base_ref": "main",
            "head_ref": "feature/tax",
            "html_url": "https://github.com/octocat/billing-app/pull/7",
        }
    ]


def test_analyze_pull_request_runs_full_impact_engine():
    with _make_mock_github_client() as gh:
        report = gh.analyze_pull_request("octocat/billing-app", 7)

    assert report["repo"] == "octocat/billing-app"
    assert report["pull_request"]["number"] == 7
    assert report["changed_files"] == ["billing.py"]
    assert report["changed_functions"] == {
        "added": ["billing.py::apply_discount"],
        "modified": ["billing.py::calculate_tax"],
        "deleted": ["billing.py::old_fee"],
    }
    assert report["affected_routes"][0]["path"] == "/checkout"
    assert report["related_tests"] == ["tests/test_billing.py::test_calculate_tax"]
    assert report["untested_changed_functions"] == ["billing.py::apply_discount"]


def test_github_client_maps_403_and_404_errors():
    def error_handler(request: httpx.Request) -> httpx.Response:
        if "rate-limit" in request.url.path:
            return httpx.Response(403, json={"message": "API rate limit exceeded"})
        return httpx.Response(404, json={"message": "Not Found"})

    http_client = httpx.Client(
        base_url="https://api.github.com",
        transport=httpx.MockTransport(error_handler),
    )
    gh = GitHubClient(http_client=http_client)

    with pytest.raises(PermissionError):
        gh.list_pull_requests("octocat/rate-limit")

    with pytest.raises(FileNotFoundError):
        gh.list_pull_requests("octocat/missing-repo")


def test_github_client_extracts_python_files_from_zip_archive(monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("octocat-app-head456/billing.py", "def tax(x):\n    return x * 0.2\n")
        zf.writestr("octocat-app-head456/.venv/skip.py", "def skip():\n    pass\n")
        zf.writestr("octocat-app-head456/README.md", "# Readme\n")

    class FakeResp:
        status_code = 200
        content = buf.getvalue()

    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs: FakeResp())

    gh = GitHubClient(token=None)
    try:
        sources, warnings = gh._fetch_sources_from_zip_archive("octocat", "app", "head456")
    finally:
        gh.close()

    assert warnings == []
    assert list(sources.keys()) == ["billing.py"]
    assert "def tax" in sources["billing.py"]
