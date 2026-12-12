"""Tests for the REACH dependency graph module."""

from reach.analyzer import analyze_code, analyze_repository
from reach.graph import build_dependency_graph, build_project_graph, get_dependents


def test_build_dependency_graph_creates_nodes_and_edges():
    sample_code = (
        "def get_tax_rate():\n"
        "    return 0.1\n"
        "\n"
        "def calculate_tax(price):\n"
        "    return price * get_tax_rate()\n"
    )
    analysis = analyze_code(sample_code)

    graph = build_dependency_graph(analysis)

    assert "get_tax_rate" in graph.nodes
    assert "calculate_tax" in graph.nodes
    assert graph.has_edge("calculate_tax", "get_tax_rate")
    assert not graph.has_edge("get_tax_rate", "calculate_tax")


def test_get_dependents_finds_direct_and_indirect_dependents():
    sample_code = (
        "def get_tax_rate():\n"
        "    return 0.1\n"
        "\n"
        "def calculate_tax(price):\n"
        "    return price * get_tax_rate()\n"
        "\n"
        "def checkout(price):\n"
        "    return price + calculate_tax(price)\n"
    )
    analysis = analyze_code(sample_code)
    graph = build_dependency_graph(analysis)

    result = get_dependents(graph, "get_tax_rate")

    assert result == {
        "direct": ["calculate_tax"],
        "indirect": ["checkout"],
    }


def test_get_dependents_handles_unknown_function_safely():
    analysis = analyze_code("def hello():\n    return 'hi'\n")
    graph = build_dependency_graph(analysis)

    result = get_dependents(graph, "does_not_exist")

    assert result == {"direct": [], "indirect": []}


def test_build_project_graph_links_calls_across_files(tmp_path):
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

    repo_analyses = analyze_repository(tmp_path)
    graph = build_project_graph(repo_analyses)
    dependents = get_dependents(graph, "billing.py::calculate_tax")

    assert dependents == {
        "direct": ["app.py::checkout"],
        "indirect": ["main.py::run_order"],
    }


def test_build_project_graph_resolves_relative_imports_and_respects_imported_names(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "billing.py").write_text(
        "def calculate_tax(price):\n"
        "    return price * 0.1\n\n"
        "def unrelated_helper():\n"
        "    return 1\n",
        encoding="utf-8",
    )
    (pkg / "api.py").write_text(
        "from .billing import calculate_tax\n\n"
        "def checkout(price):\n"
        "    unrelated_helper()\n"
        "    return calculate_tax(price)\n",
        encoding="utf-8",
    )

    repo_analyses = analyze_repository(tmp_path)
    graph = build_project_graph(repo_analyses)

    assert graph.has_edge("pkg/api.py::checkout", "pkg/billing.py::calculate_tax")
    assert not graph.has_edge("pkg/api.py::checkout", "pkg/billing.py::unrelated_helper")


def test_build_project_graph_resolves_src_layout_and_init_reexports(tmp_path):
    pkg = tmp_path / "src" / "mylib"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text(
        "from .core import create_ctx as create_ctx\n",
        encoding="utf-8",
    )
    (pkg / "core.py").write_text(
        "def create_ctx():\n"
        "    return {}\n",
        encoding="utf-8",
    )
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_core.py").write_text(
        "import mylib\n\n"
        "def test_create_ctx():\n"
        "    assert mylib.create_ctx() == {}\n",
        encoding="utf-8",
    )

    repo_analyses = analyze_repository(tmp_path)
    graph = build_project_graph(repo_analyses)

    assert graph.has_edge("tests/test_core.py::test_create_ctx", "src/mylib/core.py::create_ctx")
