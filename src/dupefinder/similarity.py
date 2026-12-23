"""
Grouping of perceptual hashes. Pure numpy: no files, no images, no UI.

``cluster_similar`` defines the groups; ``near_pairs`` makes it fast. Both are
exact — a faster path must never change which files end up in a group.
"""

import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np

_POPCOUNT = np.unpackbits(np.arange(256, dtype=np.uint8)[:, None], axis=1).sum(axis=1).astype(np.uint8)
_BAND_BITS = 16
_CANDIDATES = 2_000_000  # verified per step, bounds memory
_BLOCK = 128  # rows per step of the direct comparison
_MAX_PAIRS = 5_000_000  # above this, masses of look-alikes: use the constant-memory loop
_SMALL = 500  # below this the plain loop is fastest


def hex_to_words(hex_hashes):
    """Split each hex hash into 64-bit words: shape (n, words)."""
    return np.array(
        [[int(h[k:k + 16], 16) for k in range(0, len(h), 16)] for h in hex_hashes], dtype=np.uint64
    ).reshape(len(hex_hashes), -1)


def _popcount(x):
    if hasattr(np, "bitwise_count"):
        return np.bitwise_count(x)
    x = np.ascontiguousarray(x)
    return _POPCOUNT[x.view(np.uint8).reshape(*x.shape, 8)].sum(axis=-1)


def _distances(values, i):
    return _popcount(np.bitwise_xor(values, values[i])).sum(axis=1)


def _band_pairs(words, max_distance, bands, masks):
    n = len(words)
    for b in range(bands.shape[1]):
        band = bands[:, b]
        order = np.argsort(band, kind="stable")
        ordered = band[order]
        for mask in masks:
            keys = band ^ mask
            left = np.searchsorted(ordered, keys, side="left")
            counts = np.searchsorted(ordered, keys, side="right") - left
            ends = np.cumsum(counts)
            lo = 0
            while lo < n:
                base = int(ends[lo - 1]) if lo else 0
                hi = min(n, max(int(np.searchsorted(ends, base + _CANDIDATES, side="right")), lo + 1))
                c = counts[lo:hi]
                total = int(c.sum())
                if total:
                    i = np.repeat(np.arange(lo, hi), c)
                    j = order[np.repeat(left[lo:hi] - (np.cumsum(c) - c), c) + np.arange(total)]
                    ahead = i < j
                    i, j = i[ahead], j[ahead]
                    ok = _popcount(words[i] ^ words[j]).sum(axis=1) <= max_distance
                    if ok.any():
                        yield i[ok], j[ok]
                lo = hi


def _direct_pairs(words, max_distance):
    """Compare every pair, in blocks and on several cores (numpy releases the GIL)."""
    n = len(words)

    def block(start):
        stop = min(n, start + _BLOCK)
        distance = np.zeros((stop - start, n - start), dtype=np.uint16)
        for w in range(words.shape[1]):
            distance += _popcount(words[start:stop, w, None] ^ words[None, start:, w])
        i, j = np.nonzero(distance <= max_distance)
        ahead = i < j
        return i[ahead] + start, j[ahead] + start

    workers = max(1, min(8, (os.cpu_count() or 2) - 1))
    starts = range(0, n, _BLOCK)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for k in range(0, len(starts), workers * 4):  # in portions, so results never pile up
            for i, j in pool.map(block, starts[k:k + workers * 4]):
                if len(i):
                    yield i, j


def near_pairs(words, max_distance):
    """
    Yield index arrays ``(i, j)``, i < j, that together hold every pair of rows
    of ``words`` (shape (n, 64-bit words)) at most ``max_distance`` bits apart.
    A pair may be yielded more than once.

    Multi-index hashing: the hash is cut into 16-bit bands. By the pigeonhole
    principle a near pair differs by at most ``max_distance // bands`` bits in
    some band, so only hashes that (nearly) share a band value are compared.
    When that would not save work — loose distances, or a library whose hashes
    crowd into few band values — all pairs are compared directly.
    """
    words = np.ascontiguousarray(words, dtype=np.uint64)
    n = len(words)
    if n < 2 or max_distance < 0:
        return
    bands = words.view(np.uint16).reshape(n, -1)
    flips = max_distance // bands.shape[1]
    if flips <= 1:
        masks = [0] + ([1 << bit for bit in range(_BAND_BITS)] if flips else [])
        masks = np.array(masks, dtype=np.uint16)
        values = np.arange(1 << _BAND_BITS)
        candidates = 0
        for b in range(bands.shape[1]):
            counts = np.bincount(bands[:, b], minlength=1 << _BAND_BITS).astype(np.int64)
            candidates += sum(int(counts @ counts[values ^ int(mask)]) for mask in masks)
        # Looking a candidate up costs about 20x as much as one direct comparison.
        if candidates < n * n // 40:
            yield from _band_pairs(words, max_distance, bands, masks)
            return
    yield from _direct_pairs(words, max_distance)


def _cluster_plain(values, order, priority, max_distance):
    """The definition of the grouping: O(n) memory, one pass per group center."""
    assigned = np.zeros(len(values), dtype=bool)
    groups = []
    for i in order:
        if assigned[i]:
            continue
        assigned[i] = True
        hits = np.nonzero((~assigned) & (_distances(values, i) <= max_distance))[0]
        if len(hits):
            assigned[hits] = True
            groups.append((i, sorted(hits.tolist(), key=lambda k: priority[k])))
    return groups


def cluster_similar(hex_hashes, priority, max_distance):
    """
    Group hashes around a center so that EVERY member is within
    ``max_distance`` of its center.

    The earlier union-find grouping chained matches: A~B and B~C put A and C
    together even when they look nothing alike, which on burst photos moved
    genuinely different pictures. Here the best image (lowest ``priority``)
    claims its neighbours first, and nothing joins a group by resembling a
    member instead of the kept image.

    Returns a list of (center_index, [member_index, ...]).
    """
    n = len(hex_hashes)
    if n < 2:
        return []
    values = hex_to_words(hex_hashes)
    order = sorted(range(n), key=lambda k: priority[k])
    if n < _SMALL:
        return _cluster_plain(values, order, priority, max_distance)

    keys, found = [], 0
    for i, j in near_pairs(values, max_distance):
        found += len(i)
        if found > _MAX_PAIRS:
            return _cluster_plain(values, order, priority, max_distance)
        keys += [i.astype(np.int64) * n + j, j.astype(np.int64) * n + i]
    if not keys:
        return []
    rows, neighbours = np.divmod(np.unique(np.concatenate(keys)), n)
    start = np.searchsorted(rows, np.arange(n + 1))

    assigned = np.zeros(n, dtype=bool)
    groups = []
    for i in order:
        if assigned[i]:
            continue
        assigned[i] = True
        near = neighbours[start[i]:start[i + 1]]
        hits = near[~assigned[near]] if len(near) else near
        if len(hits):
            assigned[hits] = True
            groups.append((i, sorted(hits.tolist(), key=lambda k: priority[k])))
    return groups
