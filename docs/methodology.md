# Methodology

## Population

Apartment ownerships sold as dwellings through purchase-sale transactions, in Tallinn's eight districts, by calendar
quarter from 2018 Q1 to 2025 Q4, with no trimming. Prices are nominal; inflation is not removed. This population is
read from the manifest; the program cannot check it.

The source states that its separate price *index* excludes transactions between related parties and similar non-market
sales. It makes no such statement for this report, so such sales may be included.

## Statistic

The benchmark is the **published median EUR/m²** of one segment: district, size band, quarter. We do not compute it.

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

## Illustration

The program multiplies the median by the entered area and rounds half up to a whole 1000 EUR. This is labelled an
**illustrative calculation**: arithmetic on a group statistic, not an estimate for an apartment.
