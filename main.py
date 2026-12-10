import os
import sys
from operator import itemgetter

# Exact 0/1 knapsack solver. Per case: all-fit shortcut, item
# compression, iterative core reduction (exact fractional bounds
# fix items far from the break item; a small core is solved
# exactly and expanded until optimality is proven), and for the
# core a Pareto-frontier DP handing over to a tight SWAR packed
# DP or packed meet-in-the-middle.

_SWAR_CONST = {}


def _swar_constants(lanes, lane_bits):
    # Per-lane constants: 1 in every lane, each lane's top bit, and
    # all-ones. Cached across cases; built arithmetically so tight
    # (non-byte-aligned) lane widths work too.
    key = (lanes, lane_bits)
    const = _SWAR_CONST.get(key)
    if const is None:
        mask_lane = (1 << lane_bits) - 1
        unit = ((1 << (lane_bits * lanes)) - 1) // mask_lane
        high = unit << (lane_bits - 1)
        all_ones = (1 << (lane_bits * lanes)) - 1
        const = (unit, high, all_ones)
        _SWAR_CONST[key] = const
    return const


def _build_packed(segments, lanes, lane_bits):
    # Pack segment fills into one integer (byte-aligned lanes):
    # lane i takes the value of the last segment starting at or
    # before i. segments are (start, value), starts rising.
    lane_bytes = lane_bits // 8
    buf = bytearray(lane_bytes * lanes)
    for idx in range(len(segments)):
        start, value = segments[idx]
        end = segments[idx + 1][0] if idx + 1 < len(segments) else lanes
        if end > start:
            buf[lane_bytes * start:lane_bytes * end] = (
                value.to_bytes(lane_bytes, "little") * (end - start))
    return int.from_bytes(buf, "little")


def _capacity_loop(packed, items, capacity, lane_bits):
    # SWAR capacity DP: lane c = best value with weight at most c.
    # (packed | high) - candidate sets a lane's top bit exactly
    # where the old table wins; top bits expand to lane masks.
    # Lane sums stay below 2**(lane_bits-1): no inter-lane carry.
    unit, high, all_ones = _swar_constants(capacity + 1, lane_bits)
    top_shift = lane_bits - 1
    mask_lane = (1 << lane_bits) - 1
    for iw, iv in items:
        candidate = ((packed + iv * unit) << (lane_bits * iw)) & all_ones
        wins = ((packed | high) - candidate) & high
        packed = candidate ^ (
            (packed ^ candidate) & ((wins >> top_shift) * mask_lane))
    return (packed >> (lane_bits * capacity)) & mask_lane


def _value_loop(packed, items, capacity, total_value, lane_bits):
    # SWAR value-DP transitions, at-least semantics: lane x = least
    # weight achieving value at least x. INF = capacity + 1 and
    # 2*capacity + 1 < 2**(lane_bits-1) keeps INF + w in-lane.
    unit, high, all_ones = _swar_constants(total_value + 1, lane_bits)
    top_shift = lane_bits - 1
    mask_lane = (1 << lane_bits) - 1
    for iw, iv in items:
        candidate = ((packed << (lane_bits * iv)) + iw * unit) & all_ones
        wins = ((candidate | high) - packed) & high
        packed = candidate ^ (
            (packed ^ candidate) & ((wins >> top_shift) * mask_lane))
    lo_bound = 0
    hi_bound = total_value
    while lo_bound < hi_bound:
        mid = (lo_bound + hi_bound + 1) >> 1
        if ((packed >> (lane_bits * mid)) & mask_lane) <= capacity:
            lo_bound = mid
        else:
            hi_bound = mid - 1
    return lo_bound


def packed_capacity_dp(frontier, items, capacity, total_value):
    # Byte-aligned capacity DP seeded from a Pareto frontier.
    lane_bits = max(16, (total_value.bit_length() + 8) // 8 * 8)
    segments = [(fw, -fnegv) for fw, fnegv in frontier]
    packed = _build_packed(segments, capacity + 1, lane_bits)
    return _capacity_loop(packed, items, capacity, lane_bits)


def packed_capacity_dp_tight(items, capacity, total_value):
    # Zero-seed capacity DP at the tightest safe lane width;
    # narrower lanes shrink every big-integer operation.
    return _capacity_loop(0, items, capacity, total_value.bit_length() + 1)


def packed_value_dp_tight(items, capacity, total_value):
    # Zero-seed value DP, tight lanes. Seed: lane 0 = 0, higher
    # lanes = INF, which is INF * (unit - 1).
    lane_bits = (2 * capacity + 1).bit_length() + 1
    unit, _high, _all = _swar_constants(total_value + 1, lane_bits)
    packed = (capacity + 1) * (unit - 1)
    return _value_loop(packed, items, capacity, total_value, lane_bits)


def meet_middle_best(entries, capacity, total_value):
    # Packed meet-in-the-middle: subsets encoded as
    # (weight << value_bits) | value never carry into the weight
    # field, so packed <= limit_packed is exactly weight <=
    # capacity. Entries arrive sorted by descending weight, so
    # the heavy half's subsets stay few. Each half's frontier is
    # built by expansion; a half whose frontier explodes falls
    # back to subset enumeration. Two-pointer combine.
    value_bits = total_value.bit_length()
    value_mask = (1 << value_bits) - 1
    limit_packed = ((capacity + 1) << value_bits) - 1

    def prune_sorted(packed):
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
        # Final prune of a sorted packed list into parallel
        # weight/value lists (the combine sweep reads those).
        mask = value_mask
        vb = value_bits
        weights = []
        values = []
        w_push = weights.append
        v_push = values.append
        peak = -1
        prev_w = -1
        for entry in packed:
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
        limit = limit_packed
        frontier = [0]
        for item_w, item_v in segment:
            delta = (item_w << vb) | item_v
            frontier += [q for p in frontier if (q := p + delta) <= limit]
            if len(frontier) > 1024:
                return None
            frontier.sort()
            prune_sorted(frontier)
        return extract(frontier)

    def subset_frontier(segment):
        vb = value_bits
        limit = limit_packed
        packed = [0]
        prune_at = 2048
        for item_w, item_v in segment:
            delta = (item_w << vb) | item_v
            packed += [q for p in packed if (q := p + delta) <= limit]
            if len(packed) >= prune_at:
                packed.sort()
                before = len(packed)
                prune_sorted(packed)
                if len(packed) * 4 > before * 3:
                    prune_at = len(packed) * 2
        packed.sort()
        return extract(packed)

    half = len(entries) >> 1
    seg_left = entries[:half]
    seg_right = entries[half:]
    front_left = half_frontier(seg_left)
    if front_left is None:
        front_left = subset_frontier(seg_left)
    front_right = half_frontier(seg_right)
    if front_right is None:
        front_right = subset_frontier(seg_right)
    weights_left, values_left = front_left
    weights_right, values_right = front_right
    if len(weights_right) > len(weights_left):
        weights_left, values_left, weights_right, values_right = (
            weights_right, values_right, weights_left, values_left)
    optimum = 0
    pos = len(weights_left) - 1
    for cand_w, cand_v in zip(weights_right, values_right):
        room = capacity - cand_w
        while pos >= 0 and weights_left[pos] > room:
            pos -= 1
        if pos < 0:
            break
        combined = cand_v + values_left[pos]
        if combined > optimum:
            optimum = combined
    return optimum


def trim_by_weight(entries, capacity):
    # At most capacity // w items of weight w can ever fit, so per
    # weight keep only that many of the most valuable ones.
    from heapq import nlargest
    by_weight = [[] for _ in range(capacity + 1)]
    appends = [bucket.append for bucket in by_weight]
    for weight, value in entries:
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


def _solve_standard(entries, capacity, sum_w, sum_v):
    # entries holds usable items only (weight <= capacity,
    # value > 0); sum_w / sum_v are their total weight and value.
    if sum_w <= capacity:
        return sum_v
    count = len(entries)
    if count == 0:
        return 0
    if count == 1:
        return entries[0][1]
    if count == 2:
        (w1, v1), (w2, v2) = entries
        best = v1 if v1 >= v2 else v2
        if w1 + w2 <= capacity and v1 + v2 > best:
            best = v1 + v2
        return best
    prefer_value = sum_v < capacity
    # Direct tight packed DP for small DP dimensions: a packed
    # item over at most ~2048 lanes costs less than a Pareto step
    # once the frontier saturates a visible share of the
    # dimension, and the zero seed makes the tight width free.
    if count >= 12:
        if prefer_value:
            if sum_v <= 2048:
                return packed_value_dp_tight(entries, capacity, sum_v)
        elif capacity <= 2048:
            return packed_capacity_dp_tight(entries, capacity, sum_v)
    entries.sort(reverse=True)
    # Small n with a huge DP dimension: the packed DP can never pay
    # off, so go straight to meet-in-the-middle instead of warming
    # up a frontier that MITM would only rebuild.
    if 16 <= count <= 34 and capacity > 200000 and sum_v > 200000:
        return meet_middle_best(entries, capacity, sum_v)
    dimension = capacity if capacity < sum_v else sum_v
    # Cost model (ns) for abandoning the frontier: Pareto step
    # ~1500 + 300*f, packed item ~1200 + 0.4*lane_bits*dimension,
    # frontier conversion ~3000 + 25*dimension + 300*f. The
    # capacity side seeds a byte-aligned DP from the frontier (or
    # redoes tight from zero when that undercuts seed + width
    # saving); the value side always redoes tight (its seed is
    # one multiply). switch_at is where a step first costs more
    # than a packed item; the sentinel disables the switch.
    if count >= 12 and dimension <= 1000000:
        if prefer_value:
            lane_bits = (2 * capacity + 1).bit_length() + 1
            packed_cost = 1200 + lane_bits * dimension * 2 // 5
            packed_cost_tight = packed_cost
            tight_bits = lane_bits
        else:
            lane_bits = max(16, (sum_v.bit_length() + 8) // 8 * 8)
            tight_bits = sum_v.bit_length() + 1
            packed_cost = 1200 + lane_bits * dimension * 2 // 5
            packed_cost_tight = 1200 + tight_bits * dimension * 2 // 5
        switch_at = max(16, (packed_cost - 1500) // 300 + 1)
    else:
        packed_cost = 0
        packed_cost_tight = 0
        tight_bits = 0
        lane_bits = 0
        switch_at = 1 << 62
    frontier = [(0, 0)]
    for pos in range(count):
        item_w, item_v = entries[pos]
        frontier += [(nw, nv - item_v)
                     for w, nv in frontier if (nw := w + item_w) <= capacity]
        frontier.sort()
        # Prune dominated points in place: keep strictly improving
        # values (writes only move to earlier slots).
        threshold = 1
        keep = 0
        for point in frontier:
            nv = point[1]
            if nv < threshold:
                frontier[keep] = point
                keep += 1
                threshold = nv
        del frontier[keep:]
        remaining_count = count - pos - 1
        if remaining_count:
            frontier_size = len(frontier)
            # Switch when the cost model says the packed DP wins,
            # or when the frontier spans a visible share of the
            # dimension with many items left (saturation ahead).
            if frontier_size >= switch_at and \
                    (remaining_count * (1500 + 300 * frontier_size
                                        - packed_cost) >
                     3000 + 25 * dimension + 300 * frontier_size or
                     (frontier_size * 24 >= dimension
                      and remaining_count >= 24)):
                if prefer_value:
                    return packed_value_dp_tight(entries, capacity, sum_v)
                if tight_bits < lane_bits and \
                        (pos + 1) * packed_cost_tight < \
                        3000 + 25 * dimension + 300 * frontier_size + \
                        remaining_count * (packed_cost - packed_cost_tight):
                    return packed_capacity_dp_tight(
                        entries, capacity, sum_v)
                return packed_capacity_dp(
                    frontier, entries[pos + 1:], capacity, sum_v)
            if 16 <= count <= 34 and frontier_size >= 96 and \
                    remaining_count >= 6 and \
                    frontier_size * remaining_count > 4096:
                return meet_middle_best(entries, capacity, sum_v)
    return -frontier[-1][1]


def _core_solve(entries, capacity):
    # Iterative core reduction (Pisinger-style). Items ordered by
    # exact efficiency; a core window around the fractional break
    # item is solved exactly with earlier items fixed in and later
    # items fixed out. Core solution + fixed-in items is an
    # achievable LB; solutions violating a fix are bounded by
    # exact fractional optima. If every bound is at most LB, LB
    # is optimal; else violating items join the core. Returns the
    # optimum, or None to fall back.
    from bisect import bisect_right
    from itertools import accumulate
    zero_v = 0
    items = []
    for weight, value in entries:
        if weight == 0:
            zero_v += value
        elif weight < 0:
            return None
        else:
            items.append((weight, value))
    count = len(items)
    if count < 24:
        return None
    ordered = sorted(items, key=lambda pair: pair[1] / pair[0], reverse=True)
    # Repair the float-ratio order to the exact ratio order.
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
    if count <= 34:
        # Near-equal efficiencies make every fractional bound
        # nearly tight, so the core would expand to almost every
        # item; meet-in-the-middle handles those cases directly.
        w_first, v_first = ordered[0]
        w_last, v_last = ordered[count - 1]
        spread_num = v_first * w_last - v_last * w_first
        if spread_num * 1000000 < v_first * w_last:
            return None
    get_w = itemgetter(0)
    get_v = itemgetter(1)
    prefix_w = list(accumulate(map(get_w, ordered), initial=0))
    prefix_v = list(accumulate(map(get_v, ordered), initial=0))
    if prefix_w[count] <= capacity:
        return None
    break_idx = bisect_right(prefix_w, capacity) - 1

    # Achievable LB: integer greedy in efficiency order, or the
    # best single item.
    room = capacity
    lb_best = zero_v
    for weight, value in ordered:
        if weight <= room:
            room -= weight
            lb_best += value
    best_single = zero_v + max(map(get_v, ordered))
    if best_single > lb_best:
        lb_best = best_single
    half_window = 5
    lo = break_idx - half_window
    if lo < 0:
        lo = 0
    hi = break_idx + half_window
    if hi > count - 1:
        hi = count - 1
    in_core = bytearray(count)
    for idx in range(lo, hi + 1):
        in_core[idx] = 1
    core_size = hi - lo + 1
    for _round in range(6):
        fixed_w = 0
        fixed_v = zero_v
        core_items = []
        for idx in range(count):
            weight, value = ordered[idx]
            if in_core[idx]:
                core_items.append((weight, value))
            elif idx < break_idx:
                fixed_w += weight
                fixed_v += value
        cap_core = capacity - fixed_w
        usable_core = [(w, v) for w, v in core_items if w <= cap_core]
        lb_core = fixed_v + _solve_standard(
            usable_core, cap_core,
            sum(map(get_w, usable_core)), sum(map(get_v, usable_core)))
        if lb_core > lb_best:
            lb_best = lb_core
        # Violators: fixed items whose fractional bound (dropping
        # a fixed-in item, or taking a fixed-out item) exceeds
        # lb_best. The bound is extra + intpart + rem * v_k / w_k
        # from the fractional fill skipping idx, compared against
        # lb_best by cross-multiplication.
        violators = []
        for idx in range(count):
            if in_core[idx]:
                continue
            wi, vi = ordered[idx]
            if idx < break_idx:
                extra = 0
                cap = capacity
            elif wi <= capacity:
                extra = vi
                cap = capacity - wi
            else:
                continue
            k = bisect_right(prefix_w, cap, 0, idx + 1) - 1
            if k < idx:
                intpart = prefix_v[k]
                rem = cap - prefix_w[k]
            else:
                k = bisect_right(prefix_w, cap + wi, idx + 1, count + 1) - 1
                intpart = prefix_v[idx] + prefix_v[k] - prefix_v[idx + 1]
                rem = cap + wi - prefix_w[k]
            if k >= count:
                if zero_v + extra + intpart > lb_best:
                    violators.append(idx)
            else:
                wk, vk = ordered[k]
                if (zero_v + extra + intpart) * wk + rem * vk > \
                        lb_best * wk:
                    violators.append(idx)
        if not violators:
            return lb_best
        for idx in violators:
            in_core[idx] = 1
        core_size += len(violators)
        if core_size > (3 * count) // 4:
            return None
    return None


def solve_instance(entries, capacity, sum_w, sum_v):
    # entries holds usable items only (weight <= capacity,
    # value > 0); sum_w / sum_v are their total weight and value.
    if sum_w <= capacity:
        return sum_v
    count = len(entries)
    # Shrink oversized item lists before doing any real work: at
    # most capacity // w items of weight w can ever fit.
    if capacity <= 8192 and count > 4 * capacity:
        entries = trim_by_weight(entries, capacity)
        count = len(entries)
        sum_v = sum(value for _w, value in entries)
        sum_w = sum(weight for weight, _v in entries)
        if sum_w <= capacity:
            return sum_v
    if capacity <= 64 and count >= 6:
        return packed_capacity_dp_tight(entries, capacity, sum_v)
    dimension = capacity if capacity < sum_v else sum_v
    if count >= 24 and capacity > 64 and dimension > 256:
        answer = _core_solve(entries, capacity)
        if answer is not None:
            return answer
    return _solve_standard(entries, capacity, sum_w, sum_v)


def entrypoint():
    # Input discovery: prefer the first .in file under /input (the
    # judge layout); fall back to explicit argv paths locally.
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
                elif capacity <= 64 and len(entries) >= 6:
                    answers.append(str(packed_capacity_dp_tight(
                        entries, capacity, sum_v)))
                else:
                    answers.append(str(solve_instance(
                        entries, capacity, sum_w, sum_v)))
                continue
            weights = numbers[cursor:stop:2]
            values = numbers[cursor + 1:stop:2]
            cursor = stop
            if sum(weights) <= capacity:
                # Every item fits (weights are nonnegative), so the
                # answer is the total value.
                answers.append(str(sum(values)))
                continue
            entries = [(w, v) for w, v in zip(weights, values)
                       if w <= capacity and v > 0]
            sum_w = sum(map(get_w, entries))
            sum_v = sum(map(get_v, entries))
            answers.append(str(solve_instance(entries, capacity, sum_w, sum_v)))
    with open(output_path, "w") as handle:
        if answers:
            handle.write("\n".join(answers) + "\n")


entrypoint()
