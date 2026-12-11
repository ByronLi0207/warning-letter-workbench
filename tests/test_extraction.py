from jsonschema import Draft202012Validator
import pytest

from docai.export import letter_schema
from docai.extract import extract, extract_cfr, extract_topics


def test_protected_company_records_alias_provenance():
    record = extract({
        "source_url": "urn:docai:source:" + "a" * 32,
        "source_sha256": "b" * 64,
        "company": "Protected recipient AAAAAAAA",
    })
    company = record["fields"]["company"]
    assert company["method"] == "privacy_alias"
    assert company["evidence"] == ["Published recipient alias: Protected recipient AAAAAAAA"]
    Draft202012Validator(letter_schema(), format_checker=Draft202012Validator.FORMAT_CHECKER).validate(record)


def test_anchored_parts_list_includes_disjunctive_endpoint():
    values, _, _ = extract_cfr([
        "See 21 CFR Parts 1140, 1141, or 1143. Respond in 15 business days.",
        "A separate sentence describes 45 CFR 46.104 or 46.116.",
    ])
    assert values == ["1140", "1141", "1143"]


def test_authorization_alone_does_not_create_an_independent_marketing_finding():
    allegation = "Your unapproved products were unlawfully marketed without FDA authorization."
    assert extract_topics([allegation], "")[0] == ["Unapproved product"]
    assert extract_topics([
        allegation,
        "You made false or misleading promotional claims in violation of the Act.",
    ], "")[0] == ["Unapproved product", "Unauthorized marketing"]


def test_statute_name_does_not_look_like_cosmetic_product_evidence():
    source = {
        "source_url": "https://www.fda.gov/example-device",
        "source_sha256": "b" * 64,
        "fda_product": "Medical Devices",
        "paragraphs": ["This letter cites the Federal Food, Drug, and Cosmetic Act."],
    }
    field = extract(source)["fields"]["category"]
    assert field["value"] == "Medical devices"
    assert field["review_required"] is False
    assert not any("Competing category" in item for item in field["evidence"])

    source.pop("fda_product")
    source["paragraphs"] = ["Your cosmetics were manufactured at the inspected facility."]
    assert extract(source)["fields"]["category"]["value"] == "Cosmetics"


def test_cfr_title_scope_and_normalization():
    values = extract_cfr([
        "The requirements in 21 C.F.R. Part 111 govern your records.",
        "Under §§ 111.70(a)(1) and 111.75(c), you must verify the specifications.",
        "See 21 U.S.C. 342 and 40 CFR 111.40. Another rule says 111.80.",
        "This included 21 CFR 101.4(a), 101.9 and 101.36.",
        "See section 402(g)(1) of the Act, 21 U.S.C. 342(g)(1).",
    ])[0]
    assert values == ["101.4", "101.9", "101.36", "111", "111.70", "111.75"]


def test_cfr_title_cannot_migrate_from_us_code_or_another_title():
    assert extract_cfr(["21 U.S.C. 342, 45 CFR 46.104, and 46.116."])[0] == []
    assert extract_cfr(["See 21 CFR 117.130 through 117.139."])[0] == [
        "117.130", "117.139"
    ]


def test_cfr_shorthand_inherits_the_previous_part():
    assert extract_cfr(["See 21 CFR 211.67(a) and 67(b)."])[0] == ["211.67"]
    assert extract_cfr(["See 21 CFR 211.67(a) and 68(b)."])[0] == ["211.67", "211.68"]


@pytest.mark.parametrize(
    ("paragraph", "expected"),
    [
        ("See 21 CFR §§ 117.10(a), (b), and 117.35.", ["117.10", "117.35"]),
        ("See 21 CFR 111.70 and § 117.135.", ["111.70", "117.135"]),
        ("See 21 CFR 211.67(a)(1)–(a)(3), 68(b), (c)(2), and § 211.100.",
         ["211.67", "211.68", "211.100"]),
        ("See 21 CFR 117.10(a), (b), and 40 CFR 117.30(a), (b), and 117.35.", ["117.10"]),
    ],
)
def test_cfr_consumes_subsection_continuations_without_losing_later_sections(paragraph, expected):
    field = extract({
        "source_url": "https://www.fda.gov/example",
        "source_sha256": "b" * 64,
        "paragraphs": [paragraph],
    })["fields"]["cfr"]
    assert field["value"] == expected
    assert not field["review_required"]
    assert all(item.endswith(f"Paragraph 1: {paragraph}") for item in field["evidence"])


def test_cfr_compact_ranges_keep_qualified_endpoints_and_hyphenated_sections():
    assert extract_cfr(["See 21 CFR 117.130-117.139."])[0] == ["117.130", "117.139"]
    assert extract_cfr(["See 21 CFR 117.110, 117.130-117.139."])[0] == [
        "117.110", "117.130", "117.139"
    ]
    assert extract_cfr(["See 21 CFR 123.45-6(a)."])[0] == ["123.45-6"]


def test_cfr_stops_at_prose_numbers_and_us_code():
    assert extract_cfr(["Under 21 CFR parts 210 and 211, and 15 business days later."])[0] == [
        "210", "211"
    ]
    assert extract_cfr(["See 21 CFR 123.4; 26 U.S.C. § 123.5."])[0] == ["123.4"]
    assert extract_cfr(["See 21 CFR 211.67 and part 67."])[0] == ["67", "211.67"]


@pytest.mark.parametrize(
    ("paragraphs", "values", "resolved_value", "paragraph_number"),
    [
        (["See 21 CFR 111.70(a); CFR § 111.75(b)."], ["111.70", "111.75"], "111.75", 1),
        (["See 21 CFR Part 803.", "The definition found in 803.20(c)(1) applies."],
         ["803", "803.20"], "803.20", 2),
        (["See 21 C.F.R. § 111.70 and C.F.R. § 101.4."],
         ["101.4", "111.70"], "101.4", 1),
    ],
)
def test_cfr_resolves_shorthand_with_corroborating_title_21_context(
    paragraphs, values, resolved_value, paragraph_number
):
    actual, evidence, contextual = extract_cfr(paragraphs)
    assert actual == values
    assert contextual
    assert any(item.startswith(f"21 CFR {resolved_value} | Paragraph {paragraph_number}:")
               for item in evidence)


@pytest.mark.parametrize(
    ("paragraphs", "values", "shorthand"),
    [
        (["See 21 CFR 111.70. Elsewhere CFR § 301.50 governs."], ["111.70"], "301.50"),
        (["See 21 CFR 123.4 and 40 CFR 123.8.", "See CFR § 123.5."], ["123.4"], "123.5"),
        (["See 21 CFR 211.67 and 68."], ["211.67"], "68"),
        (["See 21 CFR §§ 117.10(a), (b), and 35 and 117.50."], ["117.10", "117.50"], "35"),
        (["See 21 CFR Part 117, (b), and 117.35."], ["117", "117.35"], "(b)"),
        (["See 21 CFR § (b), (c)(2), and 117.35."], ["117.35"], "(b)"),
        (["See 21 CFR 117.10(a), (b), and 117.35.", "See CFR (d)."], ["117.10", "117.35"], "(d)"),
        (["Certain tobacco products are regulated under C.F.R. § 1100.1.",
          "See 21 C.F.R. Parts 1140, 1141, or 1143."],
         ["1140", "1141", "1143"], "1100.1"),
        (["See 21 CFR Part 111.", "See 40 CFR Part 120. Also see CFR § 111.75."],
         ["111"], "111.75"),
        (["You violated 21 CFR 111.70.", "See § 117.135 for preventive controls."],
         ["111.70"], "§ 117.135"),
        (["See 21 CFR 111.70. Elsewhere, §§ 117.135 and 117.140 are discussed."],
         ["111.70"], "§§ 117.135 and 117.140"),
        (["See 21 CFR 117.10 and 40 CFR 117.20. Elsewhere, § 117.135 is discussed."],
         ["117.10"], "§ 117.135"),
        (["See § 117.135 for preventive controls."], [], "§ 117.135"),
    ],
)
def test_ambiguous_cfr_shorthand_requires_review_at_every_cutoff(paragraphs, values, shorthand):
    result = extract({
        "source_url": "https://www.fda.gov/example",
        "source_sha256": "b" * 64,
        "paragraphs": paragraphs,
    }, threshold=0)
    field = result["fields"]["cfr"]
    assert field["value"] == values
    assert field["review_required"]
    assert field["method"] == "title_21_unresolved_shorthand"
    assert any(item.startswith("Unresolved CFR shorthand | Paragraph ") and shorthand in item
               for item in field["evidence"])


@pytest.mark.parametrize("reference", [
    "See 40 CFR § 117.135.",
    "See 26 U.S.C. § 117.135.",
    "See 26 U.S.C.A. § 117.135.",
    "See 26 U.S.C. §§ 117.135 and § 117.140.",
    "See the California Code of Regulations § 117.135.",
    "See § 117.135 of the FD&C Act.",
    "See § 117.135 (26 U.S.C.).",
    "See § 117.135 of 40 CFR.",
    "See § 117.135 (40 C.F.R.).",
    "Follow your SOP § 117.135.",
    "Follow SOP QA-17 § 117.135.",
    "See § 117.135 of the inspection manual.",
    "See §§ 117.135 and 117.140 of the inspection manual.",
    "See § 117.135 in your operating procedures.",
    "See § 117.135 of this letter.",
    "See § 117.",
    "See § 117, 111.80.",
    "The reading was § 117.135 mg.",
    "The reading was 117.135.",
])
def test_bare_cfr_shorthand_excludes_other_authorities_internal_sections_and_measurements(reference):
    field = extract({
        "source_url": "https://www.fda.gov/example",
        "source_sha256": "b" * 64,
        "paragraphs": [f"See 21 CFR 111.70. {reference}"],
    })["fields"]["cfr"]
    assert field["value"] == ["111.70"]
    assert not field["review_required"]
    assert len(field["evidence"]) == 1


def test_cfr_shorthand_ignores_ordinary_decimals_and_clear_other_title_references():
    result = extract({
        "source_url": "https://www.fda.gov/example",
        "source_sha256": "b" * 64,
        "paragraphs": [
            "See 21 CFR 211.67, and 15 business days later. We measured 211.88 mg.",
            "See 21 CFR 211.67, and 211.88 mg of the sample was then weighed.",
            "See 21 CFR 211.67(a), (b), and 6.5 ppm was detected in the sample.",
            "See 21 CFR 211.67(a), (b), and 6.5% of the samples were retained.",
            "See 21 CFR 211.67(a), (sample), and 6.5 grams were used.",
            "See 21 CFR 211.67(a), (b), and 26 U.S.C. § 211.88.",
            "See 21 CFR 211.67(a), (b), and section 402(g)(1) of the Act.",
            "See 40 CFR 117.3 and CFR § 117.8.",
        ],
    })
    assert result["fields"]["cfr"]["value"] == ["211.67"]
    assert not result["fields"]["cfr"]["review_required"]


@pytest.mark.parametrize(
    ("header", "subject", "office", "paragraph", "competing_evidence"),
    [
        ("Drugs Food & Beverages", "New Drug/Misbranded", "Human Foods Program",
         "We reviewed claims on your butter products calling them unapproved drugs.", "Food"),
        ("Drugs", "New Drug/Misbranded", "Regional Office",
         "We reviewed the labeling of your dietary supplement products.", "Dietary supplements"),
        ("Biologics", "Investigational Device Exemptions (IDE)", "CBER",
         "Your sample self-collection kits are devices used in diagnosis.", "Medical devices"),
        ("Drugs", "Drug Product/Misbranded Advertising", "Office of Prescription Drug Promotion",
         "We reviewed your promotional communication about the injectable drug product.",
         "underlying product"),
    ],
)
def test_broad_product_metadata_with_competing_or_incomplete_evidence_is_routed(
    header, subject, office, paragraph, competing_evidence
):
    result = extract({
        "source_url": "https://www.fda.gov/example",
        "source_sha256": "b" * 64,
        "fda_product": header,
        "subject": subject,
        "office": office,
        "paragraphs": [paragraph] + ["The drug products are new drugs under the Act."] * 4,
    }, threshold=0)
    field = result["fields"]["category"]
    assert field["review_required"]
    assert field["method"] == "product_category_ambiguity"
    assert any(competing_evidence.casefold() in item.casefold() for item in field["evidence"])


def test_a_food_safety_mention_later_in_drug_letter_does_not_create_a_category_conflict():
    field = extract({
        "source_url": "https://www.fda.gov/example",
        "source_sha256": "b" * 64,
        "fda_product": "Drugs",
        "subject": "CGMP/Finished Pharmaceuticals",
        "paragraphs": [
            "We inspected the facility that manufactures your finished pharmaceuticals.",
            "The separate requirements for food safety do not apply to this inspection.",
        ],
    })["fields"]["category"]
    assert field["value"] == "Drugs"
    assert not field["review_required"]


def test_drug_promotion_letter_with_an_identified_drug_application_is_not_ambiguous():
    field = extract({
        "source_url": "https://www.fda.gov/example",
        "source_sha256": "b" * 64,
        "fda_product": "Drugs",
        "office": "Office of Prescription Drug Promotion",
        "subject": "Drug Product/Misbranded Advertising",
        "paragraphs": [
            "We reviewed your promotional communication about the drug product under NDA 123456.",
        ],
    })["fields"]["category"]
    assert field["value"] == "Drugs"
    assert not field["review_required"]


def test_only_substantive_topics_with_traceable_evidence():
    paragraphs = [
        "Your finished drug products are adulterated within the meaning of the Act.",
        "You failed to establish adequate written production and process controls.",
        "Please notify this office at the email address below within 15 working days.",
    ]
    values, evidence = extract_topics(paragraphs, "")
    assert values == ["Adulteration", "Manufacturing practices"]
    assert len(evidence) == 2


@pytest.mark.parametrize(
    ("product", "subject", "paragraph", "expected_category", "food_topic"),
    [
        pytest.param(
            "Drugs", "CGMP/Finished Pharmaceuticals",
            "Your eye drops were prepared under insanitary conditions and may have been contaminated.",
            "Drugs", False, id="drug-sanitation",
        ),
        pytest.param(
            "", "CGMP/Finished Pharmaceuticals",
            "You failed to establish adequate environmental monitoring in your aseptic processing area.",
            "Drugs", False, id="drug-environmental-monitoring",
        ),
        pytest.param(
            "Food & Beverages", "",
            "Your products were prepared under insanitary conditions and may have been contaminated.",
            "Food", True, id="food-sanitation",
        ),
        pytest.param(
            "Animal & Veterinary", "",
            "Your animal food was prepared under insanitary conditions and may have been contaminated.",
            "Veterinary products", True, id="animal-food-sanitation",
        ),
        pytest.param(
            "Drugs", "CGMP/Finished Pharmaceuticals",
            "FDA observed inadequate environmental monitoring on the infant formula line.",
            "Drugs", True, id="food-allegation-in-drug-letter",
        ),
    ],
)
def test_food_safety_controls_require_food_context_in_drug_letters(
    product, subject, paragraph, expected_category, food_topic,
):
    fields = extract({
        "source_url": "https://www.fda.gov/example",
        "source_sha256": "a" * 64,
        "fda_product": product,
        "subject": subject,
        "paragraphs": [paragraph],
    })["fields"]
    topics = fields["topics"]
    assert fields["category"]["value"] == expected_category
    assert ("Food safety controls" in topics["value"]) == food_topic
    assert any(item.startswith("Food safety controls | ") for item in topics["evidence"]) == food_topic
    assert topics["review_required"]
    if expected_category == "Drugs":
        assert "Manufacturing practices" in topics["value"]


@pytest.mark.parametrize(
    ("paragraph", "topic"),
    [
        ("Your firm failed to prepare batch production and control records.", "Recordkeeping"),
        ("You did not establish and keep records that document required training.", "Recordkeeping"),
        ("Our investigators observed incomplete manufacturing records.", "Recordkeeping"),
        ("Your facility did not submit adverse event reports to FDA.", "Reporting or registration"),
        ("You have not submitted a report of correction or removal to FDA.", "Reporting or registration"),
        ("You did not submit an update to your facility's registration.", "Reporting or registration"),
    ],
)
def test_specific_record_or_regulatory_reporting_failures_are_evidenced(paragraph, topic):
    values, evidence = extract_topics([paragraph], "")
    assert topic in values
    assert f"{topic} | Paragraph 1: {paragraph}" in evidence


@pytest.mark.parametrize(
    ("paragraph", "excluded_topic"),
    [
        ("You did not provide documentation to support your response to the inspection.", "Recordkeeping"),
        ("Your firm failed to prepare a production plan and supply completed copies.", "Recordkeeping"),
        ("Your food safety plan does not list the hazards requiring preventive controls.", "Reporting or registration"),
        ("You did not submit documentation in support of proposed corrective actions.", "Reporting or registration"),
        ("Please submit your facility registration update if you have not submitted it.", "Reporting or registration"),
    ],
)
def test_record_and_reporting_rules_preserve_scope(paragraph, excluded_topic):
    assert excluded_topic not in extract_topics([paragraph], "")[0]


def test_record_keeps_source_and_each_field_is_routed_independently():
    source = {
        "source_url": "https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations/warning-letters/example-12345-01152025",
        "source_sha256": "a" * 64,
        "company": "Example Labs",
        "letter_date": "2025-01-15",
        "office": None,
        "subject": "Dietary Supplement adulteration",
        "paragraphs": ["Your dietary supplements were manufactured without CGMP controls under 21 CFR Part 111."],
    }
    result = extract(source, threshold=0.8)
    fields = result["fields"]
    assert len(result["id"]) == 16
    assert result["source_sha256"] == "a" * 64
    assert fields["company"]["value"] == "Example Labs"
    assert fields["category"]["value"] == "Dietary supplements"
    assert fields["cfr"]["value"] == ["111"]
    assert fields["office"]["review_required"] is True
    assert fields["category"]["review_required"] is False
    assert fields["category"]["evidence"]


def test_unknown_category_and_empty_lists_are_reviewed_at_default():
    result = extract({
        "source_url": "https://www.fda.gov/example",
        "source_sha256": "b" * 64,
        "company": "Example",
        "letter_date": "2024-03-01",
        "office": "Regional Office",
        "subject": "",
        "paragraphs": ["A letter without identifiable subject matter."],
    })
    fields = result["fields"]
    assert fields["category"]["value"] == "Other / unclear"
    assert all(fields[name]["review_required"] for name in ("category", "cfr", "topics"))
