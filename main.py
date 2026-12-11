import os, sys
from operator import itemgetter

# Exact 0/1 knapsack solver, routed per case shape: all-fit
# sum, per-weight compression, packed SWAR DP for small
# dimensions, Pisinger-style core reduction, a Pareto
# frontier handing over to the packed DP, and for small n
# with huge dimensions branch-and-bound over packed
# meet-in-the-middle. Parsing converts weights first and
# values only when they can matter.

_FIRST = itemgetter(0)
_SECOND = itemgetter(1)
_LANE_CACHE = {}


def _packed_dp(items, capacity, total_value, by_value):
    # SWAR packed DP, tightest safe lane width (no carry
    # crosses lanes). By capacity: lane c = best value with
    # weight at most c. By value: lane x = least weight
    # reaching value at least x (unreachable: capacity + 1).
    if by_value:
        lane_bits = (2 * capacity + 1).bit_length() + 1
        lanes = total_value + 1
    else:
        lane_bits = total_value.bit_length() + 1
        lanes = capacity + 1
    lane_mask = (1 << lane_bits) - 1
    key = (lanes, lane_bits)
    const = _LANE_CACHE.get(key)
    if const is None:
        unit = ((1 << (lane_bits * lanes)) - 1) // lane_mask
        const = (unit, unit << (lane_bits - 1),
                 (1 << (lane_bits * lanes)) - 1)
        _LANE_CACHE[key] = const
    unit, high, full = const
    top = lane_bits - 1
    table = (capacity + 1) * (unit - 1) if by_value else 0
    for iw, iv in items:
        if by_value:
            cand = ((table << (lane_bits * iv)) + iw * unit) & full
            # Spread winning lanes' top bits to lane masks.
            wins = ((cand | high) - table) & high
        else:
            cand = ((table + iv * unit) << (lane_bits * iw)) & full
            wins = ((table | high) - cand) & high
        table = cand ^ ((table ^ cand) & ((wins >> top) * lane_mask))
    if not by_value:
        return (table >> (lane_bits * capacity)) & lane_mask
    lo, hi = 0, total_value
    while lo < hi:
        mid = (lo + hi + 1) >> 1
        if ((table >> (lane_bits * mid)) & lane_mask) <= capacity:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _branch_bound(items, capacity, node_budget=5000):
    # DFS in efficiency order, pruned by the suffix
    # fractional bound (prefix sums + one bisect per node).
    # Returns the optimum, or None past the node budget.
    from bisect import bisect_right
    from itertools import accumulate
    ordered = sorted(items, key=lambda p: p[1] / p[0], reverse=True)
    count = len(ordered)
    pref_w = list(accumulate(map(_FIRST, ordered), initial=0))
    pref_v = list(accumulate(map(_SECOND, ordered), initial=0))
    room = capacity
    best = 0
    for w, v in ordered:
        if w <= room:
            room -= w
            best += v
    best = max(best, max(map(_SECOND, ordered)))
    nodes = 0
    stack = [(0, 0, 0)]
    push = stack.append
    pop = stack.pop
    while stack:
        idx, used_w, gained_v = pop()
        nodes += 1
        if nodes > node_budget:
            return None
        if idx == count:
            if gained_v > best:
                best = gained_v
            continue
        room = capacity - used_w
        k = bisect_right(pref_w, pref_w[idx] + room, idx, count + 1) - 1
        if k >= count:
            total = gained_v + pref_v[count] - pref_v[idx]
            if total > best:
                best = total
            continue
        wk, vk = ordered[k]
        bound_num = (gained_v + pref_v[k] - pref_v[idx]) * wk + \
            (pref_w[idx] + room - pref_w[k]) * vk
        if bound_num <= best * wk:
            continue
        w, v = ordered[idx]
        push((idx + 1, used_w, gained_v))
        if used_w + w <= capacity:
            push((idx + 1, used_w + w, gained_v + v))
    return best


def _meet_middle(items, capacity, total_value):
    # Subsets packed as (weight << value_bits) | value fit
    # exactly when at most the limit. Each half enumerates
    # Horowitz-Sahni style (in-place sorts merge two sorted
    # runs in C), extracts its Pareto frontier in one pass,
    # and a two-pointer sweep combines the halves.
    from bisect import bisect_right
    value_bits = total_value.bit_length()
    value_mask = (1 << value_bits) - 1
    limit = ((capacity + 1) << value_bits) - 1

    def frontier_of(segment):
        bits = value_bits
        mask = value_mask
        packed = [0]
        sort_packed = packed.sort
        for iw, iv in segment:
            delta = (iw << bits) | iv
            packed += [p + delta for p in packed]
            sort_packed()
        del packed[bisect_right(packed, limit):]
        weights = []
        values = []
        push_w = weights.append
        push_v = values.append
        peak = -1
        for entry in packed:
            val = entry & mask
            if val > peak:
                push_w(entry >> bits)
                push_v(val)
                peak = val
        return weights, values

    half = len(items) >> 1
    left_w, left_v = frontier_of(items[:half])
    right_w, right_v = frontier_of(items[half:])
    if len(right_w) > len(left_w):
        left_w, left_v, right_w, right_v = right_w, right_v, left_w, left_v
    best = 0
    pos = len(left_w) - 1
    for cand_w, cand_v in zip(right_w, right_v):
        room = capacity - cand_w
        while pos >= 0 and left_w[pos] > room:
            pos -= 1
        if pos < 0:
            break
        combined = cand_v + left_v[pos]
        if combined > best:
            best = combined
    return best


def _small_n_huge(items, capacity, total_value):
    # Small n, huge dimension: branch-and-bound unless
    # efficiencies are nearly equal (correlated case).
    ratios = [v / w for w, v in items]
    if max(ratios) > min(ratios) * 1.001:
        answer = _branch_bound(items, capacity)
        if answer is not None:
            return answer
    return _meet_middle(items, capacity, total_value)


def _standard(items, capacity, sum_v):
    # Usable items only, not all fitting; also the core
    # subproblem solver.
    count = len(items)
    # Exactly proportional values: subset-sum over
    # reachable weights, scaled by the ratio.
    w0, v0 = items[0]
    if capacity <= 1000000 and all(v * w0 == v0 * w for w, v in items):
        reachable = 1
        mask = (1 << (capacity + 1)) - 1
        for w, _v in items:
            reachable = (reachable | (reachable << w)) & mask
        return (reachable.bit_length() - 1) * v0 // w0
    by_value = sum_v < capacity
    if count >= 12:
        if by_value:
            if sum_v <= 4096:
                return _packed_dp(items, capacity, sum_v, True)
        elif capacity <= 4096:
            return _packed_dp(items, capacity, sum_v, False)
    items.sort(reverse=True)
    if 16 <= count <= 34 and capacity > 200000 and sum_v > 200000:
        return _small_n_huge(items, capacity, sum_v)
    dimension = min(capacity, sum_v)
    # Cost model (ns) for abandoning the frontier for the
    # packed DP: frontier step ~1500 + 300/point, packed
    # item ~1200 + 0.4 * lane_bits * dimension.
    if count >= 12 and dimension <= 1000000:
        if by_value:
            lane_bits = (2 * capacity + 1).bit_length() + 1
        else:
            lane_bits = sum_v.bit_length() + 1
        packed_cost = 1200 + lane_bits * dimension * 2 // 5
        switch_at = max(16, (packed_cost - 1500) // 300 + 1)
    else:
        packed_cost = 0
        switch_at = 1 << 62
    frontier = [(0, 0)]
    sort_frontier = frontier.sort
    for pos in range(count):
        item_w, item_v = items[pos]
        frontier += [(nw, nv - item_v)
                     for w, nv in frontier if (nw := w + item_w) <= capacity]
        sort_frontier()
        threshold = 1
        keep = 0
        for point in frontier:
            nv = point[1]
            if nv < threshold:
                frontier[keep] = point
                keep += 1
                threshold = nv
        del frontier[keep:]
        remaining = count - pos - 1
        if remaining:
            fsize = len(frontier)
            if (fsize >= switch_at and
                    remaining * (1500 + 300 * fsize) > count * packed_cost) or \
                    (dimension <= 1000000 and remaining >= 24 and
                     fsize * 24 >= dimension):
                return _packed_dp(items, capacity, sum_v, by_value)
            if 16 <= count <= 34 and fsize >= 96 and remaining >= 6 and \
                    fsize * remaining > 4096:
                return _small_n_huge(items, capacity, sum_v)
    return -frontier[-1][1]


def _core(items, capacity):
    # Iterative core reduction: exact efficiency order, a
    # core around the fractional break item solved with
    # earlier items fixed in and later ones fixed out. A
    # fixed item joins the core when its violating bound
    # beats the incumbent (reduced-cost prefilter, exact
    # confirm). None falls back to _standard.
    from bisect import bisect_right
    from itertools import accumulate
    count = len(items)
    if count < 24:
        return None
    ordered = sorted(items, key=lambda p: p[1] / p[0], reverse=True)
    swaps = 0
    pos = 0
    while pos < count - 1:
        w1, v1 = ordered[pos]
        w2, v2 = ordered[pos + 1]
        if v1 * w2 < v2 * w1:
            ordered[pos], ordered[pos + 1] = ordered[pos + 1], ordered[pos]
            swaps += 1
            if swaps > 8 * count:
                return None
            if pos:
                pos -= 1
        else:
            pos += 1
    # Nearly equal efficiencies: the core would grow to
    # almost every item, so _standard takes those cases.
    w_first, v_first = ordered[0]
    w_last, v_last = ordered[count - 1]
    if (v_first * w_last - v_last * w_first) * 1000000 < v_first * w_last:
        return None
    pref_w = list(accumulate(map(_FIRST, ordered), initial=0))
    pref_v = list(accumulate(map(_SECOND, ordered), initial=0))
    break_idx = bisect_right(pref_w, capacity) - 1
    w_break, v_break = ordered[break_idx]
    bound_num = pref_v[break_idx] * w_break + \
        (capacity - pref_w[break_idx]) * v_break
    room = capacity
    best = 0
    for w, v in ordered:
        if w <= room:
            room -= w
            best += v
    best = max(best, max(map(_SECOND, ordered)))
    if bound_num <= best * w_break:
        return best

    dev = [abs(v * w_break - v_break * w) for w, v in ordered]
    in_core = bytearray(count)
    lo = max(0, break_idx - 3)
    hi = min(count - 1, break_idx + 3)
    for i in range(lo, hi + 1):
        in_core[i] = 1
    core_items = ordered[lo:hi + 1]
    fixed_w = pref_w[lo]
    fixed_v = pref_v[lo]
    if len(core_items) > (3 * count) // 4:
        return None
    for _round in range(6):
        core_cap = capacity - fixed_w
        usable = [(w, v) for w, v in core_items if w <= core_cap]
        if usable:
            cand = fixed_v + _standard(
                usable, core_cap, sum(map(_SECOND, usable)))
        else:
            cand = fixed_v
        if cand > best:
            best = cand
            if bound_num <= best * w_break:
                return best
        gap = bound_num - best * w_break
        violators = []
        for idx, (wi, vi) in enumerate(ordered):
            if in_core[idx] or dev[idx] >= gap:
                continue
            # Exact fractional bound of solutions violating
            # this item's fix, compared against the incumbent.
            if idx < break_idx:
                extra = 0
                k = bisect_right(pref_w, capacity + wi,
                                 idx + 1, count + 1) - 1
                intpart = pref_v[idx] + pref_v[k] - pref_v[idx + 1]
                rem = capacity + wi - pref_w[k]
            elif wi <= capacity:
                extra = vi
                cap_left = capacity - wi
                k = bisect_right(pref_w, cap_left, 0, idx + 1) - 1
                if k < idx:
                    intpart = pref_v[k]
                    rem = cap_left - pref_w[k]
                else:
                    k = bisect_right(pref_w, cap_left + wi,
                                     idx + 1, count + 1) - 1
                    intpart = pref_v[idx] + pref_v[k] - pref_v[idx + 1]
                    rem = cap_left + wi - pref_w[k]
            else:
                continue
            if k >= count:
                if extra + intpart > best:
                    violators.append(idx)
            else:
                wk, vk = ordered[k]
                if (extra + intpart) * wk + rem * vk > best * wk:
                    violators.append(idx)
        if not violators:
            return best
        for idx in violators:
            in_core[idx] = 1
            wi, vi = ordered[idx]
            core_items.append((wi, vi))
            if idx < break_idx:
                fixed_w -= wi
                fixed_v -= vi
        if len(core_items) > (3 * count) // 4:
            return None
    return None


def _trim(weights, values, capacity):
    # Per weight keep only the capacity // w most valuable
    # items (more can never fit); zero-weight items stay.
    from heapq import nlargest
    buckets = [[] for _ in range(capacity + 1)]
    [buckets[w].append(v) for w, v in zip(weights, values)
     if v > 0 and w <= capacity]
    kept = [(0, v) for v in buckets[0]]
    for w in range(1, capacity + 1):
        bucket = buckets[w]
        if bucket:
            keep_n = capacity // w
            if len(bucket) > keep_n:
                bucket = nlargest(keep_n, bucket)
            kept += [(w, v) for v in bucket]
    return kept


def _solve(items, capacity, sum_w, sum_v):
    # Usable items only (weight <= capacity, value > 0).
    if sum_w <= capacity:
        return sum_v
    zero_v = sum(v for w, v in items if w == 0)
    if zero_v:
        items = [(w, v) for w, v in items if w > 0]
        return zero_v + _solve(items, capacity, sum_w, sum_v - zero_v)
    if len(items) >= 24 and min(capacity, sum_v) > 256:
        answer = _core(items, capacity)
        if answer is not None:
            return answer
    return _standard(items, capacity, sum_v)


def main():
    # Judge layout: one .in file under /input; local runs
    # may pass explicit paths instead.
    try:
        names = sorted(os.listdir("/input"))
    except OSError:
        names = []
    in_files = [name for name in names if name.endswith(".in")]
    if in_files:
        input_path = "/input/" + in_files[0]
        output_path = "/output/" + in_files[0][:-3] + ".out"
    elif names:
        input_path = "/input/" + names[0]
        output_path = "/output/" + names[0] + ".out"
    else:
        input_path = sys.argv[1]
        output_path = sys.argv[2]
    with open(input_path, "rb") as handle:
        parts = handle.read().split()
    answers = []
    push_answer = answers.append
    if parts:
        case_count = int(parts[0])
        # Many-case batches convert in one map pass; the
        # rest convert selectively per case.
        preparsed = case_count >= 100
        if preparsed:
            parts = list(map(int, parts))
        cursor = 1
        for _case in range(case_count):
            item_count = int(parts[cursor])
            capacity = int(parts[cursor + 1])
            cursor += 2
            stop = cursor + 2 * item_count
            if item_count < 32:
                if preparsed:
                    chunk = parts
                    base = cursor
                else:
                    chunk = list(map(int, parts[cursor:stop]))
                    base = 0
                cursor = stop
                entries = []
                push_entry = entries.append
                sum_w = 0
                sum_v = 0
                for i in range(base, base + 2 * item_count, 2):
                    w = chunk[i]
                    v = chunk[i + 1]
                    if w <= capacity and v > 0:
                        push_entry((w, v))
                        sum_w += w
                        sum_v += v
                if sum_w <= capacity:
                    push_answer(str(sum_v))
                elif len(entries) <= 5:
                    subsets = [(0, 0)]
                    for iw, iv in entries:
                        subsets += [(a + iw, b + iv) for a, b in subsets
                                    if a + iw <= capacity]
                    push_answer(str(max(b for _a, b in subsets)))
                elif capacity <= 64:
                    push_answer(str(_packed_dp(entries, capacity, sum_v, False)))
                else:
                    push_answer(str(_solve(entries, capacity, sum_w, sum_v)))
                continue
            weights = parts[cursor:stop:2] if preparsed else list(map(int, parts[cursor:stop:2]))
            if sum(weights) <= capacity:
                # Nonnegative weights: every item fits.
                push_answer(str(sum(map(int, parts[cursor + 1:stop:2]))))
            elif capacity <= 2048 and item_count > 4 * capacity:
                values = parts[cursor + 1:stop:2] if preparsed else list(map(int, parts[cursor + 1:stop:2]))
                entries = _trim(weights, values, capacity)
                push_answer(str(_solve(entries, capacity,
                                       sum(map(_FIRST, entries)),
                                       sum(map(_SECOND, entries)))))
            else:
                entries = [(w, v) for w, vp in zip(weights, parts[cursor + 1:stop:2])
                           if w <= capacity and (v := int(vp)) > 0]
                push_answer(str(_solve(entries, capacity,
                                       sum(map(_FIRST, entries)),
                                       sum(map(_SECOND, entries)))))
            cursor = stop
    with open(output_path, "w") as handle:
        if answers:
            handle.write("\n".join(answers) + "\n")


main()
