"""Unified multi-language adapter interface for REACH."""

from reach.languages.base import empty_analysis
from reach.languages.python_adapter import analyze_python
from reach.languages.registry import (
    AST_CAPABILITIES,
    detect_file_language,
    detect_repository_languages,
    is_ast_supported_file,
    is_ast_supported_language,
)
from reach.languages.treesitter_java import analyze_java
from reach.languages.treesitter_js_ts import analyze_js_ts


def analyze_source_for_file(file_path, source_code):
    """Parse and analyze source_code using the adapter matching file_path."""
    language = detect_file_language(file_path)
    if language == "Python":
        return analyze_python(source_code, file_path=file_path)
    if language in {"JavaScript", "JSX", "TypeScript", "TSX"}:
        return analyze_js_ts(source_code, language=language, file_path=file_path)
    if language == "Java":
        return analyze_java(source_code, file_path=file_path)

    res = empty_analysis(language=language)
    res["file_path"] = file_path
    return res


def extract_functions_for_file(file_path, source_code):
    """Extract function/method blocks for any AST-supported language."""
    return analyze_source_for_file(file_path, source_code).get("functions", [])


def extract_classes_for_file(file_path, source_code):
    """Extract class/interface/type blocks for any AST-supported language."""
    return analyze_source_for_file(file_path, source_code).get("classes", [])


__all__ = [
    "AST_CAPABILITIES",
    "analyze_source_for_file",
    "detect_file_language",
    "detect_repository_languages",
    "extract_classes_for_file",
    "extract_functions_for_file",
    "is_ast_supported_file",
    "is_ast_supported_language",
]
