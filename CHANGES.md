# Changelog

All notable changes to `duckdb-code` are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/), and the project version is
tag-driven: the released version comes from the git `vYYMMDD` tag via hatch-vcs.

## Unreleased

### Added

- __MATLAB code is indexed.__ Every `.m` file becomes `file`, `module`, `class`
  and `function` nodes with `defines`, `inherits`, `calls` and `references`
  edges, using the grammar already shipped by `tree-sitter-language-pack`.
  Calls bind by file name, `+pkg` and `@Class` folder, or a name that is unique
  in the index; `*Test.m` files count as tests for `related_tests`. Simulink,
  Live Scripts, `eval`/`feval` and `import` statements are not followed (#47).

### Changed

- __Calls bind through their receiver, and shared-name guesses drop by
  two-thirds.__ A method call on a constructed or annotated local
  (`store = CodeStore(...)`, `s: CodeStore`), on `self`, or on an imported
  module binds to that class's, base's, or module's member at 0.90 or 0.95,
  instead of every same-named symbol at 0.55. A bare name with no local
  binding binds only when unique in the index, and a guess on an untyped
  attribute stays within the caller's repository when it can. Guess edges fall
  by 68% on a 46,222-file codebase (7.4 to 4.4 million edges, a full index
  about a quarter faster) and 73% on `~/Public`, and `impact` reaches fewer
  unrelated symbols (#46).

### Fixed

- __Keyword-argument names are no longer references.__ `f(url=x)` bound `url`
  to every symbol named `url`; only the argument's value is read now (#46).
- __A name imported twice is not ambiguous.__ Importing the same name at the
  top of a module and again in a function, or a name shared with import
  nodes, no longer lowers a unique bind to a guess (#46).

Rebuild existing indexes with `duckdb-code index <folder> --rebuild`.

## v261103

A scale and accuracy release: indexing goes parallel and its whole-graph passes
twice as fast, so a 46,222-file workspace indexes in about two minutes instead of
five and a half, with the same graph, and `history` reports real co-change counts,
Markdown included. Rebuild existing indexes with
`duckdb-code index <folder> --rebuild`.

### Added

- __Kilo Code benchmark results.__ The full matrix on 261102.221350 (66
  sessions) shows `duckdb-code` cutting median context by 52% and latency by
  40% on structural questions, with every arm B answer correct; the per-run
  metrics are in `fixtures/benchmarks/kilo-results-261102.csv` and the
  analysis in the performance workbook (#37).

### Changed

- __Files are extracted in parallel.__ From 500 files on, the indexer parses
  files across a pool of processes, one per core up to eight, and merges them
  in walk order, so the graph is identical to a sequential run.
  `DUCKDB_CODE_WORKERS` sets the pool size, and `1` keeps it sequential. A full
  index of `~/Public` drops from 31 s to 18 s, and of a 46,222-file workspace of
  home-assistant/core, microsoft/vscode, and apache/airflow from 333 s to
  241 s (#43).
- __Large graphs index about twice as fast.__ Test edges decide whether a
  file is a test once per path instead of once per edge, PageRank runs over
  numpy arrays, nodes and edges are built with pydantic's compiled validation
  instead of the slower pure-Python `model_construct`, and an index build
  runs with Python's cyclic garbage collector paused, collecting once at the
  end. On the 46,222-file workspace a full index drops from 241–273 s to
  123–128 s, and on `~/Public` from 18 s to 15 s, with the same stored graph
  (#45).

### Fixed

- __`history` reports real co-change counts, Markdown included.__
  `together_count` was a scaled guess, the pair's coupling normalized by the
  strongest pair in the whole index times the file's churn, so on `~/Public`
  it said `models.py` changed with `store.py` in 19 of 19 commits where git
  says 14. It is now the number of mined commits the two files share, and
  coupling is normalized within each repository. Markdown files, which have a
  `page` node and no `file` node, were left out of commits, churn, and
  co-change altogether; they now take part, so `CHANGES.md` shows up as a
  partner and `history` on a `.md` file returns its commits. Rebuild existing
  indexes with `duckdb-code index <folder> --rebuild` (#44).

## v261102.221350

A performance release: every table of the index is bulk-loaded as numpy
columns, so a full index of `~/Public` takes 31 s instead of 243 s with the
same stored rows.

### Changed

- __Indexing is about eight times faster.__ Every bulk write is loaded as numpy
  columns in one statement instead of row by row through `executemany`, and
  the per-row centrality and churn updates became one `UPDATE … FROM`. A full
  index of `~/Public` (3,976 files, 71,496 nodes, 307,487 edges) drops from
  243 s to 31 s, peak memory from 1,876 MB to 1,714 MB, and the stored rows are
  identical. `numpy` becomes a declared dependency (#42).

## v261102

A precision and multi-repo release: the graph stops treating name guesses as
facts, binds Python imports and mines git history per repository in a
workspace of several repositories, and embeds what each symbol does, all
measured by a new deterministic tool-quality check that now passes every case.
The schema moves from v5 to v7, so rebuild existing indexes with
`duckdb-code index <folder> --rebuild`.

### Added

- __Deterministic tool-quality checks.__ `make quality` runs
  `scripts/check_tool_quality.py`, which calls each MCP tool directly on an
  index of the four public repositories at pinned commits and asserts on the
  JSON it returns: expected symbols and paths, precision, list sizes, and a
  128 KB byte budget per response. The eleven cases in
  `fixtures/benchmarks/tool-checks.yaml` follow the Kilo Code benchmark
  questions, plus an import-binding case and an `impact` size case. Known gaps
  are marked `xfail` with their issue and reported as FIXED once they pass;
  none is left in this release. The command exits non-zero only on a
  regression or a tool error. `--stdio` calls over the MCP stdio transport,
  and `--offline` uses the hashing embedder (#40).
- __Kilo Code agent-benefit benchmark.__ `scripts/kilo_benchmark.py` runs each
  question of `fixtures/benchmarks/kilo-questions.yaml` in Kilo Code without
  and with `duckdb-code`, reads the session metrics from Kilo Code's database,
  and reports per-question medians; the method is in the performance workbook,
  and the Kilo Code runbook is replaced by a verified setup procedure (#37).

### Fixed

- __`impact` no longer overflows the MCP transport.__ On a high fan-in target
  in a large index, `impact` returned 10,919 affected nodes (11.8 MB) and the
  stdio connection closed. The MCP tool now caps each list at `limit` (default
  50): the nearest affected nodes, the most-affected modules with their full
  counts and their files, the entry points, and the related tests. It reports
  the uncapped `total_*` counts and a `truncated` flag, so the same call
  returns 92 KB. `CodeStore.impact()` and the CLI verb stay unbounded unless
  given `limit` / `--limit` (#40).
- __`impact`, `analytics cycles`, and `related_tests` stop over-reporting.__
  On the pinned public corpus, `impact` on `CodeStore._resolve_target` at
  depth 1 returns its 6 callers instead of 74 nodes, `cycles` reports the one
  genuine cycle instead of five, and `related_tests` on the Markdown chunker
  returns its two test files without the PDF and ranking tests (#39).
  - The Python extractor treats names assigned in a function (assignment,
    `for`, `with … as`, walrus) as bound, like parameters, so a local
    variable no longer references a same-named symbol. An attribute tail is
    still emitted when a local shares its name.
  - `self.method()` in a method binds exactly to the enclosing class's own
    method, falling back to the name for an inherited one.
  - A name match on exactly one symbol in the index is a unique-name bind
    (confidence 0.75); a match shared by several symbols stays at 0.55. Both
    remain `best_effort`.
  - `analytics cycles` uses only binds above 0.55, so a shared-name guess
    (`close`, `embed`) cannot close a cycle.
  - Each `impact` node carries `via_container`, true when it depends only on
    the target's class, module, or file. Direct dependents come first, so the
    MCP `limit` keeps them, and `total_direct` counts them.
  - `related_tests` no longer seeds a file's import nodes, and a test reaching
    a method only by its name counts only if it also reaches the method's
    class.
- __A workspace of several git repositories gets its git signals and its
  imports.__ Indexing a folder that holds repositories without being one, such
  as `~/Public`, used to return no commits, co-change, churn, or diff, and to
  bind almost no Python import (60 of 13,618 there) (#38).
  - The indexer records every git repository holding indexed files (schema
    v6, a `repositories` table) and mines each one's history, so `history`,
    churn, and `analytics hotspots` work across the workspace. On `~/Public`,
    17 repositories add 1.1 s of `git log`.
  - `index_status` lists `repositories` (path, branch, commit, dirty) on such
    a root, and its top-level `dirty` sums them up. A single-repository root
    is unchanged.
  - `context_for_change` diffs each repository and applies `base` to those
    that have the ref.
  - Python imports bind by import name, from the module's topmost
    `__init__.py` package, so a `src/` layout or a repository folder no longer
    hides them, and within the importing file's repository first. `from M
    import N` with no node `N` binds to the module `M`, and relative imports
    resolve against their package. On `~/Public`, 4,652 of 13,721 imports
    bind, including every import of the workspace's own packages.
- __`search` sees what a symbol does, and nested decorated functions are
  symbols.__ On the pinned corpus, the method that fuses two rankings ranked
  111th for a question about the fusion, below its own helpers, and the MCP
  tools registered inside `build_server` were not in the graph at all (#41).
  - A symbol's embedding text adds its Python docstring (whitespace-collapsed,
    capped at 300 characters, kept in a `docstrings` side table, schema v7)
    and the names of what it calls. `VectorStore.query` now ranks first for
    that question, and `find_similar` and the other search cases improve or
    hold.
  - A decorated function defined inside a function, such as an MCP tool or a
    route in an app factory, is extracted as a symbol qualified under its
    enclosing function, with its own calls and references, and a route
    decorator on it emits a route.
  - A decorator named by a bare name (`@cache`, `@_described(server)`) is
    recorded as used by the enclosing scope.

## v261101

A discovery-strings fix: what an MCP client reads before calling any tool now
matches the twelve tools `duckdb-code` actually serves, so agents are routed to
`analytics`, `index_status`, and `context_for_change` and never to the folded
`explain`.

### Fixed

- __MCP discovery strings match the shipped tools.__ The server routing
  instructions now name exactly the twelve MCP tools, grouped by intent (orient,
  assess a change, whole repo, the index itself), adding `analytics`,
  `index_status`, and `context_for_change` and dropping the folded `explain`.
  Tool descriptions no longer point agents to `explain` (follow-ups go to
  `impact` / `context_for_change`), the `report` description lists every node
  and edge kind, the server description mentions semantic search, git signals,
  and freshness, and the path/range claim is scoped to symbols. `analytics.kind`
  is now typed as the four allowed values, so the input schema advertises them
  as an `enum`. Drift tests check the instructions against the registered tools
  and keep every discovery string from naming a non-MCP store method (#36).

## v261031

The first release of the renamed `duckdb-code`: the full LSP-complementary MCP
tool surface over a local DuckDB code graph. Adds the schema v2–v5 data layer
(confidence cascade, index-time analytics, semantic embeddings, `tests` and
git co-change edges, cross-boundary route edges) and twelve MCP tools — search,
find_similar, overview, impact, related_tests, history, links, analytics,
index_status, context_for_change, report, export — with `explain` kept on the
SDK/CLI.

### Added

- __`context_for_change` tool and CLI verb.__ The review/PR primitive: the
  symbols a change touches plus their one-hop dependency neighbourhood. `base`
  selects the diff — omitted diffs the working tree against `HEAD` (uncommitted
  work), a branch/ref name diffs `HEAD` against it. Changed line ranges (parsed
  from `git diff --unified=0` hunk headers, rebased onto the indexed subtree)
  are mapped onto the nodes whose line span overlaps; each neighbour is tagged
  `<kind>:out` (the change depends on it) or `<kind>:in` (it depends on the
  change). Reads git at query time against `meta.root`, degrading to empty
  `changed`/`neighbourhood` when git is unavailable, the root is not a repo, or
  the diff touches nothing indexed. Exposed as `CodeStore.context_for_change()`,
  the `context_for_change` MCP tool, and `duckdb-code context-for-change`. The
  caller-supplied `base` ref is passed to `git diff` after `--end-of-options`
  and a trailing `--`, so a ref beginning with `-` can never be read as a git
  flag.
- __`analytics` tool and CLI verb.__ Whole-repo structural views for planning
  and review, all read from existing index data (no git, no re-parse):
  `cycles` (dependency strongly-connected components over
  imports/calls/inherits/references, via iterative Tarjan), `clusters` (the
  index-time `member_of` communities), `dead_code` (function/class symbols with
  zero inbound dependency edge, conservatively scoped — test symbols and
  `main`/`__init__`/`__main__` excluded, so the list is a review starting point
  not a delete list), and `hotspots` (symbols ranked by `centrality` × file
  `churn`). Returns `{kind, results}` with per-kind rows; an unknown kind is a
  deliberate error. Exposed as `CodeStore.analytics(kind)`, the `analytics` MCP
  tool, and `duckdb-code analytics <kind>`.
- __`index_status` tool and CLI verb.__ Index freshness, so an agent can decide
  whether to trust the index: the git commit/branch it was built from
  (`meta.head_commit`/`branch`), whether the working tree is dirty since then
  (a query-time `git status`, `null`/unknown when git is unavailable so an
  unknown state is never reported clean), the `indexed_at` stamp, and the
  node/edge counts. Exposed as `CodeStore.index_status()`, the `index_status`
  MCP tool, and `duckdb-code index-status`. Reshapes the freshness half of
  `report`. The MCP surface is now twelve tools.

### Changed

- __`explain` folded off the MCP surface.__ `explain` is no longer advertised as
  an MCP tool — its structural neighbourhood is covered by `overview` /
  `context_for_change` and the per-symbol detail the other tools return. It
  remains on the SDK (`CodeStore.explain`) and the `duckdb-code explain` CLI
  verb. The MCP surface stays twelve tools (`explain` out, `context_for_change`
  in).

### Added (earlier this cycle)

- __`links` tool and CLI verb.__ Surfaces the cross-boundary edges of a symbol
  or file — the links an LSP never sees together. The headline case is the
  HTTP `calls_route` bind from a client call to its server route across
  languages; the Markdown `links_to` / `embeds` / `tagged` page and tag
  crossings are the other populated kinds. Resolves the target the same way as
  `impact`/`explain`, then collects the qualifying edges in both directions,
  each returned as `{kind, from, to, path, range, resolution, confidence}` so a
  best-effort bind is never presented as certain. Ordinary in-language
  `references` and the derived `member_of` community edges are excluded —
  neither crosses a boundary. Exposed as `store.links(target)`, the
  `duckdb-code links` CLI verb, and the tenth MCP tool; the JSON key `from`
  follows the contract (dumped with `by_alias=True`). Read-only over the
  existing edges (schema unchanged at v5). A `calls_route` edge is now reachable
  from either natural endpoint: the JavaScript/TypeScript extractor anchors a
  client call to its enclosing function (not the file module), so
  `links("loadUser")` surfaces it from the call site; and a `METHOD /path`
  string (e.g. `links("GET /orders")`) resolves to the `route` node, so the
  edge is reachable from the server side by its route signature. Anchoring
  calls to the enclosing function also sharpens every JS/TS `calls` edge, not
  just route ones.
- __Cross-boundary HTTP route edges (limited frameworks).__ The indexer now
  extracts server routes and client calls across languages and links them: a
  `route` node per server route (Python Flask/FastAPI decorators `@app.get` /
  `@router.post` / `@app.route`, and Express `app.<verb>` / `router.<verb>`),
  and a `calls_route` edge from each client call (`fetch("/x")`,
  `axios.<verb>("/x")`) resolved by exact `METHOD /path` match to the matching
  route node. This is the HTTP route↔client link an LSP never sees (a
  TypeScript `fetch` to a Python handler). Scoped to those frameworks and exact
  path literals; unmatched calls are dropped. Also fixes a latent gap:
  decorated Python functions are now extracted.
- __`history` tool and CLI verb.__ Git signals for a symbol or file: the recent
  commits touching its file, the files that usually change with it (co-change
  partners), and its churn — coupling and volatility no static graph shows.
  Reads the `commits` table (schema v5, recent commits per file) plus the
  `file_changes_with` edges and `files.churn`. Exposed as
  `CodeStore.history(target)`, the `history` MCP tool, and
  `duckdb-code history <target>`.
- __Git co-change edges and per-file churn (schema v4).__ The enrichment phase
  now mines recent git history (`git log` over the last 500 commits) for files
  that change together, adding `file_changes_with` edges between file nodes
  (confidence = normalized co-occurrence) and recording per-file `churn` on the
  `files` table. This is the one place the indexer shells out to git; it
  degrades gracefully — no git, no repo, or a git error adds no edges and
  leaves churn zero, so the index still builds. Backs the forthcoming `history`
  and `context_for_change` tools.
- __`related_tests` tool and CLI verb.__ Returns the tests to run after editing
  a symbol or file — the test symbols that reach it via the `tests` edges,
  resolved the same way as `impact`/`explain`. Exposed as
  `CodeStore.related_tests(target)`, the `related_tests` MCP tool, and
  `duckdb-code related-tests <target>`.
- __`overview` tool and CLI verb.__ The repo map an agent reads to orient
  before touching anything: the indexed modules (most symbol-rich first), the
  entry points (symbols nothing depends on — dependency-graph roots), and the
  most central symbols by index-time centrality, each section sized to a token
  `budget`. Exposed as `CodeStore.overview(budget)`, the `overview` MCP tool,
  and `duckdb-code overview`.
- __`find_similar` tool and CLI verb.__ Finds code built like a given symbol or
  snippet — "how do we usually do this here?" and duplication detection. A
  resolved symbol uses its stored embedding (and is excluded from its own
  results); an unresolved string is embedded as a snippet. Exposed as
  `CodeStore.find_similar(target, limit)`, the `find_similar` MCP tool, and
  `duckdb-code find-similar <target>`.
- __`search` tool and CLI verb.__ Ranked semantic search over the indexed
  symbols — "where do we retry failed payments?" without a known name — the
  first tool of the MCP contract. Exposed as `CodeStore.search(query, limit)`,
  the `search` MCP tool, and `duckdb-code search <query>`; ranks the `vectors`
  table by cosine similarity in DuckDB and returns symbols with `path`/`range`.
- __Semantic embeddings and the `vectors` table (schema v3).__ A full index now
  embeds each searchable symbol (modules, classes, functions, pages, headings)
  and stores one vector per node in a `vectors` table keyed by `node_id`,
  backing the forthcoming `search` and `find_similar` tools. Embedding backends
  are pluggable (`duckdb_code.embedders`): the production default is `fastembed`
  (local ONNX, now a core dependency), with a dependency-free `hashing` backend
  for tests and offline use, selected via `DUCKDB_CODE_EMBEDDER` or the
  `embedder` setting. The backend id and dimensions are recorded in `meta`.
- __Index-time graph analytics (schema v2).__ A full index now computes and
  stores a PageRank-style `centrality` per node and weakly-connected-component
  `member_of` community edges in a post-index phase, over the dependency edge
  kinds. These back the forthcoming `overview` and `analytics` tools.
- __`tests` edges.__ The enrichment phase now derives `tests` edges from the
  resolved graph: a symbol in a test file (by `test_*`/`*_test`/`*.test.*`/
  `*.spec.*` naming or a `tests`/`__tests__`/`spec` directory) links to each
  non-test symbol it calls, references, or imports. Backs the forthcoming
  `related_tests` tool and the `impact` extension.

### Changed

- __`impact` returns the one-call blast radius.__ In addition to the affected
  set, the `impact` tool/CLI/SDK result now carries `affected_by_module` (the
  blast radius per module), `affected_entry_points` (the affected
  dependency-graph roots), and `related_tests` (the tests that exercise any
  affected or seed symbol, via `tests` edges) — so a change's scope and the
  tests to run come back in one call. Additive: the existing fields are
  unchanged.
- __Numeric per-edge `confidence` (schema v2).__ Call resolution now assigns a
  numeric confidence (0.0–1.0) per strategy — import map 0.95, same-module
  0.90, suffix 0.55, exact/`defines` 1.0 — stored on `edges.confidence` as the
  source of truth; the existing `exact`/`best_effort` `resolution` is derived
  from it by a documented 0.9 threshold. Schema bumped to version 2
  (`edges.confidence`, `nodes.centrality`); a store opened against a v1 file
  recreates the schema on the next full index.
- __Deferred-index bulk load.__ The full/incremental write path now recreates
  the tables without their secondary indexes, bulk-inserts, then creates the
  indexes — faster fresh indexing, and a clean post-index phase seam.
- __BREAKING: renamed the project from `duckdb-graph` to `duckdb-code`__ and
  broadened its framing from a code graph to a DuckDB-backed code-intelligence
  building block whose MCP tools help an IDE or CLI explore and change a
  codebase (the dependency graph is the first capability). Every public
  identifier changed: the PyPI distribution (`duckdb-graph` → `duckdb-code`),
  the import package (`duckdb_graph` → `duckdb_code`), the CLI command
  (`duckdb-graph` → `duckdb-code`), the environment prefix (`DUCKDB_GRAPH_*` →
  `DUCKDB_CODE_*`), the default database filename (`graph.duckdb` →
  `code.duckdb`), and the public classes (`GraphStore` → `CodeStore`,
  `GraphExport`/`GraphExportNode`/`GraphExportEdge` →
  `CodeExport`/`CodeExportNode`/`CodeExportEdge`). `duckdb-code` is published as
  a new PyPI project; the earlier `duckdb-graph` `261021` release is unaffected.

### Added

- Foundation modules and the pluggable extractor registry.
- Python and JavaScript/TypeScript extractors (tree-sitter) and the folder
  indexer that builds the `nodes` and `edges` graph.
- The `CodeStore` API with `impact` (transitive reverse-dependency set),
  `explain` (structural neighbourhood), and `report` (index introspection).
- The `duckdb-code` CLI and an MCP server over stdio.
- Incremental re-indexing by default: etag-driven reconciliation of changed,
  added, and deleted files, identical to a full rebuild of the same on-disk
  state.
- Streamable HTTP transport for the MCP server (`--transport http`).
- A `self-test` capability-evidence suite that dogfoods the tool on the
  package's own source.
- A Markdown extractor emitting `page` / `heading` / `tag` nodes and the
  `links_to` / `embeds` / `tagged` knowledge-graph edges.
- Graph `export` in the Cytoscape JSON shape and a bundled Cytoscape.js web
  viewer under `examples/graph-viewer/`.
- The documentation site (VitePress), CI and release workflows, and the
  packaging and discovery kit aligning `duckdb-code` with the sibling
  `duckdb-vectors`.
- `duckdb-code mcp --index <folder>` indexes the folder on startup before
  serving — an incremental build (full on an empty database, otherwise only
  changed files reconciled) so the served graph reflects the current source
  without a separate `index` run. Progress goes to stderr and a failed build
  aborts startup. `--no-startup-index` skips the build to serve a prebuilt
  database as a frozen snapshot.

### Removed

- The read-only store mode: the `read_only` setting, the `DUCKDB_CODE_READ_ONLY`
  environment variable, the `CodeStore(read_only=…)` argument, and the
  `ReadOnlyError` write guard. The store now always opens read-write, since
  incremental updates are the rule for this package.
