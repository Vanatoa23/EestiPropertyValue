# Asking price against the assessed land value

A separate command that looks up one parcel in the public land cadastre and puts an asking price next to the 2026
assessed value of its land. It is **not a valuation**: it does not say what the land is worth on the market.

This command uses the network. The [README](../README.md) and the [architecture](architecture.md) say so next to their
offline statements, which are about the commands of `python -m eesti_property_value` other than `fetch`. The
[limitations](limitations.md) name what is not covered.

## Use

Needs Python 3.13 and nothing else. The identifier below is invented; use the one of the parcel.

```bash
export PYTHONPATH=src        # PowerShell: $env:PYTHONPATH = "src"
python -m eesti_property_value.land --tunnus 12345:001:0001 --price 18000 --includes-buildings no
```

| Option | Value |
|---|---|
| `--tunnus` | Cadastral identifier: five digits, three digits and four digits separated by colons |
| `--price` | Asking price in whole euros, 1 to 1000000000, digits only |
| `--includes-buildings` | `yes` when the price also covers buildings, otherwise `no` |
| `--json` | Optional: machine-readable output |

Each option is given once and is not shortened. `--help` is given alone.

## What the result means

With invented figures: a parcel of 1500 m² assessed at 12 000 EUR and offered at 18 000 EUR, without buildings.

| JSON key | Example | Meaning |
|---|---|---|
| `tunnus` | `"12345:001:0001"` | The parcel |
| `intended_use` | `[{"use": "Invented residential use", "share": 100}]` | Up to three intended uses with their share in percent. A share can be null. A use that the cadastre leaves empty is left out |
| `area_m2` | `"1500.00"` | Area of the parcel, m² |
| `assessed_year` | `2026` | Year of the assessment. Fixed in the program, not read from the response |
| `assessed_land_value_eur` | `"12000.00"` | Assessed value of the land of the whole parcel |
| `assessed_eur_m2` | `"8.0000"` | Assessed value divided by area |
| `asking_price_eur` | `18000` | The price given |
| `asking_eur_m2` | `"12.0000"` | Price given divided by land area, also when the price includes buildings |
| `includes_buildings` | `"no"` | The answer given, `"yes"` or `"no"` |
| `ratio` | `"1.500"` | Asking price divided by assessed land value; null when the price includes buildings |
| `comparison`, `note` | text | What the ratio does and does not say |
| `source`, `attribution` | text | Service, layer and publisher |
| `retrieved_at_utc` | `"2026-12-25T10:00:00Z"` | When the response was received |
| `response_sha256` | text | SHA-256 of the exact response |

All figures are calculated exactly and rounded once, halves away from zero.

## Limits

- **Not a market value.** The assessed value comes from a mass assessment. A ratio above or below 1 does not show that
  a price is high or low.
- **Land only.** Buildings and trees are not valued. When the price includes buildings there is no ratio, because the
  two figures would cover different things. The program cannot check the answer given to `--includes-buildings`.
- **Constraints are not evaluated.** Planning, protection zones, access, utilities and rights of others are not looked at.
- **One moment.** The cadastre changes. The program stores nothing, so keep the output if it is needed later.
- **The year is an assumption.** The response carries no assessment year. After the next assessment this program must be
  updated before its label is right again.
- **Time.** Each network operation may take 30 seconds. The total is checked after the headers and after each part of
  the body, so a service that is very slow before that point can take longer than 30 seconds to be refused. Finding
  the address of the service is timed by the operating system.
- **No proxy.** Proxy settings are ignored, so the command fails with `NETWORK` where only a proxy reaches the internet.

## Privacy

The identifier is sent to the public service of the Land and Spatial Development Board over HTTPS. The price and the
answer about buildings stay on this computer. The program makes one request and keeps no log, cache or file; the shell
may keep the command in its history. Tests and examples here are invented: do not commit real identifiers, prices
or responses to Git.

## When there is no result

Nothing is printed to standard output. Standard error holds one line, `Input problem: CODE: text` with exit code 2 or
`Data problem: CODE: text` with exit code 3. The text repeats neither the input nor the response. Nothing is retried.

| Exit code | Code | Reason |
|---|---|---|
| 2 | `TUNNUS_FORMAT` | The identifier does not have the required form |
| 2 | `PRICE_FORMAT` | The price is not in whole euros from 1 to 1000000000 |
| 2 | `BUILDINGS_FORMAT` | The answer is not exactly `yes` or `no` |
| 2 | `USAGE` | An option is missing, unknown, shortened, repeated or without a value |
| 3 | `NETWORK` | The connection failed or broke off |
| 3 | `TIMEOUT` | The service did not answer in time |
| 3 | `HTTP_STATUS` | The service answered with anything but status 200. Redirects are not followed |
| 3 | `ENCODING` | The answer is compressed although that was not requested |
| 3 | `TOO_LARGE` | The answer is larger than 65536 bytes |
| 3 | `RESPONSE_INVALID` | The answer is not valid UTF-8 JSON in the expected form. An unknown field is refused, not guessed at |
| 3 | `PARCEL_NOT_FOUND` | No valid parcel has this identifier |
| 3 | `PARCEL_AMBIGUOUS` | More than one parcel was returned |
| 3 | `PARCEL_MISMATCH` | Another parcel was returned |
| 3 | `NO_ASSESSED_VALUE` | The assessed value is empty or zero |
| 3 | `NO_AREA` | The area is empty or zero |
| 3 | `OUTPUT` | The result could not be written |

Input is checked before anything is sent.

## Sources

Attribution: Land and Spatial Development Board (Maa- ja Ruumiamet), land cadastre.

- [Map services of the land cadastre](https://www.kataster.ee/avaandmed/kaarditeenused)
- [Data structure of the map services, 20 November 2026](https://www.kataster.ee/sites/default/files/documents/2026-11/Katastri_kaarditeenuste_andmestruktuur_20_11_2026.pdf)
- [Regular land assessment 2026](https://maaruum.ee/ruumiloome-ehitus-ja-planeerimine/fookuses/maa-korraline-hindamine-2026)
- [Terms of use of the data services](https://www.kataster.ee/sites/default/files/documents/2024-03/MTP_andmeteenuste_kasutustingimused.pdf)
- [Riigi Teataja, act 112072022001](https://www.riigiteataja.ee/akt/112072022001)

The service is `https://gsavalik.envir.ee/geoserver/kataster/wfs`, layer `kataster:ky_kehtiv`. The fields used are
`tunnus`, `maks_hind`, `pindala`, `siht1` to `siht3` and `so_prts1` to `so_prts3`. Automated tests use invented
responses only and never contact the service.
