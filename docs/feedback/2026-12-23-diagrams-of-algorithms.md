# Feedback: `diagram.show` is not well suited for algorithm flowcharts (algorigrammes)

**Date:** 2026-12-23
**Tools:** `diagram.show`, `diagram.check`, `diagram.picture` (Mermaid `flowchart`)
**Context:** documenting the cache algorithm of [Sciqlop-cache](https://github.com/SciQLop/Sciqlop-cache) (C++20 core: `include/sciqlop_cache/store.hpp`, `disk_storage.hpp`). Final diagram: 29 boxes, 29 arrows, 3 subgraphs, 17 code-anchored boxes.

---

## Summary

The code-anchoring concept is excellent and worth keeping — it is the one feature no other
diagram tool offers. But the rendering and checking layers fight algorigramme conventions in
five concrete ways, each of which cost real iterations during one documentation session.

## What works well (please keep)

- `click ID "path#symbol"` anchors verified against the language server: clicking a box jumps
  to the implementing function, and broken anchors are reported. Verified diagram-to-code links
  are the killer feature here.
- Arrow checking ("an arrow must be a real use") caught genuine mistakes in early drafts.
- Redrawing under the same tab name, and `diagram.picture` to review the actual render.

## Problems found

### 1. All node shapes are flattened to cards

Every node — decision diamond `{}`, data store `([("...")])` — renders as the same card
(tool documentation confirms: "every node shape is a card"). In an algorigramme the decision
points *are* the skeleton; when they are indistinguishable from action boxes, the diagram
loses its structure.

Evidence: the read path has four decisions ("row found?", "blob or file path?", "loaded?",
"file really gone?"); in the render they look exactly like the action boxes around them.

**Suggestion:** preserve Mermaid node shapes, or at minimum give decision nodes a distinct
visual treatment (shape, icon, colour).

### 2. The layout engine is a dependency-graph layouter, not a flowchart layouter

Mermaid/dagre chooses ranks itself, with no documented way to constrain them. Symptoms in
this one diagram:

- an edge label ("blob") rendered rotated 90° along a vertical arrow;
- a cross-subgraph arrow routed across the entire read subgraph, crossing several other
  edges — fixable only by deleting the arrow and moving its note into a node label;
- no ranking hints (`rank=same`, invisible linker edges) exposed or documented.

**Suggestion:** expose layout hints (direction per subgraph, rank constraints), keep edge
labels horizontal, or allow manual node positioning.

### 3. Unanchored boxes are auto-looked-up by name, and plain words break

Boxes without `click` are looked up by name "when they are a class or a plain identifier".
Single-word labels that were never meant as anchors — `miss`, `COMMIT` — were reported
**broken** ("no symbol \"miss\" in the workspace"). This cost two render/check iterations
and is surprising: a label is prose, not an anchor claim.

**Suggestion:** auto-anchor only on an exact symbol match; treat non-matching labels as
unanchored, not broken. Or never guess: require explicit `click`.

### 4. "Unconfirmed" conflates "contradicted by the code" with "the checker cannot see this call"

Solid arrows between anchored boxes must be real uses. Two of our arrows are real calls but
were reported `unconfirmed` because they go through `storage->`, where `storage` is
`std::unique_ptr<Storage>` and `Storage` is a template parameter of `_Store` — unresolvable
in a header:

- `_write_before_locking` → `DiskStorage::generate_random_filename` (lambda call through `storage->`)
- `_get_impl` → `DiskStorage::load` (`storage->load(path)`)

We had to render both as dotted arrows, which visually claims "not a verified use" for edges
that are real calls — the diagram now misrepresents the code to satisfy the checker.

**Suggestion:** three-state arrow checking — *confirmed* / *contradicted* / *unknown*
(not resolvable, e.g. template-dependent calls) — and never push users toward dotted arrows
for real code.

### 5. Anchored boxes grow tall, and long labels shrink the whole diagram

Each anchored box renders title + auto-added `file.hpp:line` + detail lines. With
sentence-style labels the boxes reached 4–5 lines and the diagram became a tall strip that
shrank to illegibility at fit-to-window zoom. Fixed by rewriting all labels telegraphic-style,
but the tool should help rather than punish prose.

**Suggestion:** collapse or truncate the auto-added path line; warn when a label exceeds a
line budget.

## Prioritized asks

1. Keep node shapes, or distinct styling for decision nodes (problem 1).
2. Three-state arrow checks: confirmed / contradicted / unknown (problem 4).
3. Stop auto-anchoring plain-word labels, or only on exact symbol match (problem 3).
4. Layout controls and horizontal edge labels (problem 2).
5. Tame the auto-added `path:line` line in anchored boxes (problem 5).

---

## Appendix A — the diagram source (final version)

```mermaid
flowchart TB
    subgraph WRITE["set(key, value) - write path"]
        W0["set(key, value)"] --> W1{"size <= max_blob_size?<br/>8 KB by default"}
        W1 -->|yes| W2["upsert blob in the row<br/>one EXCLUSIVE transaction"]
        W1 -->|no| W3["write the file before the lock<br/>a slow disk delays only this call"]
        W3 -.-> W4["fresh name ab/cd/&lt;uuid&gt;-&lt;pid&gt;"]
        W4 -.-> W5["exclusive create, one writev<br/>no partial file on failure"]
        W5 --> W6["lock, BEGIN EXCLUSIVE<br/>upsert row: key, path, size"]
        W6 --> W7["trigger queues the old file<br/>in trash, same transaction"]
        W2 --> W8["commit transaction"]
        W7 --> W8
        click W2 "include/sciqlop_cache/store.hpp#_set_blob"
        click W3 "include/sciqlop_cache/store.hpp#_write_before_locking"
        click W4 "include/sciqlop_cache/disk_storage.hpp#generate_random_filename"
        click W5 "include/sciqlop_cache/disk_storage.hpp#_write_exclusive"
        click W7 "include/sciqlop_cache/store.hpp#_schema_sql"
    end

    subgraph READ["get(key) - read path"]
        R0["get(key)"] --> R1["read the row<br/>WHERE skips expired entries"]
        R1 --> R2{"row found?"}
        R2 -->|no| R3["cache miss"]
        R2 -->|yes| R4{"blob or file path?"}
        R4 -->|blob| R5["return value<br/>note use for LRU"]
        R4 -.->|path| R6["load file: mmap LRU cache<br/>read <= 20 KB, mmap above"]
        R6 --> R7{"loaded?"}
        R7 -->|yes| R5
        R7 -->|no| R8["retry 5x, re-reading the row"]
        R8 --> R9{"file really gone?"}
        R9 -->|yes| R10["delete row, path-aware"]
        R9 -->|no, transient| R11["soft miss, keep row"]
        click R1 "include/sciqlop_cache/store.hpp#_read_row"
        click R4 "include/sciqlop_cache/store.hpp#_get_impl"
        click R5 "include/sciqlop_cache/store.hpp#_hit"
        click R6 "include/sciqlop_cache/disk_storage.hpp#DiskStorage::load"
        click R10 "include/sciqlop_cache/store.hpp#_handle_unloadable"
    end

    T[("trash table<br/>files wait 5 s, readers stay safe")]

    subgraph BG["background thread - about once per second"]
        B0["background thread"] --> B1["passive WAL checkpoint"]
        B0 --> B2["flush pending last_use reads"]
        B0 --> B3["delete expired, evict LRU"]
        B3 --> B4["batches of 1000 rows<br/>down to 90% of max_size"]
        B4 --> B5["delete LRU rows"]
        B0 --> B6["drain trash past grace period"]
        click B0 "include/sciqlop_cache/store.hpp#_checkpoint_loop"
        click B1 "include/sciqlop_cache/store.hpp#_checkpoint"
        click B2 "include/sciqlop_cache/store.hpp#_bg_flush_uses"
        click B3 "include/sciqlop_cache/store.hpp#_bg_evict"
        click B4 "include/sciqlop_cache/store.hpp#_bg_evict_lru"
        click B5 "include/sciqlop_cache/store.hpp#_delete_lru"
        click B6 "include/sciqlop_cache/store.hpp#_drain_trash"
    end

    W7 --> T
    T --> B6
```

## Appendix B — final check result

`diagram.check` on the version above: no `broken`, no `ambiguous`, no `unconfirmed`;
12 boxes intentionally unanchored (entry points, decisions, prose labels); all solid arrows
between anchored boxes confirmed as real uses. Earlier drafts produced the `broken`
(`miss`, `COMMIT`) and `unconfirmed` (template-dependent calls) results quoted above.
