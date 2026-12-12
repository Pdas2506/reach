"""Tree-sitter static analyzer for Java source files."""

from tree_sitter import Language, Parser
import tree_sitter_java

from reach.languages.base import empty_analysis, validate_source_bytes

SPRING_MAPPING_METHODS = {
    "getmapping": "GET",
    "postmapping": "POST",
    "putmapping": "PUT",
    "deletemapping": "DELETE",
    "patchmapping": "PATCH",
    "requestmapping": "ROUTE",
}
TEST_ANNOTATIONS = {"test", "parameterizedtest", "repeatedtest"}

_JAVA_PARSER = None


def _get_java_parser():
    global _JAVA_PARSER
    if _JAVA_PARSER is None:
        _JAVA_PARSER = Parser(Language(tree_sitter_java.language()))
    return _JAVA_PARSER


def _node_text(source_bytes, node):
    return source_bytes[node.start_byte:node.end_byte].decode("utf-8", errors="replace")


def _strip_quotes(text):
    cleaned = text.strip()
    if len(cleaned) >= 2 and cleaned[0] == '"' and cleaned[-1] == '"':
        return cleaned[1:-1]
    return cleaned


def _extract_annotations(modifiers_node, source_bytes):
    """Extract annotation names and optional path string arguments from a modifiers block."""
    annotations = []
    if modifiers_node is None:
        return annotations
    for child in modifiers_node.named_children:
        if child.type in {"marker_annotation", "annotation"}:
            name_node = child.child_by_field_name("name")
            if name_node is None:
                for sub in child.named_children:
                    if sub.type in {"identifier", "scoped_identifier"}:
                        name_node = sub
                        break
            if name_node is None:
                continue
            ann_name = _node_text(source_bytes, name_node).split(".")[-1]
            arg_path = "/"
            arg_list = child.child_by_field_name("arguments")
            if arg_list is not None:
                text = _node_text(source_bytes, arg_list)
                first_quote = text.find('"')
                if first_quote != -1:
                    second_quote = text.find('"', first_quote + 1)
                    if second_quote != -1:
                        arg_path = text[first_quote + 1 : second_quote]
            annotations.append((ann_name, arg_path))
    return annotations


def analyze_java(source_code, file_path=None):
    """Analyze Java source code using Tree-sitter."""
    source_bytes = validate_source_bytes(source_code)
    parser = _get_java_parser()
    tree = parser.parse(source_bytes)

    result = empty_analysis(language="Java")
    if file_path:
        result["file_path"] = file_path

    package_name = ""
    seen_functions = set()
    seen_classes = set()
    seen_calls = set()
    test_fn_set = set()

    def add_function(name, node):
        key = (name, node.start_point.row + 1)
        if key not in seen_functions:
            seen_functions.add(key)
            result["functions"].append({
                "name": name,
                "start_line": node.start_point.row + 1,
                "end_line": node.end_point.row + 1,
            })

    def add_class(name, node, methods=None):
        key = (name, node.start_point.row + 1)
        if key not in seen_classes:
            seen_classes.add(key)
            result["classes"].append({
                "name": name,
                "start_line": node.start_point.row + 1,
                "end_line": node.end_point.row + 1,
                "methods": methods or [],
            })

    def add_call(caller, callee, line):
        if not caller or not callee or caller == callee:
            return
        key = (caller, callee, line)
        if key not in seen_calls:
            seen_calls.add(key)
            result["calls"].append({"caller": caller, "callee": callee, "line": line})

    def walk(node, current_fn=None, current_class=None, class_route_prefix=""):
        nonlocal package_name

        if node.type == "package_declaration":
            for child in node.named_children:
                if child.type in {"scoped_identifier", "identifier"}:
                    package_name = _node_text(source_bytes, child)
                    break

        if node.type == "import_declaration":
            raw_import = _node_text(source_bytes, node).strip().rstrip(";")
            is_wildcard = raw_import.endswith(".*")
            parts_node = None
            for child in node.named_children:
                if child.type in {"scoped_identifier", "identifier"}:
                    parts_node = child
                    break
            if parts_node is not None:
                target_path = _node_text(source_bytes, parts_node)
                if is_wildcard:
                    mod = target_path
                    names = ["*"]
                    kind = "from"
                elif " import static " in f" {raw_import} " or raw_import.startswith("import static "):
                    segs = target_path.rsplit(".", 1)
                    mod = segs[0] if len(segs) == 2 else target_path
                    names = [segs[1]] if len(segs) == 2 else ["*"]
                    kind = "from"
                else:
                    mod = target_path
                    names = []
                    kind = "import"
                result["imports"].append({"module": mod, "names": names or [target_path.rsplit(".", 1)[-1]]})
                result["import_details"].append({
                    "kind": kind,
                    "module": mod,
                    "names": names,
                    "level": 0,
                })

        if node.type in {"class_declaration", "interface_declaration", "enum_declaration", "record_declaration"}:
            name_node = node.child_by_field_name("name")
            if name_node is not None:
                cls_name = _node_text(source_bytes, name_node)
                modifiers = None
                for child in node.children:
                    if child.type == "modifiers":
                        modifiers = child
                        break
                cls_anns = _extract_annotations(modifiers, source_bytes)
                prefix = ""
                for ann_name, ann_path in cls_anns:
                    if ann_name.lower() == "requestmapping" and ann_path != "/":
                        prefix = ann_path.rstrip("/")

                body = node.child_by_field_name("body")
                methods = []
                if body is not None:
                    for item in body.named_children:
                        if item.type in {"method_declaration", "constructor_declaration"}:
                            m_name_node = item.child_by_field_name("name")
                            if m_name_node is not None:
                                methods.append(_node_text(source_bytes, m_name_node))
                add_class(cls_name, node, methods=methods)

                superclass = node.child_by_field_name("superclass")
                if superclass is not None:
                    for sub in superclass.named_children:
                        if sub.type in {"type_identifier", "scoped_type_identifier"}:
                            result["class_inheritance"].append({
                                "class": cls_name,
                                "base": _node_text(source_bytes, sub).split(".")[-1],
                                "line": node.start_point.row + 1,
                            })
                interfaces = node.child_by_field_name("interfaces")
                if interfaces is not None:
                    for sub in interfaces.named_children:
                        if sub.type == "type_list":
                            for iface in sub.named_children:
                                base_name = _node_text(source_bytes, iface).split("<")[0].split(".")[-1]
                                if base_name:
                                    result["class_inheritance"].append({
                                        "class": cls_name,
                                        "base": base_name,
                                        "line": node.start_point.row + 1,
                                    })

                for child in node.children:
                    walk(
                        child,
                        current_fn=current_fn,
                        current_class=cls_name,
                        class_route_prefix=prefix,
                    )
                return

        if node.type in {"method_declaration", "constructor_declaration"}:
            name_node = node.child_by_field_name("name")
            if name_node is not None:
                m_name = _node_text(source_bytes, name_node)
                add_function(m_name, node)

                modifiers = None
                for child in node.children:
                    if child.type == "modifiers":
                        modifiers = child
                        break
                anns = _extract_annotations(modifiers, source_bytes)
                for ann_name, ann_path in anns:
                    lowered = ann_name.lower()
                    if lowered in TEST_ANNOTATIONS or m_name.startswith("test"):
                        test_fn_set.add(m_name)
                    if lowered in SPRING_MAPPING_METHODS:
                        full_path = f"{class_route_prefix}{ann_path}" if class_route_prefix else ann_path
                        result["routes"].append({
                            "function": m_name,
                            "method": SPRING_MAPPING_METHODS[lowered],
                            "path": full_path or "/",
                            "line": node.start_point.row + 1,
                        })

                if m_name.startswith("test"):
                    test_fn_set.add(m_name)

                for child in node.children:
                    walk(
                        child,
                        current_fn=m_name,
                        current_class=current_class,
                        class_route_prefix=class_route_prefix,
                    )
                return

        if node.type == "method_invocation" and current_fn:
            m_node = node.child_by_field_name("name")
            if m_node is not None:
                add_call(current_fn, _node_text(source_bytes, m_node), node.start_point.row + 1)

        if node.type == "object_creation_expression" and current_fn:
            type_node = node.child_by_field_name("type")
            if type_node is not None:
                type_name = _node_text(source_bytes, type_node).split("<")[0].split(".")[-1]
                if type_name:
                    add_call(current_fn, type_name, node.start_point.row + 1)

        for child in node.children:
            walk(
                child,
                current_fn=current_fn,
                current_class=current_class,
                class_route_prefix=class_route_prefix,
            )

    walk(tree.root_node)
    if package_name:
        result["package"] = package_name
    result["test_functions"] = sorted(test_fn_set)
    return result
