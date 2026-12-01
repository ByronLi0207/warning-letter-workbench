# FDA Warning Letter reference set

This evaluation measures field extraction against source-checked annotations of FDA Warning Letters. A letter records FDA's allegations at issuance. Its fields should be interpreted with the dated source and any subsequent FDA response or closeout information. [FDA Warning Letters](https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations/compliance-actions-and-activities/warning-letters)

## Sampling

`sample.json` records the frozen reference membership, sample size, population size and population digest under `historical-public-membership-v2`. The original reference draw ranked each unique canonical FDA URL by SHA-256 of the decimal seed `20261201`, one newline and the URL, breaking ties by URL. The first 64 ranked URLs formed the draw. The current file lists those same members in public identifier order. The private canonical mapping is required to replay the original draw. The public population digest hashes the sorted public identifiers as UTF-8 lines with a final newline.

To make a new, publicly reproducible draw, rank the identifiers in `source_manifest.json` by the same seeded SHA-256 method using the published identifier as the input and tie-breaker. Opaque identifiers participate directly, so a new draw can differ from the historical membership. The candidate frame includes all 120 selected acquisition identifiers, including any unavailable bodies.

```sh
python eval/sample.py data/source_manifest.json --output new-sample.json
```

The frozen evaluation drew from 120 acquisition members in a frame of 1,875 FDA archive records with issue dates from December 1, 2023, through November 30, 2026. The source coverage and exclusions carry through to the evaluation. [Source notes](../data/README.md)

All 64 drawn letters had retained source text and received labels. No sampled letter was excluded or replaced. The set contains 26 drug letters, 16 tobacco letters, 10 food letters, five medical device letters, three veterinary product letters, two dietary supplement letters and two biologics letters. Cosmetics and the `Other / unclear` category had zero support in this draw.

## Annotation and evidence

Four AI coding assistants annotated disjoint groups of selected letters from FDA source metadata and body text. They combined the labels and checked paragraph anchors against the frozen source and response digests against the archived FDA responses. The letters were labeled without extractor predictions. Two of the 64 references use the same opaque identifiers, display aliases and public record digests as their corresponding corpus records. Verifying their original FDA responses requires the private canonical map and source cache. Human signoff is pending, and the labels are provisional.

`gold.jsonl` stores one UTF-8 JSON object per source letter. The `fields` object gives the six expected values. `evidence` records metadata locations for the company, issue date and issuing office, then 1-based locations in that letter's `paragraphs` array for its category and each section and topic. An empty set means no qualifying item was found. The `annotation` object records source-check and reviewer status and any short notes on ambiguity. Letters with difficult layouts or ambiguous allegations remain eligible when the source body is available.

| Field | Annotation rule |
| --- | --- |
| `company` | Use the FDA recipient entity as shown in the company field. Use the release display alias for a protected recipient. |
| `letter_date` | Use the letter issue date in ISO 8601. The posting date and inspection dates are separate. |
| `office` | Use the published issuing office. An office mentioned solely for replies or copies is a separate role. |
| `category` | Select one primary product category from the list below using the product and alleged conduct. Consider the product as represented and handled in the letter even when a marketing claim causes FDA to treat it as a drug. Record meaningful ambiguity in the annotation. |
| `cfr` | Record unique [Title 21 CFR](https://www.ecfr.gov/current/title-21) sections, with each subsection rolled up to its section such as `111.70`. A direct part-only citation is represented by its part, such as `111`. Use a local Title 21 anchor or other unambiguous cross-reference for shortened references. Exclude federal statutes such as 21 U.S.C. and other CFR titles. Retain stated endpoints of a section range. |
| `topics` | Select every evidenced allegation or remedial failure from the topic list below. Ignore general law, regulatory definitions and contact boilerplate unless used to establish a substantive finding. |

### Categories

`Food`, `Dietary supplements`, `Drugs`, `Medical devices`, `Cosmetics`, `Tobacco`, `Veterinary products`, `Biologics`, `Other / unclear`.

`Food` covers human foods, including seafood and formula. `Veterinary products` covers animal drugs, animal food, pet food and medicated feed. The reference category tracks the underlying product identified in the body. A broad FDA product heading can differ from this taxonomy, for example when FDA uses the same product heading for human and animal foods or when a supplement is treated as a drug because of its claims.

### Topics

| Label | Include when the letter describes |
| --- | --- |
| `Manufacturing practices` | Production, sanitation, laboratory, process validation, specifications or quality-unit failures under the applicable manufacturing requirements. |
| `Unapproved product` | A marketed product lacking the required approval, clearance, authorization or oversight exemption. |
| `Misbranding or labeling` | Explicit misbranding or a substantive problem with product labels, directions, contents, declarations or presentation. |
| `Unauthorized marketing` | Substantive unlawful promotion, prohibited sales or another specific marketing allegation, such as misleading promotional claims or a sale to an underage buyer. Use `Unapproved product` for lack of premarket authorization by itself. |
| `Food safety controls` | HACCP, preventive controls, supplier verification, environmental monitoring, hazard control, recall controls or sanitation failures affecting food. |
| `Recordkeeping` | Absent, false or deficient records or data integrity as a described finding. |
| `Reporting or registration` | A deficiency involving mandatory reporting, listing, registration or notification to a regulator. |
| `Adulteration` | An explicit adulteration finding for the letter's products. |
| `Import controls` | Importer verification, impermissible importation or another substantive import compliance finding. |
| `Clinical investigation` | Clinical research, investigator, IRB or sponsor conduct that breached an applicable requirement. |
| `Product safety` | A concrete product hazard such as pathogen detection, contamination, a safety-related recall, a specific toxic exposure concern or reported serious adverse events. |
| `Other` | An identified allegation outside the listed topics. |

## Review and reuse

For field-level audit, open a position in the published sample list. The offline reader prints all six labels and marks their evidence within the retained body so that you can check both selected and omitted paragraphs. Follow the FDA link when one is published.

```sh
python eval/audit.py 1
```

Cross-check the three metadata fields in the FDA archive. Review the numbered evidence against the body and look for missed Title 21 sections or substantive topics. Record any independent decisions, reviewer identifier and date, including reviews that concur with the original annotation. For a revised FDA page, compare with the archived response where accessible and record the revision you checked. Preserve the original label and evidence in version control while recording the corrected value and why it changed.

## Scoring and review workload

Evaluation uses every field on every sampled letter. The first three fields measure FDA archive metadata fidelity. Category scoring compares one label per letter. CFR and topic precision and recall pool matching, extra and missing labels across letters. A whole-field match requires identical sets, so a letter with both sets empty counts as an exact match without adding a true positive to the micro totals.

The metrics JSON records per-category reference support, prediction counts, precision and recall. A descriptive majority-class baseline always assigns the most common category in this reference set. The FDA header comparison scores the first recognized product category with a fixed Drugs fallback and reports four paired counts per letter: both correct, extractor only, header only and neither. The reported 95 percent Wilson intervals apply to the per-letter whole-field match rate. Shared templates and provisional labels limit the interpretation of those intervals. The public release supports rescoring the frozen labels and validating their membership; the historical draw itself requires the private materials.

For each field, `routed` counts all review tasks on the evaluation set. `reviewed_errors` counts exact-field disagreements among those tasks. `unqueued_exact_match_rate` measures whole-field agreement among the unqueued fields and is undefined when every field is queued. `missed_disagreements` counts unqueued mismatches. Routing every theme field marks each measured theme disagreement and requires one theme check per letter. Use `--topic-review threshold` to measure threshold-only routing on the same data. At the default 0.78 cutoff, the rules give nonempty theme sets 0.82, so this comparator routes empty theme sets. Extraction scores describe the rules output under either policy.

## Independent follow-up evaluation

The same provisional annotations support release regression measurements after the first review. To measure performance independently, freeze rules and cutoffs before drawing from a later snapshot. Assign near-identical letters to one group by issuing office and common template or normalized subject. Keep all members of a group on the same side of any development and evaluation split. Record the sampling frame, seed, template groups, category support and any intentional oversampling of rarer categories.

Have two human reviewers label each selected letter separately without seeing predictions or one another's labels. Compare exact agreement on the scalar fields and both exact-set agreement and overlap on CFR and themes. An adjudicator should reconcile disagreements against the original letter, retaining both initial labels and the resolution. Report per-category support and the paired FDA header comparison on the adjudicated set.

Time review-all and threshold-only routing against the same held-out template groups. Assign both policies within each group to different analysts and balance the assignments across groups so an analyst sees each letter only once. Report active minutes per assigned letter, completed fields, missed disagreements and post-review accuracy against the adjudicated labels. Account for template groups when estimating uncertainty. Independent labels, analyst minutes and corrected accuracy remain pending.
