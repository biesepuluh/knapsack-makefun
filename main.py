import os
import sys
from array import array
from bisect import bisect_right


def meet_middle_best(entries, capacity, total_value):
    # Packed meet-in-the-middle: a subset is encoded as
    # (weight << value_bits) | value. Because subset values stay
    # below 2**value_bits, packed addition never carries into the
    # weight field, so testing against limit_packed is equivalent
    # to testing weight <= capacity.
    count = len(entries)
    half = count >> 1
    value_bits = total_value.bit_length()
    value_mask = (1 << value_bits) - 1
    limit_packed = ((capacity + 1) << value_bits) - 1

    def enumerate_frontier(segment):
        # Build every feasible subset of one half, then keep only
        # the Pareto frontier (weights rising, best values rising).
        packed = [0]
        for item_w, item_v in segment:
            delta = (item_w << value_bits) | item_v
            packed += [q for p in packed if (q := p + delta) <= limit_packed]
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
    # Walk the shorter frontier, binary-searching into the longer one.
    if len(weights_right) > len(weights_left):
        weights_left, values_left, weights_right, values_right = (
            weights_right, values_right, weights_left, values_left)
    optimum = 0
    bisect_fn = bisect_right
    for cand_w, cand_v in zip(weights_right, values_right):
        pos = bisect_fn(weights_left, capacity - cand_w) - 1
        if pos >= 0:
            combined = cand_v + values_left[pos]
            if combined > optimum:
                optimum = combined
    return optimum


def grouped_transition_dp(table, remaining, capacity, total_value, covered):
    # Value DP applied group by group. For a group whose items all
    # share value gv, sorted weights yield convex prefix sums P, so
    # each residue class modulo gv needs the min-plus convolution
    # updated[j] = min_t slice_vals[j-t] + P[t]. Curves
    # f_s(j) = slice_vals[s] + P[j-s] cross at most once and in
    # order of s, letting a lower-envelope sweep finish each
    # convolution in linear time. The extra candidate P[j+1] covers
    # taking more of the group's value than the target itself.
    # See build-log.md for the derivation.
    infinity = float("inf")
    remaining.sort(key=lambda pair: pair[1])
    total_items = len(remaining)
    cursor = 0
    while cursor < total_items:
        # Gather one group: every item sharing the value gv.
        gv = remaining[cursor][1]
        group_weights = []
        while cursor < total_items and remaining[cursor][1] == gv:
            group_weights.append(remaining[cursor][0])
            cursor += 1
        group_weights.sort()
        group_size = len(group_weights)
        # prefix_weights[t] = weight of the t lightest group items.
        prefix_weights = [0] * (group_size + 1)
        running = 0
        for take in range(group_size):
            running += group_weights[take]
            prefix_weights[take + 1] = running
        new_covered = covered + group_size * gv
        if new_covered > total_value:
            new_covered = total_value
        for residue in range(gv):
            if residue > new_covered:
                break
            slice_vals = table[residue:new_covered + 1:gv]
            slice_last = len(slice_vals) - 1
            env_idx = []
            env_from = []
            updated = [0] * (slice_last + 1)
            active = 0
            for col in range(slice_last + 1):
                col_val = slice_vals[col]
                entry_at = col
                # Insert curve col: binary-search where it starts
                # beating the envelope's last curve, popping curves
                # it renders useless.
                while env_idx:
                    last_idx = env_idx[-1]
                    last_val = slice_vals[last_idx]
                    lo = col
                    hi = slice_last + 1
                    while lo < hi:
                        mid = (lo + hi) >> 1
                        tj = mid - col
                        fj = col_val + prefix_weights[tj] if tj <= group_size else infinity
                        tg = mid - last_idx
                        fg = last_val + prefix_weights[tg] if tg <= group_size else infinity
                        if fj <= fg:
                            hi = mid
                        else:
                            lo = mid + 1
                    if lo <= env_from[-1]:
                        env_idx.pop()
                        env_from.pop()
                        continue
                    entry_at = lo
                    break
                if entry_at <= slice_last:
                    env_idx.append(col)
                    env_from.append(entry_at)
                # Move the read pointer to the curve active at col.
                if active >= len(env_idx):
                    active = len(env_idx) - 1
                while active + 1 < len(env_idx) and env_from[active + 1] <= col:
                    active += 1
                chosen = env_idx[active]
                candidate_val = slice_vals[chosen] + prefix_weights[col - chosen]
                if col < group_size:
                    extra = prefix_weights[col + 1]
                    if extra < candidate_val:
                        candidate_val = extra
                updated[col] = candidate_val
            table[residue:new_covered + 1:gv] = updated
        covered = new_covered
    return bisect_right(table, capacity) - 1


def packed_capacity_dp(frontier, leftover, capacity, total_value):
    # Capacity DP packed into a single big integer: lane c, of
    # lane_bits width, stores the best value reachable with weight
    # at most c. Taking an item shifts left by lane_bits*w, adds v
    # per lane (safe: lanes stay below 2**(lane_bits-1), so no
    # carry crosses lanes), then takes a SWAR lane-wise maximum via
    # (packed | high_bits) - candidate, whose top lane bits mark
    # lanes where the old table already wins. lane_bits is the
    # smallest byte width with total_value < 2**(lane_bits-1).
    lane_bits = max(16, (total_value.bit_length() + 8) // 8 * 8)
    lane_bytes = lane_bits // 8
    # Seed lanes from the Pareto frontier: lane c gets the last
    # frontier value whose weight does not exceed c.
    if len(frontier) * 8 < capacity or lane_bits not in (16, 32, 64):
        seed_bytes = bytearray(lane_bytes * (capacity + 1))
        frontier_len = len(frontier)
        for idx in range(frontier_len):
            fw, fnegv = frontier[idx]
            next_w = frontier[idx + 1][0] if idx + 1 < frontier_len else capacity + 1
            if next_w > fw:
                seed_bytes[lane_bytes * fw:lane_bytes * next_w] = (
                    (-fnegv).to_bytes(lane_bytes, "little") * (next_w - fw))
        packed = int.from_bytes(seed_bytes, "little")
    else:
        typecode = {16: "H", 32: "I", 64: "Q"}[lane_bits]
        seed_list = [0] * (capacity + 1)
        frontier_len = len(frontier)
        for idx in range(frontier_len):
            fw, fnegv = frontier[idx]
            next_w = frontier[idx + 1][0] if idx + 1 < frontier_len else capacity + 1
            if next_w > fw:
                seed_list[fw:next_w] = [-fnegv] * (next_w - fw)
        packed = int.from_bytes(array(typecode, seed_list).tobytes(), "little")
    # Lane constants: 1 per lane, each lane's top bit, all-ones.
    unit_lanes = int.from_bytes(
        (b"\x01" + b"\x00" * (lane_bytes - 1)) * (capacity + 1), "little")
    high_bits = int.from_bytes(
        (b"\x00" * (lane_bytes - 1) + b"\x80") * (capacity + 1), "little")
    all_ones = int.from_bytes(b"\xff" * lane_bytes * (capacity + 1), "little")
    mask_lane = (1 << lane_bits) - 1
    top_shift = lane_bits - 1
    mask_cache = {}
    value_cache = {}
    for item_w, item_v in leftover:
        shift_bits = lane_bits * item_w
        keep_mask = mask_cache.get(item_w)
        if keep_mask is None:
            keep_mask = all_ones ^ ((1 << shift_bits) - 1)
            mask_cache[item_w] = keep_mask
        value_packed = value_cache.get(item_v)
        if value_packed is None:
            value_packed = item_v * unit_lanes
            value_cache[item_v] = value_packed
        candidate = ((packed << shift_bits) + value_packed) & keep_mask
        diff = (packed | high_bits) - candidate
        packed = candidate ^ (
            (packed ^ candidate) & (((diff & high_bits) >> top_shift) * mask_lane))
    return (packed >> (lane_bits * capacity)) & mask_lane


def packed_value_dp(frontier, leftover, capacity, total_value):
    # Value DP with at-least semantics in 64-bit lanes: lane x
    # stores the least weight achieving value at least x. Shift
    # zero-fill gives lanes below v the weight w, which is exactly
    # right since the item alone achieves every value below v.
    # INF = 2**60 keeps INF + w inside its lane.
    inf_weight = 1 << 60
    seed_list = [inf_weight] * (total_value + 1)
    seed_list[0] = 0
    prev_value = 0
    for fw, fnegv in frontier:
        fval = -fnegv
        if fval > prev_value:
            seed_list[prev_value + 1:fval + 1] = [fw] * (fval - prev_value)
            prev_value = fval
    packed = int.from_bytes(array("Q", seed_list).tobytes(), "little")
    unit_lanes = int.from_bytes(
        b"\x01\x00\x00\x00\x00\x00\x00\x00" * (total_value + 1), "little")
    high_bits = int.from_bytes(
        b"\x00\x00\x00\x00\x00\x00\x00\x80" * (total_value + 1), "little")
    all_ones = int.from_bytes(b"\xff" * 8 * (total_value + 1), "little")
    mask_lane = (1 << 64) - 1
    weight_cache = {}
    for item_w, item_v in leftover:
        weight_packed = weight_cache.get(item_w)
        if weight_packed is None:
            weight_packed = item_w * unit_lanes
            weight_cache[item_w] = weight_packed
        candidate = ((packed << (64 * item_v)) + weight_packed) & all_ones
        diff = (candidate | high_bits) - packed
        packed = candidate ^ (
            (packed ^ candidate) & (((diff & high_bits) >> 63) * mask_lane))
    # Binary-search the largest value whose lane weight fits.
    lo_bound = 0
    hi_bound = total_value
    while lo_bound < hi_bound:
        mid = (lo_bound + hi_bound + 1) >> 1
        if ((packed >> (64 * mid)) & mask_lane) <= capacity:
            lo_bound = mid
        else:
            hi_bound = mid - 1
    return lo_bound


def continue_with_packed(frontier, leftover, capacity, total_value,
                         covered_value, prefer_value):
    # Hand over from the Pareto frontier to a packed DP covering
    # the items that remain unprocessed.
    if prefer_value:
        # The grouped transition wins when few distinct values
        # remain among the leftover items.
        distinct = len({val for _w, val in leftover})
        if len(leftover) > distinct * (total_value.bit_length() + 2) * 3:
            table = [capacity + 1] * (total_value + 1)
            table[0] = 0
            prev_value = 0
            for fw, fnegv in frontier:
                fval = -fnegv
                if fval > prev_value:
                    table[prev_value + 1:fval + 1] = [fw] * (fval - prev_value)
                    prev_value = fval
            return grouped_transition_dp(
                table, leftover, capacity, total_value, covered_value)
        return packed_value_dp(frontier, leftover, capacity, total_value)
    return packed_capacity_dp(frontier, leftover, capacity, total_value)


def trim_by_weight(entries, capacity):
    # At most capacity // w items of weight w can ever fit, so per
    # weight keep only that many of the most valuable ones.
    by_weight = [[] for _ in range(capacity + 1)]
    for weight, value in entries:
        by_weight[weight].append(value)
    kept = []
    for weight in range(1, capacity + 1):
        bucket = by_weight[weight]
        if bucket:
            bucket.sort(reverse=True)
            limit_keep = capacity // weight
            if len(bucket) > limit_keep:
                del bucket[limit_keep:]
            kept += [(weight, value) for value in bucket]
    return kept


def trim_by_value(entries, total_value):
    # Symmetrically, at most total_value // v items of value v can
    # ever be used, so per value keep only that many lightest.
    by_value = [[] for _ in range(total_value + 1)]
    for weight, value in entries:
        by_value[value].append(weight)
    kept = []
    for value in range(1, total_value + 1):
        bucket = by_value[value]
        if bucket:
            bucket.sort()
            limit_keep = total_value // value
            if len(bucket) > limit_keep:
                del bucket[limit_keep:]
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
    entries.sort(reverse=True)
    dimension = capacity if capacity < sum_v else sum_v
    prefer_value = sum_v < capacity
    # Cost model for abandoning the frontier for a packed DP
    # (nanoseconds): one Pareto step ~1500 + 300*f, one packed item
    # ~1500 + 0.45*lane_bits*dimension, frontier conversion
    # ~3000 + 25*dimension + 300*f. switch_at is the first frontier
    # size where a step costs more than a packed item (never below
    # 16); the huge sentinel disables the switch entirely.
    if count > 24 and dimension <= 1000000:
        if prefer_value:
            packed_cost = 1500 + 29 * dimension
        else:
            lane_bits = max(16, (sum_v.bit_length() + 8) // 8 * 8)
            packed_cost = 1500 + lane_bits * dimension * 9 // 20
        switch_at = max(16, (packed_cost - 1500) // 300 + 1)
    else:
        packed_cost = 0
        switch_at = 1 << 62
    # Meet-in-the-middle wins when remaining frontier work (frontier
    # size times remaining items, frontier still growing) clearly
    # exceeds the roughly 2**(count/2) subsets it would visit.
    mitm_limit = (1 << (count >> 1)) // 2 if 20 <= count <= 30 else -1
    frontier = [(0, 0)]
    covered = 0
    for pos in range(count):
        item_w, item_v = entries[pos]
        frontier += [(w + item_w, nv - item_v)
                     for w, nv in frontier if w + item_w <= capacity]
        frontier.sort()
        # Prune dominated points: keep strictly improving values.
        threshold = 1
        pruned = []
        for point in frontier:
            if point[1] < threshold:
                pruned.append(point)
                threshold = point[1]
        frontier = pruned
        covered += item_v
        frontier_size = len(frontier)
        remaining_count = count - pos - 1
        if remaining_count:
            if frontier_size >= switch_at and \
                    remaining_count * (1500 + 300 * frontier_size
                                       - packed_cost) > \
                    3000 + 25 * dimension + 300 * frontier_size:
                return continue_with_packed(
                    frontier, entries[pos + 1:], capacity, sum_v,
                    covered, prefer_value)
            if frontier_size >= 32 and 0 <= mitm_limit < frontier_size * remaining_count:
                return meet_middle_best(entries, capacity, sum_v)
    return -frontier[-1][1]


def entrypoint():
    # Input discovery: prefer the first .in file under /input (the
    # judge layout); fall back to explicit argv paths locally.
    try:
        dir_entries = os.listdir("/input")
    except OSError:
        dir_entries = []
    input_files = sorted(name for name in dir_entries if name.endswith(".in"))
    if input_files:
        dir_entries = input_files
    if dir_entries:
        input_path = "/input/" + dir_entries[0]
        stem = dir_entries[0][:-3] if dir_entries[0].endswith(".in") else dir_entries[0]
        output_path = "/output/" + stem + ".out"
    else:
        input_path = sys.argv[1]
        output_path = sys.argv[2]
    with open(input_path, "rb") as handle:
        raw = handle.read()
    numbers = list(map(int, raw.split()))
    answers = []
    if numbers:
        cases = numbers[0]
        cursor = 1
        for _case in range(cases):
            item_count = numbers[cursor]
            capacity = numbers[cursor + 1]
            cursor += 2
            stop = cursor + 2 * item_count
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
            answers.append(str(solve_instance(entries, capacity, sum_w, sum_v)))
    with open(output_path, "w") as handle:
        if answers:
            handle.write("\n".join(answers) + "\n")


entrypoint()
