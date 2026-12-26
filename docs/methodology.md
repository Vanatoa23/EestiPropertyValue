# Methodology

## Population

Apartment ownerships sold as dwellings through purchase-sale transactions, in Tallinn's eight districts, by calendar
quarter from 2018 Q1 to 2025 Q4, with no trimming. Prices are nominal; inflation is not removed. This population is
read from the manifest; the program cannot check it.

A window snapshot has the same population for twelve consecutive months, published by the source as one figure per
district and size band. It is not computed from quarters.

A municipal snapshot has the same population and window for the municipalities of one county:

- **Tallinn is excluded.** Its districts have their own commands, `fetch` and `screen`.
- **No overlap.** Only areas without a parent in the source's code list are requested. A part of a municipality is never
  requested beside the whole, so no sale is counted twice.
- **Whole municipalities.** One group covers all towns and villages of a municipality, whatever their prices.
- **No total.** There is no figure for the county or the country.

The source states that its separate price *index* excludes transactions between related parties and similar non-market
sales. It makes no such statement for this report, so such sales may be included.

## Statistic

The benchmark is the **published median EUR/m²** of one segment: district or municipality, size band, and quarter or window. We do not
compute it.

- A mean never stands in for a median.
- Medians are never averaged. A median of medians is not a median of transactions.
- Segments are never merged, widened or borrowed from to gain support. Other segments are shown only when the user selects them.
- Missing quarters are not interpolated.

## Size bands

Bands are closed at both ends with two decimals, for example 41.00 to 54.99 m². Input area is accepted from 10.00 to
249.99 m² with at most two decimals. Anything else is refused rather than rounded into a band.

## Evidence tiers

| Transactions in the segment | Shown |
|---|---|
| Masked, or fewer than 5 | No price |
| 5 to 19 | Published statistic, marked **sparse** |
| 20 to 49 | Published statistic, marked **limited** |
| 50 or more | Published statistic, marked **descriptive** |

The count and the limitations always accompany a statistic. These are display rules chosen before any price was examined. They are not confidence levels. The five-transaction limit
is the source's disclosure rule, not a sign of reliability.

## Masked values

The source masks values when a segment has too few transactions, and sometimes masks a further segment for protection.
We keep masked segments masked. To avoid making reconstruction possible, outputs contain no totals, sums or extremes,
and nothing is derived by subtraction.

## Asking prices next to the median

`screen` divides each asking price by its area and compares the result with the published median of the same district and
size band over the window. No other district, band or period is used when that group has too few sales.

`screen-area` does the same with the municipality in place of the district. A group that is masked, has no sales or has no row
stays that way: it is not replaced by another size band, another municipality or the county, and the published total of the
municipality is neither shown nor used in its place.

| Group | Shown |
|---|---|
| 20 or more sales | Count, median, standard deviation, ratio and difference in per cent |
| 5 to 19 sales | Count, median, standard deviation and a warning; no ratio |
| Masked | Count only |
| No sales, or no row | The reason; no price |

The ratio is asking EUR/m² divided by the median, and the difference is the exact ratio minus 1. Both are calculated
exactly and rounded once, halves away from zero. Rows with a ratio come first, lowest first; equal ratios and all other
rows keep the order of the file. There are no totals, averages or extremes over the listings.

An asking price is not a completed sale. Condition, floor and building are ignored, nothing is adjusted for market
movement since the window, and recent sales may be registered late. A ratio below 1 does not prove that a listing is
underpriced: the apartment may differ from its group, or the group from today's market.

## Illustration

The program multiplies the median by the entered area and rounds half up to a whole 1000 EUR. This is labelled an
**illustrative calculation**: arithmetic on a group statistic, not an estimate for an apartment.
