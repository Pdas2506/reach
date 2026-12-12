"""Language detection and capability registry for repository files."""

from collections import Counter
from pathlib import PurePosixPath

AST_CAPABILITIES = {
    "Python": [
        "ast_symbols",
        "dependency_graph",
        "cross_file_imports",
        "routes",
        "background_jobs",
        "test_reachability",
    ],
    "JavaScript": [
        "ast_symbols",
        "dependency_graph",
        "cross_file_imports",
        "routes",
        "test_reachability",
    ],
    "JSX": [
        "ast_symbols",
        "dependency_graph",
        "cross_file_imports",
        "jsx_components",
        "test_reachability",
    ],
    "TypeScript": [
        "ast_symbols",
        "types_and_interfaces",
        "dependency_graph",
        "cross_file_imports",
        "routes",
        "test_reachability",
    ],
    "TSX": [
        "ast_symbols",
        "types_and_interfaces",
        "dependency_graph",
        "cross_file_imports",
        "jsx_components",
        "test_reachability",
    ],
    "Java": [
        "ast_symbols",
        "classes_and_methods",
        "dependency_graph",
        "cross_file_imports",
        "spring_routes",
        "junit_tests",
    ],
}

EXTENSION_LANGUAGE_MAP = {
    ".py": "Python",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".jsx": "JSX",
    ".ts": "TypeScript",
    ".mts": "TypeScript",
    ".cts": "TypeScript",
    ".tsx": "TSX",
    ".java": "Java",
    # Other recognized programming / markup / asset formats (file-diff supported)
    ".go": "Go",
    ".rs": "Rust",
    ".c": "C",
    ".h": "C/C++ Header",
    ".cpp": "C++",
    ".cc": "C++",
    ".cxx": "C++",
    ".hpp": "C++",
    ".cs": "C#",
    ".rb": "Ruby",
    ".php": "PHP",
    ".kt": "Kotlin",
    ".kts": "Kotlin",
    ".swift": "Swift",
    ".scala": "Scala",
    ".sh": "Shell",
    ".bash": "Shell",
    ".ps1": "PowerShell",
    ".sql": "SQL",
    ".html": "HTML",
    ".htm": "HTML",
    ".css": "CSS",
    ".scss": "SCSS",
    ".md": "Markdown",
    ".mdx": "Markdown",
    ".yml": "YAML",
    ".yaml": "YAML",
    ".json": "JSON",
    ".toml": "TOML",
    ".xml": "XML",
    ".svg": "SVG",
    ".webp": "WebP",
    ".png": "PNG",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".gif": "GIF",
    ".ico": "ICO",
    ".txt": "Text",
}

SPECIAL_FILENAME_MAP = {
    "dockerfile": "Dockerfile",
    "makefile": "Makefile",
    "license": "Text",
    "readme": "Markdown",
}


def detect_file_language(file_path):
    """Detect the human-readable language or file type for a repository file path."""
    posix = PurePosixPath(file_path)
    name_lower = posix.name.lower()
    if name_lower in SPECIAL_FILENAME_MAP:
        return SPECIAL_FILENAME_MAP[name_lower]

    suffix = posix.suffix.lower()
    if suffix in EXTENSION_LANGUAGE_MAP:
        return EXTENSION_LANGUAGE_MAP[suffix]
    if suffix:
        return suffix.lstrip(".").upper()
    return "Other"


def is_ast_supported_language(language):
    """Return True if language has an active symbol & dependency graph adapter."""
    return language in AST_CAPABILITIES


def is_ast_supported_file(file_path):
    """Return True if file_path uses a language with active AST/graph support."""
    return is_ast_supported_language(detect_file_language(file_path))


def detect_repository_languages(file_paths):
    """Summarize detected languages, file counts, support tiers, and capabilities."""
    counts = Counter(detect_file_language(fp) for fp in file_paths)

    detected_languages = []
    supported_languages = []
    unsupported_languages = []
    language_capabilities = {}

    for language, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
        is_ast = is_ast_supported_language(language)
        caps = (
            list(AST_CAPABILITIES[language])
            if is_ast
            else ["file_diff"]
        )
        mode = "ast_and_graph" if is_ast else "file_diff_only"
        detected_languages.append({
            "language": language,
            "file_count": count,
            "analysis_mode": mode,
            "capabilities": caps,
        })
        language_capabilities[language] = caps
        if is_ast:
            supported_languages.append(language)
        else:
            unsupported_languages.append(language)

    return {
        "total_files": len(file_paths),
        "file_counts_by_language": dict(counts),
        "detected_languages": detected_languages,
        "supported_languages": supported_languages,
        "unsupported_languages": unsupported_languages,
        "language_capabilities": language_capabilities,
    }
