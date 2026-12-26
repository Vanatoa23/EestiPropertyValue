# Sources and usage rights

Checked on 24 December 2026 (Tallinn time), except where a section says otherwise. "Not stated" means we looked and found no statement; it does not mean "allowed".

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

### Official description of the services

The publisher now describes the interface that `fetch` and `fetch-area` use. The three pages below were read on
26 December 2026 by the project manager, not by the author of this text.

Four passages are quoted, each with an English translation:

| Page | Quotation | Translation |
|---|---|---|
| [Service description](https://www.kataster.ee/avaandmed/x-teeapi-teenused), on `grupeeri` | "False (vaikimisi) = tulemus iga koodi kohta eraldi; true = kõik koodid üheks koondiks." | False (default) = a separate result for each code; true = all codes in one total. |
| [Announcement of 14 October](https://kataster.ee/uudised/uus-kinnisvaratehingute-statistika-paring-avatud) | "Andmete kasutamisel palume viidata algallikale." | When using the data, please refer to the original source. |
| [Announcement of 14 October](https://kataster.ee/uudised/uus-kinnisvaratehingute-statistika-paring-avatud) | "Päringukeskkonnas üksiktehingute andmeid ei avaldata." | The query environment does not publish data on individual transactions. |
| [Terms of the data services](https://www.kataster.ee/sites/default/files/documents/2024-03/MTP_andmeteenuste_kasutustingimused.pdf) | "Teenuste kasutamisel tuleb järgida mõistliku kasutuse põhimõtet." | The services must be used according to the principle of reasonable use. |

The rest is a paraphrase of the project manager's reading, not the wording of the pages:

| Page | Paraphrase |
|---|---|
| [Service description](https://www.kataster.ee/avaandmed/x-teeapi-teenused) | `hinnad` is a GET request. `ovKood` takes municipalities, cities and districts; `valistus` is optional. The server limits a query to 30 seconds and to 250 codes times periods |
| [Announcement of 14 October](https://kataster.ee/uudised/uus-kinnisvaratehingute-statistika-paring-avatud) | Automated queries of the aggregates are allowed. The data is updated every two weeks |
| [Terms of the data services](https://www.kataster.ee/sites/default/files/documents/2024-03/MTP_andmeteenuste_kasutustingimused.pdf) | Free public and commercial use is possible; restricted data stays protected (sections 1.2, 1.4-1.5, 2.2, 2.4-2.6, 3.8-3.9) |

The terms were read, but whether they change the decisions marked **Not done** below has not been decided.

Volume: one run of `fetch-area` sends at most two requests, one run of `fetch` at most one. Neither repeats a request.

The code list (`filter/omavalitsused`) gives `mkNimi`, `ovKood`, `ovNimi`, `ovTyyp` and `parentOvKood` for one county. Seen once,
for county 0037, by the project manager: 24 rows, 16 of them without a parent and 8 with the parent 0784, Tallinn.
Not known when this was written: whether the price answer uses the municipal code in `geoKood`, and whether `ovNimi` contains `vald` or
`linn`. `fetch-area` refuses an answer with other codes, and `screen-area` accepts the code or the complete name from the list.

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
| Automated retrieval | Allowed, with attribution; `fetch` sends one request for one window and `fetch-area` two, only when the user runs them | The publisher [announced](https://maaruum.ee/uudised/maa-ja-ruumiamet-avas-uue-kinnisvaratehingute-statistika-paringukeskkonna) a statistics API that "võimaldab automatiseeritud päringuid avaldatud tehingustatistikale" (allows automated queries of the published transaction statistics) and asks users to name the source. The endpoint has an [official description](#official-description-of-the-services); it may still change, and a changed answer is refused |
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
| Listing platforms | Asking prices | No permission; not collected. `screen` and `screen-area` read only a file that the user wrote |
