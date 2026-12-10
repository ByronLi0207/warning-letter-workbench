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
Then go to the parent of the clone and create a separate working directory.
The live download can take a few minutes under FDA's crawl rules.

```sh
mkdir case-infant-formula
cd case-infant-formula
cp ../warning-letter-workbench/examples/infant-formula-urls.txt .
uv run --project ../warning-letter-workbench docai collect --urls infant-formula-urls.txt
uv run --project ../warning-letter-workbench docai build --input build/source/fda_letters.jsonl \
  --manifest build/source/source_manifest.json --output bundle
uv run --project ../warning-letter-workbench docai search --input bundle --cfr '106.55(a)'
uv run --project ../warning-letter-workbench docai search --input bundle --cfr '106.55(a)' \
  --output infant-formula-matches.csv
```

```text
Collected 3 of 3 URL-list entries.
Extracted 3 letters, routed 3 fields to review.
Open bundle/index.html in your browser.
Issue date  Company                         Category  21 CFR
2023-08-30  ByHeart, Inc.                   Food      106 | 106.55 | 106.150 | 106.55(a)
2023-08-30  Perrigo Wisconsin, LLC          Food      106 | 106.55 | 106.150 | 106.55(a)
2023-08-30  Reckitt/Mead Johnson Nutrition  Food      106 | 106.30 | 106.55 | 106.150 | 106.55(a)
Matched 3 of 3 letters.
Matched 3 of 3 letters.
Wrote infant-formula-matches.csv.
```

Each letter cites the requested subsection. The exported `source_url` links to
the original letter. Read the first numbered finding in each for the context.
The review queue flags the extracted themes in this run.

This set reflects one FDA announcement. It cannot show how often the issue
occurs across manufacturers or whether a firm later corrected the findings.
