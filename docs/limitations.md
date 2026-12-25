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
- **Boundaries.** The source does not state which boundary vintage it applies to older transactions.
- **Nominal prices.** Inflation is not removed.
- **No download.** This version reads an existing snapshot and cannot create one from the official source. If the
  source changes its format, a newer snapshot is refused instead of guessed at.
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
- **Not covered.** Houses, land, places outside Tallinn, asking prices, utilities, transport and amenities.
- **Extraction time.** `extracted_from_utc` and `extracted_to_utc` say when the data was taken, not that the same
  figures were available at any earlier date. Official data extracted on or before the last day of its latest quarter
  with data is refused.
- **What can be repeated here.** With this public repository alone, everything on the invented example
  `examples/synthetic` can be repeated. No official figure can be repeated: this version cannot create a snapshot
  and the official data is not supplied.
- **Open questions.** Open questions of source use and publication are listed in [sources](sources.md).

Not financial, legal or valuation advice.
