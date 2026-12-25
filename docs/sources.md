# Sources and usage rights

Checked on 24 December 2026 (Tallinn time). "Not stated" means we looked and found no statement; it does not mean "allowed".

## Primary source: official transaction price statistics

| Item | Finding |
|---|---|
| Publisher | Land and Spatial Development Board (Maa- ja Ruumiamet) |
| Query page | <https://statistika.kataster.ee/> |
| Guide | <https://www.maaruum.ee/kinnisvara-hinnastatistika-paringu-juhend> |
| Terms and background | <https://www.maaruum.ee/en/land-cadastre-and-land-valuation/real-estate-transactions/real-estate-transaction-statistics> |
| Report used | *Korteriomandite (eluruumide) tehingud*: apartment ownerships sold as dwellings, purchase-sale transactions only |
| History | Apartment records from 19 July 2003 |
| Publication | "The Land and Spatial Development Board performs an initial check and publishes monthly and quarterly overviews by the 20th day of the following month at the latest" (terms page). This covers the overviews; no deadline is stated for the query report |
| Refresh | Every two weeks. Past results can change after corrections, so the query date is part of the data |
| Status | Informative, not an official extract |

### Fields observed

Seen in a sample for Mustamäe, 2025 Q4, and a small sample for Nõmme and Pirita, 2018 Q1 and Q2.

| Source field | Meaning | Used |
|---|---|---|
| `nimi` | Size band in m², or `KOKKU` for the total | Yes |
| `arv` | Number of transactions; shown even when values are masked | Yes |
| `peidetud` | Values masked for confidentiality | Yes |
| `periood` | Period, `YYYYMM-YYYYMM`; null in a single-period query and in a window query | Yes |
| `geoKood` | District code; null in a single-district query | Yes |
| `yhikuHindMed`, `yhikuHindKeskm`, `yhikuHindHalve` | Median, arithmetic mean and standard deviation of price, EUR/m² | Yes |
| `yhikuHindMin`, `yhikuHindMaks`, `summaMin`, `summaMaks`, `hindMin`, `hindMaks` | Extremes | **No**: an extreme is one real sale |
| `summa`, `pindala`, `pindalaKeskm`, `hindMed`, `hindKeskm`, `hindHalve` | Totals, areas and whole-price statistics | No: not needed |

Size bands observed: `10-29,99`, `30-40,99`, `41-54,99`, `55-69,99`, `70-249,99`.
Numeric values arrive as decimal strings in EUR and m².

The guide says that price statistics include only purchase-sale transactions. It does not say separately that `arv`
uses the same base, so this was checked: in every unmasked row of an extract taken on 24 December 2026, the published
sum divided by the published mean price equals `arv` within rounding. The count and the prices therefore describe the
same transactions.

### Rights decision

| Use | Decision | Basis |
|---|---|---|
| View and query | Allowed | Public page, no login |
| Store a local copy | Allowed | The page offers a CSV download |
| Automated retrieval | Allowed, with attribution; `fetch` sends one request for one window, only when the user runs it | The publisher [announced](https://maaruum.ee/uudised/maa-ja-ruumiamet-avas-uue-kinnisvaratehingute-statistika-paringukeskkonna) a statistics API that "võimaldab automatiseeritud päringuid avaldatud tehingustatistikale" (allows automated queries of the published transaction statistics) and asks users to name the source. We found no technical documentation of the endpoint, so it may change |
| Publish derived figures | **Not done** until the publisher confirms the terms; a local display always carries the attribution | The terms page asks for attribution but grants no explicit permission: "When using and publishing data, please refer to or otherwise indicate the source of the data - Land and Spatial Development Board, transaction database." |
| Redistribute extracted rows | **Not done** | No licence is named. This repository contains invented data only |
| Individual transactions | **Unavailable** | Access is restricted by law. Values are shown only for five or more transactions |
| Work around masking | **Prohibited** | See "Masked values" in the [methodology](methodology.md) |

## Context source: dwelling price index

Statistics Estonia table [IA028](https://andmed.stat.ee/et/stat/IA028) is a national index (2010 = 100). It is not EUR/m²
and not specific to Tallinn. It is not used in E1. It may later serve as an outside consistency check.

## Not used, pending review

| Source | Possible use | Blocker |
|---|---|---|
| [Building register](https://www.ehr.ee/) | Building age, energy class | Historical availability and reuse terms not reviewed |
| [Geoportal](https://geoportaal.maaamet.ee/) | Boundaries, parcels | Licence review per dataset |
| [Public transport portal](https://www.peatus.ee/) | Accessibility | Terms not reviewed |
| Utility networks | Connection evidence | No lawful access established |
| Listing platforms | Asking prices | No permission; not collected. `screen` reads only a file that the user wrote |
