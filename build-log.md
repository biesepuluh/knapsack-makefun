# Build log — 0/1 Knapsack Blitz entry

## 2026-12-09 — design notes (before v1)

Scoring: pass every hidden test exactly, then least CPU time wins. Per-test
caps are 1.0–1.6 s on graders roughly 4–5× slower than a fast laptop, so the
solver needs large margins, not just correctness.

Every case meets one of four bounds (capacity DP, value DP, n ≤ 30
meet-in-the-middle, or all-fit), so the solver picks its method per case
instead of committing to one DP.

Benchmarks run before writing v1 (CPU time via `time.process_time`, this
VM is slow and shared, so only relative numbers matter):

- Parsing: `list(map(int, data.split()))` beat a list comprehension and
  crushed an `eval`-after-translate trick (13.8 ms vs ~500 ms for 90k ints).
- Capacity DP: a list-comprehension slice update
  (`[a if a >= b + v else b + v for a, b in zip(dp[w:nc+1], dp)]`) beat
  `map(max, ...)`/`map(add, ...)` and a plain descending loop; a walrus
  variant was no better. Cost ≈ 45 ns per DP cell.
- A "current max weight" slice truncation (`nc`) is only valid with
  exact-weight DP semantics (sentinel for unreachable weights); with
  ≤-capacity semantics it silently undercounts (found by brute-force
  counterexample: items (6,45),(14,4),(4,36),(4,15), W=24 → 85 vs 96).
- Pareto frontier DP (frontier as (weight, −value) pairs, extend by
  comprehension, `sort()`, prune record values): ≈ 250–350 ns per
  frontier element per item. Sorting items by weight descending shrank
  the frontier work (sum of frontier sizes) on almost every shape;
  density order was consistently worse.
- Pareto alone loses when the frontier saturates near the DP dimension
  (v = w shape: 145–297 ms vs 51 ms for capacity DP) and wins big when
  the frontier stays small (n=250, W=4000: 1.4 ms vs 34 ms). Hence the
  adaptive design: run Pareto, switch to a DP when the frontier grows
  past dim/6 (dim = min(W, total value)), converting the frontier into
  the DP array (exact-weight array for capacity DP, at-least array for
  value DP). The conversion is sound because the frontier dominates
  every processed subset.
- Meet-in-the-middle: Pareto crushes it on random values (0.9 ms vs
  68 ms at n=30) but loses when value ≈ weight/1000 (frontier ~28k:
  225 ms vs 70 ms). So MITM is also an adaptive switch, not the default.
- Weight compression (keep top W//w values per weight) turns the
  N=20000, W=60 shape from ~70–240 ms into ~5 ms; trigger it when
  n > 4·W (and symmetrically by value when n > 4·V).
- Filtering usable items: a plain indexed loop computing totals inline
  beat zip-slice and range-comprehension variants on the all-fit shape
  (3.9 ms vs 4.8/5.1 ms per 15000 items).

## 2026-12-09 — v1

Adaptive solver as designed above: all-fit shortcut, optional
compression, Pareto frontier in weight-descending order, switch to
capacity/value DP past frontier > dim/6, switch to tuple-based MITM
when n ≤ 30 and the frontier passes 2^(n/2−3).

Public examples: 4/4 pass. Replica-shape harness (independent textbook
reference: brute force / plain DP loops / textbook MITM), seed 42,
CPU min of 3 subprocess runs including ~28 ms Python startup:

| shape | result | CPU min |
|---|---|---|
| edges16 | PASS | 29.6 ms |
| small1500 | PASS | 48.5 ms |
| allfit3x15000 | PASS | 62.4 ms |
| n20000_W4000_250usable | PASS | 42.4 ms |
| mixed40 | PASS | 61.9 ms |
| mitm_26_28_30 | PASS | 107.3 ms |
| n150_W8000_vw800 | PASS | 72.4 ms |
| n20000_W60 | PASS | 50.0 ms |
| cases20 | PASS | 73.9 ms |
| n500_v1-4_x2 | PASS | 94.9 ms |
| fuzz120 | PASS | 151.0 ms |

Slowest shapes net of startup: mitm (~79 ms, tuple MITM on the
value≈weight/1000 case), n500 (~67 ms, value DP cells), n150/cases20
(~45 ms). Next revisions target those.

## 2026-12-09 — revision 1: packed MITM

Replaced tuple-based MITM enumeration with packed integers
`(weight << shift) | value`, `shift = tv.bit_length()` (subset values
never reach 2**shift, so packed addition cannot carry into the weight
part, and `q <= ((W+1) << shift) - 1` is exactly "weight ≤ W").
Micro-benchmark: 59.5 ms → 27.3 ms (value≈weight/1000) and
52.6 ms → 22.8 ms (random values) at n=30.

Also replaced the fixed MITM switch threshold with a remaining-work
budget: switch when `frontier_size * remaining_items > 2**(n/2) / 2`,
so the switch fires earlier on fast-growing frontiers and never on
small ones (random n=30 frontiers peak near 200).

Harness seed 42 after revision 1: all shapes PASS; mitm_26_28_30 CPU
107.3 ms → 65.0 ms; total 794.2 ms → 747.2 ms (other shapes within
noise).

## 2026-12-09 — revision 2: grouped value DP + at-least fix

Prototyping a grouped value DP exposed a latent bug in the v1/v2 value
DP: the item transition only updated `dp[v:]`, but under at-least
semantics ("least weight achieving value at least x") an item of value
v also improves every `dp[x]` for x < v to at most its weight. Without
that, the array is not nondecreasing and the closing `bisect_right`
can return a wrong answer (counterexample: items (138271,3),(9480,5),
W=140000 → bisect landed on 3 instead of 5). The replica shapes had
not triggered it because their frontier conversions pre-filled the
small indices. Fix: after the main slice update, also relax
`dp[1:v]` to at most w (total extra work over all items is O(tv)).
Regression cases added to the harness edge set.

Grouped value DP: items of equal value v with sorted weights have
convex prefix sums P[t], and the group transition per residue class is
the min-plus convolution b[j] = min_t a[j−t] + P[t]. (Divide-and-conquer
monotone-opt does not apply: the argmin is not monotone for arbitrary
a. The functions f_s(j) = a[s] + P[j−s] do cross at most once in order
of s, so a lower-envelope sweep with binary-searched crossings is
exact.) Out-of-range function values must be true infinity in the
crossing search; a finite sentinel breaks predicate monotonicity when
a[s] is itself the sentinel. The candidate P[j+1] covers taking more
group value than x. Verified against the naive transition on 300
random arrays and against brute force on 100 small cases. Used when
`len(rem) > groups * (tv.bit_length() + 2) * 3`.

Harness seed 42 after revision 2: all shapes PASS (edges now 19 cases
with the regressions); n500_v1-4_x2 CPU 108.8 ms → 53.9 ms; total
747.2 ms → 699.9 ms.

## 2026-12-09 — revision 3: remaining-aware DP switch

The DP switch fired as soon as the frontier passed dim/6, even with
one item left, where the O(dim) frontier conversion costs more than
finishing the Pareto loop. The switch now requires
`(remaining) * (f * 6 - dim) > dim * 2`, i.e. the saved DP work over
the remaining items must outweigh the conversion. Input-file
selection in `/input` mode also prefers `.in` files. Harness seed 42:
all PASS, total 706.1 ms (within noise of revision 2).

## 2026-12-09 — validation summary

- Public examples: 4/4 exact matches.
- Replica harness (independent textbook reference) on seeds 42, 7, 123:
  every shape PASS on every seed.
- Targeted fuzz vs the same reference: 300 small-value cases (early
  value-DP switch), 300 tiny-W capacity cases (early DP switch and
  compression), 60 correlated-value MITM cases (frontier blow-up →
  MITM switch), 200 equal-item exact-fit cases: all PASS.
- Determinism: repeated runs byte-identical on three shapes.
- `/input` mode simulated with redirected paths: output identical to
  the argv-fallback run.
- Timing (this slow shared VM, CPU min including ~25–30 ms Python
  startup): slowest replica shape is ~55–90 ms CPU, far under the
  1.0–1.6 s per-test caps; net solver CPU across all replica shapes
  is roughly 400 ms.

## 2026-12-09 — v2: SWAR packed DP

Goal: cut CPU time (the ranking metric, net of the null control) without
losing exactness. v1's slowest shapes were the DP-saturated ones
(n=150/W=8000, the 20-case DP test), where the list-comprehension DP
costs ~45–52 ns per cell.

Idea: pack the whole DP array into one big integer, one lane per
capacity (lane c = best value with weight at most c). An item
transition is then three C-speed big-integer steps: shift by w lanes,
add v to every lane (`v * ones`; no inter-lane carry because every
lane stays below 2**(lb-1)), and a SWAR lane-wise max: `(dp | H) -
cand` sets the top bit of a lane exactly where dp >= cand, spreading
that bit to a full-lane mask selects the larger lane. Lanes at or
above w only: candidate lanes below w are masked off, lanes above W
are masked by the full mask. Lane width lb is the smallest byte width
with tv < 2**(lb-1) (16/24/32/40/48/64), which keeps the packed
integer short. The value DP mirrors this with 64-bit lanes and
at-least semantics (lane x = least weight achieving value at least x;
lanes below v get w from the shift's zero fill, exactly "the item
alone achieves every value below v"; INF = 2**60 keeps INF + w
in-lane), closing with a binary search over lanes. The grouped value
DP from v1 is kept for few-distinct-value cases, where it beats SWAR
by ~6x.

Micro-benchmarks (this VM, min of reps): SWAR capacity item vs
list-comp DP item — W=60: 2.5 vs 4.5 µs; W=650: 10.2 vs 34.3 µs;
W=8000: 109 vs 418 µs (32-bit lanes; 24-bit lanes at the c150 total
value cut a further ~25%). A packed-integer Pareto step
(accumulate-based prune) lost to v1's tuple step at every frontier
size, and a comp-based MITM prune lost to the loop prune, so Pareto
and MITM keep v1's loops (the prune loop's inline `p[1]` form also
beat a locals-hoisted variant on tiny cases). Frontier→SWAR
conversion (segment fills into a bytearray or list+array, then
`int.from_bytes`) costs ~15 µs at W=60 to ~150–800 µs at W=8000
depending on frontier size, so the switch uses a measured cost model:
Pareto step ≈ 1500 + 300·f ns, SWAR item ≈ 1500 + 0.45·lb·dim ns,
conversion ≈ 3000 + 25·dim + 300·f ns; switch when the saved Pareto
work over the remaining items outweighs conversion, never for n ≤ 24
(Pareto/MITM territory) and never while f < 16. Coefficient 300 beat
450/650/900 end-to-end. Compression now also re-checks the all-fit
shortcut on the compressed item set.

Correctness: outputs identical to v1 on all six /tmp bench shapes and
four extra replica shapes (all-fit 3×15000, mixed40, correlated MITM
26/28/30, N=20000/W=4000); 601-case fuzz vs brute force (400 small
random) and an independent textbook reference (edges incl. N=0, W=0,
value 0, all too heavy, exact fit, W=10^18 all-fit, the two v1
regressions; SWAR capacity/value, grouped, MITM, compression,
64-bit-lane shapes) — all pass; 46 extra cases at lane widths
16/24/32/40/48 boundaries — all pass. Public examples: 4/4.

Timing (child CPU time via ru_utime+ru_stime, interleaved medians of
9, net of a `python3 -c pass` null control at 26.1 ms; this VM is
noisy, so mins are shown in the run log):

| shape | v1 net | v2 net | change |
|---|---|---|---|
| small1500 | 20.9 ms | 22.2 ms | +6% |
| cases20 | 32.8 ms | 24.4 ms | −26% |
| n20000_W60 | 25.9 ms | 27.6 ms | +7% (min: −1%) |
| val (all-fit) | 7.8 ms | 9.3 ms | +19% |
| val30 (N=500, W=30%) | 29.7 ms | 25.9 ms | −13% |
| mitm random | 7.6 ms | 10.3 ms | +35% |
| mitm correlated 26/28/30 | 76.7 ms | 78.1 ms | +2% |
| n150_W8000 | 49.3 ms | 21.3 ms | −57% |
| allfit 3×15000 | 37.9 ms | 39.0 ms | +3% |
| mixed40 | 22.4 ms | 20.5 ms | −9% |
| n20000_W4000 | 18.4 ms | 18.6 ms | +1% |
| **total net** | **329.3 ms** | **297.1 ms** | **−9.8%** |

Solve-only in-process totals (excluding interpreter startup and
source compile) improve ~20%. The gap between the two figures is a
fixed ~2 ms per run: v2's larger source compiles slower, which shows
on the lightest tests (edges, random MITM, all-fit val) where solve
time is near zero. The CPU-heaviest hidden shapes — the ones that
dominate total CPU — improve 13–57%. Kit pre-submit check
(`makefun check --worktree`): all 6 repo-local checks pass
(competition open, snapshot, OSI license, entrypoint, entry size
40 KB of 1 MiB, entry source); transcripts_present fails only because
no transcript bundle was supplied to the offline check, and the 5
GitHub-side checks resolve at submission time.
