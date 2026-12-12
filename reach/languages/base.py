"""Base utilities shared across REACH language adapters."""

from reach.config import get_max_file_bytes


def validate_source_bytes(source_code):
    """Ensure source text is a string within the configured per-file size limit."""
    if not isinstance(source_code, str):
        raise ValueError("Source code must be a string.")
    if "\x00" in source_code:
        raise ValueError("Source file contains null bytes.")
    max_bytes = get_max_file_bytes()
    encoded = source_code.encode("utf-8", errors="replace")
    if len(encoded) > max_bytes:
        raise ValueError(f"Source file exceeds maximum allowed size ({max_bytes} bytes).")
    return encoded


def empty_analysis(language="Unknown"):
    """Return a normalized empty analysis result dictionary."""
    return {
        "language": language,
        "functions": [],
        "classes": [],
        "class_inheritance": [],
        "imports": [],
        "import_details": [],
        "calls": [],
        "routes": [],
        "background_jobs": [],
        "test_functions": [],
    }
