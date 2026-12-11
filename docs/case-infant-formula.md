# FDA infant formula warning letters

A quality lead at an infant formula manufacturer wants to see how FDA cited
21 CFR 106.55(a) when describing gaps in microbial process controls.
This case uses every warning letter linked from the FDA announcement of
August 30, 2023. [FDA announcement](https://www.fda.gov/news-events/press-announcements/fda-issues-warning-letters-three-infant-formula-manufacturers)

The prepared [URL list](../examples/infant-formula-urls.txt) links to the
original FDA pages. The letters were downloaded on December 10, 2026.
FDA website material is in the U.S. public domain unless marked otherwise.
[FDA website policy](https://www.fda.gov/about-fda/about-website/website-policies)

Run the [README installation commands](../README.md#rebuild-the-sample).
Stay at the root of the clone. Collection updates the snapshot in `build/source`.
The first download can take a few minutes under FDA's crawl rules.

```sh
uv run docai collect --urls examples/infant-formula-urls.txt
```

```text
Collected 3 of 3 URL-list entries.
```

Build the case bundle after collection succeeds, then export the matching letters.

```sh
uv run docai build --input build/source/fda_letters.jsonl \
  --manifest build/source/source_manifest.json --output build/infant-formula
uv run docai search --input build/infant-formula --cfr '106.55(a)' \
  --output build/infant-formula-matches.csv
```

```text
Extracted 3 letters, routed 3 fields to review.
Open build/infant-formula/index.html in your browser.
Matched 3 of 3 letters.
Wrote build/infant-formula-matches.csv.
```

Each letter cites the requested subsection. The exported `source_url` links to
the original letter. Read the first numbered finding in each for the context.
The tool automatically labels the problems FDA describes. The review queue
lists one theme check for each letter.

This set reflects one FDA announcement. It cannot show how often the issue
occurs across manufacturers or whether a firm later corrected the findings.

Another worked case: [FDA warning letters on contaminated eye drops](case-eye-drops.md).
See how a retail team can [screen CPSC recall notices](case-cpsc-recalls.md).
