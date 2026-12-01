# FDA Warning Letters snapshot

The source is the U.S. Food and Drug Administration's public warning letters archive. `source_manifest.json` records the requested issue-date window, retrieval timestamp, page diagnostics, source frame and corpus hashes, sampled URLs, and any unavailable bodies. [FDA Warning Letters archive](https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations/compliance-actions-and-activities/warning-letters)

| File | Contents |
| --- | --- |
| `source_population.jsonl` | Public source identifiers and issue dates, sorted by public identifier. |
| `fda_letters.jsonl` | Normalized records for the sampled letters with usable text, sorted by public identifier. |
| `source_manifest.json` | Search window, sampling method, acquisition membership, failure reasons, and snapshot digests. |

The collector reads the archive's public DataTables feed in issue-date order, stops after reaching the older date boundary, and deduplicates canonical URLs. The manifest records observed overlaps and the server's per-page record counts because a live index can change between pages. The original acquisition used Python's `random.Random(17439).sample` on the frame sorted by canonical FDA URL and selected 120 records. This release preserves that membership under `historical-membership-v2`. Its public frame and selected list use public identifier order. The original draw can be verified with the private frame and mapping.

New limited collections use `public-id-order-v1`. The collector samples from public identifiers sorted lexicographically using Python's `random.Random(17439).sample`. A protected source enters the draw under its opaque identifier. If processing a detail page reveals an additional protected recipient, the collector updates the public frame and replays the draw, using cached results for previously attempted records. The manifest accounts for each member of the final draw. Publication lag, edits, withdrawals, and unavailable HTML affect coverage. Counts in the dashboard and report describe the acquired corpus.

The December 1, 2026 index collection observed 1,875 unique eligible URLs across 19 pages. The issue-date window runs from December 1, 2023 through November 30, 2026. Twenty-two in-window rows repeated a URL from a previous page or row. The oldest page reached November 30, 2023.

The collector attempted all 120 selected URLs and obtained 119 usable HTML bodies. It recorded one redirect rejected by FDA crawl rules. The retrieved letters represent 32 issue months from December 2023 through October 2026.

## Personal data in the snapshot and its history

The redaction policy removes detected phone numbers, response contact details, and identified personal names from public prose. For protected recipients, it also masks street addresses, narrative dates and external business links while preserving the structured FDA issue and posting dates. The `source_url` field holds either a canonical FDA link or an opaque `urn:docai:source:` identifier. The collector map holds the protected links and the rotated opaque IDs for this release. Retaining the current private map keeps those IDs stable in later refreshes.

The frozen update protects 68 frame records, including five acquired records and two reference records. The privacy review screened recipient labels and text across all 119 acquired letters using a local name-candidate sweep and contextual checks of titles, roles and trade names. Redactions preserve paragraph positions and reference membership. A direct-link record's `source_sha256` hashes the original FDA response. A protected record's `source_sha256` hashes its redacted public record. The protected digest uses UTF-8 text with the domain line `sha256-public-source-record-v1` and one newline followed by JSON of the record with the `source_sha256` field removed, keys sorted, Unicode preserved, and compact separators. The original response and its digest stay in the private collection workspace.

The retained metadata and excerpts can support reidentification from other copies of the FDA archive. The collector and release auditor both apply contextual indicators. For a source refresh and prepublication audit, pass `--reviewed-names` with the path to the private reviewed-name JSON. The offline demo and public CI use the frozen redacted records and the public contextual checks.

Keep the reviewed-name JSON beside the source cache, outside the release tree, with owner-only permissions. It holds a random 32-byte `key` and a nonempty list of `fingerprints`, both encoded as 64-character hex values. A fingerprint is HMAC-SHA-256 of the raw SHA-256 digest of the normalized spelling, under the private key. Normalize spellings by case-folding each of two to six letter tokens and joining them with one space before UTF-8 encoding. Keep the key and matching data in the collection workspace. Each refreshed release needs a source-level privacy check.

The pre-redaction local history retains personal details. Distribute the reviewed tree from the clean release root described in the runbook. The private cache and canonical mapping stay with the collection workspace. [Release procedure](../deliverables/runbook.md)

## Reuse and attribution

The FDA website reuse policy describes FDA website text as U.S. public domain unless marked otherwise. Source credit goes to the U.S. Food and Drug Administration. The project's MIT license applies to project code and documentation. The snapshot retains FDA-authored warning letter text, recognizable FDA footnotes citing 21 CFR, and source links with retrieval metadata. The normalizer strips site navigation, structured contact addresses, detected email addresses, signatory blocks, HTML block quotes, visibly quoted passages on one or more lines, explicitly marked translations, and identified reproductions of sponsor labeling. Images, attachments, and response and closeout letters remain available through FDA. The redactions preserve numbered paragraph positions for evidence. Follow the source link for the entire original record and its context. [FDA Website Policies](https://www.fda.gov/about-fda/about-website/website-policies)

The HTML downloader uses public FDA endpoints and follows the 30-second wildcard crawl delay in effect at collection. The resumable cache stores original responses locally for auditing. [FDA robots.txt](https://www.fda.gov/robots.txt)

The FDA archive explains that subsequent interactions can change the regulatory status of an issue. Consult the current FDA page before using a letter for a compliance decision.
