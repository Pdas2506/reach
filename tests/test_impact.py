"""Tests for the REACH impact analysis module."""

import subprocess
from reach.analyzer import analyze_repository
from reach.graph import build_project_graph
from reach.impact import (
    analyze_impact,
    find_affected_functions,
    find_importing_files,
)


def _run_git(repo_dir, args):
    subprocess.run(
        ["git", "-C", str(repo_dir)] + args,
        check=True,
        capture_output=True,
        text=True,
    )


def test_find_affected_functions_collects_direct_and_indirect(tmp_path):
    (tmp_path / "billing.py").write_text(
        "def get_rate():\n    return 0.1\n\n"
        "def calculate_tax(p):\n    return p * get_rate()\n",
        encoding="utf-8",
    )
    (tmp_path / "app.py").write_text(
        "from billing import calculate_tax\n\n"
        "def checkout(p):\n    return p + calculate_tax(p)\n",
        encoding="utf-8",
    )

    repo_analyses = analyze_repository(tmp_path)
    graph = build_project_graph(repo_analyses)

    result = find_affected_functions(graph, ["billing.py::get_rate"])

    assert result == {
        "direct": ["billing.py::calculate_tax"],
        "indirect": ["app.py::checkout"],
        "all": ["app.py::checkout", "billing.py::calculate_tax"],
    }


def test_find_importing_files_detects_cross_file_imports(tmp_path):
    (tmp_path / "billing.py").write_text(
        "TAX_RATE = 0.1\n",
        encoding="utf-8",
    )
    (tmp_path / "app.py").write_text(
        "from billing import TAX_RATE\n",
        encoding="utf-8",
    )
    (tmp_path / "report.py").write_text(
        "import billing\n",
        encoding="utf-8",
    )
    (tmp_path / "unrelated.py").write_text(
        "import math\n",
        encoding="utf-8",
    )

    repo_analyses = analyze_repository(tmp_path)
    result = find_importing_files(["billing.py"], repo_analyses)

    assert result == ["app.py", "report.py"]


def test_analyze_impact_end_to_end_on_git_repo(tmp_path):
    _run_git(tmp_path, ["init"])
    _run_git(tmp_path, ["config", "user.name", "Test User"])
    _run_git(tmp_path, ["config", "user.email", "test@example.com"])

    (tmp_path / "billing.py").write_text(
        "def calculate_tax(price):\n"
        "    return price * 0.1\n",
        encoding="utf-8",
    )
    (tmp_path / "app.py").write_text(
        "from billing import calculate_tax\n"
        "\n"
        "def checkout(price):\n"
        "    return price + calculate_tax(price)\n",
        encoding="utf-8",
    )
    (tmp_path / "main.py").write_text(
        "from app import checkout\n"
        "\n"
        "def run_order():\n"
        "    return checkout(100)\n",
        encoding="utf-8",
    )
    (tmp_path / "notes.py").write_text(
        "import billing\n"
        "\n"
        "def info():\n"
        "    return 'ok'\n",
        encoding="utf-8",
    )

    _run_git(tmp_path, ["add", "."])
    _run_git(tmp_path, ["commit", "-m", "Initial version"])

    (tmp_path / "billing.py").write_text(
        "def calculate_tax(price):\n"
        "    return price * 0.2\n",
        encoding="utf-8",
    )
    _run_git(tmp_path, ["add", "."])
    _run_git(tmp_path, ["commit", "-m", "Change tax rate"])

    report = analyze_impact(tmp_path, "HEAD~1", "HEAD")

    assert report["changed_files"] == ["billing.py"]
    assert report["changed_functions"] == {
        "added": [],
        "modified": ["billing.py::calculate_tax"],
        "deleted": [],
    }
    assert report["affected_functions"] == {
        "direct": ["app.py::checkout"],
        "indirect": ["main.py::run_order"],
        "all": ["app.py::checkout", "main.py::run_order"],
    }
    assert report["importing_files"] == ["app.py", "notes.py"]
    assert report["affected_files"] == ["app.py", "main.py", "notes.py"]
    assert report["affected_routes"] == []
    assert report["related_tests"] == []
    assert report["untested_changed_functions"] == ["billing.py::calculate_tax"]
    assert report["dependency_paths"] == [
        {
            "target": "app.py::checkout",
            "category": "affected_function",
            "relationship_kind": "static_call",
            "path": ["app.py::checkout", "billing.py::calculate_tax"],
            "reason": "Static call path: app.py::checkout -> billing.py::calculate_tax",
        },
        {
            "target": "main.py::run_order",
            "category": "affected_function",
            "relationship_kind": "static_call",
            "path": ["main.py::run_order", "app.py::checkout", "billing.py::calculate_tax"],
            "reason": "Static call path: main.py::run_order -> app.py::checkout -> billing.py::calculate_tax",
        },
        {
            "target": "notes.py",
            "category": "importing_file",
            "relationship_kind": "heuristic_import",
            "path": ["notes.py", "billing.py"],
            "reason": (
                "File-level import heuristic: 'notes.py' imports billing.py, "
                "with no traced call path to a changed function."
            ),
        },
    ]
    assert len(report["warnings"]) == 2
    assert len(report["limitations"]) == 3


def test_analyze_impact_detects_routes_related_tests_and_untested_functions(tmp_path):
    _run_git(tmp_path, ["init"])
    _run_git(tmp_path, ["config", "user.name", "Test User"])
    _run_git(tmp_path, ["config", "user.email", "test@example.com"])

    (tmp_path / "billing.py").write_text(
        "def calculate_tax(price):\n"
        "    return price * 0.1\n",
        encoding="utf-8",
    )
    (tmp_path / "api.py").write_text(
        "from billing import calculate_tax\n"
        "\n"
        "@app.post('/checkout')\n"
        "def checkout_route(price):\n"
        "    return price + calculate_tax(price)\n",
        encoding="utf-8",
    )
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_billing.py").write_text(
        "from billing import calculate_tax\n"
        "\n"
        "def test_calculate_tax():\n"
        "    assert calculate_tax(100) == 10\n",
        encoding="utf-8",
    )

    _run_git(tmp_path, ["add", "."])
    _run_git(tmp_path, ["commit", "-m", "Initial app with route and test"])

    (tmp_path / "billing.py").write_text(
        "def calculate_tax(price):\n"
        "    return price * 0.2\n"
        "\n"
        "def apply_discount(price):\n"
        "    return price * 0.9\n",
        encoding="utf-8",
    )
    _run_git(tmp_path, ["add", "."])
    _run_git(tmp_path, ["commit", "-m", "Modify tax and add untested discount"])

    report = analyze_impact(tmp_path, "HEAD~1", "HEAD")

    assert report["changed_functions"]["modified"] == ["billing.py::calculate_tax"]
    assert report["changed_functions"]["added"] == ["billing.py::apply_discount"]
    assert report["affected_routes"] == [
        {
            "file_path": "api.py",
            "function": "checkout_route",
            "node_id": "api.py::checkout_route",
            "method": "POST",
            "path": "/checkout",
            "line": 4,
        }
    ]
    assert report["related_tests"] == ["tests/test_billing.py::test_calculate_tax"]
    assert report["untested_changed_functions"] == ["billing.py::apply_discount"]


def test_background_jobs_deduplicated_with_registration_and_contexts(tmp_path):
    _run_git(tmp_path, ["init"])
    _run_git(tmp_path, ["config", "user.name", "Test User"])
    _run_git(tmp_path, ["config", "user.email", "test@example.com"])

    (tmp_path / "services.py").write_text("def compute(x):\n    return x * 2\n", encoding="utf-8")
    (tmp_path / "jobs.py").write_text(
        "from services import compute\n\n"
        "@shared_task\n"
        "def send_receipt_email(x):\n"
        "    return compute(x)\n",
        encoding="utf-8",
    )
    (tmp_path / "api.py").write_text(
        "from jobs import send_receipt_email\n\n"
        "@app.post('/checkout')\n"
        "def checkout_endpoint(bg, x):\n"
        "    bg.add_task(send_receipt_email, x)\n",
        encoding="utf-8",
    )
    _run_git(tmp_path, ["add", "."])
    _run_git(tmp_path, ["commit", "-m", "v1"])

    (tmp_path / "services.py").write_text("def compute(x):\n    return x * 3\n", encoding="utf-8")
    _run_git(tmp_path, ["add", "."])
    _run_git(tmp_path, ["commit", "-m", "v2"])

    report = analyze_impact(tmp_path, "HEAD~1", "HEAD")

    assert len(report["affected_background_jobs"]) == 1
    job = report["affected_background_jobs"][0]
    assert job["node_id"] == "jobs.py::send_receipt_email"
    assert job["registration_mechanisms"] == ["@shared_task"]
    assert job["execution_contexts"] == [
        {
            "caller": "api.py::checkout_endpoint",
            "mechanism": "add_task()",
            "file_path": "api.py",
            "line": 5,
        }
    ]
    assert report["summary_counts"]["unique_background_jobs"] == 1


def test_deleted_symbols_and_class_nodes_in_graph_and_revision_isolation(tmp_path):
    _run_git(tmp_path, ["init"])
    _run_git(tmp_path, ["config", "user.name", "Test User"])
    _run_git(tmp_path, ["config", "user.email", "test@example.com"])

    (tmp_path / "models.py").write_text(
        "class Order:\n"
        "    rate = 0.1\n\n"
        "class VipOrder(Order):\n"
        "    pass\n",
        encoding="utf-8",
    )
    (tmp_path / "pricing.py").write_text(
        "from models import Order\n\n"
        "def legacy_fee():\n"
        "    return 5\n\n"
        "def calc_order():\n"
        "    return Order().rate\n",
        encoding="utf-8",
    )
    (tmp_path / "caller.py").write_text(
        "from pricing import legacy_fee\n\n"
        "def old_summary():\n"
        "    return legacy_fee()\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_pricing.py").write_text(
        "from pricing import calc_order\n\n"
        "def test_calc_order():\n"
        "    assert calc_order() == 0.1\n",
        encoding="utf-8",
    )
    _run_git(tmp_path, ["add", "."])
    _run_git(tmp_path, ["commit", "-m", "v1"])

    (tmp_path / "models.py").write_text(
        "class Order:\n"
        "    rate = 0.2\n\n"
        "class VipOrder(Order):\n"
        "    pass\n",
        encoding="utf-8",
    )
    (tmp_path / "pricing.py").write_text(
        "from models import Order\n\n"
        "def calc_order():\n"
        "    return Order().rate\n",
        encoding="utf-8",
    )
    (tmp_path / "caller.py").write_text(
        "def old_summary():\n"
        "    return 0\n",
        encoding="utf-8",
    )
    _run_git(tmp_path, ["add", "."])
    _run_git(tmp_path, ["commit", "-m", "v2"])

    # Add uncommitted working-tree changes that must NOT affect HEAD~1 -> HEAD analysis
    (tmp_path / "pricing.py").write_text(
        "def dirty_uncommitted_fn(:\n",
        encoding="utf-8",
    )

    report = analyze_impact(tmp_path, "HEAD~1", "HEAD")

    nodes_by_id = {n["id"]: n for n in report["graph"]["nodes"]}
    assert nodes_by_id["pricing.py::legacy_fee"]["role"] == "deleted"
    assert nodes_by_id["pricing.py::legacy_fee"]["historical"] is True
    assert nodes_by_id["models.py::Order"]["symbol_type"] == "class"
    assert nodes_by_id["models.py::Order"]["role"] == "changed"

    edge_details = report["graph"]["edge_details"]
    assert len(edge_details) == len(report["graph"]["edges"])
    assert all(e["relationship_type"] and e["evidence"] for e in edge_details)

    rel_types = {(e["source"], e["target"]): e["relationship_type"] for e in edge_details}
    assert rel_types[("pricing.py::calc_order", "models.py::Order")] == "class_instantiation"
    assert rel_types[("models.py::VipOrder", "models.py::Order")] == "class_inheritance"
    assert rel_types[("caller.py::old_summary", "pricing.py::legacy_fee")] == "historical_static_call"

    # App vs test functions separated
    assert "tests/test_pricing.py::test_calc_order" not in report["affected_application_functions"]["all"]
    assert "pricing.py::calc_order" in report["affected_application_functions"]["direct"]
    assert "tests/test_pricing.py::test_calc_order" in report["affected_test_functions"]["all"]
    assert len(report["recommended_actions"]) >= 1
