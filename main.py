import os
import sys
from operator import itemgetter

# Exact 0/1 knapsack solver, method chosen per case: all-fit
# shortcut, per-weight item compression, Pisinger-style core
# reduction (exact fractional bounds fix items far from the break
# item; the core is solved exactly and expanded until optimality
# is proven), and for the remaining work a Pareto-frontier DP
# that hands over to a SWAR packed DP (whole DP table in one big
# integer, one lane per capacity or value) or packed
# meet-in-the-middle. Tiny cases take a fast lane.

_SWAR = {}


def _swar_const(lanes, lane_bits):
    # Cached per-lane constants: 1 in every lane, each lane's top
    # bit, all-ones. Built arithmetically so tight (non-byte-
    # aligned) lane widths work too.
    key = (lanes, lane_bits)
    const = _SWAR.get(key)
    if const is None:
        mask_lane = (1 << lane_bits) - 1
        unit = ((1 << (lane_bits * lanes)) - 1) // mask_lane
        const = (unit, unit << (lane_bits - 1),
                 (1 << (lane_bits * lanes)) - 1)
        _SWAR[key] = const
    return const


def _capacity_loop(packed, items, capacity, lane_bits):
    # SWAR capacity DP: lane c = best value with weight at most
    # c. (packed | high) - cand sets a lane's top bit exactly
    # where the old table wins; top bits expand to lane masks.
    # Lane sums stay below 2**(lane_bits-1): no inter-lane carry.
    unit, high, all_ones = _swar_const(capacity + 1, lane_bits)
    top = lane_bits - 1
    mask_lane = (1 << lane_bits) - 1
    for iw, iv in items:
        cand = ((packed + iv * unit) << (lane_bits * iw)) & all_ones
        wins = ((packed | high) - cand) & high
        packed = cand ^ ((packed ^ cand) & ((wins >> top) * mask_lane))
    return (packed >> (lane_bits * capacity)) & mask_lane


def _value_loop(packed, items, capacity, total_value, lane_bits):
    # SWAR value DP, at-least semantics: lane x = least weight
    # achieving value at least x. INF = capacity + 1 and
    # 2*capacity + 1 < 2**(lane_bits-1) keeps INF + w in-lane.
    unit, high, all_ones = _swar_const(total_value + 1, lane_bits)
    top = lane_bits - 1
    mask_lane = (1 << lane_bits) - 1
    for iw, iv in items:
        cand = ((packed << (lane_bits * iv)) + iw * unit) & all_ones
        wins = ((cand | high) - packed) & high
        packed = cand ^ ((packed ^ cand) & ((wins >> top) * mask_lane))
    lo, hi = 0, total_value
    while lo < hi:
        mid = (lo + hi + 1) >> 1
        if ((packed >> (lane_bits * mid)) & mask_lane) <= capacity:
            lo = mid
        else:
            hi = mid - 1
    return lo


def capacity_dp_tight(items, capacity, total_value):
    # Zero-seed capacity DP at the tightest safe lane width.
    return _capacity_loop(0, items, capacity, total_value.bit_length() + 1)


def value_dp_tight(items, capacity, total_value):
    # Zero-seed value DP, tight lanes. Seed: lane 0 = 0, higher
    # lanes = INF, which is INF * (unit - 1).
    lane_bits = (2 * capacity + 1).bit_length() + 1
    unit, _high, _all = _swar_const(total_value + 1, lane_bits)
    return _value_loop((capacity + 1) * (unit - 1), items, capacity,
                       total_value, lane_bits)


def meet_middle(entries, capacity, total_value):
    # Packed meet-in-the-middle: a subset is encoded as
    # (weight << value_bits) | value, so packed <= limit is
    # exactly weight <= capacity. Each half's Pareto frontier is
    # built by expansion (falling back to subset enumeration if
    # it explodes); the halves combine with a two-pointer sweep.
    value_bits = total_value.bit_length()
    value_mask = (1 << value_bits) - 1
    limit = ((capacity + 1) << value_bits) - 1

    def prune(packed):
        # packed sorted ascending: compact in place to strictly
        # improving values (writes only move to earlier slots).
        mask = value_mask
        vb = value_bits
        peak = -1
        prev_w = -1
        keep = 0
        for entry in packed:
            val = entry & mask
            if val > peak:
                wt = entry >> vb
                if wt == prev_w:
                    packed[keep - 1] = entry
                else:
                    packed[keep] = entry
                    keep += 1
                    prev_w = wt
                peak = val
        del packed[keep:]
        return packed

    def extract(packed):
        # packed sorted ascending: build the Pareto frontier as
        # parallel weight/value lists in one pass, stopping at
        # the weight limit (overweight subsets sort last).
        mask = value_mask
        vb = value_bits
        lim = limit
        weights = []
        values = []
        w_push = weights.append
        v_push = values.append
        peak = -1
        prev_w = -1
        for entry in packed:
            if entry > lim:
                break
            val = entry & mask
            if val > peak:
                wt = entry >> vb
                if wt == prev_w:
                    values[-1] = val
                else:
                    w_push(wt)
                    v_push(val)
                    prev_w = wt
                peak = val
        return weights, values

    def half_frontier(segment):
        vb = value_bits
        lim = limit
        frontier = [0]
        fsort = frontier.sort
        for iw, iv in segment:
            delta = (iw << vb) | iv
            frontier += [q for p in frontier if (q := p + delta) <= lim]
            if len(frontier) > 256:
                return None
            fsort()
            prune(frontier)
        return extract(frontier)

    def plain_hs(segment):
        # Horowitz-Sahni enumeration for a half whose frontier
        # explodes (near-proportional values barely prune): the
        # appended shifted copy of a sorted list is itself
        # sorted, so each in-place sort is a C-speed merge of
        # two runs; one extract pass at the end.
        vb = value_bits
        packed = [0]
        psort = packed.sort
        for iw, iv in segment:
            delta = (iw << vb) | iv
            packed += [p + delta for p in packed]
            psort()
        return extract(packed)

    half = len(entries) >> 1
    left = half_frontier(entries[:half])
    if left is None:
        left = plain_hs(entries[:half])
    right = half_frontier(entries[half:])
    if right is None:
        right = plain_hs(entries[half:])
    wl, vl = left
    wr, vr = right
    if len(wr) > len(wl):
        wl, vl, wr, vr = wr, vr, wl, vl
    best = 0
    pos = len(wl) - 1
    for cand_w, cand_v in zip(wr, vr):
        room = capacity - cand_w
        while pos >= 0 and wl[pos] > room:
            pos -= 1
        if pos < 0:
            break
        combined = cand_v + vl[pos]
        if combined > best:
            best = combined
    return best


def trim(pairs, capacity):
    # At most capacity // w items of weight w can ever fit, so
    # per weight keep only that many of the most valuable ones.
    # pairs may be a zip of parallel weight/value lists or an
    # entries list; unusable items are filtered in the pass.
    from heapq import nlargest
    by_weight = [[] for _ in range(capacity + 1)]
    appends = [bucket.append for bucket in by_weight]
    for weight, value in pairs:
        if value > 0 and weight <= capacity:
            appends[weight](value)
    kept = [(0, value) for value in by_weight[0]]
    for weight in range(1, capacity + 1):
        bucket = by_weight[weight]
        if bucket:
            limit_keep = capacity // weight
            if len(bucket) > limit_keep:
                bucket = nlargest(limit_keep, bucket)
            kept += [(weight, value) for value in bucket]
    return kept


def solve_standard(entries, capacity, sum_w, sum_v):
    # entries holds usable items only (weight <= capacity,
    # value > 0); sum_w / sum_v are their totals.
    if sum_w <= capacity:
        return sum_v
    count = len(entries)
    # Exactly proportional values (v_i / w_i constant) make the
    # optimum a subset-sum: maximize subset weight with a
    # bitset, then scale by the ratio. Detection breaks at the
    # first non-proportional item, so it costs almost nothing
    # on ordinary cases.
    w0, v0 = entries[0]
    if w0 > 0 and capacity <= 1000000 and \
            all(v * w0 == v0 * w for w, v in entries):
        bits = 1
        mask = (1 << (capacity + 1)) - 1
        for w, _v in entries:
            bits = (bits | (bits << w)) & mask
        return (bits.bit_length() - 1) * v0 // w0
    prefer_value = sum_v < capacity
    # Direct tight packed DP for small DP dimensions: the zero
    # seed makes the tight width free.
    if count >= 12:
        if prefer_value:
            if sum_v <= 2048:
                return value_dp_tight(entries, capacity, sum_v)
        elif capacity <= 2048:
            return capacity_dp_tight(entries, capacity, sum_v)
    entries.sort(reverse=True)
    # Small n with a huge DP dimension: packed DP can never pay
    # off, so go straight to meet-in-the-middle.
    if 16 <= count <= 34 and capacity > 200000 and sum_v > 200000:
        return meet_middle(entries, capacity, sum_v)
    dimension = capacity if capacity < sum_v else sum_v
    # Cost model (ns) for abandoning the frontier and redoing
    # the tight packed DP from zero: Pareto step ~1500 + 300*f,
    # packed item ~1200 + 0.4*lane_bits*dimension. Switch when
    # the remaining Pareto steps cost more than the packed DP
    # over all items, or when the frontier saturates a visible
    # share of the dimension with many items left.
    if count >= 12 and dimension <= 1000000:
        if prefer_value:
            lane_bits = (2 * capacity + 1).bit_length() + 1
        else:
            lane_bits = sum_v.bit_length() + 1
        packed_cost = 1200 + lane_bits * dimension * 2 // 5
        switch_at = max(16, (packed_cost - 1500) // 300 + 1)
    else:
        packed_cost = 0
        switch_at = 1 << 62
    frontier = [(0, 0)]
    fsort = frontier.sort
    for pos in range(count):
        item_w, item_v = entries[pos]
        frontier += [(nw, nv - item_v)
                     for w, nv in frontier if (nw := w + item_w) <= capacity]
        fsort()
        # Prune dominated points in place: keep strictly
        # improving values (writes only move to earlier slots).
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
            if fsize >= switch_at and \
                    (remaining * (1500 + 300 * fsize - packed_cost) >
                     (pos + 1) * packed_cost or
                     (fsize * 24 >= dimension and remaining >= 24)):
                if prefer_value:
                    return value_dp_tight(entries, capacity, sum_v)
                return capacity_dp_tight(entries, capacity, sum_v)
            if 16 <= count <= 34 and fsize >= 96 and remaining >= 6 and \
                    fsize * remaining > 4096:
                return meet_middle(entries, capacity, sum_v)
    return -frontier[-1][1]


def core_solve(entries, capacity):
    # Iterative core reduction. Items ordered by exact
    # efficiency; a core window around the fractional break item
    # is solved exactly with earlier items fixed in and later
    # items fixed out. Core solution + fixed-in items is an
    # achievable lower bound; if the fractional optimum already
    # meets it, it is optimal. Otherwise solutions violating a
    # fix are bounded by exact fractional optima and violating
    # items join the core. Returns the optimum, or None to fall
    # back to the standard solver.
    from bisect import bisect_right
    from itertools import accumulate
    zero_v = 0
    max_v = 0
    items = []
    for weight, value in entries:
        if weight == 0:
            zero_v += value
        elif weight < 0:
            return None
        else:
            items.append((weight, value))
            if value > max_v:
                max_v = value
    count = len(items)
    if count < 24:
        return None
    ordered = sorted(items, key=lambda pair: pair[1] / pair[0], reverse=True)
    # Repair the float-ratio order to the exact ratio order.
    swaps = 0
    pos = 0
    limit_swaps = 8 * count
    while pos < count - 1:
        w1, v1 = ordered[pos]
        w2, v2 = ordered[pos + 1]
        if v1 * w2 < v2 * w1:
            ordered[pos], ordered[pos + 1] = ordered[pos + 1], ordered[pos]
            swaps += 1
            if swaps > limit_swaps:
                return None
            if pos:
                pos -= 1
        else:
            pos += 1
    # Near-equal efficiencies make every fractional bound nearly
    # tight, so the core would expand to almost every item; the
    # standard solver handles those cases directly.
    w_first, v_first = ordered[0]
    w_last, v_last = ordered[count - 1]
    if (v_first * w_last - v_last * w_first) * 1000000 < v_first * w_last:
        return None
    get_w = itemgetter(0)
    get_v = itemgetter(1)
    prefix_w = list(accumulate(map(get_w, ordered), initial=0))
    prefix_v = list(accumulate(map(get_v, ordered), initial=0))
    if prefix_w[count] <= capacity:
        return None
    break_idx = bisect_right(prefix_w, capacity) - 1
    # Fractional optimum (upper bound), as a numerator over the
    # break item's weight.
    w_break, v_break = ordered[break_idx]
    bound_num = (zero_v + prefix_v[break_idx]) * w_break + \
        (capacity - prefix_w[break_idx]) * v_break
    # Achievable lower bound: integer greedy in efficiency
    # order, or the best single item.
    room = capacity
    lb_best = zero_v
    for weight, value in ordered:
        if weight <= room:
            room -= weight
            lb_best += value
    if zero_v + max_v > lb_best:
        lb_best = zero_v + max_v
    if bound_num <= lb_best * w_break:
        return lb_best
    lo = break_idx - 5
    if lo < 0:
        lo = 0
    hi = break_idx + 5
    if hi > count - 1:
        hi = count - 1
    in_core = bytearray(count)
    for idx in range(lo, hi + 1):
        in_core[idx] = 1
    core_items = ordered[lo:hi + 1]
    # Items before lo are all fixed in.
    fixed_w = prefix_w[lo]
    fixed_v = zero_v + prefix_v[lo]
    core_size = hi - lo + 1
    for _round in range(6):
        cap_core = capacity - fixed_w
        usable_core = [(w, v) for w, v in core_items if w <= cap_core]
        lb_core = fixed_v + solve_standard(
            usable_core, cap_core,
            sum(map(get_w, usable_core)), sum(map(get_v, usable_core)))
        if lb_core > lb_best:
            lb_best = lb_core
            if bound_num <= lb_best * w_break:
                return lb_best
        # Violators: fixed items whose fractional bound
        # (dropping a fixed-in item, or taking a fixed-out item)
        # exceeds lb_best. The bound is extra + intpart +
        # rem * v_k / w_k from the fractional fill skipping
        # idx, compared against lb_best by cross-multiplication.
        violators = []
        for idx in range(count):
            if in_core[idx]:
                continue
            wi, vi = ordered[idx]
            if idx < break_idx:
                # The fill skipping idx reaches past idx, so the
                # first bisect of the general form is settled.
                extra = 0
                k = bisect_right(prefix_w, capacity + wi,
                                 idx + 1, count + 1) - 1
                intpart = prefix_v[idx] + prefix_v[k] - prefix_v[idx + 1]
                rem = capacity + wi - prefix_w[k]
            elif wi <= capacity:
                extra = vi
                cap = capacity - wi
                k = bisect_right(prefix_w, cap, 0, idx + 1) - 1
                if k < idx:
                    intpart = prefix_v[k]
                    rem = cap - prefix_w[k]
                else:
                    k = bisect_right(prefix_w, cap + wi,
                                     idx + 1, count + 1) - 1
                    intpart = prefix_v[idx] + prefix_v[k] - prefix_v[idx + 1]
                    rem = cap + wi - prefix_w[k]
            else:
                continue
            if k >= count:
                if zero_v + extra + intpart > lb_best:
                    violators.append(idx)
            else:
                wk, vk = ordered[k]
                if (zero_v + extra + intpart) * wk + rem * vk > lb_best * wk:
                    violators.append(idx)
        if not violators:
            return lb_best
        for idx in violators:
            in_core[idx] = 1
            wi, vi = ordered[idx]
            core_items.append((wi, vi))
            if idx < break_idx:
                fixed_w -= wi
                fixed_v -= vi
        core_size += len(violators)
        if core_size > (3 * count) // 4:
            return None
    return None


def solve_instance(entries, capacity, sum_w, sum_v):
    # entries holds usable items only (weight <= capacity,
    # value > 0); sum_w / sum_v are their totals.
    if sum_w <= capacity:
        return sum_v
    count = len(entries)
    # Shrink oversized item lists before real work: at most
    # capacity // w items of weight w can ever fit.
    if capacity <= 8192 and count > 4 * capacity:
        entries = trim(entries, capacity)
        count = len(entries)
        sum_v = sum(value for _w, value in entries)
        sum_w = sum(weight for weight, _v in entries)
        if sum_w <= capacity:
            return sum_v
    if capacity <= 64 and count >= 6:
        return capacity_dp_tight(entries, capacity, sum_v)
    dimension = capacity if capacity < sum_v else sum_v
    if count >= 24 and capacity > 64 and dimension > 256:
        answer = core_solve(entries, capacity)
        if answer is not None:
            return answer
    return solve_standard(entries, capacity, sum_w, sum_v)


def entrypoint():
    # Input discovery: prefer the first .in file under /input
    # (the judge layout); fall back to explicit argv paths.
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
        raw = handle.read()
    numbers = list(map(int, raw.split()))
    answers = []
    if numbers:
        cursor = 1
        get_w = itemgetter(0)
        get_v = itemgetter(1)
        for _case in range(numbers[0]):
            item_count = numbers[cursor]
            capacity = numbers[cursor + 1]
            cursor += 2
            stop = cursor + 2 * item_count
            if item_count < 32:
                # Fast lane for tiny cases: build usable items
                # and totals in one pass, then answer directly.
                entries = []
                push = entries.append
                sum_w = 0
                sum_v = 0
                for offset in range(cursor, stop, 2):
                    weight = numbers[offset]
                    value = numbers[offset + 1]
                    if weight <= capacity and value > 0:
                        push((weight, value))
                        sum_w += weight
                        sum_v += value
                cursor = stop
                if sum_w <= capacity:
                    answers.append(str(sum_v))
                    continue
                if len(entries) <= 5:
                    subs = [(0, 0)]
                    for iw, iv in entries:
                        subs += [(a + iw, b + iv) for a, b in subs
                                 if a + iw <= capacity]
                    answers.append(str(max(b for _a, b in subs)))
                    continue
                if capacity <= 64:
                    answers.append(str(capacity_dp_tight(
                        entries, capacity, sum_v)))
                    continue
                answers.append(str(solve_instance(
                    entries, capacity, sum_w, sum_v)))
                continue
            weights = numbers[cursor:stop:2]
            values = numbers[cursor + 1:stop:2]
            cursor = stop
            if sum(weights) <= capacity:
                # Every item fits (weights are nonnegative), so
                # the answer is the total value.
                answers.append(str(sum(values)))
                continue
            if capacity <= 2048 and item_count > 4 * capacity:
                entries = trim(zip(weights, values), capacity)
            else:
                entries = [(w, v) for w, v in zip(weights, values)
                           if w <= capacity and v > 0]
            sum_w = sum(map(get_w, entries))
            sum_v = sum(map(get_v, entries))
            answers.append(str(solve_instance(entries, capacity, sum_w, sum_v)))
    with open(output_path, "w") as handle:
        if answers:
            handle.write("\n".join(answers) + "\n")


entrypoint()
