"""Git diff runner and parser for identifying changed Python lines."""

from pathlib import Path, PurePosixPath
import os
import re
import subprocess

from reach.analyzer import (
    IGNORED_DIRS,
    analyze_code,
    extract_classes,
    extract_functions,
    read_python_file,
)
from reach.config import (
    get_git_timeout_seconds,
    get_max_file_bytes,
    get_max_git_output_bytes,
    get_max_repo_python_files,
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


def run_git_command(repo_path, args):
    """Run a bounded, non-interactive Git command inside repo_path."""
    path = Path(repo_path)
    if not path.exists() or not path.is_dir():
        raise FileNotFoundError(f"Repository folder not found: {repo_path}")

    command = ["git", "-c", "protocol.ext.allow=never", "-C", str(path)] + args
    timeout = get_git_timeout_seconds()
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=_git_subprocess_env(),
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Git command timed out after {timeout:.0f}s.")

    if result.returncode != 0:
        error_message = result.stderr.strip() or "Unknown Git error"
        raise RuntimeError(f"Git command failed: {error_message}")

    max_output = get_max_git_output_bytes()
    if len(result.stdout.encode("utf-8", errors="replace")) > max_output:
        raise RuntimeError("Git command output exceeded configured safety limit.")

    return result.stdout


def get_git_diff(repo_path, base_ref, target_ref=None):
    """Get a zero-context unified diff between two Git commits or branches."""
    safe_base = validate_git_ref(base_ref)
    args = ["diff", "-U0", safe_base]
    if target_ref is not None:
        args.append(validate_git_ref(target_ref))
    args.append("--")

    return run_git_command(repo_path, args)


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


def parse_diff(diff_text):
    """Parse unified diff text into changed Python files and line numbers."""
    changed_files = []
    current_file = None
    old_path = None

    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            current_file = None
            old_path = None
        elif line.startswith("--- "):
            raw_old = line[4:].strip()
            old_path = None if raw_old == "/dev/null" else _strip_diff_prefix(raw_old)
        elif line.startswith("+++ "):
            raw_new = line[4:].strip()
            if raw_new == "/dev/null":
                file_path = old_path
                status = "deleted"
            else:
                file_path = _strip_diff_prefix(raw_new)
                status = "added" if old_path is None else "modified"

            if file_path and file_path.endswith(".py"):
                current_file = {
                    "file_path": file_path,
                    "status": status,
                    "old_lines": [],
                    "new_lines": [],
                }
                changed_files.append(current_file)
            else:
                current_file = None
        elif line.startswith("@@ ") and current_file is not None:
            _extract_hunk_lines(
                line,
                current_file["old_lines"],
                current_file["new_lines"],
            )

    return changed_files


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


def classify_file_functions(old_code, new_code, old_lines, new_lines):
    """Identify added, modified, and deleted functions in one changed file."""
    old_functions = extract_functions(old_code) if old_code else []
    new_functions = extract_functions(new_code) if new_code else []
    return _classify_named_blocks(old_functions, new_functions, old_lines, new_lines)


def classify_file_classes(old_code, new_code, old_lines, new_lines):
    """Identify added, modified, and deleted classes in one changed file."""
    old_classes = extract_classes(old_code) if old_code else []
    new_classes = extract_classes(new_code) if new_code else []
    return _classify_named_blocks(old_classes, new_classes, old_lines, new_lines)


def _read_target_file(repo_path, target_ref, file_path):
    """Read a file from target_ref commit, or from disk if target_ref is None."""
    if target_ref is None:
        return read_python_file(Path(repo_path) / file_path)
    return get_file_at_commit(repo_path, target_ref, file_path)


def detect_changed_functions(repo_path, base_ref, target_ref="HEAD"):
    """Find added, modified, and deleted functions and classes between two Git refs."""
    diff_text = get_git_diff(repo_path, base_ref, target_ref)
    changed_files = parse_diff(diff_text)

    added = []
    modified = []
    deleted = []
    added_classes = []
    modified_classes = []
    deleted_classes = []

    for file_change in changed_files:
        file_path = file_change["file_path"]
        status = file_change["status"]

        old_code = ""
        if status != "added":
            old_code = get_file_at_commit(repo_path, base_ref, file_path)

        new_code = ""
        if status != "deleted":
            new_code = _read_target_file(repo_path, target_ref, file_path)

        result = classify_file_functions(
            old_code,
            new_code,
            file_change["old_lines"],
            file_change["new_lines"],
        )
        class_result = classify_file_classes(
            old_code,
            new_code,
            file_change["old_lines"],
            file_change["new_lines"],
        )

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
        "added": sorted(added),
        "modified": sorted(modified),
        "deleted": sorted(deleted),
        "changed_classes": {
            "added": sorted(added_classes),
            "modified": sorted(modified_classes),
            "deleted": sorted(deleted_classes),
        },
    }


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


def list_python_files_at_ref(repo_path, ref):
    """List all .py files in a Git repository at a specific commit or branch."""
    safe_ref = validate_git_ref(ref)
    output = run_git_command(
        repo_path, ["ls-tree", "-r", "--name-only", safe_ref, "--"]
    )
    python_files = []
    for line in sorted(output.splitlines()):
        rel_path = line.strip()
        if not rel_path or not rel_path.endswith(".py"):
            continue
        try:
            safe_rel_path = sanitize_relative_repo_path(rel_path)
        except ValueError:
            continue
        parts = PurePosixPath(safe_rel_path).parts
        if any(part in IGNORED_DIRS for part in parts):
            continue
        python_files.append(safe_rel_path)
    return python_files


def analyze_repository_at_ref(repo_path, ref):
    """Analyze every Python file at a specific Git revision without reading working tree."""
    safe_ref = validate_git_ref(ref)
    py_files = list_python_files_at_ref(repo_path, safe_ref)
    if not py_files:
        return {}

    max_files = get_max_repo_python_files()
    if len(py_files) > max_files:
        raise ValueError(
            f"Repository at revision '{safe_ref}' contains {len(py_files)} Python files, "
            f"exceeding the {max_files}-file safety limit."
        )

    path = Path(repo_path)
    stdin_payload = "\n".join(f"{safe_ref}:{fp}" for fp in py_files) + "\n"
    timeout = get_git_timeout_seconds()
    try:
        proc = subprocess.run(
            ["git", "-c", "protocol.ext.allow=never", "-C", str(path), "cat-file", "--batch"],
            input=stdin_payload.encode("utf-8"),
            capture_output=True,
            timeout=timeout,
            env=_git_subprocess_env(),
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Git cat-file timed out after {timeout:.0f}s.")

    if proc.returncode != 0:
        error_text = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Git command failed: {error_text or 'Unable to read revision tree.'}")

    max_file_bytes = get_max_file_bytes()
    max_output_bytes = get_max_git_output_bytes()
    raw = proc.stdout
    if len(raw) > max_output_bytes:
        raise ValueError("Git revision tree payload exceeds configured output size limit.")

    offset = 0
    repo_analyses = {}
    for file_path in py_files:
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
            raise ValueError(
                f"Python file '{file_path}' exceeds maximum allowed size ({max_file_bytes} bytes)."
            )
        source_code = content_bytes.decode("utf-8", errors="replace")
        analysis = analyze_code(source_code)
        analysis["file_path"] = file_path
        repo_analyses[file_path] = analysis

    return repo_analyses
