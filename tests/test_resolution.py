"""The resolution pass as a pure function (no DuckDB)."""

from duckdb_code.extractors.python import UNRESOLVED
from duckdb_code.indexer import _resolve_js_specifier, resolve_edges
from duckdb_code.models import Edge, Node


def _node(kind, qn, path, line=1, language="python"):
    return Node(
        node_id=f"{kind}:{qn}@{path}:{line}",
        kind=kind,
        name=qn.split(".")[-1].split("/")[-1],
        qualified_name=qn,
        path=path,
        start_line=line,
        end_line=line,
        language=language,
    )


def _unresolved(src_id, raw, kind, path):
    return Edge(
        src_id=src_id,
        dst_id=f"{UNRESOLVED}{raw}",
        kind=kind,
        path=path,
        resolution="best_effort",
    )


def _edges_of_kind(edges, kind):
    return [e for e in edges if e.kind == kind]


def test_imported_then_bare_called_name_binds():
    # charge.py defines Charge; billing.py imports it and bare-calls Charge().
    charge_mod = _node("module", "payments.charge", "payments/charge.py")
    charge_cls = _node("class", "payments.charge.Charge", "payments/charge.py", 2)
    billing_mod = _node("module", "payments.billing", "payments/billing.py")
    billing_fn = _node("function", "payments.billing.bill", "payments/billing.py", 2)
    imp = _node(
        "import",
        "payments.billing::import:payments.charge.Charge",
        "payments/billing.py",
    )

    nodes = [charge_mod, charge_cls, billing_mod, billing_fn, imp]
    edges = [
        _unresolved(
            imp.node_id, "payments.charge.Charge", "imports", "payments/billing.py"
        ),
        _unresolved(billing_fn.node_id, "Charge", "calls", "payments/billing.py"),
    ]

    resolved = resolve_edges(nodes, edges)
    calls = _edges_of_kind(resolved, "calls")
    assert len(calls) == 1
    # Phase A bound Charge into by_local, so the bare call resolves exact.
    assert calls[0].dst_id == charge_cls.node_id
    assert calls[0].resolution == "exact"


def test_locally_defined_bare_called_name_binds_via_seed_half():
    mod = _node("module", "m", "m.py")
    helper = _node("function", "m.helper", "m.py", 2)
    caller = _node("function", "m.caller", "m.py", 5)
    nodes = [mod, helper, caller]
    edges = [_unresolved(caller.node_id, "helper", "calls", "m.py")]

    resolved = resolve_edges(nodes, edges)
    calls = _edges_of_kind(resolved, "calls")
    assert len(calls) == 1
    assert calls[0].dst_id == helper.node_id
    assert calls[0].resolution == "exact"


def test_seed_half_is_a_pure_string_test_excluding_methods_and_nested():
    # A method and a nested function have an intervening scope segment, so they
    # are NOT module-local defines; a bare call to them from the module does not
    # resolve exact via by_local (it falls back to a best_effort suffix match).
    mod = _node("module", "m", "m.py")
    cls = _node("class", "m.C", "m.py", 2)
    method = _node("function", "m.C.run", "m.py", 3)
    toplevel = _node("function", "m.run", "m.py", 8)  # same short name "run"
    caller = _node("function", "m.caller", "m.py", 12)
    nodes = [mod, cls, method, toplevel, caller]
    edges = [_unresolved(caller.node_id, "run", "calls", "m.py")]

    resolved = resolve_edges(nodes, edges)
    calls = _edges_of_kind(resolved, "calls")
    # The module-top-level `run` is in the seed half and is a single by_local
    # hit -> exact to it, not to the method.
    assert len(calls) == 1
    assert calls[0].dst_id == toplevel.node_id
    assert calls[0].resolution == "exact"


def test_attribute_tail_suffix_match_is_best_effort_not_exact():
    # fix 5: c.run() in bill resolves the tail `run` by a by_qn suffix match. A
    # same-named method on an unrelated class must yield best_effort edges.
    mod = _node("module", "m", "m.py")
    caller = _node("function", "m.bill", "m.py", 2)
    unrelated_cls = _node("class", "other.Thing", "other.py", 1, "python")
    unrelated_method = _node("function", "other.Thing.run", "other.py", 2)
    nodes = [mod, caller, unrelated_cls, unrelated_method]
    # `run` is NOT a module-local define in m, so by_local misses and the suffix
    # match applies.
    edges = [_unresolved(caller.node_id, "run", "calls", "m.py")]

    resolved = resolve_edges(nodes, edges)
    calls = _edges_of_kind(resolved, "calls")
    assert calls
    assert all(e.resolution == "best_effort" for e in calls)
    assert any(e.dst_id == unrelated_method.node_id for e in calls)


def test_zero_in_set_target_is_dropped_not_fabricated():
    mod = _node("module", "m", "m.py")
    caller = _node("function", "m.caller", "m.py", 2)
    nodes = [mod, caller]
    edges = [_unresolved(caller.node_id, "nonexistent", "calls", "m.py")]
    resolved = resolve_edges(nodes, edges)
    assert _edges_of_kind(resolved, "calls") == []


def test_defines_edges_pass_through_unchanged():
    mod = _node("module", "m", "m.py")
    fn = _node("function", "m.f", "m.py", 2)
    defines = Edge(
        src_id=mod.node_id,
        dst_id=fn.node_id,
        kind="defines",
        path="m.py",
        resolution="exact",
    )
    resolved = resolve_edges([mod, fn], [defines])
    assert resolved == [defines]


def test_phase_b_does_not_mutate_by_local():
    # Resolving a bare reference to a locally-defined name twice from two callers
    # must not grow by_local (no duplicate exact bindings leaking in).
    mod = _node("module", "m", "m.py")
    target = _node("function", "m.target", "m.py", 2)
    a = _node("function", "m.a", "m.py", 5)
    b = _node("function", "m.b", "m.py", 8)
    nodes = [mod, target, a, b]
    edges = [
        _unresolved(a.node_id, "target", "references", "m.py"),
        _unresolved(b.node_id, "target", "references", "m.py"),
    ]
    resolved = resolve_edges(nodes, edges)
    refs = _edges_of_kind(resolved, "references")
    # Each caller yields exactly one exact edge to the single target.
    assert len(refs) == 2
    assert all(e.dst_id == target.node_id for e in refs)
    assert all(e.resolution == "exact" for e in refs)


def test_inherits_resolves_via_by_local_exact():
    mod = _node("module", "m", "m.py")
    base = _node("class", "m.Base", "m.py", 2)
    sub = _node("class", "m.Sub", "m.py", 6)
    nodes = [mod, base, sub]
    edges = [_unresolved(sub.node_id, "Base", "inherits", "m.py")]
    resolved = resolve_edges(nodes, edges)
    inherits = _edges_of_kind(resolved, "inherits")
    assert len(inherits) == 1
    assert inherits[0].dst_id == base.node_id
    assert inherits[0].resolution == "exact"


def test_js_ts_edges_are_always_best_effort():
    mod = _node("module", "web/billing", "web/billing.ts", language="typescript")
    fn = _node(
        "function", "web/billing.bill", "web/billing.ts", 2, language="typescript"
    )
    target = _node(
        "function", "web/billing.helper", "web/billing.ts", 6, language="typescript"
    )
    nodes = [mod, fn, target]
    edges = [_unresolved(fn.node_id, "helper", "calls", "web/billing.ts")]
    resolved = resolve_edges(nodes, edges)
    calls = _edges_of_kind(resolved, "calls")
    assert len(calls) == 1
    assert calls[0].dst_id == target.node_id
    # A single by_local hit, but JS/TS is always best_effort.
    assert calls[0].resolution == "best_effort"


def _mod(qn, path):
    return _node("module", qn, path, language="typescript")


def test_js_specifier_resolver_fixed_order():
    modules = {
        "web/charge": "module:web/charge@web/charge.ts:1",
        "web/util/index": "module:web/util/index@web/util/index.ts:1",
    }
    # ./charge from web/billing.ts resolves to web/charge via the appended-ext.
    hit = _resolve_js_specifier("./charge", "web/billing.ts", modules)
    assert hit == "module:web/charge@web/charge.ts:1"

    # ../util resolves to web/util/index via the index fallback.
    hit = _resolve_js_specifier("./util", "web/billing.ts", modules)
    assert hit == "module:web/util/index@web/util/index.ts:1"

    # A specifier with a known extension resolves by exact (extension stripped).
    hit = _resolve_js_specifier("./charge.ts", "web/billing.ts", modules)
    assert hit == "module:web/charge@web/charge.ts:1"


def test_js_specifier_bare_never_resolves():
    modules = {"web/charge": "module:web/charge@web/charge.ts:1"}
    assert _resolve_js_specifier("react", "web/billing.ts", modules) is None
    assert _resolve_js_specifier("lodash/map", "web/billing.ts", modules) is None


def _page(path, stem):
    # Mirror the real MarkdownExtractor: a page node's qualified_name is the
    # stored POSIX path and its `name` is the file STEM (no extension), the
    # field the indexer derives the title/slug from.
    return Node(
        node_id=f"page:{path}@{path}:1",
        kind="page",
        name=stem,
        qualified_name=path,
        path=path,
        start_line=1,
        end_line=1,
        language="markdown",
    )


def test_markdown_relative_path_links_to_binds_exact():
    # index.md links to guide.md by relative path; the edge binds to the guide
    # page node, resolution exact.
    index = _page("index.md", "index")
    guide = _page("guide.md", "guide")
    nodes = [index, guide]
    edges = [_unresolved(index.node_id, "guide.md", "links_to", "index.md")]

    resolved = resolve_edges(nodes, edges)
    links = _edges_of_kind(resolved, "links_to")
    assert len(links) == 1
    assert links[0].dst_id == guide.node_id
    assert links[0].resolution == "exact"


def test_markdown_relative_path_normalizes_dotdot():
    # docs/guide.md links to ../index.md -> index.md at the tree root.
    index = _page("index.md", "index")
    guide = _page("docs/guide.md", "guide")
    nodes = [index, guide]
    edges = [_unresolved(guide.node_id, "../index.md", "links_to", "docs/guide.md")]

    resolved = resolve_edges(nodes, edges)
    links = _edges_of_kind(resolved, "links_to")
    assert len(links) == 1
    assert links[0].dst_id == index.node_id
    assert links[0].resolution == "exact"


def test_markdown_wikilink_title_binds_by_slug_exact_on_single_page():
    # A wikilink [[Guide]] (raw target "Guide") binds to the page whose stem
    # slug matches, exact on a single page.
    index = _page("index.md", "index")
    guide = _page("guide.md", "guide")
    nodes = [index, guide]
    edges = [_unresolved(index.node_id, "Guide", "links_to", "index.md")]

    resolved = resolve_edges(nodes, edges)
    links = _edges_of_kind(resolved, "links_to")
    assert len(links) == 1
    assert links[0].dst_id == guide.node_id
    assert links[0].resolution == "exact"


def test_markdown_wikilink_best_effort_when_two_pages_share_a_title():
    # Two pages in different folders share the stem "guide"; a wikilink binds to
    # both, best_effort.
    index = _page("index.md", "index")
    guide_a = _page("a/guide.md", "guide")
    guide_b = _page("b/guide.md", "guide")
    nodes = [index, guide_a, guide_b]
    edges = [_unresolved(index.node_id, "Guide", "links_to", "index.md")]

    resolved = resolve_edges(nodes, edges)
    links = _edges_of_kind(resolved, "links_to")
    assert len(links) == 2
    assert {e.dst_id for e in links} == {guide_a.node_id, guide_b.node_id}
    assert all(e.resolution == "best_effort" for e in links)


def test_markdown_external_url_target_is_dropped():
    index = _page("index.md", "index")
    nodes = [index]
    edges = [
        _unresolved(index.node_id, "https://example.com", "links_to", "index.md"),
        _unresolved(index.node_id, "mailto:a@b.co", "links_to", "index.md"),
        _unresolved(index.node_id, "#same-page", "links_to", "index.md"),
    ]
    resolved = resolve_edges(nodes, edges)
    assert _edges_of_kind(resolved, "links_to") == []


def test_markdown_missing_page_path_target_is_dropped():
    index = _page("index.md", "index")
    nodes = [index]
    edges = [_unresolved(index.node_id, "missing.md", "links_to", "index.md")]
    resolved = resolve_edges(nodes, edges)
    assert _edges_of_kind(resolved, "links_to") == []


def test_markdown_embed_binds_to_a_page_and_dangling_is_dropped():
    index = _page("index.md", "index")
    other = _page("other.md", "other")
    nodes = [index, other]
    edges = [
        _unresolved(index.node_id, "other.md", "embeds", "index.md"),
        _unresolved(index.node_id, "assets/arch.png", "embeds", "index.md"),
    ]
    resolved = resolve_edges(nodes, edges)
    embeds = _edges_of_kind(resolved, "embeds")
    assert len(embeds) == 1
    assert embeds[0].dst_id == other.node_id
    assert embeds[0].resolution == "exact"


def _tag(name):
    # Mirror the real MarkdownExtractor's corpus-global tag node: a
    # path-independent id `tag:{name}`, bare-name qualified_name, synthetic
    # empty path / line 0.
    return Node(
        node_id=f"tag:{name}",
        kind="tag",
        name=name,
        qualified_name=name,
        path="",
        start_line=0,
        end_line=0,
        language="markdown",
    )


def test_markdown_tagged_binds_to_its_tag_node_exact():
    index = _page("index.md", "index")
    tag = _tag("architecture")
    nodes = [index, tag]
    edges = [_unresolved(index.node_id, "architecture", "tagged", "index.md")]
    resolved = resolve_edges(nodes, edges)
    tagged = _edges_of_kind(resolved, "tagged")
    assert len(tagged) == 1
    assert tagged[0].dst_id == tag.node_id
    assert tagged[0].resolution == "exact"


def test_markdown_unknown_tag_target_is_dropped():
    index = _page("index.md", "index")
    nodes = [index]
    edges = [_unresolved(index.node_id, "missing", "tagged", "index.md")]
    resolved = resolve_edges(nodes, edges)
    assert _edges_of_kind(resolved, "tagged") == []


def test_markdown_tagged_never_binds_to_a_code_node():
    # A code node whose name coincidentally equals a tag name must not capture a
    # tagged edge (domain isolation): with no tag node present, it is dropped.
    index = _page("index.md", "index")
    code_fn = _node("function", "architecture", "m.py", 2, language="python")
    nodes = [index, code_fn]
    edges = [_unresolved(index.node_id, "architecture", "tagged", "index.md")]
    resolved = resolve_edges(nodes, edges)
    assert _edges_of_kind(resolved, "tagged") == []


def test_markdown_link_never_binds_to_a_code_node():
    # A code function whose qualified_name coincidentally equals the link raw
    # target must NOT capture a markdown links_to edge (domain isolation).
    index = _page("guide.md", "guide")
    code_mod = _node("module", "guide", "guide.py", language="python")
    code_fn = _node("function", "guide.md", "guide.py", 2, language="python")
    nodes = [index, code_mod, code_fn]
    # No page named "guide.md" other than the source itself; the raw target
    # "guide.md" is a path that matches no OTHER page, so the edge is dropped —
    # it must never bind to code_fn even though its qualified_name is "guide.md".
    edges = [_unresolved(index.node_id, "guide.md", "links_to", "guide.md")]

    resolved = resolve_edges(nodes, edges)
    links = _edges_of_kind(resolved, "links_to")
    # Binds to the page itself (same stored path) — a page node, never the code
    # function — and in this corpus the only page at guide.md is the source.
    assert all(node_kind_of(nodes, e.dst_id) == "page" for e in links)
    assert code_fn.node_id not in {e.dst_id for e in links}


def test_code_edge_never_binds_to_a_page_node():
    # A python call whose bare name equals a page stem must resolve only through
    # the code symbol tables, never to the page node.
    page = _page("helper.md", "helper")
    mod = _node("module", "m", "m.py", language="python")
    caller = _node("function", "m.caller", "m.py", 2, language="python")
    nodes = [page, mod, caller]
    edges = [_unresolved(caller.node_id, "helper", "calls", "m.py")]
    resolved = resolve_edges(nodes, edges)
    calls = _edges_of_kind(resolved, "calls")
    # No code "helper" exists, so the call is dropped — never captured by the
    # page node whose stem is "helper".
    assert calls == []


def node_kind_of(nodes, node_id):
    for n in nodes:
        if n.node_id == node_id:
            return n.kind
    return None


def _walker_nodes():
    module = _node("module", "m", "m.py")
    base = _node("class", "m.Base", "m.py", 2)
    base_run = _node("function", "m.Base.run", "m.py", 3)
    walker = _node("class", "m.Walker", "m.py", 5)
    walk = _node("function", "m.Walker.walk", "m.py", 6)
    visit = _node("function", "m.Walker.visit", "m.py", 8)
    other = _node("class", "n.Other", "n.py", 2)
    other_visit = _node("function", "n.Other.visit", "n.py", 3)
    other_module = _node("module", "n", "n.py")
    return [
        module,
        base,
        base_run,
        walker,
        walk,
        visit,
        other,
        other_visit,
        other_module,
    ]


def test_self_call_binds_exactly_to_its_own_class_method():
    nodes = _walker_nodes()
    walk = next(n for n in nodes if n.qualified_name == "m.Walker.walk")
    edges = [_unresolved(walk.node_id, "self::m.Walker::visit", "calls", "m.py")]
    calls = _edges_of_kind(resolve_edges(nodes, edges), "calls")
    # Not n.Other.visit, which a bare-name match would also hit.
    assert [(e.dst_id, e.confidence) for e in calls] == [
        ("function:m.Walker.visit@m.py:8", 1.0)
    ]
    assert calls[0].resolution == "exact"


def test_self_call_to_an_inherited_method_falls_back_to_the_name():
    nodes = _walker_nodes()
    walk = next(n for n in nodes if n.qualified_name == "m.Walker.walk")
    edges = [_unresolved(walk.node_id, "self::m.Walker::run", "calls", "m.py")]
    calls = _edges_of_kind(resolve_edges(nodes, edges), "calls")
    # Walker defines no `run`: the name fallback finds Base.run, uniquely.
    assert [(e.dst_id, e.confidence) for e in calls] == [
        ("function:m.Base.run@m.py:3", 0.75)
    ]
    assert calls[0].resolution == "best_effort"


def test_unique_suffix_bind_is_stronger_than_an_ambiguous_one():
    nodes = _walker_nodes()
    walk = next(n for n in nodes if n.qualified_name == "m.Walker.walk")
    edges = [
        _unresolved(walk.node_id, "run", "calls", "m.py"),
        _unresolved(walk.node_id, "attr::visit", "calls", "m.py"),
    ]
    calls = _edges_of_kind(resolve_edges(nodes, edges), "calls")
    confidence_of = {e.dst_id: e.confidence for e in calls}
    assert confidence_of["function:m.Base.run@m.py:3"] == 0.75
    # `x.visit` on an untyped receiver names two methods: both binds stay
    # at the suffix level.
    assert confidence_of["function:m.Walker.visit@m.py:8"] == 0.55
    assert confidence_of["function:n.Other.visit@n.py:3"] == 0.55


def _module_nodes(path, symbols=()):
    """A Python file's file + module nodes (path-derived qns) and symbols."""
    module_qn = path[: -len(".py")].replace("/", ".")
    if module_qn.endswith(".__init__"):
        module_qn = module_qn[: -len(".__init__")]
    nodes = [
        _node("file", path, path),
        _node("module", module_qn, path),
    ]
    for line, (kind, name) in enumerate(symbols, start=2):
        nodes.append(_node(kind, f"{module_qn}.{name}", path, line))
    return nodes


def _import_edge(importer_path, raw, nodes):
    module = next(n for n in nodes if n.kind == "module" and n.path == importer_path)
    imp = _node("import", f"{module.qualified_name}::import:{raw}", importer_path)
    nodes.append(imp)
    return imp, _unresolved(imp.node_id, raw, "imports", importer_path)


def _two_repositories():
    """Repos `a` (src layout) and `b` (flat), both with a `tests` package."""
    nodes = [
        *_module_nodes("a/src/pkg/__init__.py"),
        *_module_nodes("a/src/pkg/store.py", [("class", "Store")]),
        *_module_nodes("a/tests/__init__.py"),
        *_module_nodes("a/tests/test_indexer.py", [("function", "helper")]),
        *_module_nodes("a/tests/test_store.py"),
        *_module_nodes("a/scripts/tool.py", [("function", "run")]),
        *_module_nodes("b/lib/__init__.py"),
        *_module_nodes("b/lib/config.py", [("class", "Settings")]),
        *_module_nodes("b/lib/app.py"),
        *_module_nodes("b/tests/__init__.py"),
        *_module_nodes("b/tests/test_indexer.py", [("function", "helper")]),
        *_module_nodes("b/tests/test_app.py"),
    ]
    return nodes, ["a", "b"]


def _bound(nodes, edge, repositories):
    resolved = _edges_of_kind(resolve_edges(nodes, [edge], repositories), "imports")
    return [(e.dst_id, e.confidence) for e in resolved]


def test_src_and_flat_layout_imports_bind_by_import_name():
    nodes, repos = _two_repositories()
    _imp, src_edge = _import_edge("a/tests/test_store.py", "pkg.store.Store", nodes)
    _imp, flat_edge = _import_edge("b/lib/app.py", "lib.config.Settings", nodes)
    assert _bound(nodes, src_edge, repos) == [
        ("class:a.src.pkg.store.Store@a/src/pkg/store.py:2", 0.95)
    ]
    assert _bound(nodes, flat_edge, repos) == [
        ("class:b.lib.config.Settings@b/lib/config.py:2", 0.95)
    ]


def test_same_import_name_binds_within_the_importing_repository():
    nodes, repos = _two_repositories()
    raw = "tests.test_indexer.helper"
    _imp, from_a = _import_edge("a/tests/test_store.py", raw, nodes)
    _imp, from_b = _import_edge("b/tests/test_app.py", raw, nodes)
    assert _bound(nodes, from_a, repos) == [
        ("function:a.tests.test_indexer.helper@a/tests/test_indexer.py:2", 0.95)
    ]
    assert _bound(nodes, from_b, repos) == [
        ("function:b.tests.test_indexer.helper@b/tests/test_indexer.py:2", 0.95)
    ]


def test_import_with_no_module_in_its_repository_binds_across():
    nodes, repos = _two_repositories()
    _imp, edge = _import_edge("b/lib/app.py", "pkg.store.Store", nodes)
    assert _bound(nodes, edge, repos) == [
        ("class:a.src.pkg.store.Store@a/src/pkg/store.py:2", 0.95)
    ]


def test_module_outside_any_package_imports_by_its_stem():
    nodes, repos = _two_repositories()
    _imp, edge = _import_edge("a/tests/test_store.py", "tool.run", nodes)
    assert _bound(nodes, edge, repos) == [
        ("function:a.scripts.tool.run@a/scripts/tool.py:2", 0.95)
    ]


def test_import_of_a_name_that_is_not_a_node_binds_to_its_module():
    # `from pkg import VERSION`: a constant or re-export, not an indexed node.
    nodes, repos = _two_repositories()
    _imp, edge = _import_edge("a/tests/test_store.py", "pkg.VERSION", nodes)
    assert _bound(nodes, edge, repos) == [
        ("module:a.src.pkg@a/src/pkg/__init__.py:1", 0.95)
    ]


def test_relative_import_resolves_against_the_importing_package():
    nodes, repos = _two_repositories()
    _imp, edge = _import_edge("b/lib/app.py", ".config.Settings", nodes)
    assert _bound(nodes, edge, repos) == [
        ("class:b.lib.config.Settings@b/lib/config.py:2", 0.95)
    ]


def test_bound_import_lets_a_bare_call_bind_through_the_local_name():
    nodes, repos = _two_repositories()
    _imp, edge = _import_edge("b/lib/app.py", "lib.config.Settings", nodes)
    caller = _node("function", "b.lib.app.main", "b/lib/app.py", 5)
    nodes.append(caller)
    call = _unresolved(caller.node_id, "Settings", "calls", "b/lib/app.py")
    calls = _edges_of_kind(resolve_edges(nodes, [edge, call], repos), "calls")
    assert [(e.dst_id, e.confidence) for e in calls] == [
        ("class:b.lib.config.Settings@b/lib/config.py:2", 0.90)
    ]


def _typed_world():
    """CodeStore(Base) in pkg.store, Base.report in pkg.base, a caller in app."""
    nodes = [
        _node("module", "pkg.base", "pkg/base.py"),
        _node("class", "pkg.base.Base", "pkg/base.py", 2),
        _node("function", "pkg.base.Base.report", "pkg/base.py", 3),
        _node("module", "pkg.store", "pkg/store.py"),
        _node("class", "pkg.store.CodeStore", "pkg/store.py", 2),
        _node("function", "pkg.store.CodeStore.close", "pkg/store.py", 3),
        _node("module", "pkg.util", "pkg/util.py"),
        _node("function", "pkg.util.helper", "pkg/util.py", 2),
        _node("function", "pkg.util.loads", "pkg/util.py", 4),
        _node("module", "pkg.a", "pkg/a.py"),
        _node("function", "pkg.a.dumps", "pkg/a.py", 2),
        _node("function", "pkg.a.visit", "pkg/a.py", 3),
        _node("module", "pkg.b", "pkg/b.py"),
        _node("function", "pkg.b.dumps", "pkg/b.py", 2),
        _node("function", "pkg.b.visit", "pkg/b.py", 3),
        _node("module", "app", "app.py"),
        _node("function", "app.run", "app.py", 5),
    ]
    store_import = _node("import", "pkg.store::import:pkg.base.Base", "pkg/store.py")
    app_store = _node("import", "app::import:pkg.store.CodeStore", "app.py")
    app_util = _node("import", "app::import:pkg.util", "app.py")
    nodes += [store_import, app_store, app_util]
    edges = [
        _unresolved(store_import.node_id, "pkg.base.Base", "imports", "pkg/store.py"),
        _unresolved(app_store.node_id, "pkg.store.CodeStore", "imports", "app.py"),
        _unresolved(app_util.node_id, "pkg.util", "imports", "app.py"),
        _unresolved(
            "class:pkg.store.CodeStore@pkg/store.py:2",
            "Base",
            "inherits",
            "pkg/store.py",
        ),
    ]
    return nodes, edges


def _calls_from_run(raws):
    nodes, edges = _typed_world()
    run = "function:app.run@app.py:5"
    edges += [_unresolved(run, raw, "calls", "app.py") for raw in raws]
    resolved = _edges_of_kind(resolve_edges(nodes, edges), "calls")
    return sorted(
        (e.dst_id.split("@")[0].split(":", 1)[1], e.confidence) for e in resolved
    )


def test_typed_call_binds_to_the_class_member():
    assert _calls_from_run(["type::i::CodeStore::close"]) == [
        ("pkg.store.CodeStore.close", 0.90)
    ]


def test_typed_call_binds_to_an_inherited_member_resolved_in_the_same_pass():
    assert _calls_from_run(["type::i::CodeStore::report"]) == [
        ("pkg.base.Base.report", 0.90)
    ]


def test_module_receiver_binds_through_the_import():
    assert _calls_from_run(["type::i::util::helper"]) == [("pkg.util.helper", 0.95)]


def test_external_import_receiver_keeps_only_a_unique_name():
    # `json` is not in the index: two `dumps` are a guess, dropped; one
    # `loads` stays as a unique-name bind.
    assert _calls_from_run(["type::i::json::dumps"]) == []
    assert _calls_from_run(["type::i::json::loads"]) == [("pkg.util.loads", 0.75)]


def test_bare_name_with_several_candidates_is_not_guessed():
    assert _calls_from_run(["visit"]) == []
    assert _calls_from_run(["helper"]) == [("pkg.util.helper", 0.75)]


def test_attribute_guess_still_binds_by_shared_name():
    assert _calls_from_run(["attr::visit"]) == [
        ("pkg.a.visit", 0.55),
        ("pkg.b.visit", 0.55),
    ]


def test_attribute_guess_stays_in_the_callers_repository():
    nodes = [
        _node("module", "a.m", "a/m.py"),
        _node("function", "a.m.caller", "a/m.py", 2),
        _node("function", "a.m.Local.close", "a/m.py", 5),
        _node("module", "b.n", "b/n.py"),
        _node("function", "b.n.Other.close", "b/n.py", 3),
        _node("function", "b.n.Third.close", "b/n.py", 6),
    ]
    edges = [
        _unresolved("function:a.m.caller@a/m.py:2", "attr::close", "calls", "a/m.py")
    ]
    calls = _edges_of_kind(resolve_edges(nodes, edges, ["a", "b"]), "calls")
    assert [(e.dst_id, e.confidence) for e in calls] == [
        ("function:a.m.Local.close@a/m.py:5", 0.55)
    ]


def test_a_name_imported_twice_to_one_target_is_not_ambiguous():
    # `from pkg.store import CodeStore` at the top and again in a function.
    nodes, edges = _typed_world()
    again = _node("import", "app::import:pkg.store.CodeStore", "app.py", 6)
    nodes.append(again)
    edges.append(_unresolved(again.node_id, "pkg.store.CodeStore", "imports", "app.py"))
    edges.append(
        _unresolved("function:app.run@app.py:5", "CodeStore", "calls", "app.py")
    )
    calls = _edges_of_kind(resolve_edges(nodes, edges), "calls")
    assert [(e.dst_id, e.confidence) for e in calls] == [
        ("class:pkg.store.CodeStore@pkg/store.py:2", 0.90)
    ]


def _matlab_node(kind, qn, path, line=1):
    return _node(kind, qn, path, line, language="matlab")


def _matlab_resolve(nodes, edges):
    return resolve_edges(nodes, edges)


def _matlab_targets(resolved, kind="calls"):
    return {(e.src_id, e.dst_id, e.resolution) for e in _edges_of_kind(resolved, kind)}


def test_matlab_local_function_binds_in_its_module():
    mod = _matlab_node("module", "top", "top.m")
    main = _matlab_node("function", "top.top", "top.m")
    local = _matlab_node("function", "top.twice", "top.m", 6)
    edges = [_unresolved(main.node_id, "twice", "calls", "top.m")]
    resolved = _matlab_resolve([mod, main, local], edges)
    calls = _edges_of_kind(resolved, "calls")
    assert [(e.dst_id, e.confidence) for e in calls] == [(local.node_id, 0.90)]


def test_matlab_file_stem_binds_across_files_by_unique_name():
    helper_mod = _matlab_node("module", "helper_log", "helper_log.m")
    helper = _matlab_node("function", "helper_log.helper_log", "helper_log.m")
    run_mod = _matlab_node("module", "run", "run.m")
    edges = [_unresolved(run_mod.node_id, "helper_log", "calls", "run.m")]
    resolved = _matlab_resolve([helper_mod, helper, run_mod], edges)
    calls = _edges_of_kind(resolved, "calls")
    # The module of the same name is not a target; only the function is.
    assert [(e.dst_id, e.confidence) for e in calls] == [(helper.node_id, 0.75)]


def test_matlab_constructor_call_and_base_bind_to_the_class():
    animal_mod = _matlab_node("module", "Animal", "Animal.m")
    animal = _matlab_node("class", "Animal.Animal", "Animal.m")
    ctor = _matlab_node("function", "Animal.Animal.Animal", "Animal.m", 7)
    dog_mod = _matlab_node("module", "Dog", "Dog.m")
    dog = _matlab_node("class", "Dog.Dog", "Dog.m")
    run_mod = _matlab_node("module", "run", "run.m")
    nodes = [animal_mod, animal, ctor, dog_mod, dog, run_mod]
    edges = [
        _unresolved(dog.node_id, "Animal", "inherits", "Dog.m"),
        _unresolved(run_mod.node_id, "Animal", "calls", "run.m"),
    ]
    resolved = _matlab_resolve(nodes, edges)
    assert {e.dst_id for e in _edges_of_kind(resolved, "inherits")} == {animal.node_id}
    assert {e.dst_id for e in _edges_of_kind(resolved, "calls")} == {animal.node_id}


def test_matlab_package_call_binds_through_the_plus_folder():
    area_mod = _matlab_node("module", "proj.geo.area", "proj/+geo/area.m")
    area = _matlab_node("function", "proj.geo.area.area", "proj/+geo/area.m")
    other = _matlab_node("function", "proj.misc.area.area", "proj/+misc/area.m")
    run_mod = _matlab_node("module", "run", "run.m")
    edges = [_unresolved(run_mod.node_id, "mpkg::geo.area", "calls", "run.m")]
    resolved = _matlab_resolve([area_mod, area, other, run_mod], edges)
    calls = _edges_of_kind(resolved, "calls")
    assert [(e.dst_id, e.confidence) for e in calls] == [(area.node_id, 0.95)]


def test_matlab_class_scope_call_binds_to_the_method():
    cls = _matlab_node("class", "Shape.Shape.Shape", "@Shape/Shape.m")
    method = _matlab_node("function", "Shape.Shape.Shape.create", "@Shape/Shape.m", 5)
    run_mod = _matlab_node("module", "run", "run.m")
    edges = [_unresolved(run_mod.node_id, "mpkg::Shape.create", "calls", "run.m")]
    resolved = _matlab_resolve([cls, method, run_mod], edges)
    assert [e.dst_id for e in _edges_of_kind(resolved, "calls")] == [method.node_id]


def test_matlab_member_call_binds_a_unique_method():
    method = _matlab_node("function", "Animal.Animal.speak", "Animal.m", 10)
    run_mod = _matlab_node("module", "run", "run.m")
    edges = [_unresolved(run_mod.node_id, "attr::speak", "calls", "run.m")]
    resolved = _matlab_resolve([method, run_mod], edges)
    calls = _edges_of_kind(resolved, "calls")
    assert [(e.dst_id, e.confidence) for e in calls] == [(method.node_id, 0.75)]


def test_matlab_unresolved_name_is_dropped():
    run_mod = _matlab_node("module", "run", "run.m")
    edges = [
        _unresolved(run_mod.node_id, "fprintf", "calls", "run.m"),
        _unresolved(run_mod.node_id, "mpkg::nothing.here", "calls", "run.m"),
    ]
    assert _edges_of_kind(_matlab_resolve([run_mod], edges), "calls") == []
