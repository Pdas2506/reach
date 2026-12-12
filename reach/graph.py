"""Dependency graph builder using NetworkX."""

from pathlib import PurePosixPath
import networkx as nx


def build_dependency_graph(analysis):
    """Build a directed graph where nodes are functions and edges are calls."""
    graph = nx.DiGraph()

    for func in analysis["functions"]:
        graph.add_node(
            func["name"],
            start_line=func["start_line"],
            end_line=func["end_line"],
        )

    for call in analysis["calls"]:
        caller = call["caller"]
        callee = call["callee"]
        if caller != callee:
            graph.add_edge(caller, callee)

    return graph


def get_dependents(graph, function_name):
    """Return direct and indirect callers that depend on function_name."""
    if function_name not in graph:
        return {"direct": [], "indirect": []}

    direct = sorted(graph.predecessors(function_name))
    all_ancestors = nx.ancestors(graph, function_name)
    indirect = sorted(all_ancestors - set(direct))

    return {
        "direct": direct,
        "indirect": indirect,
    }


def module_name_from_path(rel_path):
    """Convert a file path like 'pkg/billing.py' into a module name 'pkg.billing'."""
    path = PurePosixPath(rel_path)
    parts = list(path.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def module_names_for_path(rel_path):
    """Return candidate module names for rel_path, including src/ layout aliases."""
    names = []
    primary = module_name_from_path(rel_path)
    if primary:
        names.append(primary)
    if rel_path.startswith("src/"):
        stripped = module_name_from_path(rel_path[4:])
        if stripped and stripped not in names:
            names.append(stripped)
    return names


def _resolve_relative_module(current_file, module_name, level):
    """Resolve a relative import (level > 0) against current_file's package."""
    if not current_file or level <= 0:
        return module_name

    package_parts = list(PurePosixPath(current_file).parent.parts)
    if package_parts == ["."]:
        package_parts = []

    steps_up = level - 1
    if steps_up > len(package_parts):
        return module_name

    base_parts = package_parts[: len(package_parts) - steps_up]
    if module_name:
        return ".".join(base_parts + module_name.split("."))
    return ".".join(base_parts)


def imported_module_candidates(analysis, current_file=None):
    """Build a list of module names imported by one file."""
    details = analysis.get("import_details")
    if details is None:
        details = [
            {
                "kind": "from" if imp["names"] else "import",
                "module": imp["module"],
                "names": imp["names"],
                "level": 0,
            }
            for imp in analysis["imports"]
        ]

    candidates = []
    for imp in details:
        mod = _resolve_relative_module(
            current_file, imp["module"], imp.get("level", 0)
        )
        if mod:
            candidates.append(mod)
        for name in imp["names"]:
            if name == "*":
                continue
            if mod:
                candidates.append(f"{mod}.{name}")
            else:
                candidates.append(name)
    return candidates


def _resolve_symbol_in_file(symbol_name, rel_path, analysis, module_to_file, symbols_by_file):
    """Find the target node ID for a function or class reference across files."""
    same_file_symbols = symbols_by_file.get(rel_path, {})
    if symbol_name in same_file_symbols:
        return same_file_symbols[symbol_name]

    details = analysis.get("import_details")
    if details is not None:
        for imp in details:
            mod = _resolve_relative_module(
                rel_path, imp["module"], imp.get("level", 0)
            )
            if imp["kind"] == "import":
                target_file = module_to_file.get(mod)
                if target_file and symbol_name in symbols_by_file.get(target_file, {}):
                    return symbols_by_file[target_file][symbol_name]
            else:
                names = imp["names"]
                if symbol_name in names or "*" in names:
                    target_file = module_to_file.get(mod)
                    if target_file and symbol_name in symbols_by_file.get(target_file, {}):
                        return symbols_by_file[target_file][symbol_name]
                for name in names:
                    sub_mod = f"{mod}.{name}" if mod else name
                    target_file = module_to_file.get(sub_mod)
                    if target_file and symbol_name in symbols_by_file.get(target_file, {}):
                        return symbols_by_file[target_file][symbol_name]
        return None

    for mod_name in imported_module_candidates(analysis, current_file=rel_path):
        target_file = module_to_file.get(mod_name)
        if target_file and symbol_name in symbols_by_file.get(target_file, {}):
            return symbols_by_file[target_file][symbol_name]

    return None


def _add_edge_with_evidence(graph, source_id, target_id, relationship_type, evidence):
    """Add or preserve a directed edge along with relationship type and evidence."""
    if source_id == target_id:
        return
    if graph.has_edge(source_id, target_id):
        existing = graph[source_id][target_id]
        if evidence and evidence not in existing.get("evidence", ""):
            existing["evidence"] = f"{existing['evidence']}; {evidence}"
        return

    graph.add_edge(
        source_id,
        target_id,
        relationship_type=relationship_type,
        evidence=evidence,
        historical=False,
    )


def _propagate_package_reexports(repo_analyses, module_to_file, symbols_by_file):
    """Propagate 'from ... import ...' re-exports inside __init__.py files."""
    init_files = [
        rel_path for rel_path in sorted(repo_analyses)
        if PurePosixPath(rel_path).name == "__init__.py"
    ]
    for _ in range(2):
        for rel_path in init_files:
            analysis = repo_analyses[rel_path]
            for imp in analysis.get("import_details", []):
                if imp.get("kind") != "from":
                    continue
                mod = _resolve_relative_module(
                    rel_path, imp["module"], imp.get("level", 0)
                )
                source_file = module_to_file.get(mod)
                if not source_file:
                    continue
                source_symbols = symbols_by_file.get(source_file, {})
                for name in imp.get("names", []):
                    if name == "*":
                        for sym_name, sym_id in source_symbols.items():
                            symbols_by_file[rel_path].setdefault(sym_name, sym_id)
                    elif name in source_symbols:
                        symbols_by_file[rel_path].setdefault(name, source_symbols[name])


def build_project_graph(repo_analyses):
    """Build a multi-file directed graph with function/class nodes and evidenced edges."""
    graph = nx.DiGraph()
    symbols_by_file = {}
    module_to_file = {}

    for rel_path, analysis in repo_analyses.items():
        for mod_name in module_names_for_path(rel_path):
            module_to_file.setdefault(mod_name, rel_path)

        symbols_by_file[rel_path] = {}
        for func in analysis["functions"]:
            node_id = f"{rel_path}::{func['name']}"
            symbols_by_file[rel_path][func["name"]] = node_id
            graph.add_node(
                node_id,
                file_path=rel_path,
                name=func["name"],
                symbol_type="function",
                start_line=func["start_line"],
                end_line=func["end_line"],
            )

        for cls in analysis.get("classes", []):
            node_id = f"{rel_path}::{cls['name']}"
            symbols_by_file[rel_path][cls["name"]] = node_id
            graph.add_node(
                node_id,
                file_path=rel_path,
                name=cls["name"],
                symbol_type="class",
                start_line=cls["start_line"],
                end_line=cls["end_line"],
            )

    _propagate_package_reexports(repo_analyses, module_to_file, symbols_by_file)

    for rel_path, analysis in repo_analyses.items():
        dispatch_lines = {
            (job["function"], job["line"]): job["kind"]
            for job in analysis.get("background_jobs", [])
            if job["kind"].endswith("()")
        }

        for call in analysis["calls"]:
            caller_id = f"{rel_path}::{call['caller']}"
            callee_id = _resolve_symbol_in_file(
                call["callee"],
                rel_path,
                analysis,
                module_to_file,
                symbols_by_file,
            )
            if not callee_id or caller_id == callee_id:
                continue

            callee_type = graph.nodes[callee_id].get("symbol_type", "function")
            dispatch_kind = dispatch_lines.get((call["callee"], call["line"]))
            if dispatch_kind:
                rel_type = "background_dispatch"
                evidence = f"{rel_path} line {call['line']}: {dispatch_kind} -> {call['callee']}"
            elif callee_type == "class":
                rel_type = "class_instantiation"
                evidence = f"{rel_path} line {call['line']}: instantiates {call['callee']}(...)"
            else:
                rel_type = "static_call"
                evidence = f"{rel_path} line {call['line']}: calls {call['callee']}(...)"

            _add_edge_with_evidence(graph, caller_id, callee_id, rel_type, evidence)

        for inh in analysis.get("class_inheritance", []):
            child_id = f"{rel_path}::{inh['class']}"
            base_id = _resolve_symbol_in_file(
                inh["base"],
                rel_path,
                analysis,
                module_to_file,
                symbols_by_file,
            )
            if base_id and child_id != base_id:
                evidence = f"{rel_path} line {inh['line']}: class {inh['class']}({inh['base']})"
                _add_edge_with_evidence(
                    graph, child_id, base_id, "class_inheritance", evidence
                )

    return graph


def find_shortest_call_path(graph, source_id, target_ids):
    """Find the shortest call path from source_id to any node in target_ids."""
    if source_id not in graph:
        return None

    best_path = None
    for target_id in target_ids:
        if target_id not in graph:
            continue
        try:
            path = nx.shortest_path(graph, source=source_id, target=target_id)
        except nx.NetworkXNoPath:
            continue

        if best_path is None or len(path) < len(best_path):
            best_path = path

    return best_path
