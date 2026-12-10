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

## 2026-12-10 — v5 exploration (local only, not submitted)

Goal: beat the counted v3 entry's CPU time (net of the null control)
by at least 5% in total with full exactness. v4 had already failed
this gate (-2.09% vs v3), so v5 starts from v3 and takes different
routes: core reduction and tighter SWAR lanes instead of v4's
dispatch tweaks.

Replica harness note: the previous harness files were lost in a VM
restart mid-run. Shapes were regenerated from the hidden-test list
in the kit's competition.yaml plus the extra shape names recorded in
the v3 build log (edges, 1500 small, 3x15000 all-fit, 40 mixed,
MITM 26/28/30 with the middle case correlated v=w/1000, 20 cases
N=80-120 W=500-800, 2x N=500 values 1-4, N=20000 W=4000 with wide
weights, N=150 W=8000 v=w+800, N=20000 W=60, adversarial set).
Parameters were calibrated so v3's per-shape nets match the v3 nets
recorded before the restart (v3 total 215-230 ms across runs vs
217-221 ms recorded). Timing: paired interleaved child CPU
(ru_utime+ru_stime), median and min net of a null program.

Changes from v3, each measured before adoption:

- Iterative core reduction (Pisinger-style) for count>=24,
  capacity>64, dimension>256: exact efficiency order (float sort
  plus cross-multiplication repair, aborting to the standard solver
  if repairs exceed 8x count), break item, greedy lower bound,
  then rounds that solve the core exactly and expand it by every
  fixed item whose fractional-fill upper bound beats the incumbent.
  Near-equal ratios skip the core for count<=34 (the lower-bound
  gap there makes every fixed item a violator; MITM is the right
  tool), and the core aborts if it would exceed 75% of items.
  cases20 cores measure 2-9 of 100 items; n500 core 123 of 500.
- Tight SWAR lanes: lane width = total.bit_length()+1 with
  arithmetic constants, replacing v3's byte-aligned lanes.
  Micro-benchmark: W=650 tight 0.693 ms vs byte 0.942 ms;
  W=8000 tight 13.851 ms vs byte 17.617 ms. Direct tight dispatch
  when the DP dimension is <=2048; capacity<=64 with >=6 items
  goes straight to tight SWAR from the entrypoint.
- Frontier switch cost model: capacity side chooses redo-tight vs
  seeded byte DP by estimated cost (seeded wins on late switches,
  e.g. the v=w adversarial case); value side always redoes tight.
  The grouped value DP and trim_by_value were removed (dead or
  slower paths once tight lanes and the core exist).
- MITM: half-frontier expansion (prune threshold 1024) with subset
  enumeration fallback, contiguous heavy/light split (measured
  faster than alternating on the correlated case: 6.75/9.77 ms vs
  8.58/8.41 ms), subset prune at 2048, final extract into parallel
  weight/value arrays for the combine sweep. Direct MITM dispatch
  extended to count<=34 (v3's frontier explodes on correlated
  n=31..34 with huge dimensions; hidden MITM cases stop at 30,
  but the extension is free insurance).
- trim_by_weight uses precomputed bucket append methods.
- Compile cost: v5 4.91 ms / 22,735 bytes vs v3 4.31 ms /
  19,807 bytes. Light shapes pay the ~0.6 ms/run delta; the gate
  is met despite it. JSON parsing was re-measured and rejected
  again (import ~8 ms exceeds the ~45 ns/int saving at these
  input sizes).

Benchmark, paired child CPU net-of-null (ms), seed 42, 21 reps:

| shape | v3 net | v5 net | chg% | v3 min | v5 min |
|---|---:|---:|---:|---:|---:|
| edges | 6.98 | 8.76 | +25.6 | 5.71 | 6.72 |
| small1500 | 21.18 | 20.86 | -1.5 | 19.74 | 19.38 |
| allfit3x15000 | 27.33 | 27.77 | +1.6 | 25.33 | 25.86 |
| mixed40 | 18.40 | 16.91 | -8.1 | 17.23 | 15.70 |
| mitm | 30.90 | 33.31 | +7.8 | 29.58 | 31.92 |
| cases20 | 29.21 | 22.69 | -22.3 | 18.30 | 12.24 |
| n500_v14 | 13.28 | 11.56 | -13.0 | 12.09 | 9.81 |
| n20000_W4000 | 22.44 | 20.13 | -10.3 | 18.73 | 18.42 |
| n150_W8000 | 17.46 | 9.83 | -43.7 | 15.87 | 8.21 |
| n20000_W60 | 23.28 | 25.16 | +8.1 | 21.79 | 22.49 |
| adversarial | 19.20 | 18.01 | -6.2 | 18.06 | 16.19 |
| TOTAL | 229.68 | 215.00 | -6.39 | 202.42 | 186.96 |

Seed 7, 21 reps: TOTAL 215.14 -> 201.93 (-6.14% median,
-8.12% min). Seed 42, 11 reps after the MITM dispatch extension:
216.92 -> 199.33 (-8.11% median, -8.71% min). The VM is noisy
(cases20 medians swing with throttling); mins are steadier and
agree with the medians on the gate.

Correctness: kit examples 4/4 (ex1-brief, ex2-brief, ex3-edges,
p1-practice). Replica outputs identical to the independent
reference on every shape and seed. Fuzz: 588 cases across
brute-force range, capacity/value DP shapes, MITM random and
correlated, equal and near-equal ratios, zero weights/values,
equal items, lane-width boundaries at 2^k-1/2^k/2^k+1, trim
shapes, tiny-capacity shapes, and huge values — 0 failures
(v3 sanity-checked on the subset where v3 is safe); plus a
120-case end-to-end entrypoint batch, exact.

Gate decision: PASS. Total net CPU improves 6.1-8.1% vs v3
(>=5% required) on both seeds by median and min, with full
correctness. v5 is the adoption candidate; submission is the
parent agent's call (deadline 2026-12-12 05:00 WIB). Known
regressions: mitm +7.8% (correlated case at parity in-process;
child-process allocation plus compile), edges/allfit/n20000_W60
within compile-delta noise on light shapes.
