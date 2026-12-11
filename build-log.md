# Build log — 0/1 Knapsack Blitz entry

## 2026-12-11 — v7

Goal: beat the counted v6 entry's CPU time (net of the null control)
by at least 5% in total on two seeds with full exactness.

Replica harness: shapes regenerated from the hidden-test list in the
kit's competition.yaml (edges, 1500 small, 3x15000 all-fit, N=20000
W=4000 with 250 usable, mixed 40, MITM 26/28/30 with the middle case
correlated v=w/1000, N=150 W=8000 v=w+800, N=20000 W=60, 20 cases
N=80-120, 2x N=500 values 1-4) plus an adversarial set (v=w
saturation, equal items, weights near W/2, W=1..3 compression edges,
tiny values). Reference answers come from an independent textbook
solver (brute force / capacity DP / value DP / MITM chosen per
bound). Timing: paired interleaved child CPU (ru_utime+ru_stime via
RUSAGE_CHILDREN deltas), 21 repetitions, median and min net of a
do-nothing null entry, seeds 42 and 7. This VM is noisy and shared,
so only relative numbers matter.

Changes from v6, each micro-benchmarked before adoption:

- Selective parsing. The input is split once into byte tokens; per
  case the weights convert first, an all-fit case answers from two
  C-speed sums (values summed straight off the map, never listed),
  and in other cases a value converts only when its weight fits
  (walrus in the entries comprehension). Batches of 100+ cases keep
  the single-map conversion, which tiny-case batches prefer.
  In-process: all-fit pipeline 16.5 -> 13.8 ms, N=20000/W=4000
  pipeline 6.7 -> 4.7 ms.
- Branch-and-bound for small n with huge dimensions, replacing
  meet-in-the-middle on uncorrelated cases: DFS in efficiency
  order, suffix fractional bound from prefix sums with one bisect
  per node, 5000-node budget. In-process: n=26 3.0 ms -> 0.06 ms,
  n=30 11.5 ms -> 0.06 ms. The correlated case (v = w/1000 +- 5)
  makes the bound too weak (60,000 nodes insufficient even with a
  combined LP + deviation bound), so near-equal efficiencies
  (relative spread under 0.1%) skip straight to packed
  Horowitz-Sahni meet-in-the-middle, whose frontier extraction
  now cuts at the weight limit by bisect and binds its constants
  to locals. The old incremental-frontier MITM path was removed:
  the cases it won are exactly the ones branch-and-bound crushes.
- Core reduction: the violator scan now prefilters with a
  precomputed reduced-cost deviation per item
  (|v*w_break - v_break*w| against the LP gap) and confirms only
  candidates with the exact bisect bound, instead of bisecting
  every fixed item. The initial core window shrank from +-5 to
  +-3 after a window sweep (1/2/3/4/5/8/12) on the core shapes.
  In-process core shapes: cases20 5.2 -> 3.5 ms, N=150
  1.06 -> 0.64 ms, mixedA 1.76 -> 1.28 ms.
- Direct packed-DP dispatch widened from dimension <= 2048 to
  <= 4096 (core subproblems land in that band), and the SWAR
  lane-constant cache moved inline into the DP.
- Leaner source for compile time: the capacity/value SWAR loops
  merged into one parametrized DP, dead dispatch branches
  removed, comments tightened (21.4 KB / 4012 AST nodes in v6 ->
  17.8 KB / 4069 nodes in v7; the branch-and-bound adds nodes
  back). Edges-shape net CPU (compile-dominated) is now within
  noise of v6 instead of about 0.5 ms behind.
- Rejected after measurement: packed-integer Pareto frontier
  (slower than tuples on every shape), prefix-max MITM combine
  (slower than the two-pointer sweep), Gray-code subset
  enumeration, periodic MITM frontier pruning (the correlated
  frontier keeps 16378 of 16384 subsets, so pruning only adds
  loop cost), capacity-filtered HS enumeration, compress+map
  entry filtering, islice-based parsing, sort-based trimming,
  and a full reduced-cost core (4x slower on N=150, whose core
  balloons; the hybrid prefilter keeps the exact core size).

Benchmark, paired child CPU net-of-null (ms), 21 reps:

Seed 42:

| shape | v6 med | v7 med | chg% | v6 min | v7 min |
|---|---:|---:|---:|---:|---:|
| edges | 6.93 | 7.11 | +2.6 | 6.84 | 6.29 |
| small1500 | 18.04 | 18.13 | +0.5 | 17.09 | 17.09 |
| allfit3x15000 | 32.05 | 29.35 | -8.4 | 30.63 | 29.18 |
| n20000_W4000 | 18.41 | 15.61 | -15.2 | 17.67 | 14.67 |
| mixed40 | 14.79 | 13.03 | -11.9 | 14.25 | 12.72 |
| mitm | 23.54 | 20.83 | -11.5 | 22.44 | 19.95 |
| n150_W8000 | 7.93 | 7.72 | -2.6 | 7.97 | 7.46 |
| n20000_W60 | 18.08 | 18.48 | +2.2 | 17.30 | 18.07 |
| cases20 | 13.92 | 12.06 | -13.4 | 13.72 | 12.42 |
| n500_v14 | 11.89 | 11.41 | -4.1 | 11.58 | 11.40 |
| adversarial | 10.79 | 10.37 | -3.9 | 10.39 | 9.78 |
| **TOTAL** | **176.38** | **164.11** | **-6.96** | **169.87** | **159.02** |

Seed 7: TOTAL median 176.43 -> 165.20 (-6.37%), min 171.61 ->
161.77 (-5.74%). Excluding the adversarial shape (not a hidden
test), totals improve 7.16% (seed 42) and 6.90% (seed 7) by
median. Medians on light shapes (edges, small1500, n20000_W60)
swing with VM throttling; mins agree with medians on the gate.
The remaining bottleneck is the correlated MITM case: its
half-frontiers keep 16378 of 16384 subsets, so enumeration,
extraction, and the combine sweep are all near their floor in
pure Python, and the fractional bound is too weak for
branch-and-bound there.

Correctness: kit public examples 4/4 exact (ex1-brief, ex2-brief,
ex3-edges, p1-practice). Fuzz: 685 cases through the real
entrypoint against an independent textbook reference and against
v6 — 200 brute-force-range cases (including zero weights/values),
100 capacity-DP shapes (trim and tiny capacities), 80 value-DP
shapes, 60 MITM random/correlated, 40 proportional (ratios 1, 3/2,
7/3, 5, 2/5; capacities to 10^18), 80 near-equal/equal-item cases,
30 lane-width boundary cases at 2^k-1/2^k/2^k+1, 80 core shapes,
15 hand edges — 0 failures, candidate and v6 byte-identical to
the reference on every batch, repeated runs byte-identical.

Gate decision: PASS. Total net CPU improves 6.37-6.96% by median
and 5.74-6.39% by min on both seeds (at least 5% required), and
6.90-7.16% by median with the adversarial shape excluded, with
full correctness. v7 is the adoption candidate; upload and
submission are the parent agent's call (deadline 2026-12-12 05:00
WIB).

## Earlier versions

v6 (2026-12-11) added the correlated-MITM Horowitz-Sahni fallback,
the proportional subset-sum bitset, direct trimming, and a leaner
source over v5, passing its gate at 16.9-17.1%. v5 added
Pisinger-style core reduction and tight SWAR lanes over v3. Full
v3/v5 measurements are in the v5 repository's build log.
