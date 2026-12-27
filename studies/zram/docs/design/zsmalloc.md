# SDD: Compressed Slab Allocator Internals (`zsmalloc`)

Feature Software Design Document covering size classes, chained `zspage`s,
caller-embedded `struct zs_handle`, 1-based `obj_idx` encoding, `zs_store()`,
lockless 64-bit `zs_free()` / `zs_rebind_handle()`, `folio_batch` freeing, and
compaction/migration at `Linux v7.4-rc2-24879-g19ccdec18fd3`
(`19ccdec18fd37b0d8444f1eccf231f2e344450a2`). Primary sources:
`include/linux/zsmalloc.h`, `mm/zsmalloc.c`, and `mm/zpdesc.h`.

## 1. Design Goal and Trade-offs

General-purpose slab allocators (`kmalloc`) round sizes to powers of two or
require contiguous higher-order buddy allocations, wasting memory on variable
compressed pages (typically 300–3500 bytes). `zsmalloc` targets low
fragmentation and high density under memory pressure:

- **Fine-grained size classes**: 255 size classes on 4 KiB pages
  (`ZS_SIZE_CLASS_DELTA = PAGE_SIZE >> 8 = 16` bytes) bound internal
  fragmentation.
- **Physically non-contiguous chained `zspage`s**: chaining 1 to
  `CONFIG_ZSMALLOC_CHAIN_SIZE` (4 to 16) order-0 `struct zpdesc` pages amortizes
  tail waste without requiring contiguous higher-order allocations. The
  trade-off is that objects can span two physical pages, handled by a 2-entry
  `scatterlist` on reads and split copies on writes.
- **Caller-embedded `struct zs_handle`**: replacing heap-allocated handle slots
  (`handle_cachep`) with an embedded `unsigned long __private obj` saves one
  pointer word of slab metadata per stored page (`e26c5a875a8f`).
- **Movability under memory compaction**: registering `zsmalloc_mops` lets core
  `mm` relocate order-0 `zpdesc` pages while `zsmalloc` updates each caller's
  embedded `zs_handle` via an object back-pointer.

## 2. Data Structures and Bit/Memory Layout

### `struct zs_handle` `obj` Word Encoding (`mm/zsmalloc.c:93-160`)

```text
obj word (unsigned long, 64-bit typical):
  |<-- _PFN_BITS -->|<-- ZS_OBJ_CLASS_BITS (9b) -->|<-- ZS_OBJ_IDX_BITS -->|
  +-----------------+------------------------------+-----------------------+
  |       PFN       |          class_idx           |   obj_idx (1-based)   |
  +-----------------+------------------------------+-----------------------+
  MSB               ^                                                    LSB
                    +-- ZS_OBJ_PFN_SHIFT

- Valid obj is NEVER 0 (1-based obj_idx, commit 9d7687994290).
- zs_handle_is_allocated(h) is simply: READ_ONCE(h->obj) != 0.
- class_idx is invariant across page migration (only PFN changes).
- On 32-bit or constrained 64-bit configs, ZS_OBJ_CLASS_BITS folds to 0
  and obj_class_get_and_lock() falls back to read_lock(&pool->lock).
```

### Chained `zspage` Geometry and Boundary-Spanning Object

```text
struct zspage (in zspage_cachep)
  first_zpdesc --> [ zpdesc 0 (4 KiB) ] --next--> [ zpdesc 1 (4 KiB) ] --next--> ...
                   |  ...             |           | obj B tail       |
                   |  [hdr|obj A]     |           | [hdr|obj C]      |
                   |  [hdr|obj B head]|           |  ...             |
                   +------------------+           +------------------+
                          |                                ^
                          +-- sg[0] (offset, sizes[0])     +-- sg[1] (offset=0, sizes[1])

Allocated object header (struct link_free, non-huge classes):
  hdr.handle = (unsigned long)caller_zs_handle | OBJ_ALLOCATED_TAG (bit 0)
Huge classes (size >= zs_huge_class_size(), 1 page per zspage, no header):
  zspage->first_zpdesc->handle = (unsigned long)caller_zs_handle | OBJ_ALLOCATED_TAG
```

## 3. Protocol, Control Flow, and Allocation Paths

```mermaid
flowchart TB
    store["zs_store(pool, handle, src, size)"]
    cls["lookup_size_class(pool, size)"]
    lock["spin_lock(class->lock)"]
    find{"find_get_zspage(class)"}

    subgraph FAST["Existing zspage"]
        om1["obj_malloc + fix_fullness"]
        zr["zspage_read_lock(zspage)"]
        u1["spin_unlock(class->lock)"]
        ow1["obj_write(src, size)"]
        zu["zspage_read_unlock(zspage)"]
    end

    subgraph SLOW["New zspage (not yet visible)"]
        u2["spin_unlock(class->lock)"]
        alloc["alloc_zspage (order-0 zpdescs)"]
        om2["obj_malloc + obj_write (lockless)"]
        l2["spin_lock(class->lock)"]
        ins["insert_zspage + SetZsPageMovable"]
        u3["spin_unlock(class->lock)"]
    end

    store --> cls --> lock --> find
    find -->|"found"| om1 --> zr --> u1 --> ow1 --> zu
    find -->|"none"| u2 --> alloc --> om2 --> l2 --> ins --> u3
```

*Figure 1: `zs_store()` (`mm/zsmalloc.c:1304-1365`) combining allocation and payload copy. On the slow path, a freshly allocated `zspage` is absent from `class->fullness_list` and not yet marked movable, so `obj_malloc()` and `obj_write()` execute outside `class->lock` and without `zspage_read_lock()` (`72bfdbd47795`).*

Key API operations:

- **`zs_obj_read_sg_begin()` / `end()` (`mm/zsmalloc.c:1131`, `1178`)**: takes
  `read_lock(&pool->lock)`, resolves `handle -> obj -> zpdesc -> zspage`,
  acquires preemptible `zspage_read_lock(zspage)`, drops `pool->lock`, and
  initializes a 1-entry or 2-entry `struct scatterlist` (skipping
  `ZS_HANDLE_SIZE` for non-huge classes). `zs_obj_read_sg_end()` drops
  `zspage_read_lock()`.
- **`zs_free()` (`mm/zsmalloc.c:1457`)**: acquires `class->lock` via
  `obj_class_get_and_lock()`, decrements `ZS_OBJS_INUSE`, returns the slot to
  `zspage->freeobj`, updates fullness group, and if `ZS_INUSE_RATIO_0` and
  `trylock_zspage()` succeeds, removes the `zspage` and frees its pages outside
  `class->lock` using `__free_zspage_lockless()` with a `struct folio_batch`
  (`mm/zsmalloc.c:850`, `8934f89c72b6`). Otherwise schedules `free_work`.
- **`zs_rebind_handle()` (`mm/zsmalloc.c:1505`)**: transfers ownership of a
  live object from `src` to an unallocated `dst` under `class->lock`, rewrites
  the object header back-pointer (`link->handle` or `first_zpdesc->handle`) to
  `dst | OBJ_ALLOCATED_TAG`, writes `obj` into `dst`, and zeroes `src`.
- **`zs_compact()` (`mm/zsmalloc.c:2078`)**: serializes compaction per pool via
  `atomic_xchg(&pool->compaction_in_progress, 1)`, migrates objects from sparse
  `zspage`s into fuller targets under `write_lock(&pool->lock)` and
  `class->lock`, and releases freed pages to the buddy allocator.

## 4. Concurrency, Locking, and Interleaving Timelines

### 64-bit Lockless `class_idx` Lookup vs. Page Migration

```text
CPU 0 (zs_free / zs_rebind_handle)        CPU 1 (zs_page_migrate)
----------------------------------------  -------------------------------------
obj = handle_to_obj(handle)               [acquires pool->lock write +
  reads old [PFN_A | cls=12 | idx=3]       class[12]->lock + zspage write lock]
class = pool->size_class[12]              copies object to PFN_B
                                          updates caller handle -> [PFN_B|12|3]
spin_lock(&class[12]->lock)  [blocks...]  unlocks class[12]->lock + pool->lock
  [acquired!]
obj = handle_to_obj(handle)  [RE-READ!]
  reads fresh [PFN_B | cls=12 | idx=3]    <-- migration blocked by class->lock
obj_to_zpdesc(obj) -> PFN_B (stable!)
frees / rebinds object in PFN_B
spin_unlock(&class[12]->lock)
```

Because migration never changes `class_idx`, the initial lockless read picks
the right `size_class->lock`. Re-reading `obj` *after* acquiring `class->lock`
guarantees a fresh, stable PFN without touching `pool->lock` (`59e88952a827`,
`9909b088b1f0`).

### Hand-Over-Hand Locking in `zs_obj_read_sg_begin()`

```text
read_lock(&pool->lock)      // stabilizes handle -> zpdesc -> zspage
  zspage_read_lock(zspage)  // pins zspage pages against migration (preemptible)
read_unlock(&pool->lock)    // drops global pool lock before decompression
  ... caller reads sg[0..1] and runs sleepable zcomp_decompress() ...
zspage_read_unlock(zspage)
```

## 5. Invariants and Historical Fault Lines

- Caller `struct zs_handle` must remain allocated, `unsigned long`-aligned,
  never placed on the stack, and never copied or modified outside `zsmalloc`
  APIs (`e26c5a875a8f`).
- 1-based `obj_idx` ensures a live object never encodes to `0`, making
  `zs_handle_is_allocated()` safe without a separate tag bit (`9d7687994290`).
- `zs_store()` folded allocation and copy (`6dd137e3457f`) and populates new
  `zspage`s outside `class->lock` (`72bfdbd47795`).
- Lock release order inside `zs_page_migrate()` must match acquisition
  dependencies (`f276408a8167`).
- Empty `zspage`s free all constituent order-0 pages in one `folio_batch`
  (`8934f89c72b6`).
- `CONFIG_ZSMALLOC_STAT` was removed upstream (`8e4090f74ec1`).
