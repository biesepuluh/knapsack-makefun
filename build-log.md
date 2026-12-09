# Build log — 0/1 Knapsack Blitz entry, v3

## 2026-12-09 — v3 exploration (local only, not submitted)

Goal: beat v2's CPU time (the ranking metric, net of the null control)
by at least 10% in total with no shape regressing materially, keeping
exactness. v2's profile showed where its time went: the grouped value
DP's envelope binary searches (n500 shape), MITM enumeration+prune
(correlated n=30), SWAR transitions (n150, cases20), and parsing plus
per-case overhead on the light shapes (all-fit, small1500, N=20000).

Replica harness: shapes regenerated from the hidden-test list in the
kit's competition.yaml (edges, 1500 small, 3x15000 all-fit, N=20000
W=4000 with 250 usable, mixed 40, MITM 26/28/30 + correlated 30,
N=150 W=8000 v=w+800, N=20000 W=60, 20 cases N=80-120, 2x N=500
values 1-4) plus an adversarial set (small-frontier weights near W/2,
equal items, v=w saturation, tiny values with huge weights, W=1..3
compression edges). Reference answers come from an independent
textbook solver (brute force / capacity DP / value DP / MITM / Pareto
chosen per bound). Timing: child CPU (ru_utime+ru_stime via wait4),
interleaved repetitions, median net of a do-nothing null entry; and
in-process interleaved timing (trimmed mean) with compile time added,
since the grader's net metric charges source compile to the entry.
This VM is noisy and shared, so only relative numbers matter; mins
are reported alongside medians.

Changes from v2, each micro-benchmarked before adoption:

- Parsing and per-case extraction. `list(map(int, data.split()))`
  stays (it beat a comprehension, regex findall, array('l'), and an
  eval-after-translate trick by 10-1300%). Per case, weights/values
  are now sliced from the flat list; an all-fit case is answered by
  two C-speed sums without building the item list; usable items come
  from a zip comprehension with sums via `map(itemgetter(...))`
  (zip(*pairs) was measurably expensive at 20,000 pairs). Cases with
  fewer than 32 items keep v2's indexed loop, which wins there.
  All-fit parse+filter: 27.8 ms -> 20.4 ms in micro-benchmark.
- Grouped value DP rewritten. The group transition
  out[j] = min_t in[j-t] + P[t] with convex prefix sums P has a Monge
  cost matrix (the a[s] terms cancel in the quadrangle inequality),
  so the argmin is nondecreasing in j and divide-and-conquer monotone
  optimization is exact — v2's note claiming otherwise was wrong.
  D&C replaces the lower-envelope sweep: 6.62 ms -> 3.04 ms on an
  N=500 values-1-4 case, verified against the naive transition on
  300 random arrays. The grouped DP now also dispatches directly
  (skipping the Pareto warm-up and frontier conversion) when few
  distinct values remain, guarded by distinct-count and
  sum-of-distinct-values bounds so residue loops stay short.
- SWAR packed DP tightened. The candidate is now
  ((packed + value_packed) << shift) & all_ones (the per-weight keep
  mask and its dict cache are gone; lanes below w are zero from the
  shift), per-item (shift, value_packed) pairs are precomputed in one
  comprehension, the lane-mask spread is (wins >> top) * mask_lane,
  and the value DP uses a capacity-derived lane width with
  INF = capacity + 1 instead of fixed 64-bit lanes (2*capacity + 1
  < 2**(lb-1) keeps INF + w in-lane). Per-lane constants are cached
  across cases. Micro: W=8000 item loop -22%, W=650 -13%.
- MITM: local append references in the prune loop, an adaptive
  mid-enumeration prune (prune at 2,048 subsets, doubling the
  threshold whenever a prune shrinks the set by less than a quarter,
  so correlated cases do not pay for futile sorts), a two-pointer
  combine instead of per-point bisect, and an earlier dispatch
  (frontier >= 64, frontier*remaining > 2**(n/2)/4, remaining >= 8).
- Dispatch: tiny capacities (W <= 64, n >= 6) go straight to the
  packed DP; one- and two-item cases are answered directly; the
  Pareto->packed switch keeps v2's cost model with coefficients
  re-measured for the faster SWAR loop, plus a saturation guard
  (switch when the frontier spans 1/24 of the DP dimension with at
  least 24 items left). A blind direct-SWAR dispatch for larger
  capacities was tried and reverted: frontier trajectories show
  descending-weight order keeps early Pareto steps at a few
  microseconds (cases20 frontiers stay near 10-30 for the first 40
  items), so the adaptive switch beats direct SWAR by ~25% there.
- Compression keeps the top W//w values per weight with
  heapq.nlargest instead of a full sort (0.60 ms vs 2.53 ms on the
  N=20000/W=60 buckets), imported lazily inside the trim functions.

Correctness: public examples 4/4. Outputs identical to v2 and to the
independent reference on every replica shape (seeds 42 and 7). Fuzz:
970 cases — 600 small vs brute force; 120 value-DP shapes (values up
to 5,000, weights to 10^12); 120 capacity shapes (W=1..4000, trim and
SWAR paths); 40 MITM shapes (n=20-30, correlated and random); 30
lane-width boundary cases (total values and capacities near 2^k
edges); 60 edge cases (equal items, zero weights/values, exact
fits) — all pass, v3 byte-identical to v2 on every batch.
Determinism: repeated runs byte-identical on all shapes. /input mode
simulated end-to-end (file in /input, answers in /output) matches
the argv-fallback run.

Timing (this VM, Python 3.12 locally; grader runs 3.13). Child CPU,
interleaved medians of 11, net of a null control at 28.2 ms:

| shape | v2 net | v3 net | change |
|---|---|---|---|
| adversarial | 33.38 ms | 37.32 ms | +11.8% (min: -2.6%) |
| allfit3x15000 | 55.05 ms | 32.30 ms | -41.3% |
| cases20 | 26.78 ms | 22.56 ms | -15.8% |
| edges | 7.13 ms | 13.22 ms | +85.4% (min: -1.6%) |
| mitm | 50.95 ms | 43.07 ms | -15.5% |
| mixed40 | 20.61 ms | 18.92 ms | -8.2% |
| n150_W8000 | 20.77 ms | 19.07 ms | -8.2% |
| n20000_W4000 | 17.49 ms | 20.16 ms | +15.2% (min: +0.4%) |
| n20000_W60 | 25.27 ms | 21.82 ms | -13.7% |
| n500_v14 | 24.16 ms | 13.14 ms | -45.6% |
| small1500 | 20.40 ms | 20.02 ms | -1.9% |
| **total net** | **302.01 ms** | **261.60 ms** | **-13.4%** |

Child medians on this shared VM are noisy (several shapes' medians
contradict their mins); v3's min is at or below v2's on 10 of 11
shapes. In-process interleaved trimmed means (21 reps, compile time
added to each run) are steadier: v3's run time is lower on every
shape, total net 231.68 ms -> 197.39 ms (-14.8%) on seed 42 and
241.09 ms -> 209.34 ms (-13.2%) on seed 7. The only net increase is
the edges shape (+3.5%, +0.16 ms absolute), entirely the slightly
larger source compile (v3 compiles ~0.2-0.6 ms slower than v2 on
this VM); its run time is 9% faster. Slowest replica shape net is
~36 ms (MITM), far under the 1.0-1.6 s per-test caps.
