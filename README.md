# 0/1 Knapsack Blitz Solver

[![make.fun · u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313)
[![rank](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/biesepuluh/knapsack-makefun/rank.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313)
[![reward](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/biesepuluh/knapsack-makefun/reward.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313)

Entry for the [make.fun "0/1 Knapsack Blitz: Fastest Solver Wins" bounty](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313), built with an AI coding agent.

An exact 0/1 knapsack solver in pure Python 3.13 (standard library only)
that picks its method per case, because the bounty bounds guarantee every
case is cheap for at least one exact method:

- Input parsing uses one C-speed `map(int, data.split())` pass; per case
  the weights and values are sliced out of the flat list, an all-fit case
  is answered from two C-speed sums, and usable items are filtered with a
  zip comprehension (a plain indexed loop for tiny cases). Oversized
  item lists with a small capacity are compressed straight from the
  parallel weight/value lists: per weight only the top `W // w` values
  can ever be used, selected with `heapq.nlargest`.
- Tiny cases (fewer than 32 items) take a fast lane: usable items and
  totals are built in one pass, cases with at most five usable items are
  answered by subset expansion, and tiny capacities go straight to the
  packed DP.
- Exactly proportional values (every `v / w` equal) make the optimum a
  subset-sum: a bitset over reachable weights finds the heaviest
  feasible subset and the answer is scaled by the ratio. Detection
  breaks at the first non-proportional item, so ordinary cases pay
  almost nothing for the check.
- The main engine for mid-size cases is iterative core reduction
  (Pisinger-style): items are ordered by exact efficiency (float sort
  repaired by cross-multiplication), a small core window around the
  fractional break item is solved exactly with earlier items fixed in
  and later items fixed out, and the core expands by every fixed item
  whose exact fractional bound beats the incumbent until optimality is
  proven. When the fractional optimum already meets the incumbent, the
  proof is immediate. Near-equal efficiencies skip the core, since the
  core would expand to almost every item there.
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
  (at most 2048) go straight to the packed DP.
- For n <= 34 with a huge DP dimension, it switches to packed
  meet-in-the-middle: subsets are encoded as single integers, each
  half's frontier is built by expansion with pruning, and a half whose
  frontier explodes (near-proportional values barely prune) falls back
  to Horowitz-Sahni enumeration whose in-place sorts are C-speed merges
  of two sorted runs. The halves combine with a two-pointer sweep.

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
