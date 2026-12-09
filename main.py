import os
import sys
from operator import itemgetter

# Exact 0/1 knapsack solver. Every case meets one of the bounty bounds
# (capacity DP, value DP, n <= 30 meet-in-the-middle, or all-fit), so
# the method is chosen per case: all-fit shortcut, optional item
# compression, a Pareto-frontier DP that hands over to a SWAR packed
# DP (or a grouped value DP) once the frontier grows too large, and
# packed meet-in-the-middle for small n with a fast-growing frontier.

_SWAR_CONST = {}


def _swar_constants(lanes, lane_bits):
    # Per-lane constants for the packed DPs: 1 in every lane, the top
    # bit of every lane, and all-ones. Cached across cases.
    key = (lanes, lane_bits)
    const = _SWAR_CONST.get(key)
    if const is None:
        lane_bytes = lane_bits // 8
        unit = int.from_bytes(
            (b"\x01" + b"\x00" * (lane_bytes - 1)) * lanes, "little")
        high = int.from_bytes(
            (b"\x00" * (lane_bytes - 1) + b"\x80") * lanes, "little")
        all_ones = int.from_bytes(b"\xff" * lane_bytes * lanes, "little")
        const = (unit, high, all_ones)
        _SWAR_CONST[key] = const
    return const


def _build_packed(segments, lanes, lane_bits):
    # Pack segment fills into one integer: lane i (lane_bits wide,
    # little-endian) takes the value of the last segment starting at
    # or before i. segments are (start, value) pairs, starts rising,
    # first start 0.
    lane_bytes = lane_bits // 8
    buf = bytearray(lane_bytes * lanes)
    for idx in range(len(segments)):
        start, value = segments[idx]
        end = segments[idx + 1][0] if idx + 1 < len(segments) else lanes
        if end > start:
            buf[lane_bytes * start:lane_bytes * end] = (
                value.to_bytes(lane_bytes, "little") * (end - start))
    return int.from_bytes(buf, "little")


def packed_capacity_dp(frontier, items, capacity, total_value):
    # Capacity DP packed into one big integer: lane c holds the best
    # value with weight at most c. An item transition adds its value
    # to every lane (no inter-lane carry: lanes and values stay below
    # 2**(lane_bits-1)), shifts left by w lanes, then takes a SWAR
    # lane-wise maximum: (packed | high) - candidate sets a lane's
    # top bit exactly where the old table already wins. frontier is
    # a Pareto frontier to seed from, or None for a zero seed.
    lane_bits = max(16, (total_value.bit_length() + 8) // 8 * 8)
    unit, high, all_ones = _swar_constants(capacity + 1, lane_bits)
    if frontier:
        segments = [(fw, -fnegv) for fw, fnegv in frontier]
        packed = _build_packed(segments, capacity + 1, lane_bits)
    else:
        packed = 0
    top_shift = lane_bits - 1
    mask_lane = (1 << lane_bits) - 1
    prep = [(lane_bits * iw, iv * unit) for iw, iv in items]
    for shift_bits, value_packed in prep:
        candidate = ((packed + value_packed) << shift_bits) & all_ones
        # Lane-top bits of wins mark lanes the old table wins; shift
        # each to its lane base and multiply by mask_lane to fill
        # the whole lane, then select with the expanded mask.
        wins = ((packed | high) - candidate) & high
        packed = candidate ^ (
            (packed ^ candidate) & ((wins >> top_shift) * mask_lane))
    return (packed >> (lane_bits * capacity)) & ((1 << lane_bits) - 1)


def packed_value_dp(frontier, items, capacity, total_value):
    # Value DP with at-least semantics: lane x holds the least weight
    # achieving value at least x. Shift zero-fill gives lanes below
    # an item's value the item's weight, which is exactly right since
    # the item alone achieves every value below its own. Lane width
    # keeps INF + w inside its lane: INF = capacity + 1 and item
    # weights are at most capacity, so 2*capacity + 1 < 2**(lb-1).
    lane_bits = max(16, ((2 * capacity + 1).bit_length() + 8) // 8 * 8)
    unit, high, all_ones = _swar_constants(total_value + 1, lane_bits)
    inf_weight = capacity + 1
    if frontier:
        segments = [(0, 0)]
        prev_value = 0
        for fw, fnegv in frontier:
            fval = -fnegv
            if fval > prev_value:
                segments.append((prev_value + 1, fw))
                prev_value = fval
        if prev_value < total_value:
            segments.append((prev_value + 1, inf_weight))
        packed = _build_packed(segments, total_value + 1, lane_bits)
    else:
        packed = _build_packed(
            [(0, 0), (1, inf_weight)], total_value + 1, lane_bits)
    top_shift = lane_bits - 1
    mask_lane = (1 << lane_bits) - 1
    prep = [(lane_bits * iv, iw * unit) for iw, iv in items]
    for shift_bits, weight_packed in prep:
        candidate = ((packed << shift_bits) + weight_packed) & all_ones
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


def _dc_transition(slice_vals, prefix, group_size):
    # One grouped value-DP transition on a residue slice:
    # out[j] = min over s of slice_vals[s] + prefix[j-s], plus the
    # extra candidate prefix[j+1] (taking more group value than the
    # target). prefix holds convex prefix sums of the group's sorted
    # weights, which makes the cost matrix Monge, so the argmin over
    # s is nondecreasing in j and divide-and-conquer evaluates the
    # whole transition with O(m log m) cheap probes.
    size = len(slice_vals)
    out = [0] * size
    stack = [(0, size - 1, 0, size - 1)]
    while stack:
        j_lo, j_hi, s_lo, s_hi = stack.pop()
        if j_lo > j_hi:
            continue
        mid = (j_lo + j_hi) >> 1
        s_from = mid - group_size
        if s_from < s_lo:
            s_from = s_lo
        if s_from < 0:
            s_from = 0
        s_to = mid if mid < s_hi else s_hi
        best = slice_vals[s_from] + prefix[mid - s_from]
        best_s = s_from
        for s in range(s_from + 1, s_to + 1):
            cand = slice_vals[s] + prefix[mid - s]
            if cand < best:
                best = cand
                best_s = s
        if mid < group_size:
            extra = prefix[mid + 1]
            if extra < best:
                best = extra
        out[mid] = best
        stack.append((j_lo, mid - 1, s_lo, best_s))
        stack.append((mid + 1, j_hi, best_s, s_hi))
    return out


def grouped_value_dp(entries, capacity, total_value):
    # Value DP group by group: items sharing value gv, sorted by
    # weight, have convex prefix sums P, so each residue class modulo
    # gv needs the min-plus convolution out[j] = min_t in[j-t] + P[t],
    # evaluated by _dc_transition. The table uses at-least semantics
    # (least weight achieving value at least x) and is nondecreasing,
    # so a binary search closes it. Entries are consumed by value.
    table = [capacity + 1] * (total_value + 1)
    table[0] = 0
    entries.sort(key=lambda pair: pair[1])
    total_items = len(entries)
    cursor = 0
    covered = 0
    while cursor < total_items:
        gv = entries[cursor][1]
        group_weights = []
        while cursor < total_items and entries[cursor][1] == gv:
            group_weights.append(entries[cursor][0])
            cursor += 1
        group_weights.sort()
        group_size = len(group_weights)
        prefix = [0] * (group_size + 1)
        running = 0
        for take in range(group_size):
            running += group_weights[take]
            prefix[take + 1] = running
        covered += group_size * gv
        if covered > total_value:
            covered = total_value
        for residue in range(gv):
            if residue > covered:
                break
            slice_vals = table[residue:covered + 1:gv]
            table[residue:covered + 1:gv] = _dc_transition(
                slice_vals, prefix, group_size)
    lo_bound = 0
    hi_bound = total_value
    while lo_bound < hi_bound:
        mid = (lo_bound + hi_bound + 1) >> 1
        if table[mid] <= capacity:
            lo_bound = mid
        else:
            hi_bound = mid - 1
    return lo_bound


def meet_middle_best(entries, capacity, total_value):
    # Packed meet-in-the-middle: a subset is encoded as
    # (weight << value_bits) | value. Subset values stay below
    # 2**value_bits, so packed addition never carries into the
    # weight field and comparing against limit_packed is exactly
    # weight <= capacity. Each half is enumerated, pruned to its
    # Pareto frontier (with an adaptive mid-enumeration prune that
    # backs off when pruning stops shrinking the set), and the two
    # frontiers are combined with a two-pointer sweep.
    count = len(entries)
    half = count >> 1
    value_bits = total_value.bit_length()
    value_mask = (1 << value_bits) - 1
    limit_packed = ((capacity + 1) << value_bits) - 1

    def enumerate_frontier(segment):
        packed = [0]
        prune_at = 2048
        for item_w, item_v in segment:
            delta = (item_w << value_bits) | item_v
            packed += [q for p in packed if (q := p + delta) <= limit_packed]
            if len(packed) >= prune_at:
                packed.sort()
                pruned = []
                p_push = pruned.append
                peak = -1
                prev_w = -1
                for entry in packed:
                    val = entry & value_mask
                    if val > peak:
                        wt = entry >> value_bits
                        if wt == prev_w:
                            pruned[-1] = entry
                        else:
                            p_push(entry)
                            prev_w = wt
                        peak = val
                if len(pruned) * 4 > len(packed) * 3:
                    prune_at = len(pruned) * 2
                packed = pruned
        packed.sort()
        weights = []
        values = []
        w_push = weights.append
        v_push = values.append
        peak = -1
        prev_w = -1
        for entry in packed:
            val = entry & value_mask
            if val > peak:
                wt = entry >> value_bits
                if wt == prev_w:
                    values[-1] = val
                else:
                    w_push(wt)
                    v_push(val)
                    prev_w = wt
                peak = val
        return weights, values

    weights_left, values_left = enumerate_frontier(entries[:half])
    weights_right, values_right = enumerate_frontier(entries[half:])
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
    for weight, value in entries:
        by_weight[weight].append(value)
    kept = [(0, value) for value in by_weight[0]]
    for weight in range(1, capacity + 1):
        bucket = by_weight[weight]
        if bucket:
            limit_keep = capacity // weight
            if len(bucket) > limit_keep:
                bucket = nlargest(limit_keep, bucket)
            kept += [(weight, value) for value in bucket]
    return kept


def trim_by_value(entries, total_value):
    # Symmetrically, at most total_value // v items of value v can
    # ever be used, so per value keep only that many lightest.
    from heapq import nsmallest
    by_value = [[] for _ in range(total_value + 1)]
    for weight, value in entries:
        by_value[value].append(weight)
    kept = []
    for value in range(1, total_value + 1):
        bucket = by_value[value]
        if bucket:
            limit_keep = total_value // value
            if len(bucket) > limit_keep:
                bucket = nsmallest(limit_keep, bucket)
            kept += [(weight, value) for weight in bucket]
    return kept


def solve_instance(entries, capacity, sum_w, sum_v):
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
    # Shrink oversized item lists before doing any real work.
    if capacity <= 8192 and count > 4 * capacity:
        entries = trim_by_weight(entries, capacity)
        count = len(entries)
        sum_v = sum(value for _w, value in entries)
        sum_w = sum(weight for weight, _v in entries)
        if sum_w <= capacity:
            return sum_v
    elif sum_v <= 8192 and count > 4 * sum_v:
        entries = trim_by_value(entries, sum_v)
        count = len(entries)
        sum_v = sum(value for _w, value in entries)
        sum_w = sum(weight for weight, _v in entries)
        if sum_w <= capacity:
            return sum_v
    prefer_value = sum_v < capacity
    if prefer_value:
        # The grouped DP wins when few distinct values remain and
        # their residue loops stay short (sum of distinct values
        # bounded).
        distinct = {value for _w, value in entries}
        if len(distinct) <= 32 and sum(distinct) <= 4096 and \
                count > len(distinct) * (sum_v.bit_length() + 2) * 3:
            return grouped_value_dp(entries, capacity, sum_v)
    # Direct packed DP only for tiny capacities, where the frontier
    # is capped at capacity + 1 points and a packed item is cheaper
    # than a Pareto step from the start.
    if capacity <= 64 and count >= 6:
        return packed_capacity_dp(None, entries, capacity, sum_v)
    entries.sort(reverse=True)
    dimension = capacity if capacity < sum_v else sum_v
    # Cost model for abandoning the frontier for a packed DP
    # (nanoseconds): one Pareto step ~1500 + 300*f, one packed item
    # ~1200 + 0.4*lane_bits*dimension, frontier conversion
    # ~3000 + 25*dimension + 300*f. switch_at is the first frontier
    # size where a step costs more than a packed item (never below
    # 16); the huge sentinel disables the switch entirely.
    if count > 24 and dimension <= 1000000:
        if prefer_value:
            lane_bits = max(16, ((2 * capacity + 1).bit_length() + 8) // 8 * 8)
        else:
            lane_bits = max(16, (sum_v.bit_length() + 8) // 8 * 8)
        packed_cost = 1200 + lane_bits * dimension * 2 // 5
        switch_at = max(16, (packed_cost - 1500) // 300 + 1)
    else:
        packed_cost = 0
        switch_at = 1 << 62
    # Meet-in-the-middle wins when remaining frontier work (frontier
    # size times remaining items, frontier still growing) clearly
    # exceeds the roughly 2**(count/2) subsets it would visit.
    mitm_limit = (1 << (count >> 1)) // 4 if 20 <= count <= 30 else -1
    frontier = [(0, 0)]
    for pos in range(count):
        item_w, item_v = entries[pos]
        frontier += [(nw, nv - item_v)
                     for w, nv in frontier if (nw := w + item_w) <= capacity]
        frontier.sort()
        # Prune dominated points: keep strictly improving values.
        threshold = 1
        pruned = []
        for point in frontier:
            if point[1] < threshold:
                pruned.append(point)
                threshold = point[1]
        frontier = pruned
        remaining_count = count - pos - 1
        if remaining_count:
            frontier_size = len(frontier)
            # Switch when the cost model says the packed DP wins, or
            # when the frontier already spans a visible share of the
            # DP dimension with many items left (saturation ahead).
            if frontier_size >= switch_at and \
                    (remaining_count * (1500 + 300 * frontier_size
                                        - packed_cost) >
                     3000 + 25 * dimension + 300 * frontier_size or
                     (frontier_size * 24 >= dimension
                      and remaining_count >= 24)):
                leftover = entries[pos + 1:]
                if prefer_value:
                    return packed_value_dp(
                        frontier, leftover, capacity, sum_v)
                return packed_capacity_dp(
                    frontier, leftover, capacity, sum_v)
            if frontier_size >= 64 and remaining_count >= 8 and \
                    0 <= mitm_limit < frontier_size * remaining_count:
                return meet_middle_best(entries, capacity, sum_v)
    return -frontier[-1][1]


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
                answers.append(
                    str(solve_instance(entries, capacity, sum_w, sum_v)))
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
