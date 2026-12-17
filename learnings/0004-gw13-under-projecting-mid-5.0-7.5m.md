---
id: 0004
gameweek: 13
model_version: 0.6.0
metric: bias_by_price
slice: mid (£5.0-7.5m)
observation: under-projected by 0.52 points across 297 players
status: proposed
action: none yet
---

# mid (£5.0-7.5m): under-projected by 0.52 in gameweek 13

Across 297 players in this slice the model predicted 1.24 points on average and they scored 1.76, a bias of -0.52 and a mean absolute error of 1.38.

For comparison the whole gameweek ran at a bias of -0.28 and an MAE of 1.15 over 674 players, so this slice is worse than the model as a whole.

## Slices this gameweek

| group | slice | n | predicted | actual | bias | MAE |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| overall | all players | 674 | 1.07 | 1.35 | -0.28 | 1.15 |
| by_position | GKP | 76 | 0.82 | 0.83 | -0.01 | 0.82 |
| by_position | DEF | 219 | 1.11 | 1.53 | -0.43 | 1.29 |
| by_position | MID | 300 | 1.12 | 1.36 | -0.24 | 1.10 |
| by_position | FWD | 79 | 0.99 | 1.29 | -0.30 | 1.28 |
| by_price | budget (<£5.0m) | 358 | 0.86 | 0.92 | -0.06 | 0.91 |
| by_price | mid (£5.0-7.5m) | 297 | 1.24 | 1.76 | -0.52 | 1.38 |
| by_price | premium (£7.5-10.0m) | 17 | 2.16 | 2.71 | -0.54 | 1.81 |
| by_price | elite (£10.0m+) | 2 | 2.94 | 4.50 | -1.56 | 4.75 |
| by_start_probability | P(start) 0-25% | 513 | 0.52 | 0.90 | -0.38 | 0.92 |
| by_start_probability | P(start) 25-50% | 15 | 1.55 | 1.53 | +0.02 | 1.38 |
| by_start_probability | P(start) 50-75% | 31 | 2.35 | 2.81 | -0.45 | 2.09 |
| by_start_probability | P(start) 75-100% | 115 | 3.11 | 2.93 | +0.18 | 1.92 |

## Next

One gameweek is one sample. Change a weight only once three drafts on this slice agree on the sign; two is worth noticing, not acting on. Bump `model_version` when you do, so the change can be measured against this baseline rather than replacing it. The deciding is `/fpl-learn`.
