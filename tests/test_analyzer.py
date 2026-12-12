"""Tests for the REACH source code analyzer."""

import pytest
from reach.analyzer import (
    analyze_file,
    analyze_repository,
    extract_background_jobs,
    extract_calls,
    extract_classes,
    extract_functions,
    extract_imports,
    extract_routes,
    find_python_files,
    read_python_file,
)


def test_extract_functions_finds_defined_functions():
    sample_code = (
        "def greet():\n"
        "    return 'hello'\n"
        "\n"
        "def add(a, b):\n"
        "    return a + b\n"
    )

    result = extract_functions(sample_code)

    assert len(result) == 2
    assert result[0] == {"name": "greet", "start_line": 1, "end_line": 2}
    assert result[1] == {"name": "add", "start_line": 4, "end_line": 5}


def test_extract_functions_ignores_fake_functions_in_comments():
    sample_code = (
        "# def not_a_real_function():\n"
        "message = 'def also_not_real():'\n"
    )

    result = extract_functions(sample_code)

    assert result == []


def test_extract_functions_raises_error_on_bad_syntax():
    bad_code = "def broken(:"

    with pytest.raises(ValueError):
        extract_functions(bad_code)


def test_read_python_file_raises_error_when_missing():
    with pytest.raises(FileNotFoundError):
        read_python_file("does_not_exist.py")


def test_extract_classes_finds_classes_and_methods():
    sample_code = (
        "class Calculator:\n"
        "    def add(self, a, b):\n"
        "        return a + b\n"
        "\n"
        "    def subtract(self, a, b):\n"
        "        return a - b\n"
    )

    result = extract_classes(sample_code)

    assert len(result) == 1
    assert result[0] == {
        "name": "Calculator",
        "start_line": 1,
        "end_line": 6,
        "methods": ["add", "subtract"],
    }


def test_extract_imports_finds_both_import_styles():
    sample_code = (
        "import math\n"
        "from billing import calculate_tax, apply_discount\n"
        "from . import helper\n"
    )

    result = extract_imports(sample_code)

    assert result == [
        {"module": "math", "names": [], "line": 1},
        {"module": "billing", "names": ["calculate_tax", "apply_discount"], "line": 2},
        {"module": "", "names": ["helper"], "line": 3},
    ]


def test_extract_calls_links_caller_and_callee():
    sample_code = (
        "def calculate_tax(price):\n"
        "    return price * 0.1\n"
        "\n"
        "def checkout(price):\n"
        "    tax = calculate_tax(price)\n"
        "    print(round(tax))\n"
        "    return price + tax\n"
    )

    result = extract_calls(sample_code)

    assert result == [
        {"caller": "checkout", "callee": "calculate_tax", "line": 5},
        {"caller": "checkout", "callee": "print", "line": 6},
        {"caller": "checkout", "callee": "round", "line": 6},
    ]


def test_extract_calls_detects_method_and_top_level_calls():
    sample_code = (
        "import math\n"
        "\n"
        "def get_root(number):\n"
        "    return math.sqrt(number)\n"
        "\n"
        "get_root(16)\n"
    )

    result = extract_calls(sample_code)

    assert result == [
        {"caller": "get_root", "callee": "sqrt", "line": 4},
        {"caller": "<module>", "callee": "get_root", "line": 6},
    ]


def test_analyze_file_returns_complete_summary(tmp_path):
    sample_file = tmp_path / "sample.py"
    sample_file.write_text(
        "import math\n"
        "\n"
        "class Helper:\n"
        "    def run(self):\n"
        "        return math.sqrt(9)\n",
        encoding="utf-8",
    )

    result = analyze_file(sample_file)

    assert result["file_path"] == str(sample_file)
    assert len(result["imports"]) == 1
    assert len(result["classes"]) == 1
    assert len(result["functions"]) == 1
    assert result["calls"] == [
        {"caller": "run", "callee": "sqrt", "line": 5},
    ]


def test_find_python_files_skips_ignored_folders(tmp_path):
    (tmp_path / "app.py").write_text("def main():\n    pass\n", encoding="utf-8")
    venv_dir = tmp_path / ".venv"
    venv_dir.mkdir()
    (venv_dir / "ignored.py").write_text("def skip():\n    pass\n", encoding="utf-8")

    files = find_python_files(tmp_path)

    assert files == ["app.py"]


def test_analyze_repository_analyzes_all_python_files(tmp_path):
    (tmp_path / "billing.py").write_text(
        "def calculate_tax(price):\n    return price * 0.1\n",
        encoding="utf-8",
    )
    (tmp_path / "app.py").write_text(
        "from billing import calculate_tax\n\ndef checkout(p):\n    return calculate_tax(p)\n",
        encoding="utf-8",
    )

    repo_analyses = analyze_repository(tmp_path)

    assert sorted(repo_analyses.keys()) == ["app.py", "billing.py"]
    assert repo_analyses["billing.py"]["functions"][0]["name"] == "calculate_tax"


def test_extract_routes_detects_fastapi_and_flask_decorators():
    sample_code = (
        "@app.get('/items')\n"
        "async def list_items():\n"
        "    return []\n"
        "\n"
        "@router.post(path='/checkout')\n"
        "def run_checkout():\n"
        "    return {}\n"
        "\n"
        "@staticmethod\n"
        "def helper():\n"
        "    pass\n"
    )

    routes = extract_routes(sample_code)

    assert routes == [
        {"function": "list_items", "method": "GET", "path": "/items", "line": 2},
        {"function": "run_checkout", "method": "POST", "path": "/checkout", "line": 6},
    ]


def test_extract_background_jobs_and_task_dispatch_calls():
    sample_code = (
        "@shared_task\n"
        "def send_invoice(order_id):\n"
        "    return order_id\n"
        "\n"
        "def place_order(background_tasks, order_id):\n"
        "    background_tasks.add_task(send_invoice, order_id)\n"
    )

    jobs = extract_background_jobs(sample_code)
    calls = extract_calls(sample_code)

    assert jobs == [
        {"function": "send_invoice", "kind": "@shared_task", "line": 2},
        {"function": "send_invoice", "kind": "add_task()", "line": 6},
    ]
    assert {"caller": "place_order", "callee": "send_invoice", "line": 6} in calls
