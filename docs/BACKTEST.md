# Historical replay · 17 December 2026

Model 0.8.1 scored **224 points against 222** for the five comparable archived
recommendations. It won twice, tied once and lost twice. This sample gives little
evidence of a reliable advantage over the previous advice.

Across nine opening decisions, the model scored **468 against 435** for keeping
the squad and playing no chip. GW7 contributed 35 points of that 33-point margin.
Excluding GW7, the new plan trailed by two. The GW9 hit and GW14 rebuild both lost
points against holding.

## Actual points after hits

| GW | Capture | Stance | Hold 4 | Plan 4 | Transfers | Hit | Chip | Hold | Archived | New |
|---:|---:|---|---:|---:|---:|---:|---|---:|---:|---:|
| 4 | 18 | - | 236 | 252 | 2 | 4 | 3xc | 61 | - | 62 |
| 5 | 25 | - | 206 | 264 | 0 | 0 | - | 55 | - | 55 |
| 6 | 32 | - | 172 | 220 | 0 | 0 | - | 53 | - | 53 |
| 7 | 35 | chase | 201 | 240 | 2 | 4 | 3xc | 39 | - | 74 |
| 8 | 43 | chase | 199 | 210 | 3 | 4 | - | 30 | 42 | 36 |
| 9 | 45 | chase | 232 | 235 | 1 | 4 | - | 44 | 44 | 39 |
| 11 | 47 | chase | 192 | 188 | 2 | 0 | - | 38 | 43 | 43 |
| 13 | 49 | - | - | - | 4 | 0 | - | 50 | 48 | 59 |
| 14 | 52 | - | - | - | 5 | 0 | - | 65 | 45 | 47 |

Each row starts with the squad, bank, free transfers and chip inventory saved
before that deadline. Hold uses fresh lineup and captain choices without transfers
or chips. Archived uses the last saved pre-deadline advice when present. New grades
the opening week of a newly optimized plan. The hit column gives the deduction
already included in New. The code counts actual substitutions, armband fallback
and chip multipliers. The chip code `3xc` means Triple Captain.

Hold 4 and Plan 4 score all four projected weeks from one starting snapshot without
replanning. The plan beat holding in six of seven complete windows. The windows
overlap and can reuse chips across different trials. These results cannot be added
to estimate a season score. Holding spends no chips, so this comparison includes
the benefit of spending chips as well as transfer and lineup choices. The two
latest windows extend past the last finished round.

## Forecast accuracy

| Forecast | Player rounds | Mean absolute error | Root mean squared error |
| --- | ---: | ---: | ---: |
| Archived | 3,995 | 1.1662 | 2.0881 |
| 0.8.1 | 3,995 | 1.1177 | 2.0598 |

The comparison uses identical player rounds from GW4, GW5, GW7, GW8, GW9 and
GW14. Stored forecasts for GW6, GW11 and GW13 had been rewritten after the deadline
and were excluded. The pre-deadline snapshots still support replaying those decisions.
The changes were evaluated together. These results cannot isolate the contribution
of any one feature or establish performance on future gameweeks.

## Reproduction and limits

Run `make backtest` from the repository root with the local warehouse and league
configuration. It opens the source read-only and restores each capture in a separate
in-memory database. Only preceding rounds feed playing history. Club assignments,
fixture events and difficulties come from the snapshot. Forecast corrections require
earlier graded results. Standings and ownership influence decisions only when usable.
A dash under Stance indicates neutral advice. Prior match statistics use the
warehouse's backfilled data, which may include retrospective corrections.

GW1, GW2, GW10, GW12 and GW15 lacked target captures. GW3 lacked an archived
fixture schedule. The GW4 and GW5 deadlines were derived from the first kickoff.
The optimizer holds current prices and availability fixed and estimates the value
of chips beyond four weeks separately. Vice-captain and bench order follow projected
scores. Actual future absences are used only when grading.

## GW16 verification

Snapshot 59 contained 683 players and all 15 squad members. Across all legal
formations, even ignoring budget and club limits, the highest raw projection with
a normal captain was 61.291. The held 4-4-2 reaches it. The league adjustment
slightly favors Evanilson over Isak, but adding him to Silva, Hill and Tavernier
would exceed the club limit. A GW16 Free Hit therefore adds zero projected points.
Triple Captain on Haaland adds 5.913 this week. Moving it to GW17 reduces the
four-week projection by only 0.16. Both plans schedule Free Hit in GW18.
