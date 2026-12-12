"""Impact analysis engine combining AST, dependency graph, and Git diff."""

from pathlib import Path, PurePosixPath

from reach.analyzer import analyze_repository, find_repo_files, read_python_file
from reach.config import get_max_repo_python_files
from reach.git_diff import (
    analyze_multilang_repository_at_ref,
    check_deadline,
    detect_changed_symbols,
    list_repo_files_at_ref,
    map_changes_to_graph,
)
from reach.graph import (
    build_project_graph,
    find_shortest_call_path,
    get_dependents,
    imported_module_candidates,
    module_names_for_path,
)
from reach.languages import (
    analyze_source_for_file,
    detect_file_language,
    detect_repository_languages,
    is_ast_supported_file,
)


def find_affected_functions(graph, changed_function_ids):
    """Find direct and indirect functions affected by changed_function_ids."""
    changed_set = set(changed_function_ids)
    direct_set = set()
    indirect_set = set()

    for func_id in changed_function_ids:
        dependents = get_dependents(graph, func_id)
        direct_set.update(dependents["direct"])
        indirect_set.update(dependents["indirect"])

    direct_set -= changed_set
    indirect_set -= changed_set | direct_set

    return {
        "direct": sorted(direct_set),
        "indirect": sorted(indirect_set),
        "all": sorted(direct_set | indirect_set),
    }


def split_application_and_test_functions(affected_functions, graph=None):
    """Separate application functions from test functions and test-suite helpers."""
    app_direct = [
        n for n in affected_functions["direct"]
        if not is_test_node(n, graph=graph) and not is_test_suite_node(n, graph=graph)
    ]
    app_indirect = [
        n for n in affected_functions["indirect"]
        if not is_test_node(n, graph=graph) and not is_test_suite_node(n, graph=graph)
    ]
    test_direct = [n for n in affected_functions["direct"] if is_test_node(n, graph=graph)]
    test_indirect = [n for n in affected_functions["indirect"] if is_test_node(n, graph=graph)]

    return (
        {
            "direct": app_direct,
            "indirect": app_indirect,
            "all": sorted(set(app_direct) | set(app_indirect)),
        },
        {
            "direct": test_direct,
            "indirect": test_indirect,
            "all": sorted(set(test_direct) | set(test_indirect)),
        },
    )


def find_importing_files(changed_file_paths, repo_analyses):
    """Find repository files that import any of the changed files."""
    changed_set = set(changed_file_paths)
    changed_modules = set()

    for file_path in changed_file_paths:
        if not is_ast_supported_file(file_path):
            continue
        changed_modules.update(
            module_names_for_path(file_path, analysis=repo_analyses.get(file_path))
        )

    importing_files = []
    for file_path, analysis in repo_analyses.items():
        if file_path in changed_set:
            continue

        imported = set(imported_module_candidates(analysis, current_file=file_path))
        if imported & changed_modules:
            importing_files.append(file_path)

    return sorted(importing_files)


def _file_from_node_id(node_id):
    """Extract the file path portion from a 'file_path::func_name' node ID."""
    return node_id.split("::", 1)[0]


def is_test_suite_node(node_id, graph=None):
    """Return True if node_id lives inside a test directory or multi-language test file."""
    if graph is not None and node_id in graph and graph.nodes[node_id].get("is_test"):
        return True
    file_path = _file_from_node_id(node_id)
    path = PurePosixPath(file_path)
    parts_lower = {p.lower() for p in path.parts}
    in_test_dir = bool(parts_lower & {"tests", "test", "__tests__"})
    name_lower = path.name.lower()
    is_test_file = (
        name_lower.startswith("test_")
        or name_lower.endswith(("_test.py", "test.java", "tests.java"))
        or ".test." in name_lower
        or ".spec." in name_lower
    )
    return in_test_dir or is_test_file


def is_test_node(node_id, graph=None):
    """Return True if a 'file_path::func_name' node represents a runnable test symbol."""
    if graph is not None and node_id in graph and graph.nodes[node_id].get("is_test"):
        return True
    _, func_name = node_id.split("::", 1)
    return func_name.startswith("test_") and is_test_suite_node(node_id, graph=graph)


def find_affected_routes(impacted_node_ids, repo_analyses):
    """Find web routes defined on changed or affected functions."""
    impacted_set = set(impacted_node_ids)
    affected_routes = []

    for file_path, analysis in sorted(repo_analyses.items()):
        for route in analysis.get("routes", []):
            node_id = f"{file_path}::{route['function']}"
            if node_id in impacted_set:
                affected_routes.append({
                    "file_path": file_path,
                    "function": route["function"],
                    "node_id": node_id,
                    "method": route["method"],
                    "path": route["path"],
                    "line": route["line"],
                })

    return affected_routes


def _enclosing_function_name(analysis, line_num):
    """Find the function name enclosing line_num inside one file analysis."""
    best = None
    for func in analysis.get("functions", []):
        if func["start_line"] <= line_num <= func["end_line"]:
            if best is None or (func["end_line"] - func["start_line"]) < (
                best["end_line"] - best["start_line"]
            ):
                best = func
    return best["name"] if best else "<module>"


def find_affected_background_jobs(impacted_node_ids, repo_analyses):
    """Find unique background job functions with separate registration and dispatch details."""
    impacted_set = set(impacted_node_ids)
    jobs_by_node = {}

    for file_path, analysis in sorted(repo_analyses.items()):
        for job in analysis.get("background_jobs", []):
            func_name = job["function"]
            direct_node = f"{file_path}::{func_name}"
            matched_node = direct_node if direct_node in impacted_set else None
            if matched_node is None:
                for node_id in sorted(impacted_set):
                    if node_id.endswith(f"::{func_name}"):
                        matched_node = node_id
                        break

            if not matched_node:
                continue

            entry = jobs_by_node.get(matched_node)
            if entry is None:
                def_file = _file_from_node_id(matched_node)
                def_line = job["line"]
                for fn in repo_analyses.get(def_file, {}).get("functions", []):
                    if fn["name"] == func_name:
                        def_line = fn["start_line"]
                        break

                entry = {
                    "file_path": def_file,
                    "function": func_name,
                    "node_id": matched_node,
                    "kind": job["kind"],
                    "line": def_line,
                    "registration_mechanisms": [],
                    "execution_contexts": [],
                }
                jobs_by_node[matched_node] = entry

            if job["kind"].startswith("@"):
                if job["kind"] not in entry["registration_mechanisms"]:
                    entry["registration_mechanisms"].append(job["kind"])
                entry["kind"] = job["kind"]
                entry["line"] = job["line"]
            else:
                caller_fn = _enclosing_function_name(analysis, job["line"])
                caller_id = f"{file_path}::{caller_fn}"
                context = {
                    "caller": caller_id,
                    "mechanism": job["kind"],
                    "file_path": file_path,
                    "line": job["line"],
                }
                if context not in entry["execution_contexts"]:
                    entry["execution_contexts"].append(context)

    return [jobs_by_node[node_id] for node_id in sorted(jobs_by_node)]


def find_related_tests_and_gaps(graph, changed_function_ids, affected_node_ids):
    """Find tests statically connected to changed code and functions without connections."""
    related_tests = sorted(
        node_id for node_id in affected_node_ids if is_test_node(node_id, graph=graph)
    )

    unconnected = []
    for func_id in changed_function_ids:
        if is_test_node(func_id, graph=graph):
            continue

        dependents = get_dependents(graph, func_id)
        all_callers = dependents["direct"] + dependents["indirect"]
        has_test = any(is_test_node(caller_id, graph=graph) for caller_id in all_callers)
        if not has_test:
            unconnected.append(func_id)

    return related_tests, sorted(unconnected)


STATIC_ANALYSIS_LIMITATIONS = [
    (
        "Static AST analysis detects explicit function calls, class instantiations, "
        "inheritance, and standard route/task decorators only; dynamic calls, callbacks, "
        "getattr, and runtime reflection are not traced."
    ),
    (
        "Related tests reflect static call reachability from test_* functions, "
        "not proven runtime test execution or code coverage."
    ),
    (
        "Import-only file matches are heuristic indicators and do not confirm that "
        "changed symbols are invoked at runtime."
    ),
]


def _matching_changed_imports(file_path, changed_file_paths, repo_analyses):
    """Return sorted changed file paths whose module is imported by file_path."""
    analysis = repo_analyses.get(file_path)
    if not analysis:
        return []

    imported = set(imported_module_candidates(analysis, current_file=file_path))
    matched = []
    for changed_file in changed_file_paths:
        if not is_ast_supported_file(changed_file):
            continue
        if set(module_names_for_path(changed_file, analysis=repo_analyses.get(changed_file))) & imported:
            matched.append(changed_file)
    return sorted(matched)


def build_dependency_paths(
    graph,
    matched_nodes,
    affected_functions,
    affected_routes,
    affected_background_jobs,
    importing_files,
    changed_file_paths,
    repo_analyses,
    historical_edges=None,
):
    """Build explanations showing why each element was included in the impact report."""
    explanations = []
    files_with_static_calls = set()

    for func_id in affected_functions["all"]:
        path = find_shortest_call_path(graph, func_id, matched_nodes)
        if not path:
            continue
        files_with_static_calls.add(_file_from_node_id(func_id))
        category = "related_test" if is_test_node(func_id) else "affected_function"
        explanations.append({
            "target": func_id,
            "category": category,
            "relationship_kind": "static_call",
            "path": path,
            "reason": f"Static call path: {' -> '.join(path)}",
        })

    for route in affected_routes:
        route_node_id = route["node_id"]
        path = find_shortest_call_path(graph, route_node_id, matched_nodes) or [route_node_id]
        if len(path) == 1:
            kind = "direct_change"
            reason = f"Route handler '{route_node_id}' was directly changed."
        else:
            kind = "static_call"
            reason = f"Static call path from route handler: {' -> '.join(path)}"

        explanations.append({
            "target": f"{route['method']} {route['path']} ({route_node_id})",
            "category": "affected_route",
            "relationship_kind": kind,
            "path": path,
            "reason": reason,
        })

    for job in affected_background_jobs:
        job_node_id = job["node_id"]
        path = find_shortest_call_path(graph, job_node_id, matched_nodes) or [job_node_id]
        mechanisms = ", ".join(job["registration_mechanisms"]) if job["registration_mechanisms"] else job["kind"]
        if len(path) == 1:
            kind = "direct_change"
            reason = f"Background job '{job_node_id}' ({mechanisms}) was directly changed."
        else:
            kind = "static_call"
            reason = f"Static call path from background job ({mechanisms}): {' -> '.join(path)}"

        explanations.append({
            "target": f"{mechanisms} {job_node_id}",
            "category": "affected_background_job",
            "relationship_kind": kind,
            "path": path,
            "reason": reason,
        })

    for edge in historical_edges or []:
        explanations.append({
            "target": f"{edge['source']} -> {edge['target']}",
            "category": "deleted_symbol",
            "relationship_kind": edge["relationship_type"],
            "path": [edge["source"], edge["target"]],
            "reason": edge["evidence"],
        })

    for imp_file in importing_files:
        if imp_file in files_with_static_calls:
            continue
        imported_changed = _matching_changed_imports(
            imp_file, changed_file_paths, repo_analyses
        )
        explanations.append({
            "target": imp_file,
            "category": "importing_file",
            "relationship_kind": "heuristic_import",
            "path": [imp_file] + imported_changed,
            "reason": (
                f"File-level import heuristic: '{imp_file}' imports "
                f"{', '.join(imported_changed)}, with no traced call path to a changed function."
            ),
        })

    return explanations


def _build_warnings(
    changed_file_paths,
    unconnected_changed_functions,
    dependency_paths,
    extra_warnings=None,
    language_summary=None,
    changed_file_details=None,
):
    """Build context-specific warnings for the current analysis run."""
    warnings = list(extra_warnings or [])

    if not changed_file_paths:
        warnings.append(
            "No file changes were detected between the specified revisions."
        )
    elif language_summary and not language_summary.get("supported_languages"):
        detected = ", ".join(language_summary.get("unsupported_languages", [])[:6]) or "non-AST files"
        warnings.append(
            f"Repository contains {detected}; universal file-level diff report generated "
            "(AST symbol/dependency graph requires Python, JavaScript, TypeScript/TSX, or Java)."
        )
    elif changed_file_details:
        file_only = [
            item["file_path"] for item in changed_file_details
            if item.get("analysis_mode") == "file_diff_only"
        ]
        if file_only:
            warnings.append(
                f"{len(file_only)} changed non-AST file(s) included at file-diff level only."
            )

    if unconnected_changed_functions:
        warnings.append(
            f"{len(unconnected_changed_functions)} changed function(s) have no "
            "detected static connection from any test function."
        )

    if any(item["relationship_kind"] == "heuristic_import" for item in dependency_paths):
        warnings.append(
            "One or more importing files were flagged via module-level import "
            "heuristics without a resolved function-call path."
        )

    return list(dict.fromkeys(warnings))


def build_recommended_actions(
    changed_files,
    deleted_symbols,
    historical_edges,
    affected_routes,
    affected_background_jobs,
    related_tests,
    unconnected_changed_functions,
    importing_files,
):
    """Generate actionable review steps derived strictly from actual analysis output."""
    actions = []

    if not changed_files:
        actions.append(
            "No file changes were detected between these revisions."
        )
        return actions

    if unconnected_changed_functions:
        listed = ", ".join(unconnected_changed_functions[:5])
        actions.append(
            f"Review and add test coverage for changed function(s) with no detected static test connection: {listed}."
        )

    if affected_routes:
        routes_text = ", ".join(f"{r['method']} {r['path']}" for r in affected_routes[:5])
        actions.append(
            f"Verify API request/response behavior for affected route(s): {routes_text}."
        )

    if affected_background_jobs:
        jobs_text = ", ".join(j["node_id"] for j in affected_background_jobs[:5])
        actions.append(
            f"Validate asynchronous/background job execution for: {jobs_text}."
        )

    if deleted_symbols:
        surviving_callers = sorted(
            {edge["source"] for edge in historical_edges if edge["source"] not in deleted_symbols}
        )
        if surviving_callers:
            actions.append(
                f"Audit surviving caller(s) that referenced deleted symbols in the base revision: {', '.join(surviving_callers)}."
            )
        else:
            actions.append(
                f"Confirm external callers no longer rely on deleted symbol(s): {', '.join(sorted(deleted_symbols)[:5])}."
            )

    if related_tests:
        actions.append(
            f"Run statically connected test(s): {', '.join(related_tests[:6])}."
        )

    if importing_files:
        actions.append(
            f"Inspect importing file(s) for module-level side effects or attribute usage: {', '.join(importing_files[:5])}."
        )

    return actions


def serialize_graph(
    graph,
    added_symbols,
    modified_symbols,
    deleted_functions,
    deleted_classes,
    affected_functions,
    base_analyses=None,
    base_ref=None,
):
    """Convert the NetworkX dependency graph and base-revision deletions into JSON."""
    added_set = set(added_symbols)
    modified_set = set(modified_symbols)
    changed_set = added_set | modified_set
    deleted_fn_set = set(deleted_functions)
    deleted_cls_set = set(deleted_classes)
    deleted_set = deleted_fn_set | deleted_cls_set
    affected_set = set(affected_functions["all"])

    nodes_by_id = {}
    for node_id in sorted(graph.nodes):
        attrs = graph.nodes[node_id]
        if node_id in added_set:
            role = "changed"
            status = "added"
        elif node_id in modified_set:
            role = "changed"
            status = "modified"
        elif node_id in affected_set:
            is_test = is_test_node(node_id)
            role = "related_test" if is_test else "affected"
            status = role
        else:
            role = "normal"
            status = "normal"

        nodes_by_id[node_id] = {
            "id": node_id,
            "file_path": attrs.get("file_path", _file_from_node_id(node_id)),
            "name": attrs.get("name", node_id.split("::", 1)[-1]),
            "role": role,
            "symbol_type": attrs.get("symbol_type", "function"),
            "status": status,
            "historical": False,
        }

    for del_id in sorted(deleted_set):
        nodes_by_id[del_id] = {
            "id": del_id,
            "file_path": _file_from_node_id(del_id),
            "name": del_id.split("::", 1)[-1],
            "role": "deleted",
            "symbol_type": "class" if del_id in deleted_cls_set else "function",
            "status": "deleted",
            "historical": True,
        }

    edges = []
    edge_details = []
    seen_edges = set()

    for source, target in sorted(graph.edges):
        attrs = graph[source][target]
        seen_edges.add((source, target))
        edges.append({"source": source, "target": target})
        edge_details.append({
            "source": source,
            "target": target,
            "relationship_type": attrs.get("relationship_type", "static_call"),
            "evidence": attrs.get("evidence", ""),
            "historical": False,
        })

    historical_edges = []
    if base_analyses and deleted_set:
        base_graph = build_project_graph(base_analyses)
        ref_label = base_ref or "base"
        for source, target in sorted(base_graph.edges):
            if source not in deleted_set and target not in deleted_set:
                continue
            if (source, target) in seen_edges:
                continue
            seen_edges.add((source, target))

            for endpoint in (source, target):
                if endpoint not in nodes_by_id:
                    base_attrs = base_graph.nodes[endpoint]
                    nodes_by_id[endpoint] = {
                        "id": endpoint,
                        "file_path": base_attrs.get("file_path", _file_from_node_id(endpoint)),
                        "name": base_attrs.get("name", endpoint.split("::", 1)[-1]),
                        "role": "deleted" if endpoint in deleted_set else "normal",
                        "symbol_type": base_attrs.get("symbol_type", "function"),
                        "status": "deleted" if endpoint in deleted_set else "historical",
                        "historical": True,
                    }

            attrs = base_graph[source][target]
            rel_type = f"historical_{attrs.get('relationship_type', 'static_call')}"
            evidence = f"Historical ({ref_label}): {attrs.get('evidence', '')}".strip()
            edge_obj = {"source": source, "target": target}
            detail_obj = {
                "source": source,
                "target": target,
                "relationship_type": rel_type,
                "evidence": evidence,
                "historical": True,
            }
            edges.append(edge_obj)
            edge_details.append(detail_obj)
            historical_edges.append(detail_obj)

    nodes = [nodes_by_id[node_id] for node_id in sorted(nodes_by_id)]
    return {"nodes": nodes, "edges": edges, "edge_details": edge_details}, historical_edges


def compute_impact_report(
    repo_analyses,
    changes,
    extra_warnings=None,
    base_analyses=None,
    base_ref=None,
    repo_file_paths=None,
):
    """Compute full multi-language impact report and universal file-level diff summary."""
    graph = build_project_graph(repo_analyses)
    changed_file_paths = [item["file_path"] for item in changes["changed_files"]]
    changed_file_details = changes.get("changed_file_details")
    if changed_file_details is None:
        changed_file_details = [
            {
                "file_path": item["file_path"],
                "status": item.get("status", "modified"),
                "language": detect_file_language(item["file_path"]),
                "analysis_mode": (
                    "ast_and_graph" if is_ast_supported_file(item["file_path"]) else "file_diff_only"
                ),
                "lines_added": len(item.get("new_lines", [])),
                "lines_deleted": len(item.get("old_lines", [])),
            }
            for item in changes["changed_files"]
        ]

    language_summary = detect_repository_languages(
        repo_file_paths if repo_file_paths is not None else sorted(repo_analyses.keys())
    )
    changed_classes = changes.get(
        "changed_classes",
        {"added": [], "modified": [], "deleted": []},
    )

    added_symbols = list(changes["added"]) + list(changed_classes["added"])
    modified_symbols = list(changes["modified"]) + list(changed_classes["modified"])
    live_changed_changes = {
        "added": added_symbols,
        "modified": modified_symbols,
        "deleted": [],
    }
    matched_nodes = map_changes_to_graph(live_changed_changes, graph)

    affected_functions = find_affected_functions(graph, matched_nodes)
    affected_app_functions, affected_test_functions = split_application_and_test_functions(
        affected_functions,
        graph=graph,
    )
    importing_files = find_importing_files(changed_file_paths, repo_analyses)

    impacted_node_ids = set(matched_nodes) | set(affected_functions["all"])
    affected_routes = find_affected_routes(impacted_node_ids, repo_analyses)
    affected_background_jobs = find_affected_background_jobs(
        impacted_node_ids, repo_analyses
    )

    live_changed_fn_ids = [
        node_id for node_id in (changes["added"] + changes["modified"])
        if node_id in graph
    ]
    related_tests, unconnected_changed_functions = find_related_tests_and_gaps(
        graph,
        live_changed_fn_ids,
        affected_functions["all"],
    )

    affected_file_set = set(importing_files)
    for node_id in affected_functions["all"]:
        affected_file_set.add(_file_from_node_id(node_id))

    graph_payload, historical_edges = serialize_graph(
        graph,
        added_symbols=added_symbols,
        modified_symbols=modified_symbols,
        deleted_functions=changes["deleted"],
        deleted_classes=changed_classes["deleted"],
        affected_functions=affected_functions,
        base_analyses=base_analyses,
        base_ref=base_ref,
    )

    dependency_paths = build_dependency_paths(
        graph,
        matched_nodes,
        affected_functions,
        affected_routes,
        affected_background_jobs,
        importing_files,
        changed_file_paths,
        repo_analyses,
        historical_edges=historical_edges,
    )
    warnings = _build_warnings(
        changed_file_paths,
        unconnected_changed_functions,
        dependency_paths,
        extra_warnings=extra_warnings,
        language_summary=language_summary,
        changed_file_details=changed_file_details,
    )

    deleted_symbols = set(changes["deleted"]) | set(changed_classes["deleted"])
    recommended_actions = build_recommended_actions(
        changed_files=changed_file_paths,
        deleted_symbols=deleted_symbols,
        historical_edges=historical_edges,
        affected_routes=affected_routes,
        affected_background_jobs=affected_background_jobs,
        related_tests=related_tests,
        unconnected_changed_functions=unconnected_changed_functions,
        importing_files=importing_files,
    )

    summary_counts = {
        "changed_files": len(changed_file_paths),
        "changed_functions": (
            len(changes["added"]) + len(changes["modified"]) + len(changes["deleted"])
        ),
        "changed_classes": (
            len(changed_classes["added"])
            + len(changed_classes["modified"])
            + len(changed_classes["deleted"])
        ),
        "affected_application_functions": len(affected_app_functions["all"]),
        "affected_test_functions": len(affected_test_functions["all"]),
        "total_affected_symbols": len(affected_functions["all"]),
        "affected_routes": len(affected_routes),
        "unique_background_jobs": len(affected_background_jobs),
        "functions_without_static_test_connection": len(unconnected_changed_functions),
    }

    return {
        "changed_files": sorted(changed_file_paths),
        "changed_file_details": sorted(changed_file_details, key=lambda d: d["file_path"]),
        "language_summary": language_summary,
        "changed_functions": {
            "added": changes["added"],
            "modified": changes["modified"],
            "deleted": changes["deleted"],
        },
        "changed_classes": changed_classes,
        "affected_functions": affected_functions,
        "affected_application_functions": affected_app_functions,
        "affected_test_functions": affected_test_functions,
        "summary_counts": summary_counts,
        "importing_files": importing_files,
        "affected_files": sorted(affected_file_set),
        "affected_routes": affected_routes,
        "affected_background_jobs": affected_background_jobs,
        "related_tests": related_tests,
        "untested_changed_functions": unconnected_changed_functions,
        "dependency_paths": dependency_paths,
        "graph": graph_payload,
        "recommended_actions": recommended_actions,
        "warnings": warnings,
        "limitations": list(STATIC_ANALYSIS_LIMITATIONS),
    }


def _analyze_working_tree_multilang(repo_path):
    """Analyze all AST-supported files on disk when target_ref is None."""
    root = Path(repo_path).resolve()
    all_files = find_repo_files(root)
    supported = [fp for fp in all_files if is_ast_supported_file(fp)]
    max_files = get_max_repo_python_files()
    if len(supported) > max_files:
        supported = supported[:max_files]
    analyses = {}
    for rel_path in supported:
        try:
            source = read_python_file(root / rel_path)
        except (ValueError, UnicodeDecodeError):
            continue
        analysis = analyze_source_for_file(rel_path, source)
        analysis["file_path"] = rel_path
        analyses[rel_path] = analysis
    return analyses, all_files


def analyze_impact(repo_path, base_ref, target_ref="HEAD", deadline=None):
    """Run multi-language impact analysis on a Git repository strictly at base_ref and target_ref."""
    check_deadline(deadline)
    if target_ref is None:
        repo_analyses, repo_file_paths = _analyze_working_tree_multilang(repo_path)
    else:
        repo_analyses = analyze_multilang_repository_at_ref(
            repo_path, target_ref, deadline=deadline
        )
        repo_file_paths = list_repo_files_at_ref(repo_path, target_ref)

    check_deadline(deadline)
    changes = detect_changed_symbols(
        repo_path,
        base_ref,
        target_ref,
        python_only=False,
        target_analyses=repo_analyses,
        deadline=deadline,
    )
    changed_classes = changes.get(
        "changed_classes",
        {"added": [], "modified": [], "deleted": []},
    )
    has_deletions = bool(changes["deleted"] or changed_classes["deleted"])
    check_deadline(deadline)
    base_analyses = (
        analyze_multilang_repository_at_ref(repo_path, base_ref, deadline=deadline)
        if has_deletions
        else None
    )
    check_deadline(deadline)

    return compute_impact_report(
        repo_analyses,
        changes,
        base_analyses=base_analyses,
        base_ref=base_ref,
        repo_file_paths=repo_file_paths,
    )
