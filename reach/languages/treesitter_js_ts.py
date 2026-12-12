"""Tree-sitter static analyzer for JavaScript, JSX, TypeScript, and TSX."""

import re

from tree_sitter import Language, Parser
import tree_sitter_javascript
import tree_sitter_typescript

from reach.languages.base import empty_analysis, validate_source_bytes

HTTP_ROUTE_METHODS = {"get", "post", "put", "delete", "patch", "options", "head", "all"}
ROUTE_RECEIVERS = {"app", "router", "fastify", "server", "api"}
TEST_CALL_NAMES = {"test", "it"}

_PARSERS = {}


def _get_parser(language):
    """Lazily initialize and cache a Tree-sitter parser for JS/JSX/TS/TSX."""
    if language not in _PARSERS:
        if language in {"JavaScript", "JSX"}:
            lang_obj = Language(tree_sitter_javascript.language())
        elif language == "TypeScript":
            lang_obj = Language(tree_sitter_typescript.language_typescript())
        elif language == "TSX":
            lang_obj = Language(tree_sitter_typescript.language_tsx())
        else:
            raise ValueError(f"Unsupported JS/TS language variant: {language}")
        _PARSERS[language] = Parser(lang_obj)
    return _PARSERS[language]


def _node_text(source_bytes, node):
    return source_bytes[node.start_byte:node.end_byte].decode("utf-8", errors="replace")


def _strip_quotes(raw_text):
    text = raw_text.strip()
    if len(text) >= 2 and text[0] in {"'", '"', "`"} and text[-1] == text[0]:
        return text[1:-1]
    return text


def _sanitize_test_name(label, line):
    slug = re.sub(r"[^A-Za-z0-9]+", "_", label).strip("_").lower()
    if not slug:
        return f"test_case_line_{line}"
    if not slug.startswith("test_"):
        slug = f"test_{slug}"
    return slug[:64]


def _child_by_type(node, *node_types):
    for child in node.children:
        if child.type in node_types:
            return child
    return None


def _extract_test_block_name(call_node, source_bytes):
    """Return a synthetic test_* symbol name if call_node is test('...', fn) or it('...', fn)."""
    fn_node = call_node.child_by_field_name("function")
    if fn_node is None or fn_node.type != "identifier":
        return None
    fn_name = _node_text(source_bytes, fn_node)
    if fn_name not in TEST_CALL_NAMES:
        return None

    args_node = call_node.child_by_field_name("arguments")
    if args_node is None:
        return None

    label = ""
    callback_node = None
    for child in args_node.named_children:
        if child.type in {"string", "template_string"} and not label:
            label = _strip_quotes(_node_text(source_bytes, child))
        elif child.type in {"arrow_function", "function_expression", "function"}:
            callback_node = child

    if callback_node is None:
        return None

    line = call_node.start_point.row + 1
    return _sanitize_test_name(label, line), callback_node


def _extract_route_from_call(call_node, source_bytes, enclosing_fn):
    """Detect Express/Fastify/Hono route registrations like app.get('/path', handler)."""
    fn_node = call_node.child_by_field_name("function")
    if fn_node is None or fn_node.type != "member_expression":
        return None

    obj_node = fn_node.child_by_field_name("object")
    prop_node = fn_node.child_by_field_name("property")
    if obj_node is None or prop_node is None:
        return None

    receiver = _node_text(source_bytes, obj_node).split(".")[-1].lower()
    method_name = _node_text(source_bytes, prop_node).lower()
    if method_name not in HTTP_ROUTE_METHODS:
        return None
    if not any(token in receiver for token in ROUTE_RECEIVERS):
        return None

    args_node = call_node.child_by_field_name("arguments")
    if args_node is None or not args_node.named_children:
        return None

    first_arg = args_node.named_children[0]
    if first_arg.type not in {"string", "template_string"}:
        return None
    route_path = _strip_quotes(_node_text(source_bytes, first_arg))
    if not route_path.startswith("/"):
        return None

    handler_name = enclosing_fn or f"<route:{method_name}:{route_path}>"
    for arg in args_node.named_children[1:]:
        if arg.type == "identifier":
            handler_name = _node_text(source_bytes, arg)
            break

    return {
        "function": handler_name,
        "method": method_name.upper(),
        "path": route_path,
        "line": call_node.start_point.row + 1,
    }


def _extract_imports_from_node(node, source_bytes, imports_list, import_details):
    """Extract ES imports, CommonJS requires, and re-exports."""
    if node.type == "import_statement":
        source_node = node.child_by_field_name("source")
        if source_node is None:
            source_node = _child_by_type(node, "string")
        if source_node is None:
            return
        mod = _strip_quotes(_node_text(source_bytes, source_node))
        names = []
        clause = _child_by_type(node, "import_clause")
        if clause is not None:
            for sub in clause.children:
                if sub.type == "identifier":
                    names.extend([_node_text(source_bytes, sub), "default"])
                elif sub.type == "named_imports":
                    for spec in sub.named_children:
                        if spec.type == "import_specifier":
                            orig = spec.child_by_field_name("name") or _child_by_type(
                                spec, "identifier"
                            )
                            alias = spec.child_by_field_name("alias")
                            if orig is not None:
                                names.append(_node_text(source_bytes, orig))
                            if alias is not None:
                                names.append(_node_text(source_bytes, alias))
                elif sub.type == "namespace_import":
                    names.append("*")
        unique_names = sorted(set(names))
        imports_list.append({"module": mod, "names": unique_names})
        import_details.append({
            "kind": "from" if unique_names else "import",
            "module": mod,
            "names": unique_names or ["*"],
            "level": 0,
        })
        return

    if node.type == "export_statement":
        source_node = node.child_by_field_name("source")
        if source_node is not None:
            mod = _strip_quotes(_node_text(source_bytes, source_node))
            names = []
            export_clause = _child_by_type(node, "export_clause")
            if export_clause is not None:
                for spec in export_clause.named_children:
                    orig = spec.child_by_field_name("name") or _child_by_type(spec, "identifier")
                    if orig is not None:
                        names.append(_node_text(source_bytes, orig))
            elif "*" in _node_text(source_bytes, node):
                names.append("*")
            unique_names = sorted(set(names)) or ["*"]
            imports_list.append({"module": mod, "names": unique_names})
            import_details.append({
                "kind": "reexport",
                "module": mod,
                "names": unique_names,
                "level": 0,
            })


def analyze_js_ts(source_code, language="JavaScript", file_path=None):
    """Analyze JS/JSX/TS/TSX source code using Tree-sitter."""
    source_bytes = validate_source_bytes(source_code)
    parser = _get_parser(language)
    tree = parser.parse(source_bytes)

    result = empty_analysis(language=language)
    if file_path:
        result["file_path"] = file_path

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

    def walk(node, current_fn=None, current_class=None):
        if node.type in {"import_statement", "export_statement"}:
            _extract_imports_from_node(node, source_bytes, result["imports"], result["import_details"])

        if node.type in {"function_declaration", "generator_function_declaration"}:
            name_node = node.child_by_field_name("name") or _child_by_type(node, "identifier")
            if name_node is not None:
                fn_name = _node_text(source_bytes, name_node)
                add_function(fn_name, node)
                if fn_name.startswith("test_") or fn_name.startswith("test"):
                    if fn_name.startswith("test_"):
                        test_fn_set.add(fn_name)
                for child in node.children:
                    walk(child, current_fn=fn_name, current_class=current_class)
                return

        if node.type in {"class_declaration", "abstract_class_declaration"}:
            name_node = node.child_by_field_name("name") or _child_by_type(
                node, "type_identifier", "identifier"
            )
            if name_node is not None:
                cls_name = _node_text(source_bytes, name_node)
                body = node.child_by_field_name("body") or _child_by_type(node, "class_body")
                methods = []
                if body is not None:
                    for item in body.named_children:
                        if item.type == "method_definition":
                            m_name_node = item.child_by_field_name("name") or _child_by_type(
                                item, "property_identifier"
                            )
                            if m_name_node is not None:
                                methods.append(_node_text(source_bytes, m_name_node))
                add_class(cls_name, node, methods=methods)

                heritage = _child_by_type(node, "class_heritage")
                if heritage is not None:
                    for sub in heritage.named_children:
                        if sub.type in {"identifier", "type_identifier"}:
                            result["class_inheritance"].append({
                                "class": cls_name,
                                "base": _node_text(source_bytes, sub),
                                "line": node.start_point.row + 1,
                            })
                        elif sub.type == "extends_clause":
                            for t in sub.named_children:
                                if t.type in {"identifier", "type_identifier"}:
                                    result["class_inheritance"].append({
                                        "class": cls_name,
                                        "base": _node_text(source_bytes, t),
                                        "line": node.start_point.row + 1,
                                    })

                for child in node.children:
                    walk(child, current_fn=current_fn, current_class=cls_name)
                return

        if node.type in {"interface_declaration", "type_alias_declaration", "enum_declaration"}:
            name_node = node.child_by_field_name("name") or _child_by_type(
                node, "type_identifier", "identifier"
            )
            if name_node is not None:
                add_class(_node_text(source_bytes, name_node), node, methods=[])

        if node.type == "method_definition":
            name_node = node.child_by_field_name("name") or _child_by_type(
                node, "property_identifier"
            )
            if name_node is not None:
                m_name = _node_text(source_bytes, name_node)
                add_function(m_name, node)
                for child in node.children:
                    walk(child, current_fn=m_name, current_class=current_class)
                return

        if node.type == "variable_declarator":
            name_node = node.child_by_field_name("name")
            value_node = node.child_by_field_name("value")
            if (
                name_node is not None
                and name_node.type == "identifier"
                and value_node is not None
                and value_node.type in {"arrow_function", "function_expression", "function"}
            ):
                fn_name = _node_text(source_bytes, name_node)
                add_function(fn_name, node)
                if fn_name.startswith("test_"):
                    test_fn_set.add(fn_name)
                walk(value_node, current_fn=fn_name, current_class=current_class)
                return

        if node.type == "call_expression":
            # Detect require("./module")
            fn_node = node.child_by_field_name("function")
            if fn_node is not None and fn_node.type == "identifier":
                if _node_text(source_bytes, fn_node) == "require":
                    args_node = node.child_by_field_name("arguments")
                    if args_node is not None and args_node.named_children:
                        first = args_node.named_children[0]
                        if first.type in {"string", "template_string"}:
                            mod = _strip_quotes(_node_text(source_bytes, first))
                            result["imports"].append({"module": mod, "names": []})
                            result["import_details"].append({
                                "kind": "import",
                                "module": mod,
                                "names": ["*"],
                                "level": 0,
                            })

            # Detect test("...", () => { ... }) or it("...", () => { ... })
            test_info = _extract_test_block_name(node, source_bytes)
            if test_info is not None:
                test_name, cb_node = test_info
                add_function(test_name, node)
                test_fn_set.add(test_name)
                walk(cb_node, current_fn=test_name, current_class=current_class)
                return

            # Detect Express/Fastify route handler registration
            route_info = _extract_route_from_call(node, source_bytes, current_fn)
            if route_info is not None:
                result["routes"].append(route_info)
                if current_fn:
                    add_call(current_fn, route_info["function"], route_info["line"])

            # Attribute normal call inside enclosing function
            if fn_node is not None and current_fn:
                if fn_node.type == "identifier":
                    add_call(
                        current_fn,
                        _node_text(source_bytes, fn_node),
                        node.start_point.row + 1,
                    )
                elif fn_node.type == "member_expression":
                    prop = fn_node.child_by_field_name("property")
                    if prop is not None:
                        add_call(
                            current_fn,
                            _node_text(source_bytes, prop),
                            node.start_point.row + 1,
                        )

        if node.type == "new_expression" and current_fn:
            ctor = node.child_by_field_name("constructor")
            if ctor is not None and ctor.type in {"identifier", "type_identifier"}:
                add_call(
                    current_fn,
                    _node_text(source_bytes, ctor),
                    node.start_point.row + 1,
                )

        if node.type in {"jsx_self_closing_element", "jsx_opening_element"} and current_fn:
            tag = node.child_by_field_name("name") or _child_by_type(
                node, "identifier", "member_expression"
            )
            if tag is not None:
                tag_name = _node_text(source_bytes, tag).split(".")[-1]
                # Only treat Capitalized JSX tags as component calls (ignore <div>, <span>)
                if tag_name and tag_name[0].isupper():
                    add_call(current_fn, tag_name, node.start_point.row + 1)

        for child in node.children:
            walk(child, current_fn=current_fn, current_class=current_class)

    walk(tree.root_node)
    result["test_functions"] = sorted(test_fn_set)
    return result
