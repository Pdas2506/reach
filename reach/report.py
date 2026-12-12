"""Human-readable Markdown report and PR review comment generator for REACH."""

from pathlib import Path, PurePosixPath
import re

HTML_TAG_PATTERN = re.compile(r"<(/?[A-Za-z][^>]*)>")
CONTROL_CHAR_PATTERN = re.compile(r"[\x00-\x1f\x7f]")


def _sanitize_inline_text(value):
    """Strip control/newline characters and neutralize embedded raw HTML tags."""
    cleaned = CONTROL_CHAR_PATTERN.sub(" ", str(value or ""))
    cleaned = HTML_TAG_PATTERN.sub(r"[\1]", cleaned)
    return " ".join(cleaned.split())


def _sanitize_code_span(value):
    """Sanitize a string embedded inside Markdown backticks."""
    return _sanitize_inline_text(value).replace("`", "'")


def _format_bullet_list(items, empty_message):
    """Format a list of strings as Markdown bullets, or return a fallback line."""
    if not items:
        return [f"- {empty_message}"]
    return [f"- `{_sanitize_code_span(item)}`" for item in items]


def _safe_repo_label(report):
    """Return a repository name without exposing local absolute filesystem paths."""
    if report.get("repo_name"):
        return _sanitize_code_span(report["repo_name"])
    if report.get("repo"):
        return _sanitize_code_span(report["repo"])

    raw_path = report.get("repo_path") or ""
    if raw_path.startswith("github://"):
        return _sanitize_code_span(raw_path[len("github://"):])
    if raw_path.startswith("demo://"):
        return _sanitize_code_span(raw_path[len("demo://"):])
    if not raw_path:
        return "Unknown repository"

    normalized = raw_path.replace("\\", "/").rstrip("/")
    name = PurePosixPath(normalized).name or Path(raw_path).name
    return _sanitize_code_span(name or "repository")


def generate_markdown_report(report):
    """Build a readable Markdown impact report using repository-relative paths only."""
    lines = ["# REACH Code Impact Analysis Report", ""]

    repo_label = _safe_repo_label(report)
    base_ref = _sanitize_code_span(report.get("base_ref", ""))
    target_ref = _sanitize_code_span(report.get("target_ref") or "working tree")

    lines.append(f"- **Repository:** `{repo_label}`")
    if base_ref:
        lines.append(f"- **Comparison:** `{base_ref}` -> `{target_ref}`")

    pull_request = report.get("pull_request")
    if pull_request:
        pr_title = _sanitize_inline_text(pull_request.get("title", ""))
        pr_author = _sanitize_code_span(pull_request.get("author", "unknown"))
        lines.append(
            f"- **Pull Request:** #{pull_request['number']} — "
            f"{pr_title} (by `{pr_author}`)"
        )
    lines.append("")

    changed_fns = report.get("changed_functions", {})
    added = changed_fns.get("added", [])
    modified = changed_fns.get("modified", [])
    deleted = changed_fns.get("deleted", [])
    changed_cls = report.get("changed_classes", {})
    cls_added = changed_cls.get("added", [])
    cls_modified = changed_cls.get("modified", [])
    cls_deleted = changed_cls.get("deleted", [])

    affected_fns = report.get("affected_functions", {})
    affected_app = report.get("affected_application_functions") or affected_fns
    affected_routes = report.get("affected_routes", [])
    affected_jobs = report.get("affected_background_jobs", [])
    related_tests = report.get("related_tests", [])
    unconnected = (
        report.get("functions_without_static_test_connection")
        if "functions_without_static_test_connection" in report
        else report.get("untested_changed_functions", [])
    )

    lines.extend([
        "## Summary",
        f"- **Changed files:** {len(report.get('changed_files', []))}",
        (
            f"- **Changed functions:** {len(added) + len(modified) + len(deleted)} "
            f"({len(added)} added, {len(modified)} modified, {len(deleted)} deleted)"
        ),
        (
            f"- **Changed classes:** {len(cls_added) + len(cls_modified) + len(cls_deleted)} "
            f"({len(cls_added)} added, {len(cls_modified)} modified, {len(cls_deleted)} deleted)"
        ),
        f"- **Affected application functions:** {len(affected_app.get('all', []))}",
        f"- **Affected web routes:** {len(affected_routes)}",
        f"- **Unique affected background jobs:** {len(affected_jobs)}",
        f"- **Static test reachability (connected tests):** {len(related_tests)}",
        f"- **Changed functions with no detected static test connection:** {len(unconnected)}",
        "",
    ])

    language_summary = report.get("language_summary") or {}
    detected_languages = language_summary.get("detected_languages") or []
    if detected_languages:
        lines.append("## Detected Languages & Capabilities")
        for entry in detected_languages:
            lang_name = _sanitize_code_span(entry.get("language", "unknown"))
            file_count = entry.get("file_count", 0)
            mode = entry.get("analysis_mode", "file_diff_only")
            mode_label = (
                "AST + Dependency Graph"
                if mode == "ast_and_graph"
                else "File-Level Diff Only"
            )
            caps = ", ".join(
                _sanitize_inline_text(str(cap).replace("_", " "))
                for cap in entry.get("capabilities", [])
            )
            lines.append(
                f"- **{lang_name}** ({file_count} file(s)) — {mode_label}"
                + (f": {caps}" if caps else "")
            )
        lines.append("")

    changed_file_details = report.get("changed_file_details") or []
    if changed_file_details:
        lines.append("## Changed File Details")
        for detail in changed_file_details:
            path = _sanitize_code_span(detail.get("file_path", ""))
            lang = _sanitize_code_span(detail.get("language", "unknown"))
            status = _sanitize_code_span(detail.get("status", "modified"))
            mode = (
                "AST + Graph"
                if detail.get("analysis_mode") == "ast_and_graph"
                else "File Diff Only"
            )
            added_lines = detail.get("lines_added", 0)
            deleted_lines = detail.get("lines_deleted", 0)
            lines.append(
                f"- `{path}` ({lang}, {status}, {mode}, +{added_lines}/-{deleted_lines})"
            )
        lines.append("")

    lines.append("## Changed Functions")
    lines.append("### Added")
    lines.extend(_format_bullet_list(added, "None"))
    lines.append("### Modified")
    lines.extend(_format_bullet_list(modified, "None"))
    lines.append("### Deleted")
    lines.extend(_format_bullet_list(deleted, "None"))
    lines.append("")

    if cls_added or cls_modified or cls_deleted:
        lines.append("## Changed Classes")
        lines.append("### Added")
        lines.extend(_format_bullet_list(cls_added, "None"))
        lines.append("### Modified")
        lines.extend(_format_bullet_list(cls_modified, "None"))
        lines.append("### Deleted")
        lines.extend(_format_bullet_list(cls_deleted, "None"))
        lines.append("")

    lines.append("## Affected Application Functions")
    lines.append("### Direct Callers")
    lines.extend(_format_bullet_list(affected_app.get("direct", []), "None"))
    lines.append("### Indirect Callers")
    lines.extend(_format_bullet_list(affected_app.get("indirect", []), "None"))
    lines.append("")

    lines.append("## Affected Files")
    lines.extend(
        _format_bullet_list(
            report.get("affected_files", []),
            "No affected or importing files detected.",
        )
    )
    lines.append("")

    lines.append("## Affected Web Routes")
    if not affected_routes:
        lines.append("- No affected FastAPI/Flask routes detected.")
    else:
        for route in affected_routes:
            lines.append(
                f"- **{_sanitize_code_span(route['method'])} `{_sanitize_code_span(route['path'])}`** — "
                f"`{_sanitize_code_span(route['node_id'])}` (line {route['line']})"
            )
    lines.append("")

    lines.append("## Affected Background Jobs")
    if not affected_jobs:
        lines.append("- No affected background jobs or scheduled tasks detected.")
    else:
        for job in affected_jobs:
            regs = ", ".join(
                _sanitize_code_span(r) for r in job.get("registration_mechanisms", [])
            ) or _sanitize_code_span(job["kind"])
            contexts = job.get("execution_contexts", [])
            context_text = (
                "; dispatched from "
                + ", ".join(
                    f"`{_sanitize_code_span(c['caller'])}` via `{_sanitize_code_span(c['mechanism'])}`"
                    for c in contexts
                )
                if contexts
                else ""
            )
            lines.append(
                f"- **`{_sanitize_code_span(job['node_id'])}`** "
                f"(registered via `{regs}`, line {job['line']}{context_text})"
            )
    lines.append("")

    lines.append("## Static Test Reachability & Gaps")
    lines.append("### Statically Connected Tests")
    lines.extend(
        _format_bullet_list(
            related_tests,
            "No statically connected test_* functions detected.",
        )
    )
    lines.append("### Changed Functions With No Detected Static Test Connection")
    lines.extend(
        _format_bullet_list(
            unconnected,
            "All added/modified functions have a static test connection.",
        )
    )
    lines.append("")

    lines.append("## Why Each Element Was Included")
    dependency_paths = report.get("dependency_paths", [])
    if not dependency_paths:
        lines.append("- No downstream dependency paths were triggered.")
    else:
        for entry in dependency_paths:
            lines.append(
                f"- **`{_sanitize_code_span(entry['target'])}`** "
                f"(`{_sanitize_code_span(entry['relationship_kind'])}`): "
                f"{_sanitize_inline_text(entry['reason'])}"
            )
    lines.append("")

    recommended_actions = report.get("recommended_actions", [])
    if recommended_actions:
        lines.append("## Recommended Review Actions")
        for action in recommended_actions:
            lines.append(f"- {_sanitize_inline_text(action)}")
        lines.append("")

    warnings = report.get("warnings", [])
    if warnings:
        lines.append("## Warnings")
        for warning in warnings:
            lines.append(f"- {_sanitize_inline_text(warning)}")
        lines.append("")

    limitations = report.get("limitations", [])
    if limitations:
        lines.append("## Analysis Scope & Limitations")
        for limitation in limitations:
            lines.append(f"- {_sanitize_inline_text(limitation)}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def generate_review_comment(report):
    """Generate a concise Pull Request review comment summarizing static code impact."""
    changed_fns = report.get("changed_functions", {})
    added = changed_fns.get("added", [])
    modified = changed_fns.get("modified", [])
    deleted = changed_fns.get("deleted", [])
    affected_app = (
        report.get("affected_application_functions")
        or report.get("affected_functions", {})
    ).get("all", [])
    affected_routes = report.get("affected_routes", [])
    affected_jobs = report.get("affected_background_jobs", [])
    related_tests = report.get("related_tests", [])
    unconnected = (
        report.get("functions_without_static_test_connection")
        if "functions_without_static_test_connection" in report
        else report.get("untested_changed_functions", [])
    )

    lines = ["### REACH Static Impact Review", ""]
    lines.append(
        f"**Changes:** {len(added)} added, {len(modified)} modified, {len(deleted)} deleted function(s) "
        f"across {len(report.get('changed_files', []))} file(s)."
    )
    detected_langs = (report.get("language_summary") or {}).get("detected_languages") or []
    if detected_langs:
        lang_summary_text = ", ".join(
            f"{_sanitize_inline_text(entry['language'])} ({entry['file_count']}, "
            f"{'AST+Graph' if entry.get('analysis_mode') == 'ast_and_graph' else 'File Diff Only'})"
            for entry in detected_langs[:6]
        )
        lines.append(f"**Languages:** {lang_summary_text}")
    lines.append(
        f"**Downstream Impact:** {len(affected_app)} application function(s), "
        f"{len(affected_routes)} route(s), {len(affected_jobs)} unique background job(s)."
    )
    lines.append("")

    if affected_routes:
        route_text = ", ".join(
            f"`{_sanitize_code_span(r['method'])} {_sanitize_code_span(r['path'])}`"
            for r in affected_routes
        )
        lines.append(f"- **Affected Routes:** {route_text}")
    if affected_jobs:
        job_text = ", ".join(
            f"`{_sanitize_code_span(j['node_id'])} ({_sanitize_code_span(j['kind'])})`"
            for j in affected_jobs
        )
        lines.append(f"- **Affected Background Jobs:** {job_text}")
    if related_tests:
        test_text = ", ".join(f"`{_sanitize_code_span(t)}`" for t in related_tests)
        lines.append(f"- **Static Test Reachability:** {test_text}")
    if unconnected:
        gap_text = ", ".join(f"`{_sanitize_code_span(fn)}`" for fn in unconnected)
        lines.append(f"- **No Detected Static Test Connection:** {gap_text}")

    dependency_paths = report.get("dependency_paths", [])
    if dependency_paths:
        lines.append("")
        lines.append("**Key Dependency Paths:**")
        for entry in dependency_paths[:5]:
            lines.append(
                f"- `{_sanitize_code_span(entry['target'])}` "
                f"(`{_sanitize_code_span(entry['relationship_kind'])}`): "
                f"{_sanitize_inline_text(entry['reason'])}"
            )

    lines.append("")
    lines.append(
        "_Note: Results reflect static AST call/import reachability only, not runtime execution or coverage._"
    )
    return "\n".join(lines).rstrip() + "\n"
