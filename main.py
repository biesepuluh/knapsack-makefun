import os
import sys
from bisect import bisect_right


def mitm(items, W, tv):
    # Meet in the middle over packed integers: each subset is stored as
    # (weight << shift) | value, where shift leaves room for any subset
    # value (subset values never exceed tv < 2**shift, so adding a packed
    # item never carries into the weight part). Sorting packed ints is
    # faster than sorting tuples, and q <= lim is exactly weight <= W.
    n = len(items)
    h = n // 2
    shift = tv.bit_length()
    mask = (1 << shift) - 1
    lim = ((W + 1) << shift) - 1

    def enum(part):
        pairs = [0]
        for wi, vi in part:
            d = (wi << shift) | vi
            pairs += [q for p in pairs if (q := p + d) <= lim]
        pairs.sort()
        ws = []
        vs = []
        best = -1
        for p in pairs:
            v = p & mask
            if v > best:
                w = p >> shift
                if ws and ws[-1] == w:
                    vs[-1] = v
                else:
                    ws.append(w)
                    vs.append(v)
                best = v
        return ws, vs

    ws_a, vs_a = enum(items[:h])
    ws_b, vs_b = enum(items[h:])
    if len(ws_b) > len(ws_a):
        ws_a, vs_a, ws_b, vs_b = ws_b, vs_b, ws_a, vs_a
    best = 0
    br = bisect_right
    for w2, v2 in zip(ws_b, vs_b):
        i = br(ws_a, W - w2) - 1
        if i >= 0:
            c = v2 + vs_a[i]
            if c > best:
                best = c
    return best


def grouped_value_dp(dp, rem, W, tv, cv):
    # Value DP over the remaining items grouped by value. For a group of
    # value v with weights sorted ascending and prefix sums P[t] (the
    # cheapest way to take t of them), the transition on each residue
    # class x = r + j*v is b[j] = min_t a[j-t] + P[t], where a[j] is the
    # old dp. P is convex, so the functions f_s(j) = a[s] + P[j-s] cross
    # each other at most once in order of s; a lower-envelope sweep with
    # binary-searched crossings evaluates the transition in O(V log V)
    # per group instead of O(group size * V). The extra candidate
    # P[j+1] covers taking more group value than x (the rest then needs
    # value at least a negative number, i.e. weight 0).
    inf = float("inf")
    rem.sort(key=lambda p: p[1])
    n = len(rem)
    i = 0
    while i < n:
        v = rem[i][1]
        ws = []
        while i < n and rem[i][1] == v:
            ws.append(rem[i][0])
            i += 1
        ws.sort()
        k = len(ws)
        prefix = [0] * (k + 1)
        s = 0
        for t in range(k):
            s += ws[t]
            prefix[t + 1] = s
        nc = cv + k * v
        if nc > tv:
            nc = tv
        for r in range(v):
            if r > nc:
                break
            a = dp[r:nc + 1:v]
            m = len(a) - 1
            env_s = []
            env_start = []
            b = [0] * (m + 1)
            ptr = 0
            for j in range(m + 1):
                aj = a[j]
                start = j
                while env_s:
                    sg = env_s[-1]
                    asg = a[sg]
                    lo = j
                    hi = m + 1
                    while lo < hi:
                        mid = (lo + hi) // 2
                        tj = mid - j
                        fj = aj + prefix[tj] if tj <= k else inf
                        tg = mid - sg
                        fg = asg + prefix[tg] if tg <= k else inf
                        if fj <= fg:
                            hi = mid
                        else:
                            lo = mid + 1
                    if lo <= env_start[-1]:
                        env_s.pop()
                        env_start.pop()
                        continue
                    start = lo
                    break
                if start <= m:
                    env_s.append(j)
                    env_start.append(start)
                if ptr >= len(env_s):
                    ptr = len(env_s) - 1
                while ptr + 1 < len(env_s) and env_start[ptr + 1] <= j:
                    ptr += 1
                s = env_s[ptr]
                val = a[s] + prefix[j - s]
                if j < k:
                    pj = prefix[j + 1]
                    if pj < val:
                        val = pj
                b[j] = val
            dp[r:nc + 1:v] = b
        cv = nc
    return bisect_right(dp, W) - 1


def dp_from_frontier(pairs, rem, W, tv, pv, use_value):
    # Continue from a Pareto frontier with a DP over the remaining items.
    # pairs holds (weight, -value) frontier points of the processed items;
    # pv is the total value of the processed items.
    if use_value:
        # dp[x] = least weight achieving value at least x.
        inf = W + 1
        dp = [inf] * (tv + 1)
        dp[0] = 0
        prev_v = 0
        for w, nv in pairs:
            v = -nv
            if v > prev_v:
                dp[prev_v + 1:v + 1] = [w] * (v - prev_v)
                prev_v = v
        rem.sort(key=lambda p: p[1])
        groups = 0
        prev_v = -1
        for w, v in rem:
            if v != prev_v:
                groups += 1
                prev_v = v
        if len(rem) > groups * (tv.bit_length() + 2) * 3:
            return grouped_value_dp(dp, rem, W, tv, pv)
        cv = pv
        for w, v in rem:
            nc = cv + v
            if nc > tv:
                nc = tv
            dp[v:nc + 1] = [a if a <= b + w else b + w
                            for a, b in zip(dp[v:nc + 1], dp)]
            if v > 1:
                # The item alone achieves every value below v, so those
                # entries also improve to at most w. Without this the
                # array stops being nondecreasing and the final bisect
                # can land on the wrong answer.
                dp[1:v] = [a if a <= w else w for a in dp[1:v]]
            cv = nc
        return bisect_right(dp, W) - 1
    # dp[c] = best value with weight exactly c (sentinel below zero when
    # unreachable; the sentinel can creep up by at most tv in total).
    dp = [-tv - 1] * (W + 1)
    for w, nv in pairs:
        dp[w] = -nv
    cm = pairs[-1][0]
    rem.reverse()
    for w, v in rem:
        nc = cm + w
        if nc > W:
            nc = W
        dp[w:nc + 1] = [a if a >= b + v else b + v
                        for a, b in zip(dp[w:nc + 1], dp)]
        cm = nc
    return max(dp)


def compress_by_weight(items, W):
    # At most W // w items of weight w can fit; keep the most valuable.
    buckets = [[] for _ in range(W + 1)]
    for w, v in items:
        buckets[w].append(v)
    red = []
    for w in range(1, W + 1):
        b = buckets[w]
        if b:
            b.sort(reverse=True)
            k = W // w
            if len(b) > k:
                del b[k:]
            red += [(w, v) for v in b]
    return red


def compress_by_value(items, tv):
    # At most tv // v items of value v can be used; keep the lightest.
    buckets = [[] for _ in range(tv + 1)]
    for w, v in items:
        buckets[v].append(w)
    red = []
    for v in range(1, tv + 1):
        b = buckets[v]
        if b:
            b.sort()
            k = tv // v
            if len(b) > k:
                del b[k:]
            red += [(w, v) for w in b]
    return red


def solve_case(items, W, tw, tv):
    # items: usable items (weight <= W, value > 0); tw/tv their totals.
    if tw <= W:
        return tv
    n = len(items)
    if W <= 8192 and n > 4 * W:
        items = compress_by_weight(items, W)
        n = len(items)
        tv = sum(v for w, v in items)
    elif tv <= 8192 and n > 4 * tv:
        items = compress_by_value(items, tv)
        n = len(items)
        tv = sum(v for w, v in items)
    items.sort(reverse=True)
    dim = W if W < tv else tv
    use_value = tv < W
    # Switch to meet-in-the-middle when the frontier work still ahead
    # (frontier size times remaining items, and the frontier only grows)
    # clearly exceeds the packed enumeration cost of about 2**(n/2)
    # subsets. The factor 1/2 leaves room for frontier growth.
    mitm_budget = (1 << (n // 2)) // 2 if 20 <= n <= 30 else -1
    pairs = [(0, 0)]
    pv = 0
    for idx in range(n):
        wi, vi = items[idx]
        pairs += [(w + wi, nv - vi) for w, nv in pairs if w + wi <= W]
        pairs.sort()
        best = 1
        out = []
        for p in pairs:
            if p[1] < best:
                out.append(p)
                best = p[1]
        pairs = out
        pv += vi
        f = len(pairs)
        # Switch only when the DP work saved over the remaining items
        # outweighs the O(dim) frontier conversion (per-item costs are
        # roughly f * 300 ns for Pareto vs dim * 45 ns for a DP, hence
        # the f * 6 > dim form).
        if f * 6 > dim and dim <= 4000000 and \
                (n - idx - 1) * (f * 6 - dim) > dim * 2:
            return dp_from_frontier(pairs, items[idx + 1:], W, tv, pv,
                                    use_value)
        if 0 <= mitm_budget < f * (n - idx - 1):
            return mitm(items, W, tv)
    return -pairs[-1][1]


def main():
    try:
        names = os.listdir("/input")
    except OSError:
        names = []
    in_files = sorted(x for x in names if x.endswith(".in"))
    if in_files:
        names = in_files
    if names:
        in_path = "/input/" + names[0]
        base = names[0][:-3] if names[0].endswith(".in") else names[0]
        out_path = "/output/" + base + ".out"
    else:
        in_path = sys.argv[1]
        out_path = sys.argv[2]
    with open(in_path, "rb") as fh:
        data = fh.read()
    ints = list(map(int, data.split()))
    out = []
    if ints:
        t = ints[0]
        i = 1
        for _ in range(t):
            n = ints[i]
            w_cap = ints[i + 1]
            i += 2
            end = i + 2 * n
            items = []
            append = items.append
            tw = 0
            tv = 0
            for j in range(i, end, 2):
                w = ints[j]
                v = ints[j + 1]
                if w <= w_cap and v > 0:
                    append((w, v))
                    tw += w
                    tv += v
            i = end
            out.append(str(solve_case(items, w_cap, tw, tv)))
    with open(out_path, "w") as fh:
        if out:
            fh.write("\n".join(out) + "\n")


main()
