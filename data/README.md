# FDA Warning Letters snapshot

The source is the U.S. Food and Drug Administration's public warning letters archive. `source_manifest.json` records the requested issue-date window, retrieval timestamp, page diagnostics, source frame and corpus hashes, sampled URLs, and any unavailable bodies. [FDA Warning Letters archive](https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations/compliance-actions-and-activities/warning-letters)

| File | Contents |
| --- | --- |
| `source_population.jsonl` | Public source identifiers and issue dates, sorted by public identifier. |
| `fda_letters.jsonl` | Normalized records for the sampled letters with usable text, sorted by public identifier. |
| `source_manifest.json` | Search window, sampling method, acquisition membership, failure reasons, and snapshot digests. |

The tool read the FDA list in issue-date order and removed duplicate links. It then used a fixed starting number to select 120 letters at random. Repeating that draw from the same list picks the same letters.

Late posting, edits, withdrawals, and pages without usable text can leave letters out. The dashboard and report count only the letters collected.

The December 1, 2026 index collection observed 1,875 unique eligible URLs across 19 pages. The issue-date window runs from December 1, 2023 through November 30, 2026. Twenty-two in-window rows repeated a URL from a previous page or row. The oldest page reached November 30, 2023.

The collector attempted all 120 selected URLs and obtained 119 usable HTML bodies. It recorded one redirect rejected by FDA crawl rules. The retrieved letters represent 32 issue months from December 2023 through October 2026.

The packaged [screening index](../docai/archive/letters.csv) includes every entry in this issue-date frame. Citation source text was available for 1,812 entries, with citations extracted for 1,633. The other 63 entries have legacy opaque identifiers and no available link to the body. The [coverage manifest](../docai/archive/coverage.json) lists the missing entries, inputs, and checksums.

## Personal data in the snapshot and its history

The redaction policy removes detected phone numbers, response contact details, and identified personal names from public prose. For protected recipients, it also masks street addresses, narrative dates and external business links while preserving the structured FDA issue and posting dates. For most letters, `source_url` is the FDA link. For letters whose recipients need privacy protection, it holds a code beginning with `urn:docai:source:`. The FDA link stays private.

The frozen update protects 68 frame records, including five acquired records and two reference records. The privacy review screened recipient labels and text across all 119 acquired letters using a local name-candidate sweep and contextual checks of titles, roles and trade names. Redactions preserve paragraph positions and reference membership.

The published details and excerpts can still identify individuals when compared with other copies of the FDA archive. Maintainers can follow the [release procedure](../notes/runbook.md#prepare-a-public-release) for checks before publishing a refresh.

## Reuse and attribution

The FDA website reuse policy describes FDA website text as U.S. public domain unless marked otherwise. Source credit goes to the U.S. Food and Drug Administration. The project's MIT license applies to project code and documentation. The snapshot retains FDA-authored warning letter text, recognizable FDA footnotes citing 21 CFR, and source links with retrieval metadata. The saved text leaves out page menus, contact address blocks, detected email addresses, signature blocks, visibly quoted passages, marked translations, and identified copies of product labeling. Images, attachments, and response and closeout letters remain available through FDA. The redactions preserve numbered paragraph positions for evidence. Follow the source link for the entire original record and its context. [FDA Website Policies](https://www.fda.gov/about-fda/about-website/website-policies)

The HTML downloader uses public FDA endpoints and follows the 30-second wildcard crawl delay in effect at collection. The resumable cache stores original responses locally for auditing. [FDA robots.txt](https://www.fda.gov/robots.txt)

The FDA archive explains that subsequent interactions can change the regulatory status of an issue. Consult the current FDA page before using a letter for a compliance decision.

## For maintainers

### Screening index

The index joins company labels from the December 8 FDA listing mirror to the frozen frame by the official URL and issue date. The index preserves the sample's category and citation values and extracts Title 21 citations from saved FDA letter text, including an August 10 bulk corpus, an October update, Internet Archive and Common Crawl captures, and the collector cache. Recipient redactions follow the public snapshot policy. [December 8 FDA listing mirror](https://data.pharmabro.si/fda-warning-letters/2026-12-08/manifest.json)

To reproduce the index from saved inputs, export `letter_url`, `letter_issue_date AS letter_date` and `company_name AS company` from the dated `wl_letters.parquet` listing to CSV. Pass that CSV to `uv run python -m scripts.build_archive_index --listing archive-listing.csv`, adding `--body-corpus` for each saved FDA body JSONL and `--fda-cache` for an existing collector cache. Provide the private label redactions with `--redactions` as a JSON map of FDA URLs to opaque IDs or null when the source URL may be retained. The manifest identifies the public input files. A blank CFR field can represent a letter without an extracted Title 21 citation or an unavailable body.

### Sampling

The collector reads the archive's public DataTables feed in issue-date order, stops after reaching the older date boundary, and deduplicates canonical URLs. The manifest records observed overlaps and the server's per-page record counts because a live index can change between pages. The original acquisition used Python's `random.Random(17439).sample` on the frame sorted by canonical FDA URL and selected 120 records. This release preserves that membership under `historical-membership-v2`. Its public frame and selected list use public identifier order. The original draw can be verified with the private frame and mapping.

New limited collections use `public-id-order-v1`. The collector samples from public identifiers sorted lexicographically using Python's `random.Random(17439).sample`. A protected source enters the draw under its opaque identifier. If processing a detail page reveals an additional protected recipient, the collector updates the public frame and replays the draw, using cached results for previously attempted records. The manifest accounts for each member of the final draw.

### Private links and record checksums

The collector map holds the protected links and the rotated opaque IDs for this release. Retaining the current private map keeps those IDs stable in later refreshes.

A direct-link record's `source_sha256` hashes the original FDA response. A protected record's `source_sha256` hashes its redacted public record. The protected digest uses UTF-8 text with the domain line `sha256-public-source-record-v1` and one newline followed by JSON of the record with the `source_sha256` field removed, keys sorted, Unicode preserved, and compact separators. The original response and its digest stay in the private collection workspace.
