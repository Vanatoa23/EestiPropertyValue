# Evaluation protocol

EPV-1.1. The first version, EPV-1.0, was changed as described in the next section. The gates, periods, baselines and display tiers were fixed before any district panel was extracted. The details
under "Forecast setup" were clarified during review, after the extraction; no forecast had been computed and no price was
used to choose them. Later changes need a new version, recorded before evaluation.

## Changes in EPV-1.1

Recorded in December 2026, before any E2 result was computed.

- **2018 to 2025 are exposed.** These quarters have been extracted and can be displayed. A test on them, including the
  final test below, is retrospective and is never described as a test on unseen data.
- **2026 is descriptive only.** It is never used in E2: not for development, calibration, testing or confirmation.
- **The reserve is 2027 Q1 onward.** It has not been extracted. `fetch` refuses every window that ends after December
  2026, whatever the date, so this version cannot touch it. The reserve replaces "2026 quarters" in EPV-1.0.
- **One window was queried.** The window December 2025 to November 2026 was queried twice in December 2026, first as the
  feasibility check specified by EPV-1.1, then once as a rehearsal of `fetch`. The two answers had the same SHA-256. No
  price was retained. No window ending in December 2026 or later has been queried. `fetch` accepts the one that ends in
  December 2026 from 1 January 2027 (UTC); this has been tested with invented data only.
- E2 is still not started and E3 is still blocked.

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

This section registers the design. It does not authorise a run: every remaining implementation choice must be frozen in a
new protocol version before any E2 result is computed.

| Partition | Period | Purpose |
|---|---|---|
| Development | 2018 Q1 to 2022 Q4 | Model development, rolling origin |
| Calibration | 2023 Q1 to 2023 Q4 | Interval calibration |
| Final test | 2024 Q1 to 2025 Q4 | One evaluation |
| Descriptive only | 2026 | Never used in E2 |
| Reserve | 2027 Q1 onward | Not extracted; confirms any E2 result |
| Geographic stress test | Lasnamäe and Pirita | Excluded from cross-district fitting and tuning |

E1 displays 2024 and 2025, so that test period is not strictly unseen by people. The reserve exists for this reason.
Only current data vintages are available, so any backtest is a **retrospective revised-data backtest**, not proof of
historical forecasting performance.

- Baseline B0: the latest eligible median available at prediction time for the same segment.
- Candidate B1: the median of the four latest eligible medians, described as smoothing.
- Candidate B2: a small regularised or robust regression on lagged values and season.

### Forecast setup

- Target: the published median of one segment in quarter *t*. Horizon: one quarter.
- Issue date: 45 days after quarter *t* - 1 ends, which is inside quarter *t*. Nothing from quarter *t* may be used, even
  though part of it has already happened. Earlier test quarters may be used.
- Unverified assumption: quarter *t* - 1 is available on the issue date. The publisher's deadline, the 20th of the
  following month ([sources](sources.md)), is stated for its market overviews, not for single cells of this report. Before
  any E2 run, dated extracts must confirm when cells first appear, or the issue date must move.
- Corrections made after the issue date cannot be removed, because older vintages are not available. Results carry the
  label "retrospective revised-data backtest" for this reason.
- The issue date moves forward one quarter at a time. Model form, parameters and interval widths are fixed after calibration
  and are not refitted during the final test.
- Eligible target: a segment with tier limited or descriptive (at least 20 transactions) in quarter *t*.
- Eligible history: a published median for the same segment in at least one of the four quarters before *t*. B0 takes the
  latest one. B1 needs all four; otherwise it abstains.
- Baseline-eligible cell: eligible target and eligible history. Eligible targets without history are left out of the gates,
  and their number is always reported next to the results. Matched cells: baseline-eligible cells that the candidate
  also predicts.
- Adequately supported district: at least 20 baseline-eligible cells in the final test, out of a possible 40. This depends
  only on the data, never on what a candidate chooses to predict.
- Intervals: prediction plus or minus a half-width taken from the *n* absolute errors in the calibration year, pooled over
  all segments: the error at rank ceil(0.9 *n*) in ascending order, without interpolation. Baseline and candidate use the
  same cells and the same rule. For the geographic stress test the half-width comes from the other six districts only. The candidate's mean width must not exceed the baseline's.
- Geographic stress test: reported separately for two conditions, with the target district's own history available and
  without it. Without history B0 does not apply and a model must use only the other districts or abstain. This test does
  not count towards the gates below.

Metrics: MAE in EUR/m², median absolute percentage error, signed bias, errors by district and band, abstention rate,
and interval coverage and width. Eligible segments have equal weight.

A candidate replaces B0 only if, on matched cells of the final test, MAE falls by at least 10 %; no adequately supported district worsens
by more than 10 %; at least 80 % of baseline-eligible cells are predicted,
overall and in every adequately supported district; and a nominal 90 % interval covers at least 85 % and is
no wider on average than the baseline interval. Otherwise B0 stays and the result is published as inconclusive.

## E3: individual valuation (blocked)

Requires lawful individual sales with price, date, floor area, location and eligibility rules, plus a separately frozen
protocol. Aggregate errors or intervals are never transferred to individual apartments.
