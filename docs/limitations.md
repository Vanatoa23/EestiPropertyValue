# Limitations

- **Groups, not homes.** A segment median says nothing about one apartment's condition, floor, building, renovation,
  energy class, parking or view.
- **Mix changes look like price changes.** More new buildings among one quarter's sales can raise the median with no
  change in like-for-like prices. The figures are not quality-adjusted.
- **Wide bands.** 70 to 249.99 m² covers very different apartments.
- **Possible non-market sales.** See "Population" in the [methodology](methodology.md).
- **Few sales.** A segment can be masked or sparse. The quality report counts how many are.
- **Revisions.** The source corrects past data. Two extractions can differ, and older vintages are not available.
  A new extraction may give other figures and another `snapshot_sha256`, and it cannot replace a lost snapshot.
- **Boundaries.** The source does not state which boundary vintage it applies to older transactions. This holds for the
  districts and for municipal boundaries.
- **Nominal prices.** Inflation is not removed.
- **Two kinds of download.** `fetch` and `fetch-area` store one window of twelve months. This version cannot create a quarterly snapshot
  from the official source. If the source changes its format, its answer is refused instead of guessed at. The tests use
  invented answers, so they do not show that the live source still sends this format.
- **`fetch` and `fetch-area` run on Windows and Linux only.** Elsewhere, macOS included, they refuse before the first request,
  because they know no rename there that never replaces an existing entry. Some file systems on Linux do not support that
  rename. This shows only after the requests: the command ends with `WRITE_FAILED` and stores nothing. The other commands have no such
  limit.
- **Asking prices next to a median.** `screen` compares an asking price with a group of completed sales. It ignores
  condition, floor and building, does not adjust for market movement and cannot see sales registered late. A ratio below
  1 does not prove that a listing is underpriced. The standard deviation describes the group, not the error of a
  comparison.
- **Municipalities are mixed areas.** `screen-area` has the limits of `screen`. Its result is not a valuation, and a ratio below
  1 does not prove that a listing is underpriced. One group covers a whole municipality, so towns and villages with
  different prices are mixed. The source does not state which municipal boundaries it applies to older sales.
- **Counties.** County codes other than 0037 are accepted but were not tried against the source. A county with fewer than two
  municipalities is refused, because the source omits the code in a query for one area. One run covers one county.
- **Nothing else in a municipal snapshot directory.** `screen-area` refuses a directory that holds anything besides its three
  files, such as a `desktop.ini` added by the operating system or the user's own listings file. Keep listings elsewhere. Snapshots
  of `fetch` and quarterly snapshots do not have this limit.
- **No municipal view in the local app.** The app refuses a municipal snapshot. The comparison exists as commands only.
- **Invented answers in the tests.** The tests do not show that the source answers a query for municipalities in the expected
  form. Another form is refused, not guessed at.
- **What the hashes show.** The SHA-256 values are calculated when the snapshot is made, so a change made before they
  were calculated cannot be detected. After that, they reveal damage and later changes to the stored responses while
  the manifest is unchanged. A changed manifest shows only by comparison with a `snapshot_sha256` noted earlier. They do
  not prove origin: origin (official or invented), report, transaction type and trimming are read from the manifest and
  cannot be checked by the program. Whoever rewrites both the responses and the manifest gets a consistent snapshot,
  but with another snapshot SHA-256.
- **What hosted checks show.** They run on invented data. Agreement with official figures was checked privately,
  because the rows may not be republished without a licence. It shows correct copying, not a value of a home.
- **Results page.** The page has been checked with automated tests in one browser family, Chrome, with invented
  data. A screen reader, other browsers and a physical phone have not been tried.
- **Local app.** It has the limits of `screen` and of the [land command](land.md) and adds no evidence. While it runs, another
  program on the same computer can reach it; its checks protect against other websites only. It has been checked with
  automated tests in Chromium with invented data. A screen reader, other browsers and a physical phone have not been tried.
- **Not covered.** Houses, land as a market value or valuation, places outside Tallinn
  other than whole municipalities of one county, collecting asking prices, utilities, transport and amenities.
  The assessed land value of one parcel has its own command, see [land](land.md).
- **Extraction time.** `extracted_from_utc` and `extracted_to_utc` say when the data was taken, not that the same
  figures were available at any earlier date. Official data extracted on or before the last day of its latest quarter
  with data, or of its window, is refused.
- **What can be repeated here.** With this public repository alone, everything on the invented example
  `examples/synthetic` can be repeated. No official figure can be repeated from it: the official data is not supplied,
  this version cannot create a quarterly snapshot, and a new `fetch` or `fetch-area` can give other figures after corrections.
- **Open questions.** Open questions of source use and publication are listed in [sources](sources.md).

Not financial, legal or valuation advice.
