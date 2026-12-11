# Build log — 0/1 Knapsack Blitz entry

## 2026-12-11 — v6

Goal: beat the counted v5 entry's CPU time (net of the null control)
by at least 5% in total on two seeds with full exactness. Two earlier
v6 candidates reached only 1.9% and 3.9% (paired) and were rejected;
this candidate takes different routes: the correlated MITM case, the
small-case lane, direct trimming, and a leaner source.

Replica harness: shapes regenerated from the hidden-test list in the
kit's competition.yaml (edges, 1500 small, 3x15000 all-fit, N=20000
W=4000 with 250 usable, mixed 40, MITM 26/28/30 with the middle case
correlated v=w/1000, N=150 W=8000 v=w+800, N=20000 W=60, 20 cases
N=80-120, 2x N=500 values 1-4) plus an adversarial set (v=w
saturation, equal items, weights near W/2, W=1..3 compression edges,
tiny values). Reference answers come from an independent textbook
solver (brute force / capacity DP / value DP / MITM / Pareto chosen
per bound). Timing: paired interleaved child CPU (ru_utime+ru_stime
via RUSAGE_CHILDREN deltas), 21 repetitions, median and min net of a
do-nothing null entry, seeds 42 and 7. This VM is noisy and shared,
so only relative numbers matter.

Changes from v5, each micro-benchmarked before adoption:

- Correlated MITM. Profiling showed the correlated n=28 case
  (v = w/1000 +- 5) costs 22.6 ms of the MITM shape's 23.2 ms:
  near-proportional values make almost every subset Pareto-optimal,
  so v5's incremental frontier prune barely shrinks anything and
  pays repeated sorts. v6 keeps the incremental frontier while it
  stays at most 256 points; past that it switches to plain
  Horowitz-Sahni enumeration where each appended shifted copy of a
  sorted list is itself sorted, so every in-place sort is a C-speed
  merge of two runs, followed by one extract pass that builds the
  frontier's weight/value lists directly and stops at the weight
  limit. In-process: 22.6 ms -> about 11 ms on the correlated case.
- Exactly proportional values (v_i / w_i constant) are answered as a
  subset-sum: a bitset over reachable weights (one big-integer shift
  and or per item) finds the heaviest feasible subset, scaled by the
  ratio. Detection breaks at the first non-proportional item (about
  2 us on ordinary cases); the bitset runs only for capacity at most
  1,000,000, larger proportional cases fall through to the other
  exact methods. On the adversarial v=w case: 13.8 ms -> 0.2 ms.
- Core reduction: the fractional optimum is computed once and
  compared against the incumbent after the greedy bound and after
  every core round, so a core that already proves optimality skips
  the violator scan; fixed-in sums and the core item list are
  maintained incrementally across rounds instead of rescanning all
  items; the violator scan skips a bisect whose result is settled
  for fixed-in items; near-equal efficiencies now skip the core at
  any count (the core would expand to almost every item).
- Small-case lane: cases with at most five usable items are answered
  by subset expansion instead of the standard solver's sort and
  frontier; tiny capacities call the tight SWAR DP directly.
  Small-1500 solve portion: 7.1 ms -> 5.2 ms in-process.
- Oversized item lists with capacity at most 2048 are trimmed
  straight from the parallel weight/value lists (one filtered pass
  into per-weight buckets) instead of building the entries list
  first: 4.1 ms -> 2.1 ms on the N=20000/W=60 shape.
- The byte-aligned seeded SWAR DP was removed: under the bounty
  bounds (n x dimension at most 2,000,000 on DP cases) the frontier
  switch always redoes the tight DP from zero, so the seeded path
  was dead weight. The switch cost model now compares remaining
  Pareto steps against the tight redo cost. Source compile:
  4.71 ms (v5) -> 4.57 ms per run.
- Rejected after measurement: JSON parsing (9.2 ms cold import
  against about 5 ms total parse saving), eval-based parsing,
  accumulate-based frontier pruning, direct SWAR dispatch ahead of
  the core (core-first wins by 3-10x on cases20/n500), alternating
  MITM half splits, and wider SWAR mask spreads.

Benchmark, paired child CPU net-of-null (ms), 21 reps:

Seed 42:

| shape | v5 med | v6 med | chg% | v5 min | v6 min |
|---|---:|---:|---:|---:|---:|
| edges | 6.98 | 7.45 | +6.6 | 4.90 | 5.37 |
| small1500 | 18.66 | 17.94 | -3.8 | 16.97 | 16.43 |
| allfit3x15000 | 32.70 | 32.05 | -2.0 | 27.54 | 28.51 |
| n20000_W4000 | 20.00 | 18.48 | -7.6 | 17.00 | 16.93 |
| mixed40 | 15.27 | 15.04 | -1.6 | 13.33 | 12.84 |
| mitm | 32.28 | 22.73 | -29.6 | 30.90 | 21.78 |
| n150_W8000 | 9.16 | 8.30 | -9.4 | 7.82 | 6.75 |
| n20000_W60 | 23.68 | 18.54 | -21.7 | 22.00 | 17.60 |
| cases20 | 15.22 | 14.27 | -6.2 | 13.65 | 12.96 |
| n500_v14 | 13.06 | 12.36 | -5.4 | 11.38 | 10.73 |
| adversarial | 27.22 | 10.52 | -61.3 | 26.21 | 9.23 |
| **TOTAL** | **214.23** | **177.68** | **-17.1** | **191.71** | **159.14** |

Seed 7: TOTAL median 210.90 -> 175.32 (-16.9%), min 192.81 ->
158.30 (-17.9%). The adversarial shape's gain is mostly the
proportional bitset on its v=w case, which the hidden tests do not
include at that size; excluding the adversarial shape entirely, the
totals still improve 10.6% (seed 42) and 9.8% (seed 7) by median,
driven by MITM (-30%) and N=20000/W=60 (-22%). Medians on light
shapes (edges, allfit) swing with VM throttling; mins agree with
medians on the gate.

Correctness: kit public examples 4/4 exact (ex1-brief, ex2-brief,
ex3-edges, p1-practice). Fuzz: 668 cases through the real
entrypoint against an independent textbook reference and against
v5 — 200 brute-force-range cases (including zero weights/values),
100 capacity-DP shapes (trim and tiny capacities), 80 value-DP
shapes, 60 MITM random/correlated, 40 proportional (ratios 1, 3/2,
7/3, 5, 2/5; capacities to 10^12), 80 near-equal/equal-item cases,
54 lane-width boundary cases at 2^k-1/2^k/2^k+1, 80 core shapes,
10 hand edges — 0 failures, candidate and v5 byte-identical to the
reference on every batch, repeated runs byte-identical.

Gate decision: PASS. Total net CPU improves 16.9-17.1% by median
and 17.0-17.9% by min on both seeds (at least 5% required), and
9.8-10.6% by median even with the adversarial shape excluded, with
full correctness. v6 is the adoption candidate; upload and
submission are the parent agent's call (deadline 2026-12-12 05:00
WIB).

## Earlier versions

v5 (2026-12-10) added Pisinger-style core reduction and tight SWAR
lanes over v3 and passed its gate at 6.1-8.1%. v3 (2026-12-09)
added slice-based parsing, a grouped value DP (removed in v5 as a
dead path once tight lanes and the core existed), tighter SWAR
transitions, and an adaptive MITM prune, passing at 13-15% over
v2. Full v3/v5 measurements are in the v5 repository's build log.
