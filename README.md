# 0/1 Knapsack Blitz Solver

[![make.fun · u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313)
[![rank](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/biesepuluh/knapsack-makefun/rank.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313)
[![reward](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/biesepuluh/knapsack-makefun/reward.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313)

Entry for the [make.fun "0/1 Knapsack Blitz: Fastest Solver Wins" bounty](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313), built with an AI coding agent.

An exact 0/1 knapsack solver in pure Python 3.13 (standard library only)
that routes each case to the method that is cheap for its shape, because
the bounty bounds guarantee every case is cheap for at least one exact
method:

- Parsing is selective. The input is split once; per case the weights are
  converted first, an all-fit case is answered from two C-speed sums
  without converting values into a list, and in other cases a value is
  converted only when its weight can fit. Batches of many tiny cases
  convert in one `map(int, ...)` pass instead, and tiny cases (fewer than
  32 items) build their usable items and totals in one indexed pass, with
  subset expansion for at most five usable items and the packed DP for
  tiny capacities. Oversized item lists with a small capacity are
  compressed per weight: only the top `W // w` values of each weight can
  ever be used, selected with `heapq.nlargest`.
- Exactly proportional values (every `v / w` equal) make the optimum a
  subset-sum: a bitset over reachable weights finds the heaviest feasible
  subset and the answer is scaled by the ratio.
- The main engine for mid-size cases is iterative core reduction
  (Pisinger-style): items are ordered by exact efficiency (float sort
  repaired by cross-multiplication), a small core window around the
  fractional break item is solved exactly with earlier items fixed in and
  later items fixed out, and the core expands by every fixed item whose
  exact fractional bound beats the incumbent until optimality is proven.
  A cheap reduced-cost test (precomputed per item) prefilters the
  candidates for that exact bound, so most items skip the bisect. When
  the fractional optimum already meets the incumbent, the proof is
  immediate. Near-equal efficiencies skip the core, since the core would
  expand to almost every item there.
- The core (and every case the core declines) is solved by a
  Pareto-frontier DP over (weight, value) pairs in weight-descending
  order, which is fastest while the frontier stays small. Once the
  frontier grows past the point where a DP array is cheaper (a measured
  cost model, plus a saturation guard), the solver redoes a tight-lane
  SWAR packed DP from zero: the whole DP table lives in one big integer
  (one lane per capacity or per value), so each item transition is a
  shift, a per-lane add, and a lane-wise max/min in C big-integer code.
  Lane width is the tightest safe width (`total.bit_length() + 1`), and
  the per-lane constants are cached across cases. Small DP dimensions
  (at most 4096) go straight to the packed DP.
- For n <= 34 with a huge DP dimension, it runs a branch-and-bound in
  efficiency order, pruned by the fractional bound of the remaining
  suffix (prefix sums plus one bisect per node) with a node budget.
  Uncorrelated cases finish in a few hundred nodes; the correlated case
  (values close to weight/1000, where the bound is too weak) is detected
  by its near-equal efficiencies and goes to packed meet-in-the-middle
  instead: subsets are encoded as single integers, each half enumerates
  Horowitz-Sahni style (in-place sorts merge two sorted runs in C), one
  pass extracts each half's Pareto frontier, and a two-pointer sweep
  combines the halves.

See [build-log.md](build-log.md) for design decisions and benchmarks.

## Run

The program reads the batch from the single file in `/input` and writes
answers to the matching file in `/output`, as the bounty harness expects:

```sh
python3 main.py
```

For local testing, pass explicit paths instead:

```sh
python3 main.py input.in output.out
```

Input format: first line `T`, then per case a line `N W` followed by `N`
lines of `weight value`. Output: one line per case with the exact maximum
total value within capacity `W`. The solver is deterministic and uses no
network.
