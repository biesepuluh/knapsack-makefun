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
  zip comprehension (a plain indexed loop for tiny cases).
- Items that cannot fit or have value 0 are dropped; if everything usable
  fits, the answer is the total value. One- and two-item cases are
  answered directly.
- When many items share a small capacity (or a small total value), items
  are compressed first: per weight only the top `W // w` values can ever
  be used (symmetrically per value), selected with `heapq.nlargest`.
- When few distinct values remain, a grouped value DP runs directly:
  items of equal value with sorted weights have convex prefix sums, so
  each group transition is a min-plus convolution whose cost matrix is
  Monge, and divide-and-conquer monotone optimization evaluates it with
  O(m log m) cheap probes.
- The main loop is a Pareto-frontier DP over (weight, value) pairs in
  weight-descending order, which is fastest while the frontier stays
  small. Once the frontier grows past the point where a DP array is
  cheaper (a measured cost model, plus a saturation guard), the frontier
  is converted into a packed DP array: the whole array lives in one big
  integer (SWAR, one lane per capacity or per value), so each item
  transition is a shift, a per-lane add, and a lane-wise max/min in C
  big-integer code. Lane width is the smallest byte width that holds
  every lane value, and the per-lane constants are cached across cases.
  Tiny capacities (W <= 64) go straight to the packed DP.
- For n <= 30 with a fast-growing frontier (values correlated with
  weights), it switches to meet-in-the-middle over packed integers, with
  an adaptive mid-enumeration frontier prune and a two-pointer combine.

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
