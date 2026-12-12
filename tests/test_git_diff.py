"""Tests for the REACH Git diff runner and parser."""

import subprocess
import pytest
from reach.analyzer import analyze_repository
from reach.git_diff import (
    classify_file_classes,
    classify_file_functions,
    detect_changed_functions,
    get_git_diff,
    map_changes_to_graph,
    parse_diff,
)
from reach.graph import build_project_graph


def _run_git(repo_dir, args):
    subprocess.run(
        ["git", "-C", str(repo_dir)] + args,
        check=True,
        capture_output=True,
        text=True,
    )


def test_parse_diff_extracts_modified_added_and_deleted_lines():
    sample_diff = (
        "diff --git a/billing.py b/billing.py\n"
        "index 1111111..2222222 100644\n"
        "--- a/billing.py\n"
        "+++ b/billing.py\n"
        "@@ -2 +2,2 @@ def calculate_tax(price):\n"
        "-    return price * 0.1\n"
        "+    rate = 0.2\n"
        "+    return price * rate\n"
        "diff --git a/README.md b/README.md\n"
        "--- a/README.md\n"
        "+++ b/README.md\n"
        "@@ -1 +1 @@\n"
        "-Old\n"
        "+New\n"
    )

    result = parse_diff(sample_diff)

    assert result == [
        {
            "file_path": "billing.py",
            "status": "modified",
            "old_lines": [2],
            "new_lines": [2, 3],
        }
    ]


def test_parse_diff_handles_added_and_deleted_files():
    sample_diff = (
        "diff --git a/new_mod.py b/new_mod.py\n"
        "--- /dev/null\n"
        "+++ b/new_mod.py\n"
        "@@ -0,0 +1,2 @@\n"
        "+def hi():\n"
        "+    return 'hi'\n"
        "diff --git a/old_mod.py b/old_mod.py\n"
        "--- a/old_mod.py\n"
        "+++ /dev/null\n"
        "@@ -1,2 +0,0 @@\n"
        "-def bye():\n"
        "-    return 'bye'\n"
    )

    result = parse_diff(sample_diff)

    assert result == [
        {
            "file_path": "new_mod.py",
            "status": "added",
            "old_lines": [],
            "new_lines": [1, 2],
        },
        {
            "file_path": "old_mod.py",
            "status": "deleted",
            "old_lines": [1, 2],
            "new_lines": [],
        },
    ]


def test_get_git_diff_reads_real_git_commits(tmp_path):
    _run_git(tmp_path, ["init"])
    _run_git(tmp_path, ["config", "user.name", "Test User"])
    _run_git(tmp_path, ["config", "user.email", "test@example.com"])

    py_file = tmp_path / "calc.py"
    py_file.write_text("def tax(p):\n    return p * 0.1\n", encoding="utf-8")
    _run_git(tmp_path, ["add", "calc.py"])
    _run_git(tmp_path, ["commit", "-m", "Initial commit"])

    py_file.write_text("def tax(p):\n    return p * 0.2\n", encoding="utf-8")
    _run_git(tmp_path, ["add", "calc.py"])
    _run_git(tmp_path, ["commit", "-m", "Update tax rate"])

    diff_text = get_git_diff(tmp_path, "HEAD~1", "HEAD")
    parsed = parse_diff(diff_text)

    assert parsed == [
        {
            "file_path": "calc.py",
            "status": "modified",
            "old_lines": [2],
            "new_lines": [2],
        }
    ]


def test_get_git_diff_raises_error_for_missing_folder():
    with pytest.raises(FileNotFoundError):
        get_git_diff("folder_that_does_not_exist", "HEAD~1", "HEAD")


def test_classify_file_functions_detects_added_modified_and_deleted():
    old_code = (
        "def keep_same():\n"
        "    return 1\n"
        "\n"
        "def calc(x):\n"
        "    return x * 2\n"
        "\n"
        "def old_fn():\n"
        "    return 0\n"
    )
    new_code = (
        "def keep_same():\n"
        "    return 1\n"
        "\n"
        "def calc(x):\n"
        "    return x * 3\n"
        "\n"
        "def new_fn():\n"
        "    return 9\n"
    )

    result = classify_file_functions(
        old_code,
        new_code,
        old_lines=[5, 7, 8],
        new_lines=[5, 7, 8],
    )

    assert result == {
        "added": ["new_fn"],
        "modified": ["calc"],
        "deleted": ["old_fn"],
    }


def test_detect_changed_functions_and_map_to_graph(tmp_path):
    _run_git(tmp_path, ["init"])
    _run_git(tmp_path, ["config", "user.name", "Test User"])
    _run_git(tmp_path, ["config", "user.email", "test@example.com"])

    billing = tmp_path / "billing.py"
    app = tmp_path / "app.py"

    billing.write_text(
        "def calculate_tax(price):\n"
        "    return price * 0.1\n"
        "\n"
        "def deprecated_fn():\n"
        "    return 0\n",
        encoding="utf-8",
    )
    app.write_text(
        "from billing import calculate_tax\n"
        "\n"
        "def checkout(price):\n"
        "    return price + calculate_tax(price)\n",
        encoding="utf-8",
    )
    _run_git(tmp_path, ["add", "."])
    _run_git(tmp_path, ["commit", "-m", "Initial version"])

    billing.write_text(
        "def calculate_tax(price):\n"
        "    return price * 0.2\n"
        "\n"
        "def apply_discount(price):\n"
        "    return price * 0.9\n",
        encoding="utf-8",
    )
    _run_git(tmp_path, ["add", "."])
    _run_git(tmp_path, ["commit", "-m", "Update tax, replace deprecated_fn"])

    changes = detect_changed_functions(tmp_path, "HEAD~1", "HEAD")
    assert changes["added"] == ["billing.py::apply_discount"]
    assert changes["modified"] == ["billing.py::calculate_tax"]
    assert changes["deleted"] == ["billing.py::deprecated_fn"]

    repo_analyses = analyze_repository(tmp_path)
    graph = build_project_graph(repo_analyses)
    matched_nodes = map_changes_to_graph(changes, graph)

    assert matched_nodes == [
        "billing.py::apply_discount",
        "billing.py::calculate_tax",
    ]


def test_classify_file_classes_detects_added_modified_and_deleted():
    old_code = (
        "class Keep:\n"
        "    pass\n\n"
        "class Invoice:\n"
        "    rate = 0.1\n\n"
        "class OldClass:\n"
        "    pass\n"
    )
    new_code = (
        "class Keep:\n"
        "    pass\n\n"
        "class Invoice:\n"
        "    rate = 0.2\n\n"
        "class NewClass:\n"
        "    pass\n"
    )

    result = classify_file_classes(old_code, new_code, old_lines=[5, 7], new_lines=[5, 7])

    assert result == {
        "added": ["NewClass"],
        "modified": ["Invoice"],
        "deleted": ["OldClass"],
    }
