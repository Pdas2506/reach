"""Python AST adapter delegating to REACH's existing Python analyzer."""

from reach.analyzer import analyze_code as analyze_python_source


def analyze_python(source_code, file_path=None):
    """Analyze Python source code using built-in ast without modifying legacy semantics."""
    result = analyze_python_source(source_code)
    result["language"] = "Python"
    result["test_functions"] = [
        fn["name"] for fn in result.get("functions", [])
        if fn["name"].startswith("test_")
    ]
    if file_path:
        result["file_path"] = file_path
    return result
