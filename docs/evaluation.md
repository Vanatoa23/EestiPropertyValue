# Evaluation protocol

EPV-1.0. Written before any district panel was extracted. Changes need a new version, recorded before evaluation.

## E1: descriptive benchmark (release gates)

| Check | Required |
|---|---|
| Provenance | Complete for every observation |
| Duplicate segments, unknown units, invalid counts, non-finite values | None |
| Masked prices reconstructed | None |
| Band counts equal to the published total | Every district and quarter |
| Expected cells accounted for | 8 districts x 5 bands x 32 quarters = 1280 |
| Independent comparison with the source's own CSV download | At least 30 values, several districts, periods and bands; exact agreement at published precision |
| All-Tallinn claim | At least one usable benchmark in every district |

E1 contains no model, so it has no predictive accuracy to report.

## E2: forecasting the segment median (registered, not started)

| Partition | Period | Purpose |
|---|---|---|
| Development | 2018 Q1 to 2022 Q4 | Model development, rolling origin |
| Calibration | 2023 Q1 to 2023 Q4 | Interval calibration |
| Final test | 2024 Q1 to 2025 Q4 | One evaluation |
| Reserve | 2026 quarters | Not extracted; confirms any E2 result |
| Geographic stress test | Lasnamäe and Pirita | Excluded from cross-district fitting and tuning |

E1 displays 2024 and 2025, so that test period is not strictly unseen by people. The reserve exists for this reason.
Only current data vintages are available, so any backtest is a **retrospective revised-data backtest**, not proof of
historical forecasting performance.

- Baseline B0: the latest eligible median available at prediction time for the same segment.
- Candidate B1: the median of the four latest eligible medians, described as smoothing.
- Candidate B2: a small regularised or robust regression on lagged values and season.

Metrics: MAE in EUR/m², median absolute percentage error, signed bias, errors by district and band, abstention rate,
and interval coverage and width. Eligible segments have equal weight.

A candidate replaces B0 only if, on matched cells, MAE falls by at least 10 %; no adequately supported district worsens
by more than 10 %; at least 80 % of eligible cells are predicted; and a nominal 90 % interval covers at least 85 %, judged
against a baseline interval calibrated the same way. Otherwise B0 stays and the result is published as inconclusive.

## E3: individual valuation (blocked)

Requires lawful individual sales with price, date, floor area, location and eligibility rules, plus a separately frozen
protocol. Aggregate errors or intervals are never transferred to individual apartments.
