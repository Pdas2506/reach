"""Source code analyzer using Python's built-in AST module."""

import ast
from pathlib import Path

from reach.config import get_max_file_bytes, get_max_repo_python_files

FUNCTION_NODE_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef)
ROUTE_DECORATOR_METHODS = {"get", "post", "put", "delete", "patch", "options", "head", "route"}
BACKGROUND_JOB_DECORATORS = {"task", "shared_task", "scheduled_job", "cron", "job", "periodic_task"}
TASK_DISPATCH_METHODS = {"add_task", "delay", "apply_async", "enqueue"}
IGNORED_DIRS = {".venv", "venv", ".git", "__pycache__", "node_modules", ".pytest_cache"}


def read_python_file(file_path):
    """Read and return the text inside a Python file within configured size bounds."""
    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    if not path.is_file():
        raise ValueError(f"Path is not a file: {file_path}")

    max_bytes = get_max_file_bytes()
    file_size = path.stat().st_size
    if file_size > max_bytes:
        raise ValueError(
            f"Python file exceeds maximum allowed size ({max_bytes} bytes): {path.name}"
        )

    return path.read_text(encoding="utf-8")


def parse_source(source_code):
    """Parse Python source code text into an AST tree safely."""
    if not isinstance(source_code, str):
        raise ValueError("Source code must be a string.")

    max_bytes = get_max_file_bytes()
    if len(source_code.encode("utf-8", errors="replace")) > max_bytes:
        raise ValueError(f"Python source exceeds maximum allowed size ({max_bytes} bytes).")

    try:
        return ast.parse(source_code)
    except SyntaxError as error:
        raise ValueError(f"Invalid Python syntax: {error}")
    except RecursionError:
        raise ValueError("Python file exceeds safe AST nesting depth.")


def extract_functions(source_code):
    """Find all function definitions in a string of Python code."""
    tree = parse_source(source_code)

    functions = []

    for node in ast.walk(tree):
        if isinstance(node, FUNCTION_NODE_TYPES):
            function_info = {
                "name": node.name,
                "start_line": node.lineno,
                "end_line": node.end_lineno,
            }
            functions.append(function_info)

    return functions


def extract_classes(source_code):
    """Find all class definitions and their method names in Python code."""
    tree = parse_source(source_code)
    classes = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            methods = []
            for item in node.body:
                if isinstance(item, FUNCTION_NODE_TYPES):
                    methods.append(item.name)

            class_info = {
                "name": node.name,
                "start_line": node.lineno,
                "end_line": node.end_lineno,
                "methods": methods,
            }
            classes.append(class_info)

    return classes


def _get_base_class_name(base_node):
    """Extract base class name from an AST ClassDef base expression."""
    if isinstance(base_node, ast.Name):
        return base_node.id
    if isinstance(base_node, ast.Attribute):
        return base_node.attr
    return None


def extract_class_inheritance(source_code):
    """Find class inheritance relationships (class Child(Base)) in Python code."""
    tree = parse_source(source_code)
    inheritance = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for base in node.bases:
                base_name = _get_base_class_name(base)
                if base_name:
                    inheritance.append({
                        "class": node.name,
                        "base": base_name,
                        "line": node.lineno,
                    })

    return inheritance


def extract_imports(source_code):
    """Find all import statements in a string of Python code."""
    tree = parse_source(source_code)
    imports = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append({
                    "module": alias.name,
                    "names": [],
                    "line": node.lineno,
                })
        elif isinstance(node, ast.ImportFrom):
            module_name = node.module or ""
            imported_names = []
            for alias in node.names:
                imported_names.append(alias.name)

            imports.append({
                "module": module_name,
                "names": imported_names,
                "line": node.lineno,
            })

    return imports


def extract_import_details(source_code):
    """Extract imports with kind ('import'/'from') and relative import level."""
    tree = parse_source(source_code)
    details = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                details.append({
                    "kind": "import",
                    "module": alias.name,
                    "names": [],
                    "level": 0,
                    "line": node.lineno,
                })
        elif isinstance(node, ast.ImportFrom):
            details.append({
                "kind": "from",
                "module": node.module or "",
                "names": [alias.name for alias in node.names],
                "level": node.level,
                "line": node.lineno,
            })

    return details


def _get_call_name(call_node):
    """Return the called function's name from an ast.Call node, or None."""
    if isinstance(call_node.func, ast.Name):
        return call_node.func.id

    if isinstance(call_node.func, ast.Attribute):
        return call_node.func.attr

    return None


def _collect_calls(node, current_caller, calls):
    """Walk AST nodes recursively while remembering the enclosing function."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, FUNCTION_NODE_TYPES):
            _collect_calls(child, child.name, calls)
        else:
            if isinstance(child, ast.Call):
                callee = _get_call_name(child)
                if callee is not None:
                    calls.append({
                        "caller": current_caller,
                        "callee": callee,
                        "line": child.lineno,
                    })
                if callee in TASK_DISPATCH_METHODS:
                    dispatched = _extract_dispatched_task_name(child)
                    if dispatched is not None:
                        calls.append({
                            "caller": current_caller,
                            "callee": dispatched,
                            "line": child.lineno,
                        })
            _collect_calls(child, current_caller, calls)


def _extract_dispatched_task_name(call_node):
    """Extract target function name passed to add_task(fn, ...) or enqueue(fn, ...)."""
    if not call_node.args:
        return None
    first_arg = call_node.args[0]
    if isinstance(first_arg, ast.Name):
        return first_arg.id
    if isinstance(first_arg, ast.Attribute):
        return first_arg.attr
    return None


def extract_calls(source_code):
    """Find all function calls and identify which function called them."""
    tree = parse_source(source_code)
    calls = []
    _collect_calls(tree, "<module>", calls)
    return calls


def _get_route_path(decorator):
    """Extract the URL path string from a route decorator, or return None."""
    if decorator.args:
        first_arg = decorator.args[0]
        if isinstance(first_arg, ast.Constant) and isinstance(first_arg.value, str):
            return first_arg.value

    for keyword in decorator.keywords:
        if keyword.arg in {"path", "rule"}:
            if isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, str):
                return keyword.value.value

    return None


def extract_routes(source_code):
    """Find web route handlers (e.g. FastAPI or Flask decorators) in Python code."""
    tree = parse_source(source_code)
    routes = []

    for node in ast.walk(tree):
        if not isinstance(node, FUNCTION_NODE_TYPES):
            continue

        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call):
                continue
            if not isinstance(decorator.func, ast.Attribute):
                continue

            method_name = decorator.func.attr.lower()
            if method_name not in ROUTE_DECORATOR_METHODS:
                continue

            route_path = _get_route_path(decorator)
            if route_path is not None:
                routes.append({
                    "function": node.name,
                    "method": method_name.upper(),
                    "path": route_path,
                    "line": node.lineno,
                })

    return routes


def _decorator_attr_name(decorator):
    """Return the decorator's function/attribute name, handling @dec and @dec(...)."""
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    if isinstance(target, ast.Attribute):
        return target.attr.lower()
    if isinstance(target, ast.Name):
        return target.id.lower()
    return None


def extract_background_jobs(source_code):
    """Find background job / scheduled task functions and task dispatchers."""
    tree = parse_source(source_code)
    jobs = []
    seen = set()

    for node in ast.walk(tree):
        if not isinstance(node, FUNCTION_NODE_TYPES):
            continue

        for decorator in node.decorator_list:
            dec_name = _decorator_attr_name(decorator)
            if dec_name in BACKGROUND_JOB_DECORATORS:
                key = (node.name, node.lineno)
                if key not in seen:
                    seen.add(key)
                    jobs.append({
                        "function": node.name,
                        "kind": f"@{dec_name}",
                        "line": node.lineno,
                    })

        for inner in ast.walk(node):
            if not isinstance(inner, ast.Call):
                continue
            call_name = _get_call_name(inner)
            if call_name in TASK_DISPATCH_METHODS:
                dispatched = _extract_dispatched_task_name(inner)
                if dispatched:
                    key = (dispatched, inner.lineno)
                    if key not in seen:
                        seen.add(key)
                        jobs.append({
                            "function": dispatched,
                            "kind": f"{call_name}()",
                            "line": inner.lineno,
                        })

    return jobs


def analyze_code(source_code):
    """Analyze Python code and return functions, classes, imports, calls, routes, and jobs."""
    return {
        "functions": extract_functions(source_code),
        "classes": extract_classes(source_code),
        "class_inheritance": extract_class_inheritance(source_code),
        "imports": extract_imports(source_code),
        "import_details": extract_import_details(source_code),
        "calls": extract_calls(source_code),
        "routes": extract_routes(source_code),
        "background_jobs": extract_background_jobs(source_code),
    }


def analyze_file(file_path):
    """Read a Python file from disk and return its complete analysis."""
    source_code = read_python_file(file_path)
    analysis = analyze_code(source_code)
    analysis["file_path"] = str(file_path)
    return analysis


def find_repo_files(repo_path):
    """Find all non-ignored tracked-style files inside repo_path without following symlinks."""
    root = Path(repo_path).resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Repository folder not found: {repo_path}")

    repo_files = []
    for file_path in sorted(root.rglob("*")):
        if not file_path.is_file() or file_path.is_symlink():
            continue
        resolved_file = file_path.resolve()
        if not resolved_file.is_relative_to(root):
            continue
        relative_parts = file_path.relative_to(root).parts
        if any(part in IGNORED_DIRS for part in relative_parts):
            continue
        repo_files.append(file_path.relative_to(root).as_posix())
    return repo_files


def find_python_files(repo_path):
    """Find all .py files inside a project folder, skipping ignored folders and symlink escapes."""
    root = Path(repo_path).resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Repository folder not found: {repo_path}")

    python_files = []
    for file_path in sorted(root.rglob("*.py")):
        resolved_file = file_path.resolve()
        if not resolved_file.is_relative_to(root) or file_path.is_symlink():
            continue
        relative_parts = file_path.relative_to(root).parts
        if any(part in IGNORED_DIRS for part in relative_parts):
            continue
        python_files.append(file_path.relative_to(root).as_posix())

    max_files = get_max_repo_python_files()
    if len(python_files) > max_files:
        raise ValueError(
            f"Repository contains {len(python_files)} Python files, exceeding the {max_files}-file safety limit."
        )

    return python_files


def analyze_repository(repo_path):
    """Analyze every Python file in a repository folder."""
    root = Path(repo_path)
    repo_analyses = {}

    for rel_path in find_python_files(root):
        full_path = root / rel_path
        analysis = analyze_file(full_path)
        analysis["file_path"] = rel_path
        repo_analyses[rel_path] = analysis

    return repo_analyses
