# Executive summary

Warning Letter Workbench gives a compliance team a searchable FDA sample, field-level source evidence, and a review queue. Analysts can open the exact field that needs attention, read the supporting passage and record a review decision.

## Corpus and monthly reporting

The observed archive frame contained 1,875 distinct URLs with issue dates from 2023-12-01 through 2026-11-30. The fixed draw yielded 119 usable letter bodies from 120 targets. The dashboard displays 104 letters with an extracted Title 21 citation. November ends the observation window with zero sampled letters. 5 protected letters show retained excerpts. Their original links are withheld in the audited release. Dates and retained excerpts can still allow linkage.

The report focuses on 2026-10, with 5 sampled letters. The largest product groups in the full sample were Drugs (52), Tobacco (29), Food (20). The report uses the sampled letters as its denominator. Monthly zeroes indicate an absence of observations in the sample.

Among the 3 letters classified as dietary supplements, the most frequent extracted provisions included 21 CFR 111 (3), 21 CFR 111.210 (3), 21 CFR 111.70 (3). Each citation is counted once per letter. [Monthly trend report](../docs/trend-report.pdf)

## Measured extraction quality

The current figures are AI-annotated regression evidence from the original 64-letter provisional reference set. The metadata rows use the same displayed value and privacy alias in the release and reference. The category, CFR and theme rows measure agreement with source-checked labels.

| Field | Precision | Recall | Whole-field match | Queued | Unqueued exact | Missed disagreements |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Company | 100.0% | 100.0% | 100.0% | 0/64 | 100.0% | 0 |
| Issue date | 100.0% | 100.0% | 100.0% | 0/64 | 100.0% | 0 |
| Issuing office | 100.0% | 100.0% | 100.0% | 0/64 | 100.0% | 0 |
| Product category | 92.2% | 92.2% | 92.2% | 7/64 | 100.0% | 0 |
| 21 CFR citations | 100.0% | 99.6% | 98.4% | 10/64 | 100.0% | 0 |
| Violation themes | 88.0% | 70.0% | 17.2% | 64/64 | n/a | 0 |

Category whole-field match has a descriptive 95 percent Wilson interval of 83.0% to 96.6%. Always assigning the reference set's most common category, Drugs, matches 40.6% on this set. The FDA product-header baseline matched 58/64 categories (90.6%). The extractor matched 59/64 (92.2%). On the paired comparison, 1 matched only the extractor and 0 matched only the header. Theme recall remains low for recordkeeping (3/15), reporting or registration (7/25), product safety (2/15). The metrics include support, predictions, correct matches and recall for every theme. The metrics include per-category support. The independent human and template-separated follow-up evaluation is pending. [Evaluation guide](../eval/README.md) · [Evaluation results](../docs/metrics.json)

## Review workload

Across 119 letters, the default policy creates 147 field review tasks. The threshold-only comparator creates 29. On the 64-letter reference set, the default queues 64 theme fields and flags 53/53 theme disagreements. The comparator queues 1 and flags 1/53. At 0.78, the comparator routes empty theme sets. These counts measure routing workload and disagreement capture before analyst intervention. Analyst time and post-review accuracy remain unmeasured.

## Analyst handoff

Use the dashboard for screening. Consult the displayed FDA page for context and subsequent updates. Authorized analysts can resolve protected identifiers with the private map. Record decisions in a working copy of the review queue. See the [runbook](runbook.md) and [acceptance checklist](acceptance.md).
