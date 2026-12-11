# FDA warning letters on contaminated eye drops

In 2023 a bacterial outbreak was linked to artificial tears made in India.
In February 2024 FDA sent warning letters to four drug firms within three
days. Two were the US sellers of the outbreak product. One sold a different
eye drop. One runs a sterile drug plant; its letter hides the product names.

A quality lead at a contract maker of sterile eye drops asks: which of these
letters cite 21 CFR 200.50, the rule that ophthalmic preparations must be
sterile, and which cite the aseptic process rule 21 CFR 211.113(b)?

The [URL list](../examples/eye-drop-urls.txt) links the four letters on
fda.gov. They were issued February 13 to 15, 2024 and downloaded on
December 11, 2026. The saved letter text in `build/source` is 74 KB.
FDA website material is in the U.S. public domain unless marked otherwise.
[FDA website policy](https://www.fda.gov/about-fda/about-website/website-policies)

Run the [README installation commands](../README.md#rebuild-the-sample) and
stay at the root of the clone. The collector waits at least 30 seconds
between requests, so this takes about two minutes.

```sh
uv run docai collect --urls examples/eye-drop-urls.txt
uv run docai build --input build/source/fda_letters.jsonl \
  --manifest build/source/source_manifest.json --output build/eye-drops
uv run docai search --input build/eye-drops --cfr '200.50' \
  --output build/eye-drops-matches.csv
uv run docai search --input build/eye-drops --cfr '211.113(b)'
```

```text
Collected 4 of 4 URL-list entries.
Extracted 4 letters, routed 4 fields to review.
Open build/eye-drops/index.html in your browser.
Matched 2 of 4 letters.
Wrote build/eye-drops-matches.csv.
Issue date  Company                          Category  21 CFR
2024-02-14  Amman Pharmaceutical Industries  Drugs     210 | 211 | 211.22 | 211.34 | 211.42 | 211.113 | 211.194 | 211.22(a) | 211.42(c)(10) | 211.113(b) | 211.194(a)
Matched 1 of 4 letters.
```

The two 200.50 matches are the outbreak sellers, Delsam Pharma and EzriCare.
FDA inspected their US facilities and tested sealed units, which were
contaminated. Their letters cite Parts 210 and 211 as a whole, not single
sections. Only the Amman letter cites the aseptic rule. It follows an
inspection of the plant and also cites aseptic area controls, the quality
unit and lab records. The LightEyez letter is about an eye drop FDA tested.
It cites only 211.22(a), the quality unit, and not 200.50.

The review queue includes the topic field for all four letters. Each letter
has a "Manufacturing practices" tag, and none has a "Food safety controls" tag.

This set is four letters from three days. It cannot show how
often FDA cites these rules, and it does not say whether the firms fixed
the problems. A letter that cites a whole part does not show which
sections FDA had in mind.
