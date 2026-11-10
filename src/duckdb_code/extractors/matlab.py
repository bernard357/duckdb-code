"""The MATLAB extractor.

Parses one ``.m`` file with the ``tree-sitter`` ``matlab`` grammar shipped by
``tree-sitter-language-pack`` and emits the file's ``file``/``module``/
``class``/``function`` nodes, its intra-file ``defines`` edges (always
``exact``), and *unresolved* ``inherits``/``calls``/``references`` edges. As
for the other extractors, an unresolved edge carries its raw target in
``dst_id`` and the indexer binds it against the cross-file symbol table.

Node-type names below were observed on the installed grammar pack:
``source_file``, ``function_definition`` (optional ``function_output``, a name
``identifier``, ``function_arguments``, ``comment``, ``block``),
``class_definition`` (name ``identifier``, ``superclasses`` of
``property_name``, ``methods``, ``properties``), ``function_call`` (callee
``identifier``, ``arguments``, or a ``superclass`` for ``obj@Base(...)``),
``field_expression`` (object, then an ``identifier`` or a ``function_call``),
``handle_operator`` (``@name``), ``assignment``, ``for_statement``.

MATLAB has no import statements: a call binds through the path. The module
qualified name is path-derived with the ``+pkg`` and ``@Class`` markers
dropped, the main function of ``helper.m`` is ``<module>.helper`` and a local
function is ``<module>.<name>``, so the module-local lookup of the resolver
binds a same-file call. The grammar reports ``A(1)`` and ``f(1)`` alike, so a
name bound in the enclosing function (parameter, output, assignment target) is
never a call; the edges that remain are best-effort. ``eval``, ``feval``,
``str2func`` and command syntax are not resolved.
"""

from pathlib import PurePosixPath

from duckdb_code.extractors.base import Extraction
from duckdb_code.extractors.python import UNRESOLVED, attr_target
from duckdb_code.models import Edge, Node

# Raw-target marker for ``pkg.sub.name(...)`` where the head is not a local
# variable: ``mpkg::<dotted name>``. The resolver matches it against the
# ``+pkg`` folders and ``@Class`` scopes of the index.
PACKAGE_TARGET = "mpkg::"

_DOCSTRING_CHARS = 300


def package_target(dotted: str) -> str:
    """The raw target of a dotted MATLAB name such as ``geo.area``."""
    return f"{PACKAGE_TARGET}{dotted}"


def split_package_target(raw: str) -> str | None:
    """Return the dotted name of a :func:`package_target` raw, else None."""
    return raw[len(PACKAGE_TARGET) :] if raw.startswith(PACKAGE_TARGET) else None


def _module_qn(path: str) -> str:
    """The module qualified name of a stored POSIX path.

    The extension is dropped and separators become dots; the ``+`` of a package
    folder and the ``@`` of a class folder are dropped:
    ``+geo/area.m`` -> ``geo.area``; ``@Shape/perimeter.m`` -> ``Shape.perimeter``.
    """
    pure = PurePosixPath(path)
    parts = [*pure.parts[:-1], pure.stem]
    return ".".join(p.lstrip("+@") for p in parts)


def _node_id(kind: str, qualified_name: str, path: str, start_line: int) -> str:
    return f"{kind}:{qualified_name}@{path}:{start_line}"


class MatlabExtractor:
    """Extract graph nodes and edges from a single MATLAB source file."""

    @property
    def language(self) -> str:
        return "matlab"

    def extract(self, text: str, path: str) -> Extraction:
        from tree_sitter_language_pack import get_parser

        parser = get_parser("matlab")
        tree = parser.parse(text.encode("utf-8"))
        builder = _MatlabBuilder(path)
        builder.run(tree.root_node)
        return Extraction(
            nodes=builder.nodes, edges=builder.edges, docstrings=builder.docstrings
        )


class _MatlabBuilder:
    """Single-pass walk collecting nodes and unresolved edges for one file."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.module_qn = _module_qn(path)
        self.nodes: list[Node] = []
        self.edges: list[Edge] = []
        self.docstrings: dict[str, str] = {}
        self._seen_edges: set[tuple[str, str, str]] = set()
        self._module_id = ""

    # -- helpers ---------------------------------------------------------

    @staticmethod
    def _text(node) -> str:
        return node.text.decode("utf-8", "replace")

    @staticmethod
    def _lines(node) -> tuple[int, int]:
        return node.start_point[0] + 1, node.end_point[0] + 1

    def _add_node(self, kind: str, name: str, qualified_name: str, node) -> str:
        start, end = self._lines(node)
        node_id = _node_id(kind, qualified_name, self.path, start)
        self.nodes.append(
            Node(
                node_id=node_id,
                kind=kind,
                name=name,
                qualified_name=qualified_name,
                path=self.path,
                start_line=start,
                end_line=end,
                language="matlab",
            )
        )
        return node_id

    def _add_defines(self, src_id: str, dst_id: str) -> None:
        self.edges.append(
            Edge(
                src_id=src_id,
                dst_id=dst_id,
                kind="defines",
                path=self.path,
                resolution="exact",
            )
        )

    def _add_unresolved(self, src_id: str, raw_target: str, kind: str) -> None:
        key = (src_id, raw_target, kind)
        if key in self._seen_edges:
            return
        self._seen_edges.add(key)
        self.edges.append(
            Edge(
                src_id=src_id,
                dst_id=f"{UNRESOLVED}{raw_target}",
                kind=kind,
                path=self.path,
                resolution="best_effort",
            )
        )

    def _record_docstring(self, node_id: str, definition) -> None:
        """Keep the first comment of a definition as its docstring."""
        for child in definition.named_children:
            if child.type == "comment":
                text = " ".join(self._text(child).lstrip("%").split())
                if text:
                    self.docstrings[node_id] = text[:_DOCSTRING_CHARS]
                return
            if child.type == "block":
                return

    # -- traversal -------------------------------------------------------

    def run(self, root) -> None:
        start, end = self._lines(root)
        file_id = _node_id("file", self.path, self.path, start)
        self.nodes.append(
            Node(
                node_id=file_id,
                kind="file",
                name=PurePosixPath(self.path).name,
                qualified_name=self.path,
                path=self.path,
                start_line=start,
                end_line=end,
                language="matlab",
            )
        )
        self._module_id = self._add_node(
            "module", self.module_qn or self.path, self.module_qn, root
        )
        self._add_defines(file_id, self._module_id)
        script_bound = self._assigned(root)
        for child in root.named_children:
            if child.type == "function_definition":
                self._function(child, self.module_qn, self._module_id)
            elif child.type == "class_definition":
                self._class(child)
            else:
                self._calls(child, self._module_id, script_bound)

    def _class(self, node) -> None:
        name_node = self._name_of(node)
        if name_node is None:
            return
        name = self._text(name_node)
        qn = f"{self.module_qn}.{name}" if self.module_qn else name
        class_id = self._add_node("class", name, qn, node)
        self._add_defines(self._module_id, class_id)
        self._record_docstring(class_id, node)
        for child in node.named_children:
            if child.type == "superclasses":
                for base in child.named_children:
                    tail = self._last_identifier(base)
                    if tail:
                        self._add_unresolved(class_id, tail, "inherits")
            elif child.type == "methods":
                for method in child.named_children:
                    if method.type == "function_definition":
                        self._function(method, qn, class_id)

    def _function(self, node, scope_qn: str, container_id: str) -> None:
        name_node = self._name_of(node)
        if name_node is None:
            return
        name = self._text(name_node)
        qn = f"{scope_qn}.{name}" if scope_qn else name
        func_id = self._add_node("function", name, qn, node)
        self._add_defines(container_id, func_id)
        self._record_docstring(func_id, node)
        bound: set[str] = set()
        body = None
        for child in node.named_children:
            if child.type in ("function_arguments", "function_output"):
                bound.update(self._identifiers(child))
            elif child.type == "block":
                body = child
        if body is None:
            return
        bound |= self._assigned(body)
        for statement in body.named_children:
            if statement.type == "function_definition":
                self._function(statement, qn, func_id)
            else:
                self._calls(statement, func_id, bound)

    def _name_of(self, node):
        """The name identifier of a function or class definition."""
        named = node.child_by_field_name("name")
        if named is not None:
            return named
        for child in node.named_children:
            if child.type == "identifier":
                return child
        return None

    def _last_identifier(self, node) -> str:
        """The last identifier of a dotted name (``matlab.unittest.TestCase``)."""
        found = [c for c in node.named_children if c.type == "identifier"]
        if found:
            return self._text(found[-1])
        return self._text(node) if node.type == "identifier" else ""

    def _identifiers(self, node) -> set[str]:
        """Every identifier below ``node``."""
        names: set[str] = set()
        stack = [node]
        while stack:
            current = stack.pop()
            if current.type == "identifier":
                names.add(self._text(current))
            stack.extend(current.named_children)
        return names

    def _assigned(self, scope) -> set[str]:
        """Names assigned in a scope: assignment targets and loop variables.

        Nested function and class definitions open their own scope.
        """
        names: set[str] = set()
        stack = list(scope.named_children)
        while stack:
            node = stack.pop()
            if node.type in ("function_definition", "class_definition"):
                continue
            if node.type == "assignment":
                left = node.child_by_field_name("left")
                if left is None and node.named_children:
                    left = node.named_children[0]
                if left is not None:
                    names.update(self._targets(left))
            elif node.type == "for_statement":
                first = node.named_children[0] if node.named_children else None
                if first is not None and first.type == "identifier":
                    names.add(self._text(first))
            stack.extend(node.named_children)
        return names

    def _targets(self, left) -> set[str]:
        """The variables an assignment target binds (``x``, ``x(2)``, ``[a,b]``)."""
        if left.type == "identifier":
            return {self._text(left)}
        if left.type in ("function_call", "field_expression"):
            head = left
            while head.type in ("function_call", "field_expression"):
                if not head.named_children:
                    return set()
                head = head.named_children[0]
            return {self._text(head)} if head.type == "identifier" else set()
        return self._identifiers(left)

    # -- calls and references --------------------------------------------

    def _calls(self, node, src_id: str, bound: set[str]) -> None:
        kind = node.type
        if kind == "function_call":
            self._call(node, src_id, bound)
        elif kind == "field_expression":
            self._field(node, src_id, bound)
        elif kind == "handle_operator":
            for child in node.named_children:
                if child.type == "identifier" and self._text(child) not in bound:
                    self._add_unresolved(src_id, self._text(child), "references")
        elif kind in ("function_definition", "class_definition"):
            return
        else:
            for child in node.named_children:
                self._calls(child, src_id, bound)

    def _call(self, node, src_id: str, bound: set[str]) -> None:
        named = node.named_children
        callee = named[0] if named else None
        if callee is not None and callee.type == "identifier":
            superclass = next((c for c in named if c.type == "superclass"), None)
            if superclass is not None:
                # ``obj@Base(args)`` calls the constructor of ``Base``.
                tail = self._last_identifier(superclass)
                if tail:
                    self._add_unresolved(src_id, tail, "calls")
            elif self._text(callee) not in bound:
                self._add_unresolved(src_id, self._text(callee), "calls")
        for child in named:
            if child.type == "arguments":
                self._calls(child, src_id, bound)

    def _flatten(self, node, names: list[str], args: list) -> bool | None:
        """Collect the identifiers of a ``a.b.f(x)`` chain into ``names``.

        Returns True when the chain ends in a call, False when it ends in a
        field, None when it holds anything else (a dynamic field, a matrix).
        """
        if node.type == "identifier":
            names.append(self._text(node))
            return False
        if node.type == "function_call":
            named = node.named_children
            if not named or named[0].type != "identifier":
                return None
            names.append(self._text(named[0]))
            args.extend(c for c in named if c.type == "arguments")
            return True
        if node.type == "field_expression":
            ends_in_call: bool | None = False
            for child in node.named_children:
                ends_in_call = self._flatten(child, names, args)
                if ends_in_call is None:
                    return None
            return ends_in_call
        return None

    def _field(self, node, src_id: str, bound: set[str]) -> None:
        names: list[str] = []
        args: list = []
        ends_in_call = self._flatten(node, names, args)
        if ends_in_call is None or len(names) < 2:
            for child in node.named_children:
                self._calls(child, src_id, bound)
            return
        head, tail = names[0], names[-1]
        if head in bound:
            # ``obj.method(...)``: a member of a value of unknown class.
            if ends_in_call:
                self._add_unresolved(src_id, attr_target(tail), "calls")
        else:
            kind = "calls" if ends_in_call else "references"
            self._add_unresolved(src_id, package_target(".".join(names)), kind)
        for argument in args:
            self._calls(argument, src_id, bound)
