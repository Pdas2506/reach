"""Git diff runner and parser for identifying changed Python lines."""

from pathlib import Path, PurePosixPath
import os
import re
import subprocess
import time

from reach.analyzer import (
    IGNORED_DIRS,
    analyze_code,
    extract_classes,
    extract_functions,
    read_python_file,
)
from reach.config import (
    AnalysisTimeoutError,
    get_analysis_timeout_seconds,
    get_git_timeout_seconds,
    get_max_file_bytes,
    get_max_git_output_bytes,
    get_max_repo_python_files,
)
from reach.languages import (
    analyze_source_for_file,
    detect_file_language,
    extract_classes_for_file,
    extract_functions_for_file,
    is_ast_supported_file,
)
from reach.security import sanitize_relative_repo_path

HUNK_HEADER_PATTERN = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
VALID_GIT_REF_PATTERN = re.compile(r"^[A-Za-z0-9._/\-~^]+$")
MAX_GIT_REF_LENGTH = 256


def validate_git_ref(ref):
    """Ensure a Git branch, tag, or commit reference is safely formatted."""
    if not isinstance(ref, str) or not ref.strip():
        raise ValueError("Git reference must be a non-empty string.")

    cleaned = ref.strip()
    if len(cleaned) > MAX_GIT_REF_LENGTH:
        raise ValueError("Git reference exceeds maximum allowed length.")

    if cleaned.startswith("-") or cleaned.startswith("/") or cleaned.endswith("/"):
        raise ValueError(f"Invalid Git reference '{ref}': disallowed leading or trailing character.")

    if ".." in cleaned or "@{" in cleaned or "//" in cleaned or cleaned.endswith(".lock"):
        raise ValueError(f"Invalid Git reference '{ref}': disallowed Git ref sequence.")

    if not VALID_GIT_REF_PATTERN.match(cleaned):
        raise ValueError(f"Invalid Git reference '{ref}': contains unsupported characters.")

    return cleaned


def _git_subprocess_env():
    """Return non-interactive environment variables for Git CLI subprocesses."""
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_ASKPASS"] = ""
    return env


def check_deadline(deadline):
    """Raise AnalysisTimeoutError if monotonic deadline has been exceeded."""
    if deadline is not None and time.monotonic() > deadline:
        limit = get_analysis_timeout_seconds()
        raise AnalysisTimeoutError(
            f"Analysis timed out after exceeding the {limit:.0f}s budget."
        )


def remaining_timeout(deadline, fallback_timeout):
    """Return effective subprocess timeout bounded by deadline."""
    if deadline is None:
        return fallback_timeout
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        check_deadline(deadline)
    return min(float(fallback_timeout), max(0.1, remaining))


def run_git_command(repo_path, args, timeout=None):
    """Run a bounded, non-interactive Git command inside repo_path."""
    path = Path(repo_path)
    if not path.exists() or not path.is_dir():
        raise FileNotFoundError(f"Repository folder not found: {repo_path}")

    command = ["git", "-c", "protocol.ext.allow=never", "-C", str(path)] + args
    effective_timeout = timeout if timeout is not None else get_git_timeout_seconds()
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=effective_timeout,
            env=_git_subprocess_env(),
        )
    except subprocess.TimeoutExpired:
        raise AnalysisTimeoutError(
            f"Git command timed out after {effective_timeout:.0f}s."
        )

    if result.returncode != 0:
        error_message = result.stderr.strip() or "Unknown Git error"
        raise RuntimeError(f"Git command failed: {error_message}")

    max_output = get_max_git_output_bytes()
    if len(result.stdout.encode("utf-8", errors="replace")) > max_output:
        raise RuntimeError("Git command output exceeded configured safety limit.")

    return result.stdout


def get_git_diff(repo_path, base_ref, target_ref=None, deadline=None):
    """Get a zero-context unified diff between two Git commits or branches."""
    safe_base = validate_git_ref(base_ref)
    args = ["diff", "-U0", safe_base]
    if target_ref is not None:
        args.append(validate_git_ref(target_ref))
    args.append("--")

    return run_git_command(
        repo_path,
        args,
        timeout=remaining_timeout(deadline, get_git_timeout_seconds()),
    )


def _strip_diff_prefix(raw_path):
    """Remove Git's 'a/' or 'b/' prefix from a diff file path."""
    if raw_path.startswith("a/") or raw_path.startswith("b/"):
        return raw_path[2:]
    return raw_path


def _extract_hunk_lines(line, old_lines, new_lines):
    """Extract old and new changed line numbers from a single '@@ ... @@' header."""
    match = HUNK_HEADER_PATTERN.match(line)
    if not match:
        return

    old_start = int(match.group(1))
    old_count = int(match.group(2)) if match.group(2) is not None else 1
    new_start = int(match.group(3))
    new_count = int(match.group(4)) if match.group(4) is not None else 1

    if old_count > 0:
        old_lines.extend(range(old_start, old_start + old_count))
    if new_count > 0:
        new_lines.extend(range(new_start, new_start + new_count))


def parse_patch_hunks(patch_text):
    """Parse unified diff hunks (e.g., from a GitHub PR file patch) into line numbers."""
    old_lines = []
    new_lines = []
    for line in (patch_text or "").splitlines():
        if line.startswith("@@ "):
            _extract_hunk_lines(line, old_lines, new_lines)
    return {"old_lines": old_lines, "new_lines": new_lines}


def parse_diff_all_files(diff_text):
    """Parse unified diff text into changed files of any type, including binary files."""
    changed_files = []
    current_file = None
    header_old_path = None
    header_new_path = None
    old_path = None
    seen_paths = set()

    def _register_file(file_path, status, is_binary=False):
        if not file_path or file_path in seen_paths:
            return None
        seen_paths.add(file_path)
        entry = {
            "file_path": file_path,
            "status": status,
            "old_lines": [],
            "new_lines": [],
            "is_binary": is_binary,
        }
        changed_files.append(entry)
        return entry

    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            current_file = None
            old_path = None
            header_old_path = None
            header_new_path = None
            # Extract fallback paths from `diff --git a/<p> b/<p>`
            tokens = line[len("diff --git "):].split(" b/", 1)
            if len(tokens) == 2:
                header_old_path = _strip_diff_prefix(tokens[0].strip())
                header_new_path = tokens[1].strip()
        elif line.startswith("new file mode "):
            old_path = None
        elif line.startswith("deleted file mode "):
            header_new_path = "/dev/null"
        elif line.startswith("Binary files ") and line.endswith(" differ"):
            body = line[len("Binary files "):-len(" differ")]
            if " and " in body:
                left, right = body.split(" and ", 1)
                left_clean = None if left.strip() == "/dev/null" else _strip_diff_prefix(left.strip())
                right_clean = None if right.strip() == "/dev/null" else _strip_diff_prefix(right.strip())
                if right_clean is None:
                    _register_file(left_clean or header_old_path, "deleted", is_binary=True)
                elif left_clean is None:
                    _register_file(right_clean or header_new_path, "added", is_binary=True)
                else:
                    _register_file(right_clean, "modified", is_binary=True)
        elif line.startswith("--- "):
            raw_old = line[4:].strip()
            old_path = None if raw_old == "/dev/null" else _strip_diff_prefix(raw_old)
        elif line.startswith("+++ "):
            raw_new = line[4:].strip()
            if raw_new == "/dev/null":
                file_path = old_path or header_old_path
                status = "deleted"
            else:
                file_path = _strip_diff_prefix(raw_new)
                status = "added" if old_path is None else "modified"
            current_file = _register_file(file_path, status, is_binary=False)
        elif line.startswith("@@ ") and current_file is not None:
            _extract_hunk_lines(
                line,
                current_file["old_lines"],
                current_file["new_lines"],
            )

    return changed_files


def parse_diff(diff_text):
    """Parse unified diff text into changed Python files and line numbers."""
    return [
        {
            "file_path": item["file_path"],
            "status": item["status"],
            "old_lines": item["old_lines"],
            "new_lines": item["new_lines"],
        }
        for item in parse_diff_all_files(diff_text)
        if item["file_path"].endswith(".py")
    ]


def get_file_at_commit(repo_path, ref, file_path):
    """Read a file's contents at a specific Git commit or branch."""
    safe_ref = validate_git_ref(ref)
    safe_file_path = sanitize_relative_repo_path(file_path)
    return run_git_command(repo_path, ["show", f"{safe_ref}:{safe_file_path}"])


def _lines_overlap_function(changed_lines, func_info):
    """Return True if any changed line number falls inside func_info."""
    start = func_info["start_line"]
    end = func_info["end_line"]
    return any(start <= line_num <= end for line_num in changed_lines)


def _classify_named_blocks(old_items, new_items, old_lines, new_lines):
    """Identify added, modified, and deleted named AST blocks (functions or classes)."""
    old_by_name = {item["name"]: item for item in old_items}
    new_by_name = {item["name"]: item for item in new_items}

    added = []
    modified = []
    deleted = []

    for name, new_item in new_by_name.items():
        if name not in old_by_name:
            added.append(name)
        else:
            old_item = old_by_name[name]
            touched_new = _lines_overlap_function(new_lines, new_item)
            touched_old = _lines_overlap_function(old_lines, old_item)
            if touched_new or touched_old:
                modified.append(name)

    for name in old_by_name:
        if name not in new_by_name:
            deleted.append(name)

    return {
        "added": sorted(added),
        "modified": sorted(modified),
        "deleted": sorted(deleted),
    }


def classify_file_functions(old_code, new_code, old_lines, new_lines, file_path="file.py"):
    """Identify added, modified, and deleted functions in one changed file."""
    old_functions = extract_functions_for_file(file_path, old_code) if old_code else []
    new_functions = extract_functions_for_file(file_path, new_code) if new_code else []
    return _classify_named_blocks(old_functions, new_functions, old_lines, new_lines)


def classify_file_classes(old_code, new_code, old_lines, new_lines, file_path="file.py"):
    """Identify added, modified, and deleted classes in one changed file."""
    old_classes = extract_classes_for_file(file_path, old_code) if old_code else []
    new_classes = extract_classes_for_file(file_path, new_code) if new_code else []
    return _classify_named_blocks(old_classes, new_classes, old_lines, new_lines)


def _read_target_file(repo_path, target_ref, file_path):
    """Read a file from target_ref commit, or from disk if target_ref is None."""
    if target_ref is None:
        return read_python_file(Path(repo_path) / file_path)
    return get_file_at_commit(repo_path, target_ref, file_path)


def _read_target_file_universal(repo_path, target_ref, file_path):
    """Read a source file cleanly from target_ref or disk."""
    if target_ref is None:
        return read_python_file(Path(repo_path) / file_path)
    return get_file_at_commit(repo_path, target_ref, file_path)


def detect_changed_symbols(
    repo_path,
    base_ref,
    target_ref="HEAD",
    python_only=False,
    target_analyses=None,
    deadline=None,
):
    """Find changed files (all languages) plus added/modified/deleted AST symbols."""
    check_deadline(deadline)
    diff_text = get_git_diff(repo_path, base_ref, target_ref, deadline=deadline)
    changed_files = (
        parse_diff(diff_text) if python_only else parse_diff_all_files(diff_text)
    )

    added = []
    modified = []
    deleted = []
    added_classes = []
    modified_classes = []
    deleted_classes = []
    changed_file_details = []

    ast_changes = []
    for file_change in changed_files:
        file_path = file_change["file_path"]
        status = file_change["status"]
        is_binary = bool(file_change.get("is_binary"))
        language = detect_file_language(file_path)
        ast_supported = (not is_binary) and is_ast_supported_file(file_path)

        changed_file_details.append({
            "file_path": file_path,
            "status": status,
            "language": language,
            "analysis_mode": "ast_and_graph" if ast_supported else "file_diff_only",
            "lines_added": len(file_change.get("new_lines", [])),
            "lines_deleted": len(file_change.get("old_lines", [])),
        })

        if ast_supported:
            ast_changes.append(file_change)

    if not ast_changes:
        return {
            "changed_files": changed_files,
            "changed_file_details": changed_file_details,
            "added": [],
            "modified": [],
            "deleted": [],
            "changed_classes": {"added": [], "modified": [], "deleted": []},
        }

    # Batch-read all needed base-revision and target-revision blobs once via git cat-file --batch.
    safe_base = validate_git_ref(base_ref)
    old_paths = []
    for fc in ast_changes:
        if fc["status"] != "added":
            try:
                old_paths.append(sanitize_relative_repo_path(fc["file_path"]))
            except ValueError:
                pass
    old_blobs = read_blobs_at_ref(repo_path, safe_base, old_paths, deadline=deadline)

    new_blobs = {}
    cached_target = target_analyses or {}
    if target_ref is not None:
        safe_target = validate_git_ref(target_ref)
        new_paths = []
        for fc in ast_changes:
            fp = fc["file_path"]
            if fc["status"] != "deleted" and fp not in cached_target:
                try:
                    new_paths.append(sanitize_relative_repo_path(fp))
                except ValueError:
                    pass
        if new_paths:
            new_blobs = read_blobs_at_ref(repo_path, safe_target, new_paths, deadline=deadline)

    for file_change in ast_changes:
        check_deadline(deadline)
        file_path = file_change["file_path"]
        status = file_change["status"]

        try:
            if status != "added":
                old_code = old_blobs.get(file_path)
                if old_code is None:
                    old_parsed = {"functions": [], "classes": []}
                else:
                    old_parsed = analyze_source_for_file(file_path, old_code)
            else:
                old_parsed = {"functions": [], "classes": []}

            if status != "deleted":
                if file_path in cached_target:
                    new_parsed = cached_target[file_path]
                else:
                    if target_ref is None:
                        new_code = read_python_file(Path(repo_path) / file_path)
                    else:
                        new_code = new_blobs.get(file_path)
                    new_parsed = (
                        analyze_source_for_file(file_path, new_code)
                        if new_code is not None
                        else {"functions": [], "classes": []}
                    )
            else:
                new_parsed = {"functions": [], "classes": []}

            result = _classify_named_blocks(
                old_parsed.get("functions", []),
                new_parsed.get("functions", []),
                file_change["old_lines"],
                file_change["new_lines"],
            )
            class_result = _classify_named_blocks(
                old_parsed.get("classes", []),
                new_parsed.get("classes", []),
                file_change["old_lines"],
                file_change["new_lines"],
            )
        except ValueError:
            if file_path.endswith(".py"):
                raise
            # Degrade gracefully to file-level diff if a non-Python AST blob exceeds size limit.
            continue

        for name in result["added"]:
            added.append(f"{file_path}::{name}")
        for name in result["modified"]:
            modified.append(f"{file_path}::{name}")
        for name in result["deleted"]:
            deleted.append(f"{file_path}::{name}")

        for name in class_result["added"]:
            added_classes.append(f"{file_path}::{name}")
        for name in class_result["modified"]:
            modified_classes.append(f"{file_path}::{name}")
        for name in class_result["deleted"]:
            deleted_classes.append(f"{file_path}::{name}")

    return {
        "changed_files": changed_files,
        "changed_file_details": changed_file_details,
        "added": sorted(added),
        "modified": sorted(modified),
        "deleted": sorted(deleted),
        "changed_classes": {
            "added": sorted(added_classes),
            "modified": sorted(modified_classes),
            "deleted": sorted(deleted_classes),
        },
    }


def detect_changed_functions(repo_path, base_ref, target_ref="HEAD"):
    """Backward-compatible wrapper returning Python/AST changed functions and classes."""
    return detect_changed_symbols(repo_path, base_ref, target_ref, python_only=True)


def map_changes_to_graph(changed_functions, graph):
    """Map changed function IDs onto nodes present in the dependency graph."""
    all_changed = (
        changed_functions["added"]
        + changed_functions["modified"]
        + changed_functions["deleted"]
    )
    matched_nodes = sorted(node_id for node_id in all_changed if node_id in graph)
    return matched_nodes


def list_branches(repo_path):
    """Return sorted local branch names in a Git repository."""
    output = run_git_command(repo_path, ["branch", "--format=%(refname:short)"])
    branches = [line.strip() for line in output.splitlines() if line.strip()]
    return sorted(branches)


def list_recent_commits(repo_path, limit=10):
    """Return recent commit hashes and subjects for a Git repository."""
    safe_limit = max(1, min(int(limit), 50))
    try:
        output = run_git_command(
            repo_path,
            ["log", "-n", str(safe_limit), "--pretty=format:%h|%s"],
        )
    except RuntimeError:
        return []

    commits = []
    for line in output.splitlines():
        if "|" in line:
            sha, message = line.split("|", 1)
            commits.append({"sha": sha.strip(), "message": message.strip()})
    return commits


def list_repo_files_at_ref(repo_path, ref):
    """List all non-ignored tracked files in a Git repository at a specific revision."""
    safe_ref = validate_git_ref(ref)
    output = run_git_command(
        repo_path, ["ls-tree", "-r", "--name-only", safe_ref, "--"]
    )
    files = []
    for line in sorted(output.splitlines()):
        rel_path = line.strip()
        if not rel_path:
            continue
        try:
            safe_rel_path = sanitize_relative_repo_path(rel_path)
        except ValueError:
            continue
        parts = PurePosixPath(safe_rel_path).parts
        if any(part in IGNORED_DIRS for part in parts):
            continue
        files.append(safe_rel_path)
    return files


def list_python_files_at_ref(repo_path, ref):
    """List all .py files in a Git repository at a specific commit or branch."""
    return [fp for fp in list_repo_files_at_ref(repo_path, ref) if fp.endswith(".py")]


def list_supported_source_files_at_ref(repo_path, ref):
    """List all AST-supported source files at a specific Git revision."""
    return [fp for fp in list_repo_files_at_ref(repo_path, ref) if is_ast_supported_file(fp)]


def read_blobs_at_ref(repo_path, safe_ref, files, deadline=None):
    """Read raw decoded text blobs for files at safe_ref via one git cat-file --batch call."""
    if not files:
        return {}

    path = Path(repo_path)
    stdin_payload = "\n".join(f"{safe_ref}:{fp}" for fp in files) + "\n"
    timeout = remaining_timeout(deadline, get_git_timeout_seconds())
    try:
        proc = subprocess.run(
            ["git", "-c", "protocol.ext.allow=never", "-C", str(path), "cat-file", "--batch"],
            input=stdin_payload.encode("utf-8"),
            capture_output=True,
            timeout=timeout,
            env=_git_subprocess_env(),
        )
    except subprocess.TimeoutExpired:
        raise AnalysisTimeoutError(f"Git cat-file timed out after {timeout:.0f}s.")

    if proc.returncode != 0:
        error_text = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Git command failed: {error_text or 'Unable to read revision tree.'}")

    max_file_bytes = get_max_file_bytes()
    max_output_bytes = get_max_git_output_bytes()
    raw = proc.stdout
    if len(raw) > max_output_bytes:
        raise ValueError("Git revision tree payload exceeds configured output size limit.")

    offset = 0
    blobs = {}
    for file_path in files:
        check_deadline(deadline)
        newline_idx = raw.find(b"\n", offset)
        if newline_idx == -1:
            break
        header = raw[offset:newline_idx].decode("utf-8", errors="replace").strip()
        offset = newline_idx + 1
        if header.endswith(" missing"):
            continue
        parts = header.split()
        if len(parts) < 3:
            continue
        size = int(parts[2])
        content_bytes = raw[offset : offset + size]
        offset += size + 1
        if size > max_file_bytes:
            if file_path.endswith(".py"):
                raise ValueError(
                    f"Python file '{file_path}' exceeds maximum allowed size ({max_file_bytes} bytes)."
                )
            continue
        blobs[file_path] = content_bytes.decode("utf-8", errors="replace")

    return blobs


def _analyze_blobs_at_ref(repo_path, safe_ref, files, parse_fn, deadline=None):
    """Read and parse repository blobs at safe_ref via bounded git cat-file --batch."""
    blobs = read_blobs_at_ref(repo_path, safe_ref, files, deadline=deadline)
    repo_analyses = {}
    for file_path, source_code in blobs.items():
        check_deadline(deadline)
        analysis = parse_fn(file_path, source_code)
        analysis["file_path"] = file_path
        repo_analyses[file_path] = analysis
    return repo_analyses


def analyze_multilang_repository_at_ref(repo_path, ref, deadline=None):
    """Analyze every AST-supported source file at ref without reading working tree."""
    safe_ref = validate_git_ref(ref)
    source_files = list_supported_source_files_at_ref(repo_path, safe_ref)
    max_files = get_max_repo_python_files()
    if len(source_files) > max_files:
        source_files = source_files[:max_files]
    return _analyze_blobs_at_ref(
        repo_path,
        safe_ref,
        source_files,
        analyze_source_for_file,
        deadline=deadline,
    )


def analyze_repository_at_ref(repo_path, ref):
    """Analyze every Python file at a specific Git revision without reading working tree."""
    safe_ref = validate_git_ref(ref)
    py_files = list_python_files_at_ref(repo_path, safe_ref)
    max_files = get_max_repo_python_files()
    if len(py_files) > max_files:
        raise ValueError(
            f"Repository at revision '{safe_ref}' contains {len(py_files)} Python files, "
            f"exceeding the {max_files}-file safety limit."
        )
    return _analyze_blobs_at_ref(
        repo_path,
        safe_ref,
        py_files,
        lambda _fp, src: analyze_code(src),
    )
