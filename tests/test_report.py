"""Tests for the REACH readable Markdown report generator."""

from reach.report import generate_markdown_report, generate_review_comment


def test_generate_markdown_report_includes_all_sections_and_reasons():
    sample_report = {
        "repo_path": "github://octocat/billing-app",
        "base_ref": "main",
        "target_ref": "feature/tax",
        "pull_request": {
            "number": 7,
            "title": "Update tax rate",
            "author": "octocat",
        },
        "changed_files": ["billing.py"],
        "changed_functions": {
            "added": ["billing.py::apply_discount"],
            "modified": ["billing.py::calculate_tax"],
            "deleted": ["billing.py::old_fee"],
        },
        "affected_functions": {
            "direct": ["api.py::checkout_route"],
            "indirect": ["main.py::run_order"],
            "all": ["api.py::checkout_route", "main.py::run_order"],
        },
        "affected_files": ["api.py", "main.py", "notes.py"],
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
            },
            {
                "target": "notes.py",
                "category": "importing_file",
                "relationship_kind": "heuristic_import",
                "path": ["notes.py", "billing.py"],
                "reason": "File-level import heuristic: 'notes.py' imports billing.py.",
            },
        ],
        "warnings": ["1 changed function(s) have no detected static connection."],
        "limitations": ["Static AST analysis does not trace dynamic calls."],
    }

    markdown = generate_markdown_report(sample_report)

    assert "# REACH Code Impact Analysis Report" in markdown
    assert "PR" not in markdown or "#7 — Update tax rate" in markdown
    assert "## Summary" in markdown
    assert "`billing.py::apply_discount`" in markdown
    assert "`billing.py::calculate_tax`" in markdown
    assert "`billing.py::old_fee`" in markdown
    assert "**POST `/checkout`**" in markdown
    assert "`tests/test_billing.py::test_calculate_tax`" in markdown
    assert "## Why Each Element Was Included" in markdown
    assert "`static_call`" in markdown
    assert "`heuristic_import`" in markdown
    assert "## Warnings" in markdown
    assert "## Analysis Scope & Limitations" in markdown


def test_generate_markdown_report_handles_empty_changes_cleanly():
    empty_report = {
        "repo_path": "/repos/demo",
        "base_ref": "HEAD",
        "target_ref": "HEAD",
        "changed_files": [],
        "changed_functions": {"added": [], "modified": [], "deleted": []},
        "affected_functions": {"direct": [], "indirect": [], "all": []},
        "affected_files": [],
        "affected_routes": [],
        "related_tests": [],
        "functions_without_static_test_connection": [],
        "dependency_paths": [],
        "warnings": ["No Python file changes were detected."],
        "limitations": [],
    }

    markdown = generate_markdown_report(empty_report)

    assert "# REACH Code Impact Analysis Report" in markdown
    assert "- No affected FastAPI/Flask routes detected." in markdown
    assert "- No downstream dependency paths were triggered." in markdown


def test_generate_review_comment_formats_concise_pr_summary():
    report = {
        "changed_files": ["billing.py"],
        "changed_functions": {
            "added": ["billing.py::apply_discount"],
            "modified": ["billing.py::calculate_tax"],
            "deleted": [],
        },
        "affected_functions": {"all": ["api.py::checkout_route"]},
        "affected_routes": [
            {"method": "POST", "path": "/checkout", "node_id": "api.py::checkout_route", "line": 4}
        ],
        "affected_background_jobs": [
            {"node_id": "jobs.py::send_receipt", "kind": "@shared_task", "line": 3}
        ],
        "related_tests": ["tests/test_billing.py::test_calculate_tax"],
        "functions_without_static_test_connection": ["billing.py::apply_discount"],
        "dependency_paths": [
            {
                "target": "api.py::checkout_route",
                "relationship_kind": "static_call",
                "reason": "Static call path: api.py::checkout_route -> billing.py::calculate_tax",
            }
        ],
    }

    comment = generate_review_comment(report)

    assert "### REACH Static Impact Review" in comment
    assert "`POST /checkout`" in comment
    assert "`jobs.py::send_receipt (@shared_task)`" in comment
    assert "`billing.py::apply_discount`" in comment
    assert "not runtime execution or coverage" in comment


def test_markdown_report_hides_local_absolute_paths():
    report = {
        "repo_path": r"C:\Users\developer\Desktop\reach\reach-demo",
        "repo_name": "reach-demo",
        "base_ref": "HEAD~1",
        "target_ref": "HEAD",
        "changed_files": ["pricing.py"],
        "changed_functions": {"added": [], "modified": ["pricing.py::calculate_tax"], "deleted": []},
        "affected_functions": {"direct": [], "indirect": [], "all": []},
        "affected_files": [],
        "affected_routes": [],
        "related_tests": [],
        "functions_without_static_test_connection": [],
        "dependency_paths": [],
        "warnings": [],
        "limitations": [],
    }

    markdown = generate_markdown_report(report)

    assert "**Repository:** `reach-demo`" in markdown
    assert "C:\\Users" not in markdown
    assert "developer" not in markdown
